from decimal import Decimal as D
from pathlib import Path
import zipfile
import pytest
from financial.models import TaxPeriod,TaxDeclaration,TaxPayment,TaxDocument,TaxEvent,Invoice,Expense
from financial.declarations import AMOUNT_MODES,annual_adjustment
from financial.fiscal import monthly,annual
from financial.service import Store

@pytest.fixture(autouse=True)
def fiscal_clock(monkeypatch):
    monkeypatch.setattr('financial.declarations.today',lambda:'2026-10-14')

@pytest.fixture
def case(store):return store.ensure_tax_period('Mensual',2026,8)

def declaration(**kw):
    data=dict(state='Presentada',filed_date='01-09-2026',due_date='17-09-2026',due_confirmed=True,isr_due='100',iva_due='200')
    data.update(kw);return data

def pay(dec,**kw):
    data=dict(declaration_id=dec,date='10-09-2026',amount='300',isr_amount='100',iva_amount='200',bank='Banco demo',movement='0001')
    data.update(kw);return data


def test_period_unique_and_validation(store,case):
    assert store.ensure_tax_period('Mensual',2026,8)==case
    assert store.get(TaxPeriod,case)['month']==8
    annual_id=store.ensure_tax_period('Anual',2026,9)
    assert store.get(TaxPeriod,annual_id)['month']==0
    for args in [('Mensual',2026,0),('Mensual',2026,13),('Diaria',2026,1),('Anual',2021,0)]:
        with pytest.raises(ValueError):store.ensure_tax_period(*args)


def test_drafts_not_debt_and_dates(store,case):
    dec=store.save_tax_declaration(case,declaration(state='Borrador',filed_date=''))
    assert store.tax_case(case)['balance']==0
    assert store.tax_case(case)['status']=='Borrador'
    store.save_tax_declaration(case,declaration(),dec)
    assert store.tax_case(case)['balance']==300
    assert store.get(TaxDeclaration,dec)['filed_date']=='2026-09-01'
    with pytest.raises(ValueError):store.save_tax_declaration(case,declaration(isr_due='200'),dec)


def test_presented_requires_date_and_not_future(store,case):
    for kw in [dict(filed_date=''),dict(filed_date='15-10-2026'),dict(due_date='',due_confirmed=True),dict(isr_due='-1'),dict(isr_favor='5')]:
        with pytest.raises(ValueError):store.save_tax_declaration(case,declaration(**kw))
    assert not store.all(TaxDeclaration)


def test_full_correction_keeps_paid_once(store,case):
    first=store.save_tax_declaration(case,declaration());store.add_tax_payment(case,pay(first))
    new=store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Importe corregido',filed_date='12-09-2026',isr_due='150',iva_due='230',surcharges='10'))
    c=store.tax_case(case)
    assert c['current']['id']==new and c['total']==390 and c['paid_total']==300 and c['balance']==90
    assert c['outstanding']==dict(isr=D(50),iva=D(30),charges=D(10))
    assert store.get(TaxDeclaration,new)['parent_id']==first
    assert len(c['declarations'])==2 and len(c['payments'])==1


def test_incremental_correction_and_reset(store,case):
    first=store.save_tax_declaration(case,declaration());store.add_tax_payment(case,pay(first))
    second=store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Diferencia nueva',filed_date='12-09-2026',amount_mode=AMOUNT_MODES[1],isr_due='25',iva_due='50'))
    assert store.tax_case(case)['balance']==75
    third=store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Total final',filed_date='13-09-2026',isr_due='120',iva_due='240'))
    assert store.tax_case(case)['balance']==60
    assert store.get(TaxDeclaration,third)['parent_id']==second


def test_draft_correction_does_not_supersede(store,case):
    first=store.save_tax_declaration(case,declaration())
    store.save_tax_declaration(case,declaration(kind='Complementaria',reason='En revisión',state='Borrador',filed_date='',isr_due='500'))
    assert store.tax_case(case)['current']['id']==first
    assert store.tax_case(case)['total']==300


def test_stale_draft_cannot_replace_latest(store,case):
    store.save_tax_declaration(case,declaration())
    old=store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Borrador antiguo',state='Borrador',filed_date=''))
    store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Actual',filed_date='12-09-2026',isr_due='110'))
    with pytest.raises(ValueError,match='desactualizado'):store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Borrador antiguo',filed_date='13-09-2026'),old)


