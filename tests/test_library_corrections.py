from pathlib import Path
from decimal import Decimal as D
import shutil,zipfile,sqlite3
import pytest
from financial.library import scan_folder,inspect_files,zip_members,materialize_bundle
from financial.models import Invoice,InvoiceDocument,Payment,Quote,Correction,Expense,ExpenseAttachment
from financial.fiscal import monthly
from financial.service import Store
from financial.filedialogs import LibraryDialog,CorrectionDialog
from financial.ui import MainWindow,ExpenseDialog
from financial.timeline import TimelineView

def packet(xml,tmp_path,loose=True,name=None):
    folder=tmp_path/('packet-'+xml.stem);folder.mkdir(exist_ok=True)
    filename=name or xml.stem
    if loose:shutil.copyfile(xml,folder/(filename+'.xml'))
    pdf=folder/(filename+'.PDF');pdf.write_bytes(b'%PDF-1.4\nPrueba documento\n')
    archive=folder/(filename+'.zip')
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        z.write(xml,filename+'.xml');z.write(pdf,filename+'.pdf')
    return folder

def bundle_for(folder,uid=None):
    result=scan_folder(folder)
    assert not result['errors']
    return next(g for g in result['groups'] if g['uuid']==uid) if uid else result['groups'][0]

def rep(xml_factory,uuid,amount='1147.50',date='2026-09-15',before='1147.50',after='0',relations=None):
    return xml_factory(kind='P',total='0',subtotal='0',vat='0',isr='0',currency='XXX',relations=relations,
        docs=[dict(uuid=uuid,amount=amount,date=date,before=before,after=after)])

def test_loose_pdf_xml_and_zip_group_same_uuid(xml_factory,tmp_path):
    path=xml_factory();group=bundle_for(packet(path,tmp_path))
    assert group['uuid']==path.stem.upper() and group['formats']=='PDF + XML + ZIP'
    with materialize_bundle(group) as files:
        assert {x['source']['kind'] for x in files}=={'PDF','XML','ZIP'}
        assert len(files)==3

def test_zip_only_reads_xml(xml_factory,tmp_path):
    path=xml_factory();folder=packet(path,tmp_path,loose=False)
    next(folder.glob('*.PDF')).unlink()
    group=bundle_for(folder);assert group['parsed']['uuid']==path.stem.upper()
    assert group['formats']=='PDF + XML + ZIP'

def test_filename_alias_groups_non_uuid_names(xml_factory,tmp_path):
    group=bundle_for(packet(xml_factory(),tmp_path,name='Factura-A-100'))
    assert group['formats']=='PDF + XML + ZIP'

def test_library_import_idempotent_original_files_preserved(store,xml_factory,tmp_path):
    xml=xml_factory();folder=packet(xml,tmp_path);before={p.name:p.read_bytes() for p in folder.iterdir()}
    group=bundle_for(folder);first=store.import_bundle(group);again=store.import_bundle(group)
    assert first['new'] and first['files_added']==3 and not again['new'] and again['files_added']==0
    assert len(store.all(Invoice))==1 and len(store.all(InvoiceDocument))==3
    assert {p.name:p.read_bytes() for p in folder.iterdir()}==before
    assert {x['kind'] for x in store.invoice_documents(first['invoice_id'])}=={'PDF','XML','ZIP'}
    assert all(not x['name'].startswith('0-') for x in store.all(InvoiceDocument))

def test_changed_xml_since_scan_rejected(store,xml_factory,tmp_path):
    xml=xml_factory();folder=packet(xml,tmp_path);group=bundle_for(folder)
    loose=next(folder.glob('*.xml'));loose.write_bytes(xml.read_bytes().replace(b'Total="1147.50"',b'Total="99999"'))
    with pytest.raises(ValueError):store.import_bundle(group)
    assert not store.all(Invoice)

@pytest.mark.parametrize('member',['../danger.xml','/absolute.xml','C:\\danger.xml'])
def test_zip_path_traversal_rejected(tmp_path,member):
    p=tmp_path/'bad.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr(member,'<root/>')
    with pytest.raises(ValueError,match='rutas inseguras'):zip_members(p)
    result=scan_folder(tmp_path);assert not result['groups'] and result['errors']

def test_multiple_invoice_zip_does_not_guess_pdf(xml_factory,tmp_path):
    a=xml_factory();b=xml_factory();archive=tmp_path/'batch.zip'
    with zipfile.ZipFile(archive,'w') as z:
        z.write(a,a.name);z.write(b,b.name);z.writestr('sin-folio.pdf',b'%PDF-1.4\n')
    result=inspect_files([archive])
    assert len(result['groups'])==2 and any('no se asoció' in e for e in result['errors'])
    assert all(not any(x['kind']=='PDF' for x in g['files']) for g in result['groups'])

