from pathlib import Path
from decimal import Decimal as D
import csv
import zipfile
import sqlite3
import pytest
from sqlalchemy import select
from financial.validation import quote_totals, rfc, day, number, money, STATES
from financial.models import Quote, Order, Invoice, Payment, Client, Expense
from financial.cfdi import parse_cfdi
from financial.fiscal import monthly, rate_for
from financial.legacy import import_tracking
from financial.pdf import quote_pdf

@pytest.mark.parametrize('bad',['NaN','Infinity','-1','1,000','texto'])
def test_invalid_numbers(bad):
    with pytest.raises(ValueError):number(bad)

def test_rounding_and_discount():
    t=quote_totals([dict(name='A',quantity=3,price='19.995',discount_pct='10',vat_rate='.16')],'.0125')
    assert t['subtotal']==D('53.99') and t['vat']==D('8.64') and t['withheld_isr']==D('.67')
    assert t['total']==D('61.96')

@pytest.mark.parametrize('base,rate',[('25000','.01'),('25000.01','.011'),('50000','.011'),('50000.01','.015'),('83333.33','.015'),('83333.34','.02'),('208333.33','.02'),('208333.34','.025')])
def test_resico_brackets(store,base,rate):
    assert rate_for(D(base),store.settings('tax'))==D(rate)

def test_dates_and_rfc():
    assert rfc(' xaxx010101000 ')=='XAXX010101000'
    with pytest.raises(ValueError):day('2026-02-30')
    with pytest.raises(ValueError):rfc('ABC')

def test_quote_revisions_keep_snapshot(store,client,quote):
    old=store.get(Quote,quote)
    c=store.get(Client,client);c.pop('id');c['name']='NUEVO NOMBRE';store.save_client(c,client)
    revised=store.create_quote(client,old['items'],dict(date='2026-10-01',valid_until='2026-12-31',isr_rate='.0125'),parent_id=quote)
    assert store.get(Quote,quote)['client_snapshot']['name']=='CLIENTE DEMOSTRACIÓN'
    assert store.get(Quote,revised)['parent_id']==quote
    assert store.get(Quote,revised)['order_id']==old['order_id']
    assert store.get(Quote,revised)['folio']!=old['folio']

def test_client_duplicate_rfc(store,client):
    c=store.get(Client,client);c.pop('id')
    with pytest.raises(ValueError,match='ya existe'):store.save_client(c)

def test_quote_grouping(store,client,quote):
    old=store.get(Quote,quote)
    second=store.create_quote(client,old['items'],dict(date='2026-09-01',valid_until='2026-12-31'))
    q2=store.get(Quote,second);store.link_quote(second,old['order_id'])
    assert store.get(Quote,second)['order_id']==old['order_id']
    assert store.get(Order,q2['order_id'])['state'].startswith('D.')

def test_xml_tax_reading(xml_factory):
    data=parse_cfdi(xml_factory())
    assert data['vat']=='160.00' and data['withheld_isr']=='12.50' and data['total']=='1147.50'

def test_cfdi33(xml_factory):
    assert parse_cfdi(xml_factory(version='3.3'))['data']['version']=='3.3'

def test_xml_entity_attack(tmp_path):
    p=tmp_path/'bad.xml';p.write_text('<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><foo>&xxe;</foo>')
    with pytest.raises(Exception):parse_cfdi(p)

def test_inconsistent_xml(xml_factory):
    with pytest.raises(ValueError,match='inconsistente'):parse_cfdi(xml_factory(total='9999'))

def test_import_duplicate_preserves_single_cfdi(store,xml_factory):
    p=xml_factory();i,new=store.import_xml(p);second,new2=store.import_xml(p)
    assert new and not new2 and i==second and len(store.all(Invoice))==1

def test_wrong_rfc_rejected(store,xml_factory):
    issuer=store.settings('issuer');issuer['rfc']='AAAA000101AAA';store.set_issuer(issuer)
    with pytest.raises(ValueError,match='RFC'):store.import_xml(xml_factory())

