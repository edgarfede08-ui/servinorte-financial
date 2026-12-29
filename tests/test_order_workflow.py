from decimal import Decimal as D
from pathlib import Path
import zipfile
import pytest
from financial.models import Quote,Order,Invoice,Payment,Attachment,Event
from financial.validation import STATES
from financial.library import inspect_files
from financial.order_workflow import EVIDENCE_KINDS
from financial.order_workflow_ui import OrderWorkflowDialog,RegisteredFolioDialog
from financial.fiscal import monthly


def operation(store,quote):return store.get(Quote,quote)['order_id']

def complement(store,xml_factory,invoice,amount='1147.50',date='2026-10-02',extra=None):
    docs=[dict(uuid=store.get(Invoice,invoice)['uuid'],date=date,amount=amount,before='1147.50',after=str(D('1147.50')-D(amount)))]+(extra or [])
    return store.import_xml(xml_factory(kind='P',total='0',subtotal='0',vat='0',isr='0',docs=docs))[0]

def test_actual_workflow_reuses_manual_payment_and_requires_date_confirmation(store,quote,xml_factory):
    order=operation(store,quote);inv,_=store.import_xml(xml_factory(),order);rep=complement(store,xml_factory,inv)
    payment=store.add_payment(dict(invoice_id=inv,date='2026-10-17',amount='1147.50',bank='Banco demo',movement='MOV-1'))
    preview=store.workflow_documents(order)
    assert preview['payments'][0]['suggested']==payment and len(store.all(Payment))==1
    key=preview['payments'][0]['key']
    with pytest.raises(ValueError,match='Confirma'):
        store.save_order_workflow(order,dict(state=STATES[6]),payment_matches={key:payment},reconcile=True)
    assert store.get(Payment,payment)['date']=='2026-10-17' and store.get(Order,order)['state']==STATES[0]
    store.save_order_workflow(order,dict(state=STATES[6]),payment_matches={key:payment},reconcile=True,confirm_date_changes=True)
    p=store.get(Payment,payment)
    assert p['date']=='2026-10-02' and p['complement_id']==rep and p['rep_key']==key
    assert p['bank']=='Banco demo' and p['movement']=='MOV-1' and len(store.all(Payment))==1
    assert any(e['action']=='Fecha de cobro conciliada' and '2026-10-17' in e['notes'] for e in store.history(order))
    store.save_order_workflow(order,dict(state=STATES[6]),reconcile=True)
    assert len(store.all(Payment))==1


def test_reuses_order_only_payment_and_detects_registered_invoice_from_rep(store,quote,xml_factory):
    order=operation(store,quote);p=store.add_payment(dict(order_id=order,date='2026-10-02',amount='1147.50'))
    inv,_=store.import_xml(xml_factory());rep=complement(store,xml_factory,inv)
    preview=store.workflow_documents(order,[rep]);assert len(preview['documents'])==2
    key=preview['payments'][0]['key'];assert preview['payments'][0]['suggested']==p
    store.save_order_workflow(order,dict(state=STATES[6]),[rep],payment_matches={key:p},reconcile=True)
    assert store.get(Invoice,inv)['order_id']==order and store.get(Payment,p)['invoice_id']==inv
    assert len(store.all(Payment))==1


def test_cannot_duplicate_order_only_payment_even_without_mapping(store,quote,xml_factory):
    order=operation(store,quote);store.add_payment(dict(order_id=order,date='2026-10-17',amount='1147.50'))
    inv,_=store.import_xml(xml_factory());rep=complement(store,xml_factory,inv)
    with pytest.raises(ValueError,match='saldo de la orden'):
        store.save_order_workflow(order,dict(state=STATES[6]),[rep],reconcile=True)
    assert store.get(Invoice,inv)['order_id'] is None and len(store.all(Payment))==1


def test_shared_rep_only_applies_selected_order(store,client,quote,xml_factory):
    order=operation(store,quote);a,_=store.import_xml(xml_factory(),order)
    q2=store.create_quote(client,[dict(name='Otra venta',quantity=1,price=1000,vat_rate='.16')],dict(date='2026-09-01',valid_until='2026-12-31'))
    other=operation(store,q2);b,_=store.import_xml(xml_factory(),other)
    rep=complement(store,xml_factory,a,extra=[dict(uuid=store.get(Invoice,b)['uuid'],date='2026-10-02',amount='1147.50')])
    store.save_order_workflow(order,dict(state=STATES[6]),[rep],reconcile=True)
    assert len(store.all(Payment))==1 and store.all(Payment)[0]['order_id']==order
    assert store.get(Order,other)['state']==STATES[0] and store.get(Invoice,b)['order_id']==other
    store.save_order_workflow(other,dict(state=STATES[6]),[rep],reconcile=True)
    assert len(store.all(Payment))==2


