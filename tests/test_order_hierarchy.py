from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
import pytest
from PySide6.QtCore import QPoint
from financial.models import (Order,Quote,Invoice,Payment,Event,Delivery,DeliveryLine,
    CustomerPurchaseOrder,DeliveryPurchaseOrder,InvoicePurchaseOrder,Attachment)
from financial.timeline_board import board_model,archify_board_layout
from financial.activity_calendar import calendar_events
from financial.pending_tasks import pending_tasks

BASE=Path(__file__).resolve().parents[1]


def order(store,quote):return store.get(Quote,quote)['order_id']
def line(quote,qty):return [dict(quote_id=quote,item_index=0,quantity=qty)]
def po(store,oid,number,**values):return store.save_customer_po(oid,dict(number=number,**values))
def invoice(store,make,oid,**values):return store.import_xml(make(**values),oid)[0]
def rep(store,make,ident,amount='1147.50',after='0'):
    return store.import_xml(make(kind='P',subtotal='0',vat='0',isr='0',total='0',docs=[dict(uuid=store.get(Invoice,ident)['uuid'],amount=amount,before='1147.50',after=after,date='2026-10-30')]))[0]
def node(model,kind,ident):return next(n for n in model['nodes'] if n['kind']==kind and n['record_id']==ident)


def test_two_customer_orders_keep_their_delivery_invoice_branches(store,quote,xml_factory,tmp_path):
    oid=order(store,quote);a=po(store,oid,'OC-A');b=po(store,oid,'OC-B')
    i=invoice(store,xml_factory,oid);j=invoice(store,xml_factory,oid)
    da=store.create_delivery(oid,line(quote,1),'02-09-2026',invoice_ids=[i],purchase_order_id=a)
    db=store.create_delivery(oid,line(quote,1),'03-09-2026',invoice_ids=[j],purchase_order_id=b)
    model=board_model(store,oid)
    for delivery,inv,pid in ((da,i,a),(db,j,b)):
        assert node(model,'invoice',inv)['parent']==node(model,'delivery',delivery)['id']
        assert node(model,'delivery',delivery)['parent']==node(model,'purchase_order',pid)['id']
        assert node(model,'purchase_order',pid)['parent']=='quote_'+str(quote)
    assert not store.order_fulfillment(oid)['assumed_deliveries']
    layout=archify_board_layout(model,tmp_path,BASE)
    assert set(layout['positions'])=={n['id'] for n in model['nodes']}


def test_multiple_invoices_below_one_delivery_and_shared_invoice_reference(store,quote,xml_factory):
    oid=order(store,quote);i=invoice(store,xml_factory,oid);j=invoice(store,xml_factory,oid)
    a=store.create_delivery(oid,line(quote,1),'02-09-2026',invoice_ids=[i,j])
    b=store.create_delivery(oid,line(quote,1),'03-09-2026',invoice_ids=[i])
    model=board_model(store,oid)
    assert node(model,'invoice',i)['parent']==node(model,'delivery',a)['id']
    assert node(model,'invoice',j)['parent']==node(model,'delivery',a)['id']
    aliases=[n for n in model['nodes'] if n.get('stage_label')=='Factura compartida']
    assert len(aliases)==1 and aliases[0]['parent']==node(model,'delivery',b)['id'] and not aliases[0]['amount']
    assert len(store.all(Invoice))==2 and not store.all(Payment)


def test_implicit_delivery_has_no_fake_date_quantity_or_database_event(store,quote,xml_factory):
    oid=order(store,quote);ident=invoice(store,xml_factory,oid);before=deepcopy(store.all(Event))
    data=store.order_fulfillment(oid);model=board_model(store,oid)
    assumed=data['assumed_deliveries'][0]
    assert assumed['basis_uuid']==store.get(Invoice,ident)['uuid'] and not assumed['date']
    assert not data['has_deliveries'] and data['progress'][0]['delivered']==0
    assert not store.all(Delivery) and not store.all(DeliveryLine) and store.all(Event)==before
    actual=store.create_delivery(oid,line(quote,2),'30-10-2026',invoice_ids=[ident])
    model=board_model(store,oid)
    assert not store.order_fulfillment(oid)['assumed_deliveries']
    assert node(model,'invoice',ident)['parent']==node(model,'delivery',actual)['id']


