from pathlib import Path
from decimal import Decimal as D
import csv
import sqlite3
import pytest
from financial.models import TaxPeriod,TaxDeclaration,TaxPayment,TaxImport,TaxEvent,Payment,PaymentDocument,Quote,Order
from financial.tax_history import read_history,import_history,spanish_date,reported_status
from financial.status_colors import category,PALETTE
from financial.declarations import REPORTED_STATUSES
from financial.ui import MainWindow,table,fill,STYLE

USER_SOURCE=Path('/home/usuario/.codex/attachments/f0d35222-116e-4ee9-ae36-779f1c599a3f/Texto pegado.txt')

@pytest.fixture
def history_file(tmp_path):
    path=tmp_path/'history.tsv'
    fields=['Mes','Declaración','ISR','IVA','Total a pagar','No. operación','Línea de captura','Estatus ISR','fecha limite de pago','Comprobante de pago','Sello digital','Notas']
    rows=[['2025 Enero','Mensual','$66.00','$1,055.00','$1,121.00','','DEMO 123','Pagada','lunes, 24 de feb del 25','','',''],
          ['2025 Mayo','Mensual','-$27.00','$344.00','$344.00','','DEMO 456','Presentada excenta de pago','lunes, 23 de jun del 25','','',''],
          ['2025 Anual','Complementaria, Anual','$474.00','$0.00','$474.00','','DEMO 789','','jueves, 8 de may del 25','','',''],
          ['2026 Enero','Mensual','$0.00','-$207.00','-$207.00','DEMO-OP','','Presentada excenta de pago','lunes, 23 de feb del 26','','sello\nmultilinea','Nota'],
          ['2026 Septiembre','','','','$0.00','','','','','','','']]
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f,delimiter='\t');w.writerow(fields);w.writerows(rows)
    return path


def test_parse_spanish_dates_status_and_negative_values(history_file):
    rows=read_history(history_file)
    assert len(rows)==5 and rows[0]['due_date']=='2025-02-24'
    assert rows[1]['isr']==D('-27') and rows[1]['isr_status']=='Presentada exenta de pago'
    assert rows[3]['digital_seal']=='sello\nmultilinea' and rows[4]['placeholder']
    assert spanish_date('jueves,\u00a08\u00a0de\u00a0ene\u00a0del\u00a026')=='2026-01-08'
    assert reported_status('Presentada y pago extemporaneo')=='Presentada y pago extemporáneo'


def test_import_reported_without_fabricated_bank_or_dates(store,history_file):
    result=import_history(store,history_file)
    assert result['declarations']==4 and result['placeholders']==1
    assert len(store.all(TaxPeriod))==5 and not store.all(TaxPayment)
    declarations=store.all(TaxDeclaration)
    assert all(not d['filed_date'] and d['historical'] for d in declarations)
    january=next(d for d in declarations if d['reported_statuses'].get('ISR')=='Pagada')
    c=store.tax_case(january['period_id'])
    assert c['isr_status']=='Pagada' and c['iva_status']=='Por confirmar'
    assert c['paid_total']==0 and c['report_pending']
    annual=next(p for p in store.all(TaxPeriod) if p['frequency']=='Anual')
    assert annual['year']==2025
    favor=next(d for d in declarations if d['iva_favor']==207)
    assert favor['iva_due']==0 and favor['source_data']['total']=='-207.00'
    assert any('anterior al cierre' in x[2] for x in store.tax_diagnostics())


def test_import_idempotent_and_source_copy_permanent(store,history_file):
    result=import_history(store,history_file,paid_scope='ISR e IVA')
    second=import_history(store,history_file,paid_scope='ISR e IVA')
    assert second['repeated'] and len(store.all(TaxDeclaration))==4
    doc=store.all(TaxImport)[0];history_file.unlink();assert (store.attachments/doc['path']).is_file()
    paid=next(d for d in store.all(TaxDeclaration) if d['reported_statuses'].get('ISR')=='Pagada')
    assert store.tax_case(paid['period_id'])['iva_status']=='Pagada'


def test_import_conflict_rolls_back_all_periods(store,history_file):
    period=store.ensure_tax_period('Mensual',2026,1)
    store.save_tax_declaration(period,dict(state='Borrador',isr_due=0,iva_due=0))
    with pytest.raises(ValueError,match='ya tiene'):import_history(store,history_file)
    assert len(store.all(TaxPeriod))==1 and not store.all(TaxImport)


