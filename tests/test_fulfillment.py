from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest
from financial.models import Quote,Order,Invoice,Payment,Delivery,DeliveryLine,DeliveryInvoice,InvoiceDue,InvoiceProgress
from financial.validation import PARTIAL_DELIVERY,STATES
from financial.activity_calendar import calendar_events
from financial.pending_tasks import pending_tasks
from financial.fiscal import monthly


@pytest.fixture
def sale(store,client):
    quote=store.create_quote(client,[dict(name='Producto A',sku='A',quantity='2',price='100',vat_rate='.16',unit='Pieza'),
        dict(name='Producto B',sku='B',quantity='3',price='200',vat_rate='.16',unit='Pieza')],dict(date='01-09-2026',valid_until='31-12-2026',isr_rate='.0125'))
    return quote,store.get(Quote,quote)['order_id']


def items(quote,index,qty):return [dict(quote_id=quote,item_index=index,quantity=qty)]


def invoice(store,xml_factory,order,base='100',vat='16',isr='1.25',total='114.75'):
    return store.import_xml(xml_factory(subtotal=base,vat=vat,isr=isr,total=total),order)[0]


def test_delivery_partial_quantity_and_remainder_are_separate_from_money(store,sale):
    q,o=sale;before=deepcopy(store.get(Quote,q));financial=store.get(Order,o)['total']
    first=store.create_delivery(o,items(q,0,'.5'),'01-09-2026')
    data=store.order_fulfillment(o)
    assert data['progress'][0]['delivered']==D('.5') and data['progress'][0]['remaining']==D('1.5')
    assert data['progress'][1]['remaining']==3 and data['delivery_status']=='Mercancía parcialmente entregada'
    assert store.get(Order,o)['state']==PARTIAL_DELIVERY and store.get(Order,o)['total']==financial and not store.all(Payment)
    store.create_delivery(o,items(q,0,'1.5')+items(q,1,'3'),'02-09-2026')
    assert store.order_fulfillment(o)['delivery_complete'] and store.get(Order,o)['state']==STATES[3]
    assert store.get(Quote,q)==before and len(store.all(DeliveryLine))==3
    store.void_delivery(first,'Cantidad capturada equivocadamente')
    assert store.order_fulfillment(o)['progress'][0]['remaining']==D('.5') and store.get(Order,o)['state']==PARTIAL_DELIVERY
    assert len(store.all(Delivery))==2 and not store.get(Delivery,first)['active']


@pytest.mark.parametrize('rows',[lambda q:items(q,0,3),lambda q:items(q,0,1)+items(q,0,1),lambda q:items(q,0,'0.00001'),lambda q:items(q,0,-1)])
def test_invalid_delivery_rolls_back_without_headers_or_lines(store,sale,rows):
    q,o=sale;before=store.history(o)
    with pytest.raises(ValueError):store.create_delivery(o,rows(q),'01-09-2026')
    assert not store.all(Delivery) and not store.all(DeliveryLine) and store.history(o)==before


def test_delivery_of_other_order_or_unaccepted_revision_is_rejected(store,sale,client):
    q,o=sale;revision=store.create_quote(client,store.get(Quote,q)['items'],dict(date='02-09-2026',valid_until='31-12-2026'),q)
    with pytest.raises(ValueError):store.create_delivery(o,items(revision,0,1),'01-09-2026')
    other=store.create_quote(client,[dict(name='Otro',quantity=1,price=1)],dict(date='01-09-2026',valid_until='31-12-2026'))
    with pytest.raises(ValueError):store.create_delivery(o,items(other,0,1),'01-09-2026')


def test_concurrent_deliveries_cannot_exceed_pending_quantity(store,sale):
    q,o=sale
    def act(_):
        try:return store.create_delivery(o,items(q,0,2),'01-09-2026')
        except ValueError:return None
    with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(act,range(2)))
    assert sum(x is not None for x in result)==1 and store.order_fulfillment(o)['progress'][0]['delivered']==2