def test_pdf_only_known_invoice_relates(store,xml_factory,tmp_path):
    xml=xml_factory();i,_=store.import_xml(xml);pdf=tmp_path/(xml.stem+'.pdf');pdf.write_bytes(b'%PDF-1.4\n')
    group=inspect_files([pdf])['groups'][0];result=store.import_bundle(group)
    assert result['invoice_id']==i and len(store.invoice_documents(i))==2

def test_pdf_only_new_invoice_is_evidence_for_order(store,quote,tmp_path):
    pdf=tmp_path/'FOL-1.pdf';pdf.write_bytes(b'%PDF-1.4\n');group=inspect_files([pdf])['groups'][0]
    with pytest.raises(ValueError,match='solo contiene evidencia'):store.import_bundle(group)
    o=store.get(Quote,quote)['order_id'];result=store.import_bundle(group,o)
    assert result['invoice_id'] is None and len(store.order_documents(o))==1

def test_received_folio_from_zip_expense_is_atomic(store,xml_factory,tmp_path):
    xml=xml_factory(direction='Recibida',isr='0',total='1160');group=bundle_for(packet(xml,tmp_path,loose=False))
    eid=store.save_expense_bundle(dict(date='15-09-2026',kind='Gasto',category='Consumibles',concept='Compra',amount='1160'),None,group)
    expense=store.get(Expense,eid);assert expense['invoice_id']
    assert len(store.all(ExpenseAttachment))==3 and len(store.invoice_documents(expense['invoice_id']))==3

def test_invoice_correction_preserves_cash_and_tracking(store,quote,xml_factory,tmp_path):
    o=store.get(Quote,quote)['order_id'];original,_=store.import_xml(xml_factory(),o)
    pid=store.add_payment(dict(invoice_id=original,date='15-09-2026',amount='573.75'))
    old=store.get(Invoice,original)
    new=xml_factory(subtotal='2000',vat='320',isr='25',total='2295',relations=[old['uuid']])
    group=bundle_for(packet(new,tmp_path));cid=store.register_correction_bundle(original,group,'Corrección de concepto')
    c=store.get(Correction,cid)
    assert c['status']=='Registrada' and store.get(Invoice,original)['active']
    assert not store.get(Invoice,c['replacement_id'])['active']
    assert monthly(store,'2026-09')['totals']['income']==500
    with pytest.raises(ValueError,match='tiene cobros'):store.apply_correction(cid)
    store.apply_correction(cid,True)
    assert not store.get(Invoice,original)['active'] and store.get(Payment,pid)['invoice_id']==c['replacement_id']
    assert store.orders()[0]['received']==D('573.75') and store.orders()[0]['total']==2295
    assert store.apply_correction(cid,True)==0
    assert len(store.corrections_for_order(o))==1 and 'Aplicada' in store.orders()[0]['correction_status']
    assert any('corregida aplicada' in e['action'] for e in store.history(o))
    assert len(store.order_documents(o))==4

def test_correction_smaller_total_blocks_without_losing_cash(store,xml_factory):
    a,_=store.import_xml(xml_factory());store.add_payment(dict(invoice_id=a,date='15-09-2026',amount='1147.50'))
    b,_=store.import_xml(xml_factory(subtotal='500',vat='80',isr='6.25',total='573.75',relations=[store.get(Invoice,a)['uuid']]))
    c=store.register_correction(a,b,'Cantidad menor')
    with pytest.raises(ValueError,match='exceden'):store.apply_correction(c,True)
    assert store.get(Invoice,a)['active'] and store.get(Correction,c)['status']=='Registrada'
    assert monthly(store,'2026-09')['totals']['income']==1000

def test_rep_correction_replaces_payments_without_duplication(store,quote,xml_factory,tmp_path):
    order=store.get(Quote,quote)['order_id'];i,_=store.import_xml(xml_factory(),order);inv=store.get(Invoice,i)
    old_rep,_=store.import_xml(rep(xml_factory,inv['uuid']));store.apply_rep(old_rep)
    old_uuid=store.get(Invoice,old_rep)['uuid']
    corrected=rep(xml_factory,inv['uuid'],date='2026-10-01',relations=[old_uuid])
    cid=store.register_correction_bundle(old_rep,bundle_for(packet(corrected,tmp_path)), 'Fecha del pago',apply=True)
    assert not store.get(Invoice,old_rep)['active']
    assert store.orders()[0]['received']==D('1147.50')
    assert len([p for p in store.all(Payment) if p['active']])==1
    assert monthly(store,'2026-09')['totals']['income']==0 and monthly(store,'2026-10')['totals']['income']==1000
    assert store.get(Correction,cid)['status']=='Aplicada'
    assert any('Complemento corregido aplicado'==e['action'] for e in store.history(order))