def test_annual_year_presentation_optional_preserves_literal_source(store,history_file):
    import_history(store,history_file,annual_year_mode='Año de presentación')
    annual=next(p for p in store.all(TaxPeriod) if p['frequency']=='Anual')
    assert annual['year']==2024
    dec=next(d for d in store.all(TaxDeclaration) if d['period_id']==annual['id'])
    assert dec['source_data']['raw']['Mes']=='2025 Anual'


def test_unknown_status_and_invalid_date_do_not_import(store,history_file):
    history_file.write_text(history_file.read_text().replace('Pagada','INVENTADA'))
    with pytest.raises(ValueError):import_history(store,history_file)
    assert not store.all(TaxPeriod)
    with pytest.raises(ValueError):spanish_date('el otro día')


def test_real_user_table_read_only(store):
    if not USER_SOURCE.exists():pytest.skip('Adjunto no disponible')
    rows=read_history(USER_SOURCE);assert len(rows)==26
    result=import_history(store,USER_SOURCE)
    assert result['declarations']==22 and result['placeholders']==4
    assert not store.all(TaxPayment)
    june=next(p for p in store.all(TaxPeriod) if p['frequency']=='Mensual' and p['year']==2025 and p['month']==6)
    assert store.tax_case(june['id'])['status']=='No presentada'
    aug=next(p for p in store.all(TaxPeriod) if p['frequency']=='Mensual' and p['year']==2026 and p['month']==8)
    assert any('antes del cierre' in x[2] for x in store.tax_diagnostics() if '2026' in x[1])
    assert store.tax_case(aug['id'])['expected']['iva']==3930


def test_document_historical_presentation_and_status_is_audited(store,history_file):
    import_history(store,history_file)
    dec=next(d for d in store.all(TaxDeclaration) if d['iva_favor']==207)
    store.set_tax_evidence(dec['id'],dict(filed_date='23-02-2026',ISR='Presentada exenta de pago',IVA='Presentada exenta de pago',reason='Acuse revisado'))
    saved=store.get(TaxDeclaration,dec['id'])
    assert saved['filed_date']=='2026-02-23' and saved['iva_favor']==207 and not store.all(TaxPayment)
    assert any(e['action']=='Estados / evidencia actualizados' for e in store.all(TaxEvent))
    with pytest.raises(ValueError):store.set_tax_evidence(dec['id'],dict(ISR='Pagada',reason=''))


def test_manual_reported_late_requires_correction_documents(store):
    p=store.ensure_tax_period('Mensual',2026,8)
    dec=store.save_tax_declaration(p,dict(state='Presentada',filed_date='01-09-2026',isr_due=100,iva_due=0))
    store.set_tax_evidence(dec,dict(ISR='Presentada y pago extemporáneo',IVA='Por confirmar',reason='Confirmado por titular'))
    assert any('Pago extemporáneo reportado' in x[2] for x in store.tax_diagnostics())
    assert not store.all(TaxPayment)


def test_dejar_sin_efecto_zeros_cargo_preserves_previous_payments(store):
    p=store.ensure_tax_period('Mensual',2026,8)
    dec=store.save_tax_declaration(p,dict(state='Presentada',filed_date='01-09-2026',isr_due=100,iva_due=0))
    store.add_tax_payment(p,dict(declaration_id=dec,date='10-09-2026',amount=100,isr_amount=100,movement='DEMO-1'))
    kind='Complementaria: Dejar sin efecto obligación'
    with pytest.raises(ValueError):store.save_tax_declaration(p,dict(kind=kind,state='Presentada',filed_date='12-09-2026',isr_due=1,reason='Cancelar error'))
    correction=store.save_tax_declaration(p,dict(kind=kind,state='Presentada',filed_date='12-09-2026',isr_due=0,iva_due=0,reason='Obligación errónea'))
    c=store.tax_case(p);assert c['balance']==0 and c['paid_total']==100 and c['excess']['isr']==100
    assert c['current']['id']==correction and len(c['declarations'])==2


@pytest.mark.parametrize('status,expected',[('0. Cotización generada','blue'),('1. Cotización enviada','cyan'),
 ('2. Orden de compra recibida','purple'),('3. Mercancía entregada','teal'),('5. Pago recibido','green'),
 ('6. Complemento de pago subido','green'),('A. Pedido en proceso','amber'),('B. Refacturación','purple'),
 ('C. Pendiente','amber'),('D. Cotización cancelada','red'),('Presentada excenta de pago','teal'),
 ('Presentada y No pagada','amber'),('Presentada y pago extemporaneo','purple'),('No Presentada','red')])
def test_state_palette(status,expected):assert category(status)==expected