def test_correction_requires_original_reason_and_chronology(store,case):
    with pytest.raises(ValueError):store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Sin original'))
    store.save_tax_declaration(case,declaration())
    for kw in [dict(kind='Normal'),dict(kind='Complementaria',reason=''),dict(kind='Complementaria',reason='Antes',filed_date='31-08-2026')]:
        with pytest.raises(ValueError):store.save_tax_declaration(case,declaration(**kw))


def test_partial_paid_and_no_tax_cross_offset(store,case):
    dec=store.save_tax_declaration(case,declaration())
    store.add_tax_payment(case,pay(dec,amount='150',isr_amount='150',iva_amount='0'))
    c=store.tax_case(case)
    assert c['balance']==200 and c['outstanding']['iva']==200 and c['excess']['isr']==50
    assert any('superior al impuesto' in x[2] for x in store.tax_diagnostics())


def test_unallocated_not_marked_paid(store,case):
    dec=store.save_tax_declaration(case,declaration(due_confirmed=False))
    store.add_tax_payment(case,pay(dec,isr_amount='0',iva_amount='0'))
    c=store.tax_case(case)
    assert c['paid_total']==300 and c['unallocated']==300 and c['balance']==300
    assert c['status']=='Conciliación de pago pendiente'


def test_due_unconfirmed_vs_explicit_expiry(store,case):
    store.save_tax_declaration(case,declaration(due_confirmed=False))
    assert not store.tax_case(case)['overdue']
    dec=store.save_tax_declaration(case,declaration(kind='Corrección por pago vencido',reason='Renovar línea',filed_date='13-09-2026',due_confirmed=False,capture_expires='14-09-2026'))
    assert store.tax_case(case)['overdue']
    assert not store.tax_case(case,as_of='14-09-2026')['overdue']
    assert store.tax_case(case)['current']['id']==dec


def test_paid_late_and_expired_line_flagged(store,case):
    dec=store.save_tax_declaration(case,declaration(capture_expires='17-09-2026'))
    store.add_tax_payment(case,pay(dec,date='18-09-2026'))
    assert store.tax_case(case)['status']=='Pagada fuera de plazo: revisar cargos'
    assert any('posterior a la vigencia' in x[2] for x in store.tax_diagnostics())


def test_payment_validations_and_atomic_rejection(store,case):
    dec=store.save_tax_declaration(case,declaration())
    for kw in [dict(amount=0,isr_amount=0,iva_amount=0),dict(amount=1),dict(movement=''),dict(date='15-10-2026'),dict(date='31-08-2026')]:
        with pytest.raises(ValueError):store.add_tax_payment(case,pay(dec,**kw))
    assert not store.all(TaxPayment)
    store.add_tax_payment(case,pay(dec))
    with pytest.raises(ValueError):store.add_tax_payment(case,pay(dec))
    assert len(store.all(TaxPayment))==1


def test_wrong_period_payment_and_attachment_rejected(store,case,tmp_path):
    dec=store.save_tax_declaration(case,declaration());other=store.ensure_tax_period('Mensual',2026,9)
    with pytest.raises(ValueError):store.add_tax_payment(other,pay(dec))
    pdf=tmp_path/'acuse.pdf';pdf.write_bytes(b'%PDF-1.4\n')
    with pytest.raises(ValueError):store.attach_tax_document(other,pdf,'Declaración / acuse',dec)
    assert not store.all(TaxDocument)


def test_payment_anulment_restores_balance_and_history(store,case):
    dec=store.save_tax_declaration(case,declaration());payment=store.add_tax_payment(case,pay(dec))
    assert store.tax_case(case)['status']=='Pagada'
    with pytest.raises(ValueError):store.void_tax_payment(payment,'')
    store.void_tax_payment(payment,'Duplicado de captura')
    assert store.tax_case(case)['balance']==300 and len(store.all(TaxPayment))==1
    assert any(e['action']=='Pago anulado' for e in store.all(TaxEvent))
    store.add_tax_payment(case,pay(dec))


def test_no_tax_due_needs_no_fake_zero_payment(store,case):
    dec=store.save_tax_declaration(case,declaration(isr_due=0,iva_due=0,iva_favor=100))
    assert store.tax_case(case)['status']=='Sin importe a pagar' and store.tax_case(case)['favor']['iva']==100
    with pytest.raises(ValueError):store.add_tax_payment(case,pay(dec,amount=0,isr_amount=0,iva_amount=0))