def test_delivery_invoice_links_are_manual_many_to_many_and_order_scoped(store,sale,client,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o);b=invoice(store,xml_factory,o)
    first=store.create_delivery(o,items(q,0,1),'01-09-2026',invoice_ids=[a])
    second=store.create_delivery(o,items(q,1,1),'02-09-2026',invoice_ids=[a,b])
    store.link_delivery_invoice(first,a,'Repetición del vínculo')
    assert len(store.all(DeliveryInvoice))==3
    data=store.order_fulfillment(o);assert set(next(i for i in data['invoices'] if i['id']==a)['delivery_ids'])=={first,second}
    other=store.create_quote(client,[dict(name='Otra',quantity=1,price=100)],dict(date='01-09-2026',valid_until='31-12-2026'))
    bad=invoice(store,xml_factory,store.get(Quote,other)['order_id'])
    with pytest.raises(ValueError):store.link_delivery_invoice(first,bad,'Orden incorrecta')
    store.unlink_delivery_invoice(first,a,'Asociación incorrecta')
    assert len(store.all(DeliveryInvoice))==3 and next(i for i in store.order_fulfillment(o)['invoices'] if i['id']==a)['delivery_ids']==[second]


def test_cannot_replace_delivered_quote_or_claim_full_delivery_early(store,sale,client):
    q,o=sale;store.create_delivery(o,items(q,0,1),'01-09-2026')
    with pytest.raises(ValueError,match='cantidades'):store.update_order(o,dict(state=STATES[3]))
    rev=store.create_quote(client,store.get(Quote,q)['items'],dict(date='02-09-2026',valid_until='31-12-2026'),q)
    with pytest.raises(ValueError,match='entregas activas'):store.accept_quote(rev)


def test_invoice_schedules_have_independent_dates_and_only_their_own_cash(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o);b=invoice(store,xml_factory,o,base='700',vat='112',isr='8.75',total='803.25')
    store.update_order(o,dict(state=STATES[2],due_date='30-11-2026'))
    store.save_invoice_schedule(a,[dict(due_date='13-11-2026',amount='114.75')]);store.save_invoice_schedule(b,[dict(due_date='30-11-2026',amount='803.25')])
    cash_before=store.all(Payment);forecast=[e for e in calendar_events(store)['events'] if e['kind']=='expected']
    assert len(forecast)==2 and {(e['invoice_id'],e['date'],e['amount']) for e in forecast}=={(a,'2026-11-13',D('114.75')),(b,'2026-11-30',D('803.25'))}
    assert store.all(Payment)==cash_before and monthly(store,'2026-11')['totals']['income']==0
    pay=store.add_payment(dict(invoice_id=a,date='02-10-2026',amount='114.75'))
    rows=store.order_fulfillment(o)['dues'];assert next(d for d in rows if d['invoice_id']==a)['balance']==0 and next(d for d in rows if d['invoice_id']==b)['balance']==D('803.25')
    assert len([e for e in calendar_events(store)['events'] if e['kind']=='expected'])==1
    store.void_payment(pay,'Movimiento no recibido');assert len([e for e in calendar_events(store)['events'] if e['kind']=='expected'])==2


def test_reprogramming_uses_paid_baseline_and_preserves_prior_agreement(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o)
    store.save_invoice_schedule(a,[dict(due_date='13-11-2026',amount='114.75')])
    pay=store.add_payment(dict(invoice_id=a,date='02-10-2026',amount='40'))
    with pytest.raises(ValueError,match='Motivo'):store.save_invoice_schedule(a,[dict(due_date='30-11-2026',amount='74.75')])
    store.save_invoice_schedule(a,[dict(due_date='30-11-2026',amount='74.75')],reason='Nuevo acuerdo')
    assert len(store.all(InvoiceDue))==2 and sum(d['active'] for d in store.all(InvoiceDue))==1
    row=store.order_fulfillment(o)['dues'][0];assert row['paid_baseline']==40 and row['balance']==D('74.75')
    store.add_payment(dict(invoice_id=a,date='03-10-2026',amount='20'));assert store.order_fulfillment(o)['dues'][0]['balance']==D('54.75')
    store.void_payment(pay,'Pago original anulado')
    inv=store.order_fulfillment(o)['invoices'][0];assert inv['unplanned']==20 and inv['balance']==D('94.75')


