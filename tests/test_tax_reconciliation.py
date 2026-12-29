from pathlib import Path
from decimal import Decimal as D
from types import SimpleNamespace
import pytest
from financial.models import TaxPeriod,TaxDeclaration,TaxDocument,TaxEvent,Payment,Invoice,Quote
from financial.fiscal import monthly
from financial.tax_reconciliation import monthly_reconciliation,payment_pesos,document_differences
from financial.tax_pdf import extract_tax_pdf
from financial.tax_ingest import attach_tax_pdf_folder
from financial.ui import MainWindow


def meta(month=9,operation='123456',**values):
    return dict(format='Acuse SAT: lectura local',summary_only=True,rfc=['XAXX010101000'],year=['2026'],frequency='Mensual',month=[str(month)],filed_date='2026-10-17',due_date='2026-10-23',operation=operation,declaration_type='Normal',amounts={'isr_favor':'14.00','isr_due':'0.00','iva_due':'921.00'},**values)


def declared(store,month=9,operation='123456',**values):
    ident=store.ensure_tax_period('Mensual',2026,month)
    dec=store.save_tax_declaration(ident,dict(state='Presentada',filed_date='17-10-2026',operation=operation,isr_favor=14,iva_due=921,**values))
    return ident,dec


@pytest.mark.parametrize('value,expected',[('922.60',923),('14.42',14),('1.50',1),('1.51',2),('0.50',0),('0',0)])
def test_cff_payment_peso_adjustment(value,expected):assert payment_pesos(value)==expected