def test_import_documents_and_state_rollback_together(store,quote,xml_factory):
    order=operation(store,quote);bundle=inspect_files([xml_factory()])['groups'][0]
    before=store.history(order)
    with pytest.raises(ValueError,match='complemento'):
        store.save_order_workflow(order,dict(state=STATES[6]),bundles=[bundle],reconcile=True)
    assert not store.all(Invoice) and not store.all(Payment) and store.history(order)==before
    store.save_order_workflow(order,dict(state=STATES[4]),bundles=[bundle])
    assert store.all(Invoice)[0]['order_id']==order and store.get(Order,order)['state']==STATES[4]


def test_multiple_equal_payments_require_explicit_selection(store,quote,xml_factory):
    order=operation(store,quote);inv,_=store.import_xml(xml_factory(),order)
    p1=store.add_payment(dict(invoice_id=inv,date='2026-10-02',amount='573.75'))
    p2=store.add_payment(dict(invoice_id=inv,date='2026-10-02',amount='573.75'))
    rep=complement(store,xml_factory,inv,amount='573.75');preview=store.workflow_documents(order)
    assert preview['payments'][0]['suggested'] is None
    key=preview['payments'][0]['key']
    with pytest.raises(ValueError,match='varios abonos'):store.save_order_workflow(order,{},[rep],reconcile=True)
    store.save_order_workflow(order,{},[rep],payment_matches={key:p1},reconcile=True)
    assert store.get(Payment,p1)['complement_id']==rep and store.get(Payment,p2)['complement_id'] is None
    with pytest.raises(ValueError,match='sin complemento'):store.update_order(order,dict(state=STATES[6]))


def test_wrong_invoice_and_wrong_payment_are_rejected(store,client,quote,xml_factory):
    order=operation(store,quote);inv,_=store.import_xml(xml_factory(),order);rep=complement(store,xml_factory,inv)
    q2=store.create_quote(client,[dict(name='Otra',quantity=1,price=1000,vat_rate='.16')],dict(date='2026-09-01',valid_until='2026-12-31'))
    other=operation(store,q2);other_inv,_=store.import_xml(xml_factory(),other)
    other_pay=store.add_payment(dict(invoice_id=other_inv,date='2026-10-02',amount='1147.50'))
    with pytest.raises(ValueError,match='otra orden'):store.workflow_documents(order,[other_inv])
    key=store.workflow_documents(order)['payments'][0]['key']
    with pytest.raises(ValueError,match='no coincide'):
        store.save_order_workflow(order,dict(state=STATES[6]),[rep],payment_matches={key:other_pay},reconcile=True)
    assert store.get(Payment,other_pay)['complement_id'] is None and len(store.all(Payment))==1


@pytest.mark.parametrize('state',[STATES[4],STATES[6]])
def test_pdf_only_can_report_stage_explicitly_and_stays_pending_xml(store,quote,tmp_path,state):
    order=operation(store,quote);pdf=tmp_path/'folio.pdf';pdf.write_bytes(b'%PDF-1.4\nDemo\n%%EOF')
    bundle=inspect_files([pdf])['groups'][0]
    if state==STATES[6]:store.add_payment(dict(order_id=order,date='2026-10-02',amount='1147.50'))
    with pytest.raises(ValueError):store.save_order_workflow(order,dict(state=state),bundles=[bundle])
    assert not store.all(Attachment)
    store.save_order_workflow(order,dict(state=state),bundles=[bundle],confirm_evidence=True)
    assert store.get(Order,order)['state']==state and not store.all(Invoice)
    assert any(a['kind']==EVIDENCE_KINDS[state] for a in store.all(Attachment))
    assert any('XML' in detail and 'administrativa' in detail for _,_,detail in store.diagnostics())
    assert monthly(store,'2026-10')['totals']['income']==0


def test_pdf_complement_does_not_invent_payment(store,quote,tmp_path):
    order=operation(store,quote);pdf=tmp_path/'pago.pdf';pdf.write_bytes(b'%PDF-1.4\nDemo\n%%EOF')
    with pytest.raises(ValueError,match='cobro real'):
        store.save_order_workflow(order,dict(state=STATES[6]),bundles=inspect_files([pdf])['groups'],confirm_evidence=True)
    assert not store.all(Payment) and not store.all(Attachment)


def test_reuse_existing_pdf_evidence(store,quote,tmp_path):
    order=operation(store,quote);pdf=tmp_path/'factura.pdf';pdf.write_bytes(b'%PDF-1.4\nDemo\n%%EOF');store.attach(order,pdf,'Otros')
    attachment=store.all(Attachment)[0]
    store.save_order_workflow(order,dict(state=STATES[4]),attachment_ids=[attachment['id']],confirm_evidence=True)
    assert store.get(Order,order)['state']==STATES[4]
    assert len([a for a in store.all(Attachment) if a['kind']=='Otros'])==1


