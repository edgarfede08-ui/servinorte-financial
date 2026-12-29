from copy import deepcopy
import pytest
from financial.models import TaxDeclaration,TaxDocument,TaxEvent,TaxPayment
from financial.tax_capture import tax_capture_preview,reconcile_tax_capture


@pytest.fixture
def capture(store,tmp_path,monkeypatch):
    import financial.tax_pdf as reader
    import financial.tax_capture as repair
    period=store.ensure_tax_period('Mensual',2026,9)
    dec=store.save_tax_declaration(period,dict(state='Presentada',historical=True,filed_date='17-10-2026',due_date='17-10-2026',iva_due=0,source_data={'original':'preservar'}))
    meta=dict(format='Acuse SAT: lectura local',summary_only=True,rfc=['XAXX010101000'],year=['2026'],frequency='Mensual',month=['9'],
        declaration_type='Normal',operation='1234',filed_date='2026-10-17',due_date='2026-10-23',capture_expires='2026-10-26',
        amounts={'isr_favor':'14.00','isr_total':'0.00','iva_due':'921.00','iva_total':'921.00'})
    monkeypatch.setattr(reader,'extract_tax_pdf',lambda _:deepcopy(meta));monkeypatch.setattr(repair,'extract_tax_pdf',lambda _:deepcopy(meta))
    path=tmp_path/'acuse.pdf';path.write_bytes(b'%PDF-1.4 fixture')
    doc=store.attach_tax_document(period,path,'Declaración / acuse',dec)
    return period,dec,doc,meta


def test_capture_repair_keeps_snapshot_payments_and_original_values(store,capture):
    period,dec,doc,meta=capture
    pay=store.add_tax_payment(period,dict(declaration_id=dec,date='17-10-2026',amount=100,iva_amount=100,movement='BANK-123'))
    before=store.get(TaxDeclaration,dec);bank=store.get(TaxPayment,pay);plan=tax_capture_preview(store,doc)
    assert plan['changes']['due_date']['after']=='2026-10-23'
    assert store.get(TaxDeclaration,dec)==before
    reconcile_tax_capture(store,doc,'Acuse cotejado por usuario',expected=plan)
    after=store.get(TaxDeclaration,dec)
    assert after['due_date']=='2026-10-23' and after['due_confirmed'] and after['iva_due']==921 and after['isr_favor']==14
    assert after['revision']==before['revision'] and after['estimate_snapshot']==before['estimate_snapshot'] and after['state']==before['state']
    assert store.get(TaxPayment,pay)==bank and after['source_data']['original']=='preservar'
    assert after['source_data']['capture_repairs'][0]['changes']['iva_due']['before']=='0.00'
    events=store.all(TaxEvent)
    assert any(e['action']=='Captura conciliada con acuse' and 'sha256' in e['notes'] for e in events)
    assert not reconcile_tax_capture(store,doc,'Repetición')['changes'] and store.all(TaxEvent)==events


@pytest.mark.parametrize('key,bad',[('month',['10']),('year',['2025']),('rfc',['OTRO123456ABC']),('frequency','Anual'),('declaration_type','Complementaria')])
def test_capture_repair_rejects_incompatible_document(store,capture,key,bad):
    _,dec,doc,meta=capture;before=store.get(TaxDeclaration,dec);meta[key]=bad
    with pytest.raises(ValueError):reconcile_tax_capture(store,doc,'Revisado')
    assert store.get(TaxDeclaration,dec)==before


def test_capture_repair_rejects_changed_file(store,capture):
    _,_,doc,_=capture;path=store.tax_document_path(store.get(TaxDocument,doc));path.write_bytes(b'%PDF-other')
    with pytest.raises(ValueError,match='cambió'):reconcile_tax_capture(store,doc,'Revisado')


def test_capture_repair_requires_link_and_matching_operation(store,capture):
    _,dec,doc,_=capture
    with store.transaction() as s:s.get(TaxDeclaration,dec).operation='9999'
    with pytest.raises(ValueError,match='operación'):reconcile_tax_capture(store,doc,'Revisado')
    with store.transaction() as s:s.get(TaxDocument,doc).declaration_id=None
    with pytest.raises(ValueError,match='revisión'):reconcile_tax_capture(store,doc,'Revisado')


def test_capture_repair_detects_changes_since_preview(store,capture):
    _,dec,doc,_=capture;plan=tax_capture_preview(store,doc)
    with store.transaction() as s:s.get(TaxDeclaration,dec).iva_due=200
    with pytest.raises(ValueError,match='vista previa'):reconcile_tax_capture(store,doc,'Revisado',expected=plan)
    assert store.get(TaxDeclaration,dec)['iva_due']==200


def test_capture_repair_does_not_retime_bank_payment(store,capture):
    period,dec,doc,meta=capture
    with store.transaction() as s:s.get(TaxDeclaration,dec).filed_date='2026-10-01'
    store.add_tax_payment(period,dict(declaration_id=dec,date='02-10-2026',amount=100,movement='BANK-1'))
    with pytest.raises(ValueError,match='pago bancario'):reconcile_tax_capture(store,doc,'Revisado')
    assert store.all(TaxPayment)[0]['date']=='2026-10-02'


def test_capture_repair_rejects_conflicting_acuses(store,capture):
    _,_,doc,_=capture
    original=store.get(TaxDocument,doc)
    with store.transaction() as s:s.add(TaxDocument(**{k:v for k,v in original.items() if k!='id'}))
    import financial.tax_capture as repair
    real=repair.extract_tax_pdf;calls=[]
    def different(path):
        value=real(path);calls.append(path)
        if len(calls)>1:value['operation']='9999'
        return value
    repair.extract_tax_pdf=different
    try:
        with pytest.raises(ValueError,match='acuses vinculados'):reconcile_tax_capture(store,doc,'Revisado')
    finally:repair.extract_tax_pdf=real