def test_colors_sort_preserves_status_mapping_and_accessible_text(app):
    t=table(['ID','Estado']);fill(t,[dict(id=2,state='Pagada'),dict(id=1,state='No presentada')],['id','state'])
    t.sortItems(0)
    for row in range(t.rowCount()):
        item=t.item(row,1);assert item.background().color().name()==PALETTE[category(item.text())][1]
        assert item.text() in ('Pagada','No presentada') and item.font().bold()


def test_quote_cancelled_state_visible_and_colored(app,store,quote):
    q=store.get(Quote,quote);store.update_order(q['order_id'],dict(state='D. Cotización cancelada'))
    w=MainWindow(store,Path(__file__).resolve().parents[1]);w.refresh_quotes()
    item=w.quotes.item(0,4);assert 'operación cancelada' in item.text()
    assert item.background().color().name()==PALETTE['red'][1];w.close()


def test_receipt_with_bank_proof_atomic_and_duplicate_guard(store,quote,tmp_path):
    q=store.get(Quote,quote);proof=tmp_path/'bank.pdf';proof.write_bytes(b'%PDF-1.4\nReceipt sample')
    data=dict(order_id=q['order_id'],date='15-09-2026',amount=100,bank='Banco demo',movement='REC-001')
    ident=store.add_payment(data,proof);docs=store.payment_documents(ident)
    assert len(docs)==1 and store.get(Payment,ident)['movement']=='REC-001'
    with pytest.raises(ValueError):store.add_payment(data)
    with pytest.raises(ValueError):store.add_payment({**data,'movement':'OTHER'},proof)
    assert len(store.all(Payment))==1
    proof.unlink();assert store.payment_document_path(docs[0]).is_file()
    store.void_payment(ident,'Captura incorrecta')
    assert store.payment_document_path(docs[0]).is_file()


def test_receipt_can_upload_documents_later_and_detect_tamper(store,quote,tmp_path):
    q=store.get(Quote,quote);ident=store.add_payment(dict(order_id=q['order_id'],date='15-09-2026',amount=100))
    proof=tmp_path/'receipt.xml';proof.write_text('<ComprobanteBancario/>')
    doc=store.attach_payment_document(ident,proof);store.attach_payment_document(ident,proof)
    assert len(store.payment_documents(ident))==1
    path=store.payment_document_path(store.get(PaymentDocument,doc));path.write_bytes(b'changed')
    assert store.receipt_diagnostics()[0][0]=='ERROR'
    with pytest.raises(ValueError):store.payment_document_path(store.get(PaymentDocument,doc))
    store.exclude_payment_document(doc,'Documento incorrecto');assert not store.receipt_diagnostics()


def test_invalid_receipt_rolls_back_payment(store,quote,tmp_path):
    q=store.get(Quote,quote);proof=tmp_path/'fake.pdf';proof.write_bytes(b'not PDF')
    with pytest.raises(ValueError):store.add_payment(dict(order_id=q['order_id'],date='15-09-2026',amount=100),proof)
    assert not store.all(Payment)
    proof=tmp_path/'unsafe.xml';proof.write_text('<!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]><x>&a;</x>')
    with pytest.raises(ValueError):store.add_payment(dict(order_id=q['order_id'],date='15-09-2026',amount=100),proof)
    assert not store.all(PaymentDocument)


def test_receipt_unknown_order_rejected(store):
    with pytest.raises(ValueError,match='inexistente'):store.add_payment(dict(order_id=999,date='15-09-2026',amount=100))


def test_migration_preserves_old_payment_and_declaration(store,quote):
    from financial.service import Store
    q=store.get(Quote,quote);pay=store.add_payment(dict(order_id=q['order_id'],date='15-09-2026',amount=100))
    p=store.ensure_tax_period('Mensual',2026,8);dec=store.save_tax_declaration(p,dict(state='Presentada',filed_date='01-09-2026',isr_due=100,iva_due=0))
    directory=store.directory;store.engine.dispose()
    with sqlite3.connect(directory/'financial.sqlite3') as s:
        for table_,field in [('payments','bank'),('payments','movement'),('tax_declarations','historical'),('tax_declarations','reported_statuses'),('tax_declarations','source_data'),('tax_declarations','digital_seal')]:
            s.execute(f'ALTER TABLE {table_} DROP COLUMN {field}')
    migrated=Store(directory)
    assert migrated.get(Payment,pay)['amount']==100 and migrated.get(Payment,pay)['bank']==''
    assert migrated.get(TaxDeclaration,dec)['isr_due']==100 and migrated.get(TaxDeclaration,dec)['reported_statuses']=={}
    assert migrated.tax_case(p)['balance']==100
    migrated.engine.dispose()