def test_explicit_direct_delivery_does_not_get_assigned_to_sole_or_multiple_oc(store,quote,xml_factory):
    oid=order(store,quote);po(store,oid,'OC-A');ident=invoice(store,xml_factory,oid)
    delivery=store.create_delivery(oid,line(quote,2),'30-10-2026',invoice_ids=[ident],purchase_order_explicit=True)
    for _ in range(2):
        data=store.order_fulfillment(oid);model=board_model(store,oid)
        assert data['invoices'][0]['purchase_order_ids']==[] and not data['invoices'][0]['po_ambiguous']
        assert node(model,'delivery',delivery)['parent']=='quote_'+str(quote)
        if len(data['purchase_orders'])==1:po(store,oid,'OC-B')


def test_multiple_oc_require_explicit_invoice_choice_and_wrong_order_is_rejected(store,quote,client,xml_factory):
    oid=order(store,quote);a=po(store,oid,'OC-A');po(store,oid,'OC-B');ident=invoice(store,xml_factory,oid)
    assert store.order_fulfillment(oid)['tracking']['po_ambiguous']
    store.link_invoice_po(ident,a,'Productos de la OC A confirmados')
    assert store.order_fulfillment(oid)['invoices'][0]['purchase_order_ids']==[a]
    other=store.create_quote(client,[dict(name='Otro',quantity=1,price=10)],dict(date='01-09-2026',valid_until='31-12-2026'))
    wrong=po(store,order(store,other),'OC-C')
    before=store.all(Event)
    with pytest.raises(ValueError):store.link_invoice_po(ident,wrong,'No corresponde')
    assert store.all(Event)==before and store.all(InvoicePurchaseOrder)[0]['purchase_order_id']==a


def test_po_quote_scope_rejects_other_quote_products_and_rollback(store,quote,client):
    oid=order(store,quote);other=store.create_quote(client,[dict(name='Ampliación',quantity=1,price=10)],dict(date='01-09-2026',valid_until='31-12-2026'))
    store.link_quote(other,oid);p=po(store,oid,'OC-A',quote_id=quote)
    with pytest.raises(ValueError,match='otra cotización'):store.create_delivery(oid,line(other,1),'02-09-2026',purchase_order_id=p)
    assert not store.all(Delivery)


def test_legacy_po_keeps_document_and_no_guessed_issue_date_when_materialized(store,quote,tmp_path):
    oid=order(store,quote);store.update_order(oid,dict(document_code='OC-ANTERIOR'))
    path=tmp_path/'oc.pdf';path.write_bytes(b'%PDF-1.4\n%%EOF');store.attach(oid,path,'Orden de compra')
    data=store.order_fulfillment(oid);assert data['purchase_orders'][0]['id']==-oid
    assert not store.all(CustomerPurchaseOrder) and not data['purchase_orders'][0]['issued_date']
    ident=store.save_customer_po(oid,dict(number='OC-EDITADA'),-oid)
    data=store.order_fulfillment(oid);assert len(data['purchase_orders'])==1
    assert data['purchase_orders'][0]['id']==ident and len(data['purchase_orders'][0]['documents'])==1
    assert not data['purchase_orders'][0]['issued_date'] and store.get(Order,oid)['document_code']=='OC-EDITADA'


