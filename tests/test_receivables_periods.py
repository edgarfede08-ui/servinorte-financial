from pathlib import Path
from decimal import Decimal as D
import pytest
from financial.models import Quote,Order,Invoice,Payment,PaymentPlan,TaxDeclaration
from financial.validation import STATES,QUOTE_RECEIVABLE,receivable_order
from financial.payment_plans import schedule
from financial.fiscal import monthly,annual
from financial.fiscal_periods import month_period,year_period,period_documents
from financial.ui import MainWindow
BASE=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('state,expected',[(STATES[0],False),(STATES[1],False),('D. Cotización cancelada',False),
    (STATES[2],True),(STATES[3],True),('C. Pendiente',True),(QUOTE_RECEIVABLE,True)])
def test_receivable_state_policy(state,expected):assert receivable_order(dict(state=state))==expected


def test_dashboard_excludes_proposals_without_losing_their_history(app,store,quote):
    ident=store.get(Quote,quote)['order_id'];window=MainWindow(store,BASE)
    assert window.kpi_labels['balance'].text()=='$0.00 '
    assert window.dashboard.item(0,3).text()=='Propuesta; no suma'
    store.update_order(ident,dict(state=STATES[1]));window.refresh_all()
    assert window.kpi_labels['balance'].text()=='$0.00 '
    store.create_delivery(ident,[dict(quote_id=quote,item_index=0,quantity='2')],'2026-09-02');window.refresh_all()
    assert '1,147.50' in window.kpi_labels['balance'].text()
    store.update_order(ident,dict(state='D. Cotización cancelada'));window.refresh_all()
    assert window.kpi_labels['balance'].text()=='$0.00 ' and store.get(Quote,quote)
    window.close()


def test_plan_activates_quotation_receivable_and_mode_change_preserves_cash(store,quote):
    ident=store.get(Quote,quote)['order_id']
    with pytest.raises(ValueError,match='modalidad'):store.update_order(ident,dict(state=QUOTE_RECEIVABLE))
    store.update_order(ident,dict(fiscal_mode='Sin comprobante fiscal'))
    store.save_payment_plan(ident,schedule('1147.50','01-11-2026',3,'Mensual'))
    assert store.get(Order,ident)['state']==QUOTE_RECEIVABLE
    store.add_payment(dict(order_id=ident,date='01-09-2026',amount=100,bank='Efectivo'))
    store.update_order(ident,dict(fiscal_mode='Con comprobante fiscal'))
    assert store.get(Order,ident)['state']=='C. Pendiente' and store.orders()[0]['received']==100
    assert not store.all(PaymentPlan)[0]['active']


@pytest.mark.parametrize('value,first,last,due',[
 ('2026-09','2026-09-01','2026-09-30','2026-10-17'),
 ('15-02-2024','2024-02-01','2024-02-29','2024-03-17'),
 ('2026-12','2026-12-01','2026-12-31','2027-01-17')])
def test_calendar_period_bounds(value,first,last,due):
    p=month_period(value);assert (p['start'],p['end'],p['due_base'])==(first,last,due)


def test_cash_dates_cross_months_even_for_older_invoice(store,xml_factory):
    inv,_=store.import_xml(xml_factory(issued='2026-08-20T12:00:00'))
    store.add_payment(dict(invoice_id=inv,date='31-08-2026',amount='573.75'))
    store.add_payment(dict(invoice_id=inv,date='01-09-2026',amount='573.75'))
    august=monthly(store,'2026-08');september=monthly(store,'2026-09')
    assert august['totals']['income']==500 and september['totals']['income']==500
    assert september['evidence'][0]['invoice_date']=='2026-08-20'
    assert len([d for d in september['documents'] if d['included']])==1
    assert september['documents'][0]['date']=='2026-09-01'


def test_rep_fechapago_controls_period_not_timbre_or_import_date(store,xml_factory):
    inv,_=store.import_xml(xml_factory(issued='2026-07-01T12:00:00'))
    uid=store.get(Invoice,inv)['uuid']
    rep,_=store.import_xml(xml_factory(kind='P',issued='2026-09-04T12:00:00',total='0',subtotal='0',vat='0',isr='0',
        docs=[dict(uuid=uid,date='2026-08-31',amount='1147.50',before='1147.50',after='0')]))
    before=monthly(store,'2026-08');assert before['totals']['income']==0
    assert any(d['state']=='Complemento pendiente de aplicar' for d in before['documents'])
    store.apply_rep(rep)
    august=monthly(store,'2026-08');september=monthly(store,'2026-09')
    assert august['totals']['income']==1000 and september['totals']['income']==0
    assert august['evidence'][0]['complement_uuid']==store.get(Invoice,rep)['uuid']
    assert not any(d['state']=='Complemento pendiente de aplicar' for d in august['documents'])