def test_separate_isr_does_not_imply_iva_exempt(store):
    p=store.ensure_tax_period('Mensual',2026,8)
    store.save_tax_declaration(p,dict(obligation='ISR',state='Presentada',filed_date='01-09-2026',isr_due=0))
    c=store.tax_case(p)
    assert c['isr_status']=='Presentada exenta de pago' and c['iva_status']=='Por confirmar'


def test_receipt_form_registers_pending_proof_and_searches_client(app,store,quote):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    q=store.get(Quote,quote);order=store.orders()[0]
    w=MainWindow(store,Path(__file__).resolve().parents[1]);results=[]
    def act():
        d=QApplication.activeModalWidget()
        try:
            d.widgets['order_id'].setCurrentIndex(d.widgets['order_id'].findData(order['id']))
            d.widgets['date'].setText('15-09-2026');d.widgets['amount'].setText('100');d.widgets['bank'].setText('Banco prueba');d.widgets['movement'].setText('GUI-REC-001')
            d.save();results.append(d.result())
        finally:
            if not d.result():d.reject()
    QTimer.singleShot(10,act);w.payment_form()
    assert results==[1] and len(store.all(Payment))==1 and not store.all(PaymentDocument)
    w.receipt_search.setText(order['client']);w.refresh_payments();assert w.payments.rowCount()==1
    w.receipt_search.setText('No existe tal receptor');assert w.payments.rowCount()==0
    w.close()


def test_repeat_import_different_interpretation_requires_explicit_review(store,history_file):
    import_history(store,history_file,paid_scope='ISR')
    with pytest.raises(ValueError,match='otras opciones'):import_history(store,history_file,paid_scope='ISR e IVA')
    assert len(store.all(TaxDeclaration))==4 and not store.all(TaxPayment)


def test_complete_unconfirmed_presentation_with_acuse_date(store,history_file):
    import_history(store,history_file)
    annual=next(p for p in store.all(TaxPeriod) if p['frequency']=='Anual')
    dec=next(d for d in store.all(TaxDeclaration) if d['period_id']==annual['id'])
    assert store.tax_case(annual['id'])['total']==0
    with pytest.raises(ValueError):store.set_tax_evidence(dec['id'],dict(confirm_presented=True,ISR='Presentada',reason='Acuse'))
    store.set_tax_evidence(dec['id'],dict(confirm_presented=True,filed_date='10-05-2026',ISR='Presentada',reason='Acuse revisado'))
    assert store.get(TaxDeclaration,dec['id'])['state']=='Presentada'
    assert store.tax_case(annual['id'])['total']==474 and not store.all(TaxPayment)


def test_complete_bank_metadata_preserves_amount_and_date(store,quote):
    q=store.get(Quote,quote);ident=store.add_payment(dict(order_id=q['order_id'],date='15-09-2026',amount=100))
    store.set_payment_bank(ident,'Banco revisado','REC-02','Comprobante revisado')
    p=store.get(Payment,ident);assert p['amount']==100 and p['date']=='2026-09-15' and p['movement']=='REC-02'
    with pytest.raises(ValueError):store.add_payment(dict(order_id=q['order_id'],date='15-09-2026',amount=100,bank='Banco revisado',movement='REC-02'))


def test_late_correction_document_clears_missing_correction_warning(store,tmp_path):
    p=store.ensure_tax_period('Mensual',2026,8)
    original=store.save_tax_declaration(p,dict(state='Presentada',filed_date='01-09-2026',isr_due=100,iva_due=0))
    store.set_tax_evidence(original,dict(ISR='Presentada y pago extemporáneo',IVA='Por confirmar',reason='Pago reportado'))
    replacement=store.save_tax_declaration(p,dict(kind='Complementaria: Modificación de obligaciones',state='Presentada',filed_date='12-09-2026',isr_due=100,iva_due=0,reason='Actualizar obligación'))
    pdf=tmp_path/'correction.pdf';pdf.write_bytes(b'%PDF-1.4\nCorrection example')
    store.attach_tax_document(p,pdf,'Corrección / complementaria',replacement)
    findings=[x for x in store.tax_diagnostics() if 'Pago extemporáneo reportado' in x[2]]
    assert findings and all(x[0]=='INFO' for x in findings)


def test_history_source_hash_checked_in_diagnostics(store,history_file):
    import_history(store,history_file);source=store.all(TaxImport)[0]
    (store.attachments/source['path']).write_bytes(b'altered source')
    assert any(x[0]=='ERROR' and x[1]=='Fuente del histórico' for x in store.tax_diagnostics())