def test_cash_closes_then_partial_new_invoice_and_manual_reopen_keep_correct_status(store,quote,xml_factory):
    oid=order(store,quote);ident=invoice(store,xml_factory,oid)
    pay=store.add_payment(dict(invoice_id=ident,amount='1147.50',date='30-10-2026'))
    data=store.order_fulfillment(oid)
    assert data['tracking']['closed'] and data['tracking']['pending'] # fiscal REP still pending
    store.reopen_tracking(oid,'Error en el RFC, revisar factura')
    assert store.order_fulfillment(oid)['tracking']['status']=='Reabierta'
    assert any(t['id']=='reopened:'+str(oid) for t in pending_tasks(store))
    store.resume_tracking_auto(oid,'Revisión terminada')
    assert store.order_fulfillment(oid)['tracking']['closed']
    other=invoice(store,xml_factory,oid)
    assert not store.order_fulfillment(oid)['tracking']['closed']
    store.add_payment(dict(invoice_id=other,amount=20,date='30-10-2026'))
    assert not store.order_fulfillment(oid)['tracking']['closed']
    store.void_payment(pay,'Pago anulado')
    assert not store.order_fulfillment(oid)['invoices'][0]['tracking_closed']


def test_full_rep_closes_administratively_without_posting_duplicate_cash(store,quote,xml_factory):
    oid=order(store,quote);ident=invoice(store,xml_factory,oid)
    store.save_invoice_schedule(ident,[dict(due_date='13-11-2026',amount='1147.50')])
    rid=rep(store,xml_factory,ident);before=deepcopy(store.all(Event));data=store.order_fulfillment(oid)
    assert data['tracking']['closed'] and data['invoices'][0]['payment_to_reconcile']==D('1147.50')
    assert not store.all(Payment) and store.all(Event)==before
    assert not [e for e in calendar_events(store)['events'] if e['kind']=='expected']
    model=board_model(store,oid);r=node(model,'rep',rid);pay=next(n for n in model['nodes'] if n['kind']=='payment_documented')
    assert r['parent']==node(model,'invoice',ident)['id'] and pay['parent']==r['id'] and pay['date']=='2026-10-30'
    store.apply_rep(rid);model=board_model(store,oid)
    assert len(store.all(Payment))==1 and not [n for n in model['nodes'] if n['kind']=='payment_documented']
    assert node(model,'payment',store.all(Payment)[0]['id'])['parent']==node(model,'rep',rid)['id']
    assert store.order_fulfillment(oid)['tracking']['closed']


def test_partial_rep_and_registered_remaining_delivery_do_not_close_whole_order(store,quote,xml_factory):
    oid=order(store,quote);ident=invoice(store,xml_factory,oid)
    rep(store,xml_factory,ident,'100','1047.50')
    assert not store.order_fulfillment(oid)['tracking']['closed']
    store.add_payment(dict(invoice_id=ident,amount='1147.50',date='30-10-2026'))
    assert store.order_fulfillment(oid)['tracking']['closed']
    store.create_delivery(oid,line(quote,1),'30-10-2026',invoice_ids=[ident])
    data=store.order_fulfillment(oid)
    assert data['invoices'][0]['tracking_closed'] and data['tracking']['real_delivery_pending'] and not data['tracking']['closed']


def test_customer_po_ui_and_context_offer_hierarchy_and_reopen(app,store,quote,xml_factory,monkeypatch,tmp_path):
    from financial.order_hierarchy_ui import CustomerPOManager
    from financial.ui import MainWindow
    from PySide6.QtGui import QDesktopServices
    oid=order(store,quote);pid=po(store,oid,'OC-A');ident=invoice(store,xml_factory,oid)
    proof=tmp_path/'oc.pdf';proof.write_bytes(b'%PDF-1.4\n%%EOF');store.attach_customer_po(oid,pid,proof)
    host=MainWindow(store,BASE);manager=CustomerPOManager(host,store,oid)
    assert manager.pos.rowCount()==1 and manager.invoices.rowCount()==1;manager.close()
    board=host.timeline_board;model=board_model(store,oid);n=node(model,'invoice',ident)
    menu=board.context_menu(n,QPoint(20,20));labels={a.text() for a in menu.actions()}
    assert 'OC del cliente / relacionar ramas' in labels and 'Registrar entrega real de productos' in labels
    assert 'Reabrir seguimiento / revisar incidencia' in labels;menu.close()
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toLocalFile()) or True)
    board.open_document(node(model,'purchase_order',pid),'PDF')
    assert len(opened)==1 and Path(opened[0]).is_file();host.close()