def test_excluded_declaration_retains_branch_and_guard(store,case):
    dec=store.save_tax_declaration(case,declaration());cor=store.save_tax_declaration(case,declaration(kind='Complementaria',reason='Nueva',filed_date='12-09-2026'))
    with pytest.raises(ValueError):store.void_tax_declaration(dec,'Incorrecta')
    store.void_tax_declaration(cor,'No presentada realmente');store.void_tax_declaration(dec,'Captura errónea')
    assert len(store.all(TaxDeclaration))==2 and store.tax_case(case)['balance']==0
    store.save_tax_declaration(case,declaration())


def test_documents_archived_integrity_and_diagnostics(store,case,tmp_path):
    dec=store.save_tax_declaration(case,declaration());pdf=tmp_path/'acuse.pdf';pdf.write_bytes(b'%PDF-1.4\nAcuse ejemplo')
    doc=store.attach_tax_document(case,pdf,'Declaración / acuse',dec)
    with pytest.raises(ValueError):store.attach_tax_document(case,pdf,'Declaración / acuse',dec)
    path=store.tax_document_path(store.get(TaxDocument,doc));assert path.read_bytes()==pdf.read_bytes()
    pdf.unlink();assert path.is_file()
    path.write_bytes(b'alterado')
    assert any(x[0]=='ERROR' and 'cambió' in x[2] for x in store.tax_diagnostics())
    with pytest.raises(ValueError):store.tax_document_path(store.get(TaxDocument,doc))


def test_xml_metadata_mismatch_and_unsafe_rejected(store,case,tmp_path):
    dec=store.save_tax_declaration(case,declaration())
    xml=tmp_path/'acuse.xml';xml.write_text('<Declaracion RFC="OTR970517AA1" Ejercicio="2025" Mes="7"/>')
    doc=store.attach_tax_document(case,xml,'Declaración / acuse',dec)
    assert store.get(TaxDocument,doc)['metadata_json']['year']==['2025']
    issues=store.tax_diagnostics();assert any('RFC XML' in x[2] for x in issues) and any('ejercicio / mes XML' in x[2] for x in issues)
    xml.write_text('<!DOCTYPE x [<!ENTITY secret SYSTEM "file:///etc/passwd">]><x>&secret;</x>')
    with pytest.raises(ValueError,match='inseguro'):store.attach_tax_document(case,xml,'Declaración / acuse',dec)
    assert len(store.all(TaxDocument))==1


def test_cfdi_is_not_declaration_proof(store,case,xml_factory):
    dec=store.save_tax_declaration(case,declaration())
    store.attach_tax_document(case,xml_factory(),'Declaración / acuse',dec)
    assert any('es un CFDI' in x[2] for x in store.tax_diagnostics())


def test_proof_only_payment_and_duplicate_document_guard(store,case,tmp_path):
    dec=store.save_tax_declaration(case,declaration());pdf=tmp_path/'banco.pdf';pdf.write_bytes(b'%PDF-1.4\nBanco')
    payment=store.add_tax_payment(case,pay(dec,movement=''),pdf)
    assert len(store.all(TaxDocument))==1
    with pytest.raises(ValueError):store.add_tax_payment(case,pay(dec,movement='Otra'),pdf)
    assert len(store.all(TaxPayment))==1
    doc=store.all(TaxDocument)[0]
    with pytest.raises(ValueError):store.exclude_tax_document(doc['id'],'Comprobante equivocado')
    store.void_tax_payment(payment,'Pago incorrecto');store.exclude_tax_document(doc['id'],'Documento ajeno')
    assert not store.get(TaxDocument,doc['id'])['active']


def test_invalid_pdf_and_path_traversal(store,case,tmp_path):
    dec=store.save_tax_declaration(case,declaration());pdf=tmp_path/'fake.pdf';pdf.write_bytes(b'No PDF')
    with pytest.raises(ValueError):store.attach_tax_document(case,pdf,'Declaración / acuse',dec)
    with pytest.raises(ValueError):store.tax_document_path(dict(path='../../fake.pdf',sha256=''))


def test_annual_manual_adjustment_no_automatic_annual_debt(store):
    ident=store.ensure_tax_period('Anual',2025)
    assert store.tax_case(ident)['balance']==0
    vals=dict(enabled=True,determined='1000',monthly_credits='700',withholding_credits='200',other_credits='0')
    data=declaration(filed_date='10-04-2026',due_date='30-04-2026',isr_due=100,iva_due=0,annual_data=vals)
    with pytest.raises(ValueError,match='supuesto'):store.save_tax_declaration(ident,data)
    store.update_tax_period(ident,'Supuesto específico RESICO','Copropiedad: revisión contable')
    dec=store.save_tax_declaration(ident,data)
    assert store.tax_case(ident)['balance']==100
    assert store.get(TaxDeclaration,dec)['annual_data']['net']=='100.00'
    with pytest.raises(ValueError):store.save_tax_declaration(ident,declaration(kind='Complementaria',reason='Ajuste',iva_due=5))