def test_invoice_with_rep_then_corrected_rep_reuses_transferred_cash(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];i,_=store.import_xml(xml_factory(),order);old=store.get(Invoice,i)
    cp,_=store.import_xml(rep(xml_factory,old['uuid']));store.apply_rep(cp)
    ii,_=store.import_xml(xml_factory(relations=[old['uuid']]));c=store.register_correction(i,ii,'Concepto');store.apply_correction(c,True)
    payments=store.all(Payment);assert len(payments)==1 and payments[0]['complement_id'] is None
    newcp,_=store.import_xml(rep(xml_factory,store.get(Invoice,ii)['uuid'],relations=[store.get(Invoice,cp)['uuid']]))
    cc=store.register_correction(cp,newcp,'Nueva factura relacionada');store.apply_correction(cc)
    assert len(store.all(Payment))==1 and store.get(Payment,payments[0]['id'])['complement_id']==newcp
    assert store.orders()[0]['received']==D('1147.50')

def test_failed_rep_correction_rolls_back_everything(store,xml_factory):
    import uuid
    i,_=store.import_xml(xml_factory());oldrep,_=store.import_xml(rep(xml_factory,store.get(Invoice,i)['uuid']));store.apply_rep(oldrep)
    corrected,_=store.import_xml(rep(xml_factory,str(uuid.uuid4()),relations=[store.get(Invoice,oldrep)['uuid']]))
    c=store.register_correction(oldrep,corrected,'UUID incorrecto')
    with pytest.raises(ValueError,match='primero'):store.apply_correction(c)
    assert store.get(Invoice,oldrep)['active'] and len([p for p in store.all(Payment) if p['active']])==1
    assert store.get(Correction,c)['status']=='Registrada'

def test_same_uuid_changed_document_rejected(store,xml_factory):
    path=xml_factory();store.import_xml(path)
    changed=xml_factory(uuid_value=path.stem,method='PUE')
    with pytest.raises(ValueError,match='UUID nuevo'):store.import_xml(changed)

def test_wrong_relation_and_cycle_rejected(store,xml_factory):
    import uuid
    a,_=store.import_xml(xml_factory());b,_=store.import_xml(xml_factory(relations=[str(uuid.uuid4())]))
    with pytest.raises(ValueError,match='relación 04'):store.register_correction(a,b,'Error')
    c,_=store.import_xml(xml_factory());store.register_correction(a,c,'Manual')
    with pytest.raises(ValueError,match='ciclo'):store.register_correction(c,a,'Ciclo')

def test_correction_chain_uses_latest(store,xml_factory):
    a,_=store.import_xml(xml_factory());b,_=store.import_xml(xml_factory());c=store.register_correction(a,b,'Primera');store.apply_correction(c)
    d,_=store.import_xml(xml_factory());second=store.register_correction(b,d,'Segunda');store.apply_correction(second)
    assert store.get(Invoice,d)['active'] and not store.get(Invoice,b)['active']

def test_archive_stays_after_original_folder_moves(store,xml_factory,tmp_path):
    folder=packet(xml_factory(),tmp_path);result=store.import_bundle(bundle_for(folder));shutil.rmtree(folder)
    for doc in store.invoice_documents(result['invoice_id']):assert (store.attachments/doc['path']).is_file()
    assert not any(x[0]=='ERROR' for x in store.diagnostics())

def test_library_ui_search_and_correction_preview(app,store,xml_factory,tmp_path):
    xml=xml_factory();folder=packet(xml,tmp_path);result=scan_folder(folder)
    picker=LibraryDialog(None,store,auto_scan=False);picker.folder.setText(str(folder));picker.set_results(result)
    assert picker.rows.rowCount()==1
    picker.search.setText('no-existe');assert picker.rows.rowCount()==0
    picker.search.setText(xml.stem);picker.select();assert picker.bundle['uuid']==xml.stem.upper()
    i,_=store.import_xml(xml);form=CorrectionDialog(None,store,store.get(Invoice,i));assert form.transfer.isChecked() and not form.apply_now.isChecked()

def test_corrections_visible_in_graph(app,store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];a,_=store.import_xml(xml_factory(),order);b,_=store.import_xml(xml_factory())
    c=store.register_correction(a,b,'Cambio');graph=store.order_graph(order);view=TimelineView(graph)
    assert 'correction:'+str(c)+':original' in view.nodes
    assert 'correction:'+str(c)+':replacement' in view.nodes

def test_actual_user_zip_folder_scans_without_changes():
    folder=Path('/home/usuario/Descargas/facturas-demo')
    if not folder.exists():pytest.skip('Carpeta de muestras no disponible')
    result=scan_folder(folder)
    assert any(g['formats']=='PDF + XML + ZIP' for g in result['groups'])
    assert any(g['parsed'] and all(s.get('member') for s in g['files'] if s['kind']=='XML') for g in result['groups'])