def test_excluded_rep_reopens_and_restores_its_calendar_without_losing_history(store,quote,xml_factory):
    oid=order(store,quote);ident=invoice(store,xml_factory,oid)
    store.update_order(oid,dict(state='A. Pedido en proceso',due_date='13-11-2026'))
    rid=rep(store,xml_factory,ident)
    assert store.order_fulfillment(oid)['tracking']['closed']
    store.invoice_flags(rid,False,False,'Complemento emitido con error')
    assert not store.order_fulfillment(oid)['tracking']['closed']
    assert [e for e in calendar_events(store)['events'] if e['kind']=='expected']
    model=board_model(store,oid);doc=next(n for n in model['nodes'] if n['kind']=='payment_documented')
    assert doc['status']=='XML excluido' and not store.all(Payment)


def test_paid_invoice_is_not_forecast_again_while_other_merchandise_is_pending(store,quote,xml_factory):
    oid=order(store,quote);ident=invoice(store,xml_factory,oid)
    store.create_delivery(oid,line(quote,1),'30-10-2026',invoice_ids=[ident])
    store.update_order(oid,dict(due_date='13-11-2026'))
    rep(store,xml_factory,ident)
    data=store.order_fulfillment(oid)
    assert not data['tracking']['closed'] and data['invoices'][0]['tracking_closed']
    assert not [e for e in calendar_events(store)['events'] if e['kind']=='expected']


def test_void_customer_po_cannot_remove_inferred_links_and_cancelled_oc_is_historical(store,quote,xml_factory):
    oid=order(store,quote);pid=po(store,oid,'OC-A');ident=invoice(store,xml_factory,oid)
    with pytest.raises(ValueError,match='vigentes'):store.void_customer_po(oid,pid,'No usar')
    second=po(store,oid,'OC-B');store.link_invoice_po(ident,pid,'Confirmado')
    store.void_customer_po(oid,second,'El cliente retiró esta OC sin entregas')
    model=board_model(store,oid)
    assert node(model,'purchase_order',second)['status']=='Anulada'
    assert not any(n['title']=='OC por relacionar' for n in model['nodes'])


def test_shared_rep_only_concludes_and_displays_payments_of_its_own_order(store,quote,client,xml_factory):
    oid=order(store,quote);ident=invoice(store,xml_factory,oid)
    other=store.create_quote(client,[dict(name='Otra operación',quantity=1,price=100)],dict(date='01-09-2026',valid_until='31-12-2026'))
    other_oid=order(store,other);second=invoice(store,xml_factory,other_oid)
    docs=[dict(uuid=store.get(Invoice,i)['uuid'],amount='1147.50',before='1147.50',after='0',date='2026-10-30') for i in (ident,second)]
    rid=store.import_xml(xml_factory(kind='P',subtotal='0',vat='0',isr='0',total='0',docs=docs))[0]
    for current,inv in ((oid,ident),(other_oid,second)):
        data=store.order_fulfillment(current);model=board_model(store,current)
        assert data['tracking']['closed'] and data['invoices'][0]['documented_payment']==D('1147.50')
        assert node(model,'rep',rid)['parent']==node(model,'invoice',inv)['id']
        assert len([n for n in model['nodes'] if n['kind']=='payment_documented'])==1
    assert not store.all(Payment)


def test_reopening_uses_local_civil_date_and_notes_stay_under_customer_po(store,quote,monkeypatch):
    import financial.order_hierarchy as module
    from financial.timeline_board import add_board_note
    oid=order(store,quote);pid=po(store,oid,'OC-A')
    monkeypatch.setattr(module,'stamp',lambda:'2026-11-03T02:00:00+00:00')
    store.reopen_tracking(oid,'Revisión nocturna')
    assert store.order_fulfillment(oid)['tracking']['date']=='2026-11-02'
    add_board_note(store,oid,'purchase_order',pid,'Recepción por confirmar')
    model=board_model(store,oid);note=next(n for n in model['nodes'] if n['kind']=='note')
    assert note['parent']==node(model,'purchase_order',pid)['id']
