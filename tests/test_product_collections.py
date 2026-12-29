"""Recepciones y cobros independientes por producto, fecha y factura."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from pathlib import Path
import pytest
from financial.models import (Quote,Invoice,Payment,DeliveryLine,InvoiceDue,
    InvoiceDueProduct,PaymentDueAllocation,Order)
from financial.activity_calendar import calendar_events
from financial.fiscal import monthly
from financial.tracking_map import tracking_snapshot,map_model
from financial.fulfillment_ui import FulfillmentDialog,InvoiceScheduleDialog
from financial.product_collections_ui import DueProductsDialog
from financial.ui import MainWindow,FormDialog

BASE=Path(__file__).resolve().parents[1]


@pytest.fixture
def setup_sale(store,client,xml_factory):
    q=store.create_quote(client,[dict(name='Equipo entregado',quantity=2,price=1250,unit='Pieza',vat_rate=0),
        dict(name='Trapo',quantity=3,price=218.33333333,unit='Kilogramo',vat_rate=0)],dict(date='01-09-2026',valid_until='31-12-2026'))
    oid=store.get(Quote,q)['order_id']
    def invoice(total):return store.import_xml(xml_factory(total=str(total),subtotal=str(total),vat='0',isr='0'),oid)[0]
    a=invoice('2500');b=invoice('655')
    store.create_delivery(oid,[dict(quote_id=q,item_index=0,quantity=1),dict(quote_id=q,item_index=1,quantity=3)],'01-09-2026')
    lines={l['item_index']:l for l in store.all(DeliveryLine)}
    return oid,a,b,lines


def row(date,amount,line=None,quantity=1):
    return dict(due_date=date,amount=amount,products=[dict(delivery_line_id=line['id'],quantity=quantity)] if line else [])


def test_two_invoices_products_dates_and_only_actual_cash_in_taxes(store,setup_sale):
    oid,a,b,lines=setup_sale
    before=[store.get(Invoice,a),store.get(Invoice,b)]
    store.save_invoice_schedule(a,[row('13-11-2026',2500,lines[0])])
    store.save_invoice_schedule(b,[row('30-10-2026',655,lines[1],3)])
    data=store.order_fulfillment(oid)
    assert {(d['due_date'],d['products'][0]['name'],d['balance']) for d in data['dues']}=={
        ('2026-11-13','Equipo entregado',D(2500)),('2026-10-30','Trapo',D(655))}
    assert [store.get(Invoice,a),store.get(Invoice,b)]==before and not store.all(Payment)
    events=[e for e in calendar_events(store)['events'] if e['kind']=='expected']
    assert len(events)==2 and any('Trapo' in e['title'] and 'recepción' in e['details'] for e in events)
    assert monthly(store,'2026-10')['totals']['income']==0
    due=next(d for d in data['dues'] if d['invoice_id']==b)
    p=store.add_payment(dict(invoice_id=b,due_id=due['id'],date='02-10-2026',amount=655,bank='Transferencia'))
    data=store.order_fulfillment(oid);by_id={i['id']:i for i in data['invoices']}
    assert by_id[b]['balance']==0 and by_id[a]['balance']==2500
    assert data['progress'][0]['remaining']==1 and data['progress'][1]['remaining']==0
    assert len(store.all(Payment))==1 and store.get(Payment,p)['invoice_id']==b


def test_one_invoice_payment_can_target_later_product_before_earlier_date(store,setup_sale):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',1000,lines[0]),row('13-11-2026',1500,lines[1],3)])
    dues=store.order_fulfillment(oid)['dues'];later=next(d for d in dues if d['invoice_id']==a and d['sequence']==2)
    store.add_payment(dict(invoice_id=a,due_id=later['id'],amount=1500,date='03-10-2026'))
    dues=[d for d in store.order_fulfillment(oid)['dues'] if d['invoice_id']==a]
    assert [d['balance'] for d in dues]==[1000,0] and dues[1]['assigned_payments'][0]['amount']==1500


def test_assigning_existing_cash_moves_destination_without_a_second_payment(store,setup_sale):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',1000,lines[0]),row('13-11-2026',1500,lines[1])])
    p=store.add_payment(dict(invoice_id=a,amount=800,date='03-10-2026',bank='Efectivo'))
    before=store.get(Payment,p);dues=store.order_fulfillment(oid)['dues']
    assert dues[0]['balance']==200
    store.assign_payment_due(p,dues[1]['id'],800,'Pago del trapo, según cliente')
    dues=store.order_fulfillment(oid)['dues']
    assert [d['balance'] for d in dues]==[1000,700] and store.get(Payment,p)==before
    store.clear_payment_due(p,dues[1]['id'],'El cliente corrigió el destino')
    assert store.order_fulfillment(oid)['dues'][0]['balance']==200 and len(store.all(Payment))==1


def test_split_cash_respects_payment_and_due_limits_atomically(store,setup_sale):
    oid,a,b,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',1000,lines[0]),row('13-11-2026',1500,lines[1])])
    store.save_invoice_schedule(b,[row('30-10-2026',655)])
    dues=store.order_fulfillment(oid)['dues'];p=store.add_payment(dict(invoice_id=a,amount=900,date='03-10-2026'))
    store.assign_payment_due(p,dues[0]['id'],400,'Parte 1')
    with pytest.raises(ValueError,match='excede el importe del cobro'):store.assign_payment_due(p,dues[1]['id'],600,'Parte 2 incorrecta')
    store.assign_payment_due(p,dues[1]['id'],500,'Parte 2')
    with pytest.raises(ValueError,match='misma factura'):store.assign_payment_due(p,dues[2]['id'],100,'Factura equivocada')
    assert [d['balance'] for d in store.order_fulfillment(oid)['dues'][:2]]==[600,1000]
    assert len(store.all(PaymentDueAllocation))==2 and len(store.all(Payment))==1
    before=len(store.history(oid))
    with pytest.raises(ValueError,match='misma factura'):
        store.add_payment(dict(invoice_id=b,due_id=dues[0]['id'],amount=100,date='03-10-2026'))
    assert len(store.all(Payment))==1 and len(store.history(oid))==before


@pytest.mark.parametrize('quantity',['0','1.1','0.00001','-1'])
def test_bad_received_quantity_rolls_back_reprogramming(store,setup_sale,quantity):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',2500,lines[0])])
    with pytest.raises(ValueError):store.save_invoice_schedule(a,[row('13-11-2026',2500,lines[0],quantity)],'Cambio')
    assert len(store.all(InvoiceDue))==1 and store.order_fulfillment(oid)['dues'][0]['due_date']=='2026-10-30'


def test_product_of_another_order_or_void_reception_is_rejected(store,setup_sale,client):
    oid,a,_,lines=setup_sale
    q=store.create_quote(client,[dict(name='Ajeno',quantity=1,price=1)],dict(date='01-09-2026',valid_until='31-12-2026'))
    other=store.get(Quote,q)['order_id'];store.create_delivery(other,[dict(quote_id=q,item_index=0,quantity=1)],'01-09-2026')
    line=next(l for l in store.all(DeliveryLine) if l['quote_id']==q)
    with pytest.raises(ValueError,match='misma cotización'):store.save_invoice_schedule(a,[row('30-10-2026',2500,line)])
    store.void_delivery(lines[0]['delivery_id'],'Recepción cancelada')
    with pytest.raises(ValueError,match='vigente'):store.save_invoice_schedule(a,[row('30-10-2026',2500,lines[0])])
    assert not store.all(InvoiceDue)


def test_voiding_cash_restores_only_the_target_date_and_keeps_assignment_history(store,setup_sale):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',1000,lines[0]),row('13-11-2026',1500,lines[1])])
    dues=store.order_fulfillment(oid)['dues'];p=store.add_payment(dict(invoice_id=a,due_id=dues[1]['id'],amount=1500,date='03-10-2026'))
    store.void_payment(p,'Transferencia devuelta')
    dues=store.order_fulfillment(oid)['dues']
    assert [d['balance'] for d in dues]==[1000,1500] and not dues[1]['assigned_payments']
    assert len(store.all(PaymentDueAllocation))==1


def test_reprogramming_retains_old_products_and_does_not_reuse_old_money(store,setup_sale):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',2500,lines[0])])
    old=store.order_fulfillment(oid)['dues'][0]
    p=store.add_payment(dict(invoice_id=a,due_id=old['id'],date='03-10-2026',amount=500))
    store.save_invoice_schedule(a,[row('13-11-2026',2000,lines[1])],'Nuevo acuerdo')
    new=store.order_fulfillment(oid)['dues'][0]
    assert new['balance']==2000 and new['products'][0]['name']=='Trapo'
    assert len(store.all(InvoiceDueProduct))==2 and len(store.all(PaymentDueAllocation))==1
    with pytest.raises(ValueError,match='incluido antes'):store.assign_payment_due(p,new['id'],500,'No repetir')


def test_two_concurrent_allocations_cannot_distribute_more_than_one_payment(store,setup_sale):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',1000,lines[0]),row('13-11-2026',1500,lines[1])])
    dues=store.order_fulfillment(oid)['dues'];p=store.add_payment(dict(invoice_id=a,date='03-10-2026',amount=1000))
    def assign(due):
        try:store.assign_payment_due(p,due['id'],800,'Distribución concurrente');return True
        except ValueError:return False
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(assign,dues))
    assert sum(results)==1 and sum(a['amount'] for a in store.all(PaymentDueAllocation) if a['active'])==800


def test_reusing_cash_with_rep_preserves_product_destination(store,setup_sale,xml_factory):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',1000,lines[0]),row('13-11-2026',1500,lines[1])])
    due=store.order_fulfillment(oid)['dues'][1]
    p=store.add_payment(dict(invoice_id=a,due_id=due['id'],date='03-10-2026',amount=800))
    inv=store.get(Invoice,a)
    rep,_=store.import_xml(xml_factory(kind='P',total='0',subtotal='0',vat='0',isr='0',docs=[dict(uuid=inv['uuid'],date='2026-10-03',amount='800',before='2500',after='1700')]))
    store.apply_rep(rep)
    assert len(store.all(Payment))==1 and store.get(Payment,p)['complement_id']==rep
    assert store.order_fulfillment(oid)['dues'][1]['balance']==700


def test_void_receipt_flags_product_reference_and_does_not_change_cash(store,setup_sale):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',2500,lines[0])])
    store.void_delivery(lines[0]['delivery_id'],'Captura incorrecta')
    assert any('recepción anulada' in f[2] for f in store.collection_diagnostics()) and not store.all(Payment)


def test_product_selector_and_schedule_save_retain_exact_received_line(app,store,setup_sale):
    oid,a,_,lines=setup_sale;data=store.order_fulfillment(oid)
    picker=DueProductsDialog(None,data,[]);picker.entries[0][1].setText('0.5');picker.save()
    assert picker.products==[dict(delivery_line_id=lines[0]['id'],quantity='0.5')]
    inv=next(i for i in data['invoices'] if i['id']==a);dialog=InvoiceScheduleDialog(None,store,inv,[])
    dialog.rows.item(0,0).setText('13-11-2026');dialog.set_products(0,picker.products);dialog.save()
    assert dialog.saved and store.order_fulfillment(oid)['dues'][0]['products'][0]['quantity']==D('.5')
    picker.close();dialog.close()


def test_collection_form_prefills_and_atomically_applies_selected_date(app,store,setup_sale,monkeypatch):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('30-10-2026',1000,lines[0]),row('13-11-2026',1500,lines[1])])
    data=store.order_fulfillment(oid);due=data['dues'][1];inv=next(i for i in data['invoices'] if i['id']==a)
    host=MainWindow(store,BASE)
    def save_dialog(dialog):
        assert dialog.widgets['invoice_id'].currentData()==a and dialog.widgets['due_id'].currentData()==due['id']
        assert dialog.widgets['amount'].text()=='1500.00'
        dialog.widgets['date'].setText('03-10-2026');dialog.save();assert dialog.result()==1
        return dialog.result()
    monkeypatch.setattr(FormDialog,'exec',save_dialog)
    host.payment_form(current=inv,due=due)
    assert store.order_fulfillment(oid)['dues'][0]['balance']==1000 and store.order_fulfillment(oid)['dues'][1]['balance']==0
    host.close()


def test_small_screen_has_product_columns_and_selecting_date_follows_invoice(app,store,setup_sale):
    oid,a,b,lines=setup_sale
    store.save_invoice_schedule(a,[row('13-11-2026',2500,lines[0])]);store.save_invoice_schedule(b,[row('30-10-2026',655,lines[1])])
    host=MainWindow(store,BASE);dialog=FulfillmentDialog(host,store,oid,1);dialog.resize(1000,570);dialog.show();app.processEvents()
    assert dialog.dues.columnCount()==11 and dialog.dues.item(0,1).text()
    from financial.ui import selected
    dialog.dues.selectRow(1);assert selected(dialog.invoices)['id']==selected(dialog.dues)['invoice_id']
    assert dialog.height()<=app.primaryScreen().availableGeometry().height()
    dialog.close();host.close()


def test_tracking_map_preserves_products_as_due_evidence(store,setup_sale):
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('13-11-2026',2500,lines[0])])
    model=map_model(tracking_snapshot(store),order_id=oid)
    due=next(n for n in model['nodes'] if n['kind']=='expected')
    assert 'Equipo entregado' in due['detail']


def test_calendar_opens_the_exact_invoice_and_product_date(app,store,setup_sale,monkeypatch):
    from PySide6.QtCore import QDate
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('13-11-2026',2500,lines[0])])
    due=store.order_fulfillment(oid)['dues'][0];host=MainWindow(store,BASE);calendar=host.visual_calendar
    calendar.calendar.setSelectedDate(QDate(2026,11,13));calendar.day_only.setChecked(True)
    calendar.search.setText('Equipo entregado');calendar.show_agenda()
    assert calendar.current_event()['due_id']==due['id']
    seen=[];monkeypatch.setattr(host,'open_fulfillment',lambda *args,**kwargs:seen.append((args,kwargs)))
    calendar.open_order()
    assert seen==[((oid,1,a),dict(due_id=due['id']))]
    host.close()


def test_google_payload_includes_products_without_changing_event_identity(store,setup_sale):
    from financial.google_calendar import event_body
    oid,a,_,lines=setup_sale
    store.save_invoice_schedule(a,[row('13-11-2026',2500,lines[0])])
    due=store.order_fulfillment(oid)['dues'][0]
    event=next(e for e in calendar_events(store)['events'] if e.get('due_id')==due['id'])
    payload=event_body(event,'test-local')
    assert 'Equipo entregado' in payload['description'] and 'recepción' in payload['description']
    assert payload['start']['date']=='2026-11-13' and payload['extendedProperties']['private']['key']=='invoice-due:'+str(due['id'])