def test_cfdi_link_and_paid_state(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];i,_=store.import_xml(xml_factory(),order)
    assert store.get(Order,order)['total']==D('1147.50')
    with pytest.raises(ValueError,match='saldo'):store.update_order(order,{'state':STATES[5]})
    store.add_payment(dict(invoice_id=i,date='2026-09-15',amount='1147.50'))
    store.update_order(order,{'state':STATES[5]})
    assert store.orders()[0]['balance']==0
    with pytest.raises(ValueError,match='excede'):store.add_payment(dict(invoice_id=i,date='2026-09-15',amount='1'))

def test_order_po_requirements(store,quote):
    order=store.get(Quote,quote)['order_id']
    with pytest.raises(ValueError,match='código'):store.update_order(order,{'state':STATES[2]})
    with pytest.raises(ValueError,match='pendiente'):store.update_order(order,{'state':'C. Pendiente','pending':''})
    store.update_order(order,{'state':STATES[2],'document_code':'OC-TEST'})
    assert store.history(order)[-1]['action']==STATES[2]

def test_unpaid_pue_does_not_count(store,xml_factory):
    store.import_xml(xml_factory(method='PUE'))
    assert monthly(store,'2026-09')['totals']['income']==0

def test_partial_payments_cash_month(store,xml_factory):
    i,_=store.import_xml(xml_factory())
    store.add_payment(dict(invoice_id=i,date='2026-09-15',amount='573.75'))
    store.add_payment(dict(invoice_id=i,date='2026-10-01',amount='573.75'))
    a=monthly(store,'2026-09')['totals'];b=monthly(store,'2026-10')['totals']
    assert a['income']==D('500') and b['income']==D('500')
    assert a['vat']==D('80') and a['withheld_isr']==D('6.25')
    assert a['isr_gross']==D('5') and a['isr_due']==0 and a['isr_retention_excess']==D('1.25')

def test_creditable_received_invoice(store,xml_factory):
    i,_=store.import_xml(xml_factory(direction='Recibida',isr='0',total='1160'))
    store.add_payment(dict(invoice_id=i,date='2026-09-15',amount='1160'))
    assert monthly(store,'2026-09')['totals']['credit_vat']==0
    store.invoice_flags(i,True,True,'Uso exclusivo del negocio revisado')
    assert monthly(store,'2026-09')['totals']['credit_vat']==D('160')
    assert monthly(store,'2026-09')['totals']['income']==0

def test_manual_order_payment_excluded_from_fiscal(store,quote):
    order=store.get(Quote,quote)['order_id']
    store.add_payment(dict(order_id=order,date='2026-09-15',amount='500'))
    assert store.orders()[0]['received']==500
    report=monthly(store,'2026-09');assert report['totals']['income']==0
    assert any('sin CFDI' in w for w in report['warnings'])

def test_void_payment_keeps_history(store,xml_factory):
    i,_=store.import_xml(xml_factory());p=store.add_payment(dict(invoice_id=i,date='2026-09-15',amount='100'))
    store.void_payment(p,'Captura duplicada')
    assert monthly(store,'2026-09')['totals']['income']==0
    assert not store.get(Payment,p)['active']

def test_rep_reuses_manual_and_is_idempotent(store,xml_factory):
    i,_=store.import_xml(xml_factory());inv=store.get(Invoice,i)
    manual=store.add_payment(dict(invoice_id=i,date='2026-09-15',amount='1147.50'))
    rep_path=xml_factory(kind='P',total='0',subtotal='0',vat='0',isr='0',currency='XXX',docs=[dict(uuid=inv['uuid'],amount='1147.50',vat='160',isr='12.50')])
    rep,_=store.import_xml(rep_path)
    assert store.apply_rep(rep)==1 and store.apply_rep(rep)==0
    assert len(store.all(Payment))==1
    assert store.get(Payment,manual)['complement_id']==rep
    assert monthly(store,'2026-09')['totals']['vat']==D('160')

def test_rep_before_invoice_atomic(store,xml_factory):
    import uuid
    rep,_=store.import_xml(xml_factory(kind='P',total='0',subtotal='0',vat='0',isr='0',currency='XXX',docs=[dict(uuid=str(uuid.uuid4()),amount='1147.50')]))
    with pytest.raises(ValueError,match='primero'):store.apply_rep(rep)
    assert not store.all(Payment)