def test_correction_cannot_bypass_pending_or_reactivate_original(store,xml_factory):
    a,_=store.import_xml(xml_factory());b,_=store.import_xml(xml_factory())
    c=store.register_correction(a,b,'Error')
    with pytest.raises(ValueError,match='pendiente'):store.invoice_flags(b,True,False,'Manual')
    store.apply_correction(c)
    with pytest.raises(ValueError,match='sustituido'):store.invoice_flags(a,True,False,'Manual')

def test_zip_duplicate_uuid_conflict_is_reported(xml_factory,tmp_path):
    import uuid
    uid=str(uuid.uuid4());original=xml_factory(uuid_value=uid);copy=tmp_path/'original.xml';shutil.copyfile(original,copy)
    corrected_same_uuid=xml_factory(uuid_value=uid,subtotal='2000',vat='320',isr='25',total='2295')
    result=inspect_files([copy,corrected_same_uuid]);assert len(result['groups'])==1
    assert result['groups'][0]['problem']

def test_zip_pdf_filename_can_match_existing_loose_xml(xml_factory,tmp_path):
    xml=xml_factory();archive=tmp_path/(xml.stem+'.zip')
    with zipfile.ZipFile(archive,'w') as z:z.writestr('factura.pdf',b'%PDF-1.4\n')
    result=inspect_files([xml,archive]);assert len(result['groups'])==1
    assert result['groups'][0]['formats']=='PDF + XML + ZIP'

def test_async_library_scan_finishes(app,store,xml_factory,tmp_path):
    from PySide6.QtCore import QEventLoop,QTimer
    folder=packet(xml_factory(),tmp_path);picker=LibraryDialog(None,store,auto_scan=False);picker.folder.setText(str(folder))
    loop=QEventLoop();picker.start_scan();picker.worker.finished.connect(loop.quit);QTimer.singleShot(5000,loop.quit);loop.exec()
    assert not picker.worker.isRunning() and picker.rows.rowCount()==1
    picker.reject()

def test_library_settings_and_backup_include_zip(store,xml_factory,tmp_path):
    folder=packet(xml_factory(),tmp_path);store.set_library_settings(folder)
    store.import_bundle(bundle_for(folder));backup=store.backup(tmp_path/'all.zip')
    with zipfile.ZipFile(backup) as z:
        assert any(p.endswith('.zip') and p.startswith('data/attachments/') for p in z.namelist())
        assert 'data/financial.sqlite3' in z.namelist()
    reopened=Store(store.directory);assert reopened.library_settings()['folder']==str(folder);reopened.engine.dispose()

def test_xml_substitution_automatically_registers_pending_without_double_total(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];a,_=store.import_xml(xml_factory(),order)
    original=store.get(Invoice,a)
    b,_=store.import_xml(xml_factory(relations=[original['uuid']]),order)
    rows=store.corrections();assert len(rows)==1 and rows[0]['status']=='Registrada'
    assert store.get(Invoice,a)['active'] and not store.get(Invoice,b)['active']
    assert store.orders()[0]['total']==D('1147.50')
    c=store.register_correction(a,b,'Motivo escrito por usuario');assert store.get(Correction,c)['reason']=='Motivo escrito por usuario'

def test_already_paid_corrected_invoice_can_be_applied_atomically(store,xml_factory,tmp_path):
    a,_=store.import_xml(xml_factory());new=xml_factory();b,_=store.import_xml(new)
    p=store.add_payment(dict(invoice_id=b,date='15-09-2026',amount='573.75'))
    group=bundle_for(packet(new,tmp_path))
    cid=store.register_correction_bundle(a,group,'Corrección registrada después del cobro',apply=True,transfer_payments=True)
    assert store.get(Correction,cid)['status']=='Aplicada'
    assert store.get(Payment,p)['active'] and store.get(Payment,p)['invoice_id']==b
    assert monthly(store,'2026-09')['totals']['income']==500

def test_already_applied_corrected_rep_keeps_its_payments(store,xml_factory,tmp_path):
    i,_=store.import_xml(xml_factory());invoice=store.get(Invoice,i)
    original,_=store.import_xml(rep(xml_factory,invoice['uuid']))
    corrected=rep(xml_factory,invoice['uuid']);new,_=store.import_xml(corrected);store.apply_rep(new)
    cid=store.register_correction_bundle(original,bundle_for(packet(corrected,tmp_path)), 'Registro posterior',apply=True)
    assert store.get(Correction,cid)['status']=='Aplicada' and len([p for p in store.all(Payment) if p['active']])==1
    assert monthly(store,'2026-09')['totals']['income']==1000
