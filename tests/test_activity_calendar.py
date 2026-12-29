from pathlib import Path
from decimal import Decimal as D
from PySide6.QtCore import QDate
from financial.models import Quote,Invoice,InvoiceDocument,Event,Payment,Order
from financial.activity_calendar import calendar_events,local_day
from financial.ui import MainWindow
from financial.payment_plans import schedule,WITHOUT_CFDI
from financial.validation import STATES

BASE=Path(__file__).resolve().parents[1]


def expected(store):return [e for e in calendar_events(store)['events'] if e['kind']=='expected']


def test_estimates_exclude_proposals_cancelled_and_paid_orders(store,quote):
    order=store.get(Quote,quote)['order_id'];store.update_order(order,dict(due_date='06-11-2026'))
    assert not expected(store)
    store.update_order(order,dict(state=STATES[1]));assert not expected(store)
    store.update_order(order,dict(state=STATES[2],requires_po=False));assert len(expected(store))==1
    store.add_payment(dict(order_id=order,date='01-09-2026',amount=200))
    assert expected(store)[0]['amount']==D('947.50')
    store.update_order(order,dict(state='D. Cotización cancelada'));assert not expected(store)
    store.update_order(order,dict(state=STATES[2],requires_po=False))
    store.add_payment(dict(order_id=order,date='02-09-2026',amount='947.50'));assert not expected(store)


def test_installments_replace_single_estimate_and_follow_real_abonos(store,quote):
    order=store.get(Quote,quote)['order_id'];store.update_order(order,dict(fiscal_mode=WITHOUT_CFDI,due_date='30-11-2026'))
    store.save_payment_plan(order,schedule('1147.50','01-11-2026',3,'Mensual'))
    rows=expected(store);assert len(rows)==3 and all(e['id'].startswith('installment:') for e in rows)
    store.add_payment(dict(order_id=order,date='01-09-2026',amount=400,bank='Efectivo'))
    rows=expected(store);assert len(rows)==2 and sum(e['amount'] for e in rows)==D('747.50')


def test_load_dates_are_distinct_from_emission_and_formats_group_per_day(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];inv,_=store.import_xml(xml_factory(issued='2026-09-01T12:00:00'),order)
    uuid=store.get(Invoice,inv)['uuid']
    with store.transaction() as s:
        for doc in s.query(InvoiceDocument).filter_by(invoice_id=inv):doc.created='2026-10-17T12:00:00-06:00'
        for e in s.query(Event).filter_by(action='CFDI importado'):
            if uuid in e.notes:e.created='2026-10-17T12:00:00-06:00'
        original=s.query(InvoiceDocument).filter_by(invoice_id=inv).first()
        s.add(InvoiceDocument(invoice_id=inv,name='representacion.pdf',kind='PDF',path=original.path,sha256='0'*64,created='2026-10-17T12:01:00-06:00'))
    rows=[e for e in calendar_events(store)['events'] if e['invoice_id']==inv]
    assert len(rows)==1 and rows[0]['date']=='2026-10-17' and rows[0]['formats']=='PDF + XML'
    emitted=[e for e in calendar_events(store,'issued')['events'] if e['invoice_id']==inv]
    assert len(emitted)==1 and emitted[0]['date']=='2026-09-01'


def test_unrecoverable_upload_date_is_never_replaced_by_emission(store,xml_factory):
    inv,_=store.import_xml(xml_factory())
    with store.transaction() as s:
        for doc in s.query(InvoiceDocument):doc.created=''
        for e in s.query(Event).filter_by(action='CFDI importado'):e.created=''
    result=calendar_events(store);assert not result['events'] and result['undated']==[store.get(Invoice,inv)['uuid']]