def test_annual_adjustment_favor_and_wrong_credits(store):
    a=annual_adjustment(dict(enabled=True,determined=100,monthly_credits=150))
    assert a['favor']==50 and a['due']==0
    ident=store.ensure_tax_period('Anual',2025,annual_basis='Supuesto específico RESICO')
    with pytest.raises(ValueError,match='ajuste anual'):store.save_tax_declaration(ident,declaration(iva_due=0,annual_data=dict(enabled=True,determined=1000,monthly_credits=400)))


def test_actual_tax_payment_in_statement_not_isr_deduction(store,case):
    dec=store.save_tax_declaration(case,declaration());payment=store.add_tax_payment(case,pay(dec))
    statement=store.account_statement('2026-09')
    assert statement['outflow']==300 and statement['rows'][0]['value']==-300
    assert statement['rows'][0]['source']=='Declaraciones / pago bancario'
    assert monthly(store,'2026-09')['totals']['paid_expenses']==0
    store.void_tax_payment(payment,'Error');assert store.account_statement('2026-09')['outflow']==0


def test_monthly_vs_annual_cash_and_reconciliation(store,xml_factory):
    inv,_=store.import_xml(xml_factory(method='PUE'))
    assert annual(store,2026)['totals']['income']==0
    store.add_payment(dict(invoice_id=inv,date='15-09-2026',amount='1147.50'))
    a=annual(store,2026);assert a['totals']['income']==1000 and a['totals']['isr_due']==0
    assert a['totals']['isr_retention_excess']==D('2.50')
    assert len(a['rows'])==12 and a['rows'][8]['month']=='01-09-2026'
    assert any('hay actividad fiscal' in w for w in a['warnings'])


def test_tax_documents_in_complete_backup_and_reopen(store,case,tmp_path):
    dec=store.save_tax_declaration(case,declaration());pdf=tmp_path/'acuse.pdf';pdf.write_bytes(b'%PDF-1.4\nDeclaracion')
    doc=store.attach_tax_document(case,pdf,'Declaración / acuse',dec)
    target=tmp_path/'backup.zip';store.backup(target)
    with zipfile.ZipFile(target) as z:
        assert z.testzip() is None
        assert any(store.get(TaxDocument,doc)['path'] in name for name in z.namelist())
    reopened=Store(store.directory)
    assert reopened.tax_case(case)['balance']==300 and reopened.tax_document_path(reopened.get(TaxDocument,doc)).is_file()
    reopened.engine.dispose()


def test_gui_tax_tabs_and_date_formats(app,store,case):
    from financial.ui import MainWindow,STYLE
    from financial.tax_ui import TaxCaseDialog
    dec=store.save_tax_declaration(case,declaration());store.add_tax_payment(case,pay(dec))
    window=MainWindow(store,Path(__file__).resolve().parents[1]);window.setStyleSheet(STYLE)
    window.month.setText('01-09-2026');window.calculate();window.show();app.processEvents()
    assert window.analytics_tabs.count()==5
    assert window.analytics_tabs.tabText(4)=='Inconsistencias'
    assert window.monthly_cases.rowCount()==1 and window.annual_months.rowCount()==12
    assert window.statement.item(0,0).text()=='10-09-2026'
    assert window.statement.item(0,2).foreground().color().name()=='#c33434'
    d=TaxCaseDialog(window,store,case);d.show();app.processEvents()
    assert d.revisions.item(0,6).text()=='01-09-2026'
    assert d.payments.rowCount()==1 and not d.grab().isNull()
    d.close();window.close()


def test_separate_isr_iva_acuses_and_independent_correction(store,case):
    isr=store.save_tax_declaration(case,declaration(obligation='ISR',iva_due=0))
    iva=store.save_tax_declaration(case,declaration(obligation='IVA',isr_due=0))
    c=store.tax_case(case)
    assert c['total']==300 and len(c['currents'])==2
    store.add_tax_payment(case,pay(isr,amount=100,isr_amount=100,iva_amount=0))
    store.add_tax_payment(case,pay(iva,amount=200,isr_amount=0,iva_amount=200,movement='IVA001'))
    correction=store.save_tax_declaration(case,declaration(obligation='ISR',kind='Complementaria',reason='Ajuste solo ISR',isr_due=130,iva_due=0,filed_date='12-09-2026'))
    c=store.tax_case(case)
    assert c['expected']['iva']==200 and c['balance']==30
    assert store.get(TaxDeclaration,correction)['parent_id']==isr
    assert c['currents']['IVA']['id']==iva