def test_rep_overpayment_no_duplicate(store,xml_factory):
    i,_=store.import_xml(xml_factory());inv=store.get(Invoice,i)
    store.add_payment(dict(invoice_id=i,date='2026-09-14',amount='1147.50'))
    rep,_=store.import_xml(xml_factory(kind='P',total='0',subtotal='0',vat='0',isr='0',currency='XXX',docs=[dict(uuid=inv['uuid'],amount='1147.50')]))
    with pytest.raises(ValueError,match='duplicaría'):store.apply_rep(rep)
    assert len(store.all(Payment))==1

def test_rep_partial_actual_tax(store,xml_factory):
    i,_=store.import_xml(xml_factory());inv=store.get(Invoice,i)
    rep,_=store.import_xml(xml_factory(kind='P',total='0',subtotal='0',vat='0',isr='0',currency='XXX',docs=[dict(uuid=inv['uuid'],amount='573.75',before='1147.50',after='573.75',vat='80.01',isr='6.25',base='500')]))
    store.apply_rep(rep)
    assert monthly(store,'2026-09')['totals']['vat']==D('80.01')

def test_forecast_remaining_not_double_counted(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];i,_=store.import_xml(xml_factory(),order)
    store.update_order(order,{'due_date':'2026-10-20'})
    store.add_payment(dict(invoice_id=i,date='2026-09-15',amount='573.75'))
    report=monthly(store,'2026-10')['totals']
    assert report['projected_income']==500 and report['forecast_income']==500

def test_search_client_phone_rfc_folio_date(store,quote):
    for query in ['8441234567','DEM010101AA1','DEMOSTRACION','C-2026-00001','2026-09-01']:
        assert store.orders(query)

def test_diagnostic_hash_detects_change(store,xml_factory):
    i,_=store.import_xml(xml_factory());inv=store.get(Invoice,i)
    path=store.attachments/inv['attachment'];path.write_text('alterado')
    assert any(x[0]=='ERROR' and 'alterado' in x[2] for x in store.diagnostics())

def test_backup_sql_and_attachments(store,xml_factory,tmp_path):
    store.import_xml(xml_factory());target=store.backup(tmp_path/'backup.zip')
    with zipfile.ZipFile(target) as z:
        assert 'data/financial.sqlite3' in z.namelist()
        assert any('attachments/' in n for n in z.namelist())
        z.extract('data/financial.sqlite3',tmp_path/'restore')
    with sqlite3.connect(tmp_path/'restore/data/financial.sqlite3') as db:
        assert db.execute('select count(*) from invoices').fetchone()[0]==1
        assert db.execute('pragma integrity_check').fetchone()[0]=='ok'

def test_legacy_idempotence_no_fake_xml(store,tmp_path):
    p=tmp_path/'legacy.csv';p.write_text('requisition,client,concept,total,received\nREQ-1,Empresa,Test,100,50\n')
    assert import_tracking(store,p)==1 and import_tracking(store,p)==0
    assert store.orders()[0]['received']==50 and not store.all(Invoice)
    assert monthly(store,'2026-09')['totals']['income']==0

def test_legacy_rollback(store,tmp_path):
    p=tmp_path/'legacy.csv';p.write_text('requisition,client,concept,total,received\nREQ-1,Empresa,Test,100,0\nREQ-2,Empresa,Test,100,150\n')
    with pytest.raises(ValueError):import_tracking(store,p)
    assert not store.all(Order) and not store.all(Client)

def test_pdf_multipage(store,quote,tmp_path):
    from pypdf import PdfReader
    q=store.get(Quote,quote);q['items']*=40
    target=quote_pdf(q,tmp_path/'test.pdf',Path(__file__).resolve().parents[1]/'assets')
    pdf=PdfReader(target);text=''.join(p.extract_text() for p in pdf.pages)
    assert len(pdf.pages)>1 and q['folio'] in text and 'XAXX010101000' in text
    assert 'IVA trasladado' in text and 'Documento administrativo' in text