def test_rep_shared_between_orders_has_one_document_event_without_fake_cash(store,quote,client,xml_factory):
    one=store.get(Quote,quote)['order_id']
    second=store.create_quote(client,[dict(name='Otra compra',quantity=1,price=1000,vat_rate='.16')],dict(date='2026-09-01',valid_until='2026-12-31',isr_rate='.0125'))
    two=store.get(Quote,second)['order_id'];a,_=store.import_xml(xml_factory(),one);b,_=store.import_xml(xml_factory(),two)
    rep,_=store.import_xml(xml_factory(kind='P',subtotal='0',vat='0',isr='0',total='0',issued='2026-10-05T10:00:00',docs=[dict(uuid=store.get(Invoice,i)['uuid'],amount='1147.50',date='2026-10-02') for i in (a,b)]))
    before=store.all(Payment);result=calendar_events(store)
    events=[e for e in result['events'] if e['kind']=='rep']
    assert len(events)==1 and set(events[0]['order_ids'])=={one,two} and events[0]['order_id'] is None
    assert events[0]['amount'] is None and '02-10-2026' in events[0]['details'] and store.all(Payment)==before
    store.apply_rep(rep);rows=calendar_events(store)['events']
    assert len([e for e in rows if e['kind']=='payment'])==2 and len([e for e in rows if e['kind']=='rep'])==1


def test_excluded_documents_and_voided_payments_require_history(store,quote,xml_factory):
    inv,_=store.import_xml(xml_factory(),store.get(Quote,quote)['order_id'])
    pay=store.add_payment(dict(invoice_id=inv,date='2026-09-02',amount=100))
    store.void_payment(pay,'Captura incorrecta');store.invoice_flags(inv,False,False,'Sustitución')
    assert not calendar_events(store)['events']
    rows=calendar_events(store,include_history=True)['events'];assert len(rows)==2 and all(not e['active'] for e in rows)


def test_calendar_timestamp_uses_mexico_without_moving_civil_date():
    assert local_day('2026-10-02T01:00:00+00:00')=='2026-10-01'
    assert local_day('02-10-2026')=='2026-10-02' and local_day('inválido')==''


def test_pending_xml_evidence_is_visible_and_relinked_files_are_not_duplicated(store,quote,xml_factory,tmp_path):
    order=store.get(Quote,quote)['order_id'];file=tmp_path/'evidencia.pdf';file.write_bytes(b'%PDF-1.4 fixture')
    store.attach(order,file,'Factura timbrada / XML pendiente')
    rows=calendar_events(store)['events'];assert len(rows)==1 and rows[0]['state']=='Evidencia sin XML' and rows[0]['amount'] is None
    assert not calendar_events(store,'issued')['events']
    xml=xml_factory();store.attach(order,xml,'Complemento de pago / XML pendiente');inv,_=store.import_xml(xml,order)
    rows=calendar_events(store)['events']
    assert len(rows)==2 and sum(e['invoice_id']==inv for e in rows)==1


def test_calendar_filters_navigation_fit_and_refresh_do_not_change_money(app,store,quote):
    order=store.get(Quote,quote)['order_id'];store.update_order(order,dict(state=STATES[2],requires_po=False,due_date='06-11-2026'))
    window=MainWindow(store,BASE);window.resize(1024,600);window.show();window.open_activity_calendar();widget=window.visual_calendar
    widget.calendar.setCurrentPage(2026,11);app.processEvents();assert widget.agenda.rowCount()==1
    assert widget.calendar.height()>=280 and widget.agenda.viewport().height()>=70 and window.receipt_search.isHidden()
    widget.search.setText('no-existe');assert widget.agenda.rowCount()==0
    widget.search.setText('');widget.toggles['expected'].setChecked(False);assert widget.agenda.rowCount()==0
    widget.toggles['expected'].setChecked(True);widget.calendar.setSelectedDate(QDate(2026,11,6));assert widget.day_only.isChecked() and widget.agenda.rowCount()==1
    widget.shift(-1);assert widget.calendar.monthShown()==10 and not widget.day_only.isChecked()
    before=store.all(Payment);widget.refresh();widget.refresh();assert store.all(Payment)==before
    store.add_payment(dict(order_id=order,date='01-09-2026',amount=100));window.refresh_all();widget.calendar.setCurrentPage(2026,11)
    assert widget.current_event()['amount']==D('1047.50')
    window.close()