def test_zip_invoice_rep_and_pdf_import_once(store,quote,xml_factory,tmp_path):
    order=operation(store,quote);invoice=xml_factory();inv_id,_=store.import_xml(invoice)
    rep_id=complement(store,xml_factory,inv_id);rep=store.get(Invoice,rep_id)
    # Usa documentos ya registrados para comprobar idempotencia del paquete y enlace al guardar.
    zip_path=tmp_path/'documentos.zip'
    with zipfile.ZipFile(zip_path,'w') as z:
        z.write(invoice,invoice.name);z.write(store.attachments/rep['attachment'],rep['uuid']+'.xml')
        z.writestr(invoice.stem+'.pdf',b'%PDF-1.4\n%%EOF')
    bundles=inspect_files([zip_path])['groups']
    store.save_order_workflow(order,dict(state=STATES[6]),bundles=bundles,reconcile=True)
    store.save_order_workflow(order,dict(state=STATES[6]),bundles=bundles,reconcile=True)
    assert len(store.all(Invoice))==2 and len(store.all(Payment))==1


def test_date_confirmation_moves_tax_period_without_new_cash(store,quote,xml_factory):
    order=operation(store,quote);inv,_=store.import_xml(xml_factory(),order);complement(store,xml_factory,inv,date='2026-09-30')
    p=store.add_payment(dict(invoice_id=inv,date='2026-10-01',amount='1147.50'))
    key=store.workflow_documents(order)['payments'][0]['key']
    store.save_order_workflow(order,dict(state=STATES[6]),payment_matches={key:p},reconcile=True,confirm_date_changes=True)
    assert monthly(store,'2026-09')['totals']['income']==1000 and monthly(store,'2026-10')['totals']['income']==0
    assert len(store.all(Payment))==1


def test_dialog_requires_confirmation_and_cancel_does_not_save(app,store,quote,xml_factory):
    order=operation(store,quote);inv,_=store.import_xml(xml_factory(),order);complement(store,xml_factory,inv)
    p=store.add_payment(dict(invoice_id=inv,date='2026-10-17',amount='1147.50'))
    d=OrderWorkflowDialog(None,store,store.get(Order,order));d.widgets['state'].setCurrentIndex(d.widgets['state'].findData(STATES[6]))
    assert d.tabs.currentIndex()==1 and d.confirm_dates.isEnabled() and '17-10-2026' in d.confirm_dates.text()
    d.save();assert d.result()==0 and 'Confirma' in d.error.text()
    d.confirm_dates.setChecked(True);d.save()
    assert d.result()==1 and store.get(Payment,p)['date']=='2026-10-02'
    d.close()
    other=OrderWorkflowDialog(None,store,store.get(Order,order));other.widgets['comments'].setPlainText('No guardar');other.reject()
    assert store.get(Order,order)['comments']!='No guardar'


def test_dialog_stages_files_without_side_effects_and_finds_uuid(app,store,quote,xml_factory):
    order=operation(store,quote);file=xml_factory()
    d=OrderWorkflowDialog(None,store,store.get(Order,order));d.stage_files([file]);assert not store.all(Invoice)
    d.save();assert d.result()==0 and not store.all(Invoice)
    d.document_kind.setCurrentIndex(d.document_kind.findData('Factura'))
    d.widgets['state'].setCurrentIndex(d.widgets['state'].findData(STATES[4]));d.save()
    assert d.result()==1 and store.all(Invoice)[0]['order_id']==order
    picker=RegisteredFolioDialog(None,store,order);picker.search.setText(store.all(Invoice)[0]['uuid']);assert picker.rows.rowCount()==1
    picker.close();d.close()


def test_import_duplicate_with_order_links_existing_folio(store,quote,xml_factory):
    file=xml_factory();inv,_=store.import_xml(file);order=operation(store,quote)
    same,new=store.import_xml(file,order)
    assert same==inv and not new and store.get(Invoice,inv)['order_id']==order


def test_shared_rep_does_not_absorb_unassigned_invoice_into_order(store,quote,xml_factory):
    order=operation(store,quote);a,_=store.import_xml(xml_factory(),order);b,_=store.import_xml(xml_factory())
    rep=complement(store,xml_factory,a,extra=[dict(uuid=store.get(Invoice,b)['uuid'],date='2026-10-02',amount='1147.50')])
    preview=store.workflow_documents(order,[rep])
    assert [p['invoice_uuid'] for p in preview['payments']]==[store.get(Invoice,a)['uuid']]
    store.save_order_workflow(order,dict(state=STATES[6]),[rep],reconcile=True)
    assert store.get(Invoice,b)['order_id'] is None and len(store.all(Payment))==1
    assert store.get(Order,order)['total']==D('1147.50')


def test_ambiguous_unassigned_invoices_need_explicit_choice(store,quote,xml_factory):
    order=operation(store,quote);a,_=store.import_xml(xml_factory());b,_=store.import_xml(xml_factory())
    rep=complement(store,xml_factory,a,extra=[dict(uuid=store.get(Invoice,b)['uuid'],date='2026-10-02',amount='1147.50')])
    with pytest.raises(ValueError,match='varias facturas'):store.workflow_documents(order,[rep])
    store.save_order_workflow(order,dict(state=STATES[6]),[a,rep],reconcile=True)
    assert store.get(Invoice,b)['order_id'] is None and len(store.all(Payment))==1