def test_cff_adjustment_is_not_rounding_every_invoice(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id']
    for _ in range(2):
        inv,_=store.import_xml(xml_factory(total='3.83',subtotal='3.30',vat='.53',isr='0'),order)
        store.add_payment(dict(invoice_id=inv,date='2026-09-02',amount='3.83'))
    result=monthly(store,'2026-09')
    assert result['totals']['vat_due']==D('1.06') and result['payment_reference']['iva']==1
    assert result['totals']['income']==D('6.60')


def test_reconciliation_does_not_move_october_cash_to_september_or_invent_credit(store,quote,xml_factory):
    ident,dec=declared(store);order=store.get(Quote,quote)['order_id']
    inv,_=store.import_xml(xml_factory(subtotal='5766.25',vat='922.60',isr='72.08',total='6616.77'),order)
    store.add_payment(dict(invoice_id=inv,date='2026-10-02',amount='6616.77'))
    before=store.all(Payment);result=monthly(store,'2026-09');report=monthly_reconciliation(store,result)
    timeline=next(r for r in report['rows'] if r['concept']=='PPD: cobro en otro mes')
    assert '02-10-2026' in timeline['note'] and 'Octubre 2026' in timeline['note'] and timeline['difference'] is None
    assert not any('candidato' in r['concept'] or 'Coincidencia numérica' in r['concept'] for r in report['rows'])
    assert result['totals']['income']==0 and result['totals']['credit_vat']==0
    october=monthly(store,'2026-10')
    assert october['totals']['income']==D('5766.25') and october['totals']['vat_due']==D('922.60')
    assert any(r['concept']=='PPD: factura de mes anterior' for r in monthly_reconciliation(store,october)['rows'])
    assert '02-10-2026' in next(d['reason'] for d in result['documents'] if d['invoice_id']==inv)
    assert store.all(Payment)==before and store.get(TaxDeclaration,dec)['isr_favor']==14


def test_pending_pue_link_is_suggested_and_only_changes_estimate_when_confirmed(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];inv,_=store.import_xml(xml_factory(method='PUE'),order)
    p=store.add_payment(dict(order_id=order,date='2026-09-09',amount='1147.50'))
    result=monthly(store,'2026-09');report=monthly_reconciliation(store,result)
    pending=next(r for r in report['rows'] if r.get('action')=='link_payment')
    assert pending['payment_id']==p and pending['invoice_id']==inv and result['totals']['income']==0
    store.link_payment(p,inv);assert monthly(store,'2026-09')['totals']['income']==1000
    assert len(store.all(Payment))==1


def test_acuse_summary_parser_separates_vat_and_surcharges(tmp_path,monkeypatch):
    import pypdf
    text='''ACUSE DE RECIBO\nDECLARACIÓN PROVISIONAL O DEFINITIVA DE IMPUESTOS FEDERALES
RFC: XAXX010101000\nTipo de declaración: Complementaria\nTipo de Complementaria: Modificación de Obligaciones
Periodicidad: Mensual  Período de la declaración: Agosto\nEjercicio: 2026
Fecha y hora de presentación: 07/10/2026\nVencimiento Obligación: 23/09/2026\nNúmero de operación: 55555
Concepto de pago 1: ISR simplificado de confianza\nA favor: 38\nCantidad a cargo: 0
Concepto de pago 2: IVA simplificado de confianza\nA cargo: 3,930\nRecargos: 81\nCantidad a cargo: 4,011
Vigente hasta: 08/10/2026'''
    monkeypatch.setattr(pypdf,'PdfReader',lambda path:SimpleNamespace(is_encrypted=False,pages=[SimpleNamespace(extract_text=lambda **kw:text)]))
    file=tmp_path/'input';file.write_bytes(b'fixture')
    data=extract_tax_pdf(file)
    assert data['month']==['8'] and data['declaration_type']=='Complementaria' and data['correction_type']=='MODIFICACION DE OBLIGACIONES'
    assert data['amounts']['iva_due']=='3930.00' and data['amounts']['iva_total']=='4011.00' and data['charges']['surcharges']=='81.00'


def test_annual_parser_uses_exercise_not_filename(tmp_path,monkeypatch):
    import pypdf
    text='''ACUSE DE RECIBO\nDECLARACIÓN DEL EJERCICIO DE IMPUESTOS FEDERALES
RFC: XAXX010101000\nTipo de declaración: Complementaria\nPeríodo de la declaración: Del Ejercicio\nEjercicio: 2024
Fecha y hora de presentación: 01/05/2025\nFecha de vencimiento: 30/04/2025'''
    monkeypatch.setattr(pypdf,'PdfReader',lambda path:SimpleNamespace(is_encrypted=False,pages=[SimpleNamespace(extract_text=lambda **kw:text)]))
    file=tmp_path/'MensualMayo2025';file.write_bytes(b'fixture')
    result=extract_tax_pdf(file)
    assert result['frequency']=='Anual' and result['year']==['2024'] and result['due_date']=='2025-04-30' and 'month' not in result


def test_unknown_pdf_never_supplies_fiscal_amounts(tmp_path,monkeypatch):
    import pypdf
    monkeypatch.setattr(pypdf,'PdfReader',lambda path:SimpleNamespace(is_encrypted=False,pages=[SimpleNamespace(extract_text=lambda **kw:'Factura simple Total 921')]))
    file=tmp_path/'input';file.write_bytes(b'fixture')
    result=extract_tax_pdf(file);assert 'amounts' not in result and 'format' not in result


def test_attach_acuse_checks_period_and_reports_captured_deadline(store,tmp_path,monkeypatch):
    import financial.tax_pdf as reader
    ident,dec=declared(store,due_date='17-10-2026',due_confirmed=True)
    path=tmp_path/'acuse.pdf';path.write_bytes(b'%PDF-1.4 fixture')
    monkeypatch.setattr(reader,'extract_tax_pdf',lambda p:meta())
    doc=store.attach_tax_document(ident,path,'Declaración / acuse',dec)
    record=store.get(TaxDocument,doc)
    assert ('Vencimiento','2026-10-17','2026-10-23') in document_differences(record,store.get(TaxDeclaration,dec))
    assert any('Vencimiento' in detail and '2026-10-23' in detail for _,_,detail in store.tax_diagnostics())
    wrong,wrong_dec=declared(store,month=10,operation='222')
    with pytest.raises(ValueError,match='mes'):store.attach_tax_document(wrong,path,'Declaración / acuse',wrong_dec)
    assert store.get(TaxDeclaration,dec)['due_date']=='2026-10-17'


def test_report_distinguishes_filing_base_due_date_and_capture_expiry(store):
    declared(store,due_date='23-10-2026',due_confirmed=True,capture_expires='26-10-2026')
    report=monthly_reconciliation(store,monthly(store,'2026-09'));rows=report['rows']
    assert next(r for r in rows if r['concept']=='Presentación: fecha base')['calculated']=='17-10-2026'
    assert next(r for r in rows if r['concept'].startswith('Vencimiento obligación'))['declared']=='23-10-2026'
    assert next(r for r in rows if r['concept'].startswith('Vigencia línea de captura'))['declared']=='26-10-2026'


def test_folder_attaches_by_content_keeps_august_correction_and_original(store,tmp_path,monkeypatch):
    import financial.tax_pdf as reader
    import financial.tax_ingest as ingest
    period=store.ensure_tax_period('Mensual',2026,8)
    original=store.save_tax_declaration(period,dict(state='Presentada',filed_date='18-09-2026',operation='100',isr_favor=38,iva_due=3930))
    normal={**meta(8,'100'),'filed_date':'2026-09-18','due_date':'2026-09-23','amounts':{'isr_favor':'38.00','isr_due':'0','iva_due':'3930.00'}}
    comp={**normal,'declaration_type':'Complementaria','correction_type':'MODIFICACION DE OBLIGACIONES','operation':'200','filed_date':'2026-10-07','charges':{'surcharges':'81.00','adjustment':'0.00'},'capture_expires':'2026-10-08'}
    cases={'wrong-month-name':normal,'AgostoComp':comp}
    folder=tmp_path/'sources';folder.mkdir()
    for name in cases:(folder/(name+'.pdf')).write_bytes(b'%PDF-1.4 '+name.encode())
    fake=lambda file:cases[Path(file).stem]
    monkeypatch.setattr(reader,'extract_tax_pdf',fake);monkeypatch.setattr(ingest,'extract_tax_pdf',fake)
    result=attach_tax_pdf_folder(store,folder)
    assert {r['status'] for r in result}=={'Adjunto','Corrección registrada'}
    case=store.tax_case(period)
    assert case['current']['parent_id']==original and case['expected']['iva']==3930 and case['expected']['charges']==81 and case['total']==4011
    assert store.get(TaxDeclaration,original)['iva_due']==3930 and len(store.all(TaxDocument))==2
    second=attach_tax_pdf_folder(store,folder)
    assert all(r['status']=='Ya adjunto' for r in second) and len(store.all(TaxDeclaration))==2


def test_folder_archives_incompatible_history_without_overwriting_it(store,tmp_path,monkeypatch):
    import financial.tax_pdf as reader
    import financial.tax_ingest as ingest
    period=store.ensure_tax_period('Mensual',2026,9)
    old=store.save_tax_declaration(period,dict(state='Presentada',historical=True,kind='Complementaria',reason='Histórico pendiente de conciliar',isr_favor=14,iva_due=921))
    path=tmp_path/'Normal.pdf';path.write_bytes(b'%PDF-1.4 Normal')
    monkeypatch.setattr(reader,'extract_tax_pdf',lambda p:meta());monkeypatch.setattr(ingest,'extract_tax_pdf',lambda p:meta())
    before=store.get(TaxDeclaration,old);result=attach_tax_pdf_folder(store,tmp_path)
    assert result[0]['status']=='Adjunto por conciliar' and store.get(TaxDeclaration,old)==before
    assert store.all(TaxDocument)[0]['declaration_id'] is None


def test_monthly_analysis_and_attachment_buttons_fit_small_screen(app,store):
    declared(store);window=MainWindow(store,Path(__file__).resolve().parents[1]);window.month.setText('01-09-2026');window.calculate()
    window.nav.setCurrentRow(9);window.analytics_tabs.setCurrentIndex(1);window.evidence_views.setCurrentIndex(3);window.show();window.resize(1024,600);app.processEvents()
    assert window.monthly_calculation.viewport().height()>=200 and window.monthly_calculation.verticalHeader().defaultSectionSize()==24
    assert window.monthly_calculation.rowCount()>=14 and window.monthly_summary_panel.isHidden()
    from PySide6.QtWidgets import QPushButton
    names=[b.text() for b in window.findChildren(QPushButton)]
    assert 'Adjuntar declaración mensual' in names and 'Adjuntar declaración anual' in names
    window.close()


def test_section_attachment_uses_correct_month_and_year(app,store,monkeypatch):
    from financial.tax_ui import TaxCaseDialog
    monthly_id,_=declared(store);annual_id=store.ensure_tax_period('Anual',2025);seen=[]
    monkeypatch.setattr(TaxCaseDialog,'attach_document',lambda self:seen.append(self.ident))
    window=MainWindow(store,Path(__file__).resolve().parents[1]);window.month.setText('01-09-2026');window.calculate()
    window.attach_tax_from_section('Mensual');window.annual_year.setValue(2025);window.attach_tax_from_section('Anual')
    assert seen==[monthly_id,annual_id]
    window.close()