def test_combined_and_separate_not_mixed(store,case):
    store.save_tax_declaration(case,declaration(obligation='ISR',iva_due=0))
    with pytest.raises(ValueError,match='formato'):store.save_tax_declaration(case,declaration())
    with pytest.raises(ValueError):store.save_tax_declaration(case,declaration(obligation='ISR'))


def test_overdue_separate_acuses_preserves_older_due(store,case):
    store.save_tax_declaration(case,declaration(obligation='ISR',iva_due=0,due_date='17-09-2026'))
    store.save_tax_declaration(case,declaration(obligation='IVA',isr_due=0,due_date='17-11-2026'))
    assert store.tax_case(case)['overdue'] and store.tax_case(case)['balance']==300


def test_separate_charges_not_offset_automatically(store,case):
    isr=store.save_tax_declaration(case,declaration(obligation='ISR',isr_due=0,iva_due=0,surcharges=10))
    store.save_tax_declaration(case,declaration(obligation='IVA',isr_due=0,iva_due=0,surcharges=20))
    store.add_tax_payment(case,pay(isr,amount=30,isr_amount=0,iva_amount=0,charges_amount=30))
    assert store.tax_case(case)['balance']==20
    assert store.tax_case(case)['excess']['charges']==20


def test_movement_duplicate_case_and_whitespace(store,case):
    dec=store.save_tax_declaration(case,declaration());store.add_tax_payment(case,pay(dec))
    with pytest.raises(ValueError):store.add_tax_payment(case,pay(dec,bank=' banco DEMO '))


def test_annual_credit_inconsistencies(store):
    ident=store.ensure_tax_period('Anual',2025,annual_basis='Supuesto específico RESICO')
    store.save_tax_declaration(ident,declaration(iva_due=0,annual_data=dict(enabled=True,determined=1000,monthly_credits=700,withholding_credits=200)))
    issues=store.tax_diagnostics()
    assert any('Créditos mensuales' in x[2] for x in issues)
    assert any('Retenciones del ajuste' in x[2] for x in issues)


def test_selected_annual_year_persists_after_calculate(app,store):
    from financial.ui import MainWindow
    w=MainWindow(store,Path(__file__).resolve().parents[1]);w.month.setText('01-09-2026');w.calculate()
    w.annual_year.setValue(2025);w.calculate()
    assert w.annual_year.value()==2025 and w.annual_result['year']==2025
    w.close()


def test_monthly_form_saves_separate_acuse(app,store,case):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from financial.tax_ui import TaxCaseDialog
    dialog=TaxCaseDialog(None,store,case);results=[]
    def act():
        d=QApplication.activeModalWidget()
        try:
            d.widgets['obligation'].setCurrentIndex(d.widgets['obligation'].findData('ISR'))
            d.widgets['state'].setCurrentIndex(d.widgets['state'].findData('Presentada'))
            d.widgets['filed_date'].setText('01-09-2026');d.widgets['isr_due'].setText('100')
            d.save();results.append(d.result())
        finally:
            if not d.result():d.reject()
    QTimer.singleShot(10,act);dialog.declaration_form()
    assert results==[1] and store.all(TaxDeclaration)[0]['obligation']=='ISR'
    assert store.tax_case(case)['expected']['iva']==0
    dialog.close()


def test_annual_form_computes_and_saves_adjustment(app,store):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication,QPushButton
    from financial.tax_ui import TaxCaseDialog
    ident=store.ensure_tax_period('Anual',2025,annual_basis='Supuesto específico RESICO')
    dialog=TaxCaseDialog(None,store,ident);results=[]
    def act():
        d=QApplication.activeModalWidget()
        try:
            d.widgets['state'].setCurrentIndex(d.widgets['state'].findData('Presentada'))
            d.widgets['filed_date'].setText('10-04-2026');d.widgets['annual_determined'].setText('1200')
            d.widgets['annual_monthly_credits'].setText('800');d.widgets['annual_withholding_credits'].setText('200')
            next(b for b in d.findChildren(QPushButton) if b.text()=='Calcular ajuste con estos créditos').click()
            d.save();results.append(d.result())
        finally:
            if not d.result():d.reject()
    QTimer.singleShot(10,act);dialog.declaration_form()
    assert results==[1] and store.tax_case(ident)['expected']['isr']==200
    dialog.close()