def test_pue_is_flagged_until_confirmed_and_never_creates_cash(store,xml_factory):
    inv,_=store.import_xml(xml_factory(method='PUE'))
    r=monthly(store,'2026-09')
    assert r['totals']['income']==0 and not store.all(Payment)
    assert any(d['state']=='PUE sin pago confirmado' for d in r['documents'])
    store.add_payment(dict(invoice_id=inv,date='01-10-2026',amount='1147.50'))
    assert monthly(store,'2026-10')['totals']['income']==1000
    assert any('PUE con pago en mes distinto' in w for w in monthly(store,'2026-10')['warnings'])


def test_year_uses_payment_year_and_does_not_invent_annual_debt(store,xml_factory):
    inv,_=store.import_xml(xml_factory(issued='2025-12-10T12:00:00'))
    store.add_payment(dict(invoice_id=inv,date='31-12-2025',amount='573.75'))
    store.add_payment(dict(invoice_id=inv,date='01-01-2026',amount='573.75'))
    a=annual(store,2025);b=annual(store,2026)
    assert a['totals']['income']==500 and b['totals']['income']==500
    assert b['period']['start']=='2026-01-01' and b['period']['end']=='2026-12-31'
    assert any(d['included'] and d['invoice_date']=='2025-12-10' for d in b['documents'])
    assert not store.all(TaxDeclaration)
    assert 'relevo' in b['period']['annual_note'] and 'Revisar obligación' in year_period(2023)['annual_note']


def test_future_and_undated_payments_need_review_without_changing_records(store,xml_factory):
    inv,_=store.import_xml(xml_factory())
    with store.transaction() as s:
        s.add(Payment(invoice_id=inv,date='2099-01-01',amount=100))
        s.add(Payment(invoice_id=inv,date='',amount=100,source='Histórico'))
    r=monthly(store,'2099-01')
    assert r['totals']['income']==0 and len(store.all(Payment))==2
    assert any(d['state']=='Fecha pendiente / futura' for d in r['documents'])


def test_void_and_excluded_documents_do_not_affect_scope_totals(store,xml_factory):
    inv,_=store.import_xml(xml_factory());pay=store.add_payment(dict(invoice_id=inv,date='15-09-2026',amount=100))
    store.void_payment(pay,'Prueba de anulación')
    assert monthly(store,'2026-09')['totals']['income']==0
    store.invoice_flags(inv,False,False,'Exclusión')
    assert any(d['state']=='Excluido / sustituido' for d in monthly(store,'2026-09')['documents'])


def test_iva_credit_and_income_keep_their_separate_directions(store,xml_factory):
    purchase,_=store.import_xml(xml_factory(direction='Recibida',isr='0',total='1160'))
    store.invoice_flags(purchase,True,True,'Acreditamiento revisado')
    store.add_payment(dict(invoice_id=purchase,date='15-09-2026',amount=1160))
    r=monthly(store,'2026-09')
    assert r['totals']['credit_vat']==160 and r['totals']['income']==0
    assert any(d['state']=='IVA acreditable' for d in r['documents'])


def test_period_scopes_visible_in_monthly_and_annual(app,store,xml_factory):
    store.import_xml(xml_factory(method='PUE'))
    w=MainWindow(store,BASE);w.nav.setCurrentRow(9);w.month.setText('15-09-2026');w.calculate()
    assert w.fiscal_calendar.rowCount()==12 and w.fiscal_documents.rowCount()>0
    assert '01-09-2026' in w.fiscal_scope_label.text() and '30-09-2026' in w.fiscal_scope_label.text()
    assert w.annual_documents.rowCount()>0 and w.analytics_tabs.count()==5
    w.resize(1024,600);w.show();w.analytics_tabs.setCurrentIndex(1);w.evidence_views.setCurrentIndex(1);app.processEvents()
    assert w.fiscal_documents.viewport().height()>180
    w.close()


def test_legacy_formatted_date_is_normalized_for_analysis_without_overwrite(store,xml_factory):
    inv,_=store.import_xml(xml_factory())
    with store.transaction() as s:
        p=Payment(invoice_id=inv,date='15-09-2026',amount='1147.50');s.add(p);s.flush();ident=p.id
    result=monthly(store,'2026-09')
    assert result['totals']['income']==1000
    assert result['evidence'][0]['date']=='2026-09-15'
    assert store.get(Payment,ident)['date']=='15-09-2026'


def test_unassigned_date_and_unbilled_receipts_remain_visible_for_review(store,quote):
    ident=store.get(Quote,quote)['order_id']
    with store.transaction() as s:
        s.add(Payment(order_id=ident,date='fecha por confirmar',amount=50,source='Histórico'))
    store.add_payment(dict(order_id=ident,date='15-09-2026',amount=100))
    result=monthly(store,'2026-09')
    assert result['totals']['income']==0
    assert any(d['state']=='Fecha pendiente / futura' for d in result['documents'])
    assert any(d['state']=='Pendiente de XML' for d in result['documents'])
    assert any('no implica exención' in w for w in result['warnings'])