def test_gross_reference_does_not_change_xml_or_create_excess_balance(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o);before=store.get(Invoice,a)
    with pytest.raises(ValueError,match='saldo neto'):store.save_invoice_schedule(a,[dict(due_date='13-11-2026',amount='116')])
    store.save_invoice_schedule(a,[dict(due_date='13-11-2026',amount='114.75',reported_amount='116')])
    row=store.order_fulfillment(o)['dues'][0];assert row['discrepancy']==D('1.25') and row['balance']==D('114.75')
    assert store.get(Invoice,a)==before and not store.all(Payment)


def test_one_paid_ppd_with_rep_does_not_require_rep_for_unpaid_second_invoice(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o);b=invoice(store,xml_factory,o)
    uid=store.get(Invoice,a)['uuid'];rep,_=store.import_xml(xml_factory(kind='P',subtotal='0',total='0',vat='0',isr='0',docs=[dict(uuid=uid,amount='114.75',date='2026-10-02',before='114.75',after='0')]))
    store.apply_rep(rep);store.update_order(o,dict(state=STATES[6]))
    data=store.order_fulfillment(o);by_id={i['id']:i for i in data['invoices']}
    assert by_id[a]['rep_status']=='Complementos completos' and by_id[b]['rep_status']=='Sin cobros' and data['collection_status']=='Cobro parcial'
    store.add_payment(dict(invoice_id=b,date='03-10-2026',amount=10))
    with pytest.raises(ValueError,match='sin complemento'):store.update_order(o,dict(state=STATES[6]))


def test_portal_status_is_per_invoice_and_rep_not_whole_order(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o);b=invoice(store,xml_factory,o)
    store.set_invoice_portal(a,'03-10-2026','Confirmado por el usuario')
    rows={i['id']:i for i in store.order_fulfillment(o)['invoices']}
    assert rows[a]['portal_date']=='2026-10-03' and not rows[b]['portal_date']
    assert store.all(InvoiceProgress)[0]['invoice_id']==a


def test_multiple_invoices_without_dates_generate_tasks_not_one_invented_due_date(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o);b=invoice(store,xml_factory,o);store.update_order(o,dict(state=STATES[2],due_date='30-11-2026'))
    result=calendar_events(store)
    assert not [e for e in result['events'] if e['kind']=='expected'] and len(result['pending_forecasts'])==2
    tasks=pending_tasks(store);assert {t['invoice_id'] for t in tasks if t['id'].startswith('due:')}=={a,b}


def test_cancelled_invoice_calendar_does_not_revive_old_general_date(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o);store.update_order(o,dict(state=STATES[2],due_date='30-11-2026'))
    store.save_invoice_schedule(a,[dict(due_date='13-11-2026',amount='114.75')]);store.cancel_invoice_schedule(a,'Cambió el acuerdo')
    assert not [e for e in calendar_events(store)['events'] if e['kind']=='expected']
    assert any(t['id']=='due:'+str(a) for t in pending_tasks(store))


def test_stale_calendar_editor_cannot_overwrite_another_revision(store,sale,xml_factory):
    q,o=sale;a=invoice(store,xml_factory,o)
    store.save_invoice_schedule(a,[dict(due_date='13-11-2026',amount='114.75')],expected_revision=0)
    with pytest.raises(ValueError,match='cambiaron'):store.save_invoice_schedule(a,[dict(due_date='30-11-2026',amount='114.75')],reason='Cambio',expected_revision=0)
    assert len(store.all(InvoiceDue))==1 and store.order_fulfillment(o)['dues'][0]['due_date']=='2026-11-13'
