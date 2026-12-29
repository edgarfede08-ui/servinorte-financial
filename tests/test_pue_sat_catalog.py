from decimal import Decimal as D
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import pytest
from financial.models import Quote,Order,Invoice,Payment,AdministrativeReceipt,Product,SatCodeHistory
from financial.validation import STATES,quote_totals
from financial.catalogs import sat_reference,normalize_sat_fields,UNITS
from financial.fiscal import monthly
from financial.ui import FormDialog,product_fields,EditableHistoryCombo,QuoteDialog
from financial.order_workflow_ui import OrderWorkflowDialog
from financial.service import Store
from financial.library import inspect_files


def order_id(store,quote):return store.get(Quote,quote)['order_id']

def pue_values(store,inv,**values):
    return dict(confirmed=True,uuid=store.get(Invoice,inv)['uuid'],date='31-08-2026',bank='Efectivo',mark_paid=True,**values)


def product(**values):
    return dict(sku='SAT-DEMO',name='Refacción demo',unit='Pieza',sat_unit='H87',sat_code='23121612 - Agujas para máquina de coser',price='100',cost='50',vat_rate='.16',**values)


def test_pue_cash_paid_before_invoice_updates_balance_and_month_without_rep(store,quote,xml_factory):
    order=order_id(store,quote);inv,_=store.import_xml(xml_factory(method='PUE'),order)
    store.save_order_workflow(order,{},pue_confirmation=pue_values(store,inv))
    p=store.all(Payment)[0]
    assert p['date']=='2026-08-31' and p['amount']==D('1147.50') and p['bank']=='Efectivo' and p['source']=='Manual PUE'
    assert not p['rep_key'] and not p['complement_id'] and not store.all(AdministrativeReceipt)
    assert store.get(Order,order)['state']==STATES[5] and store.orders()[0]['balance']==0
    assert monthly(store,'2026-08')['totals']['income']==1000 and monthly(store,'2026-09')['totals']['income']==0
    assert len(store.account_statement('2026-08')['rows'])==1
    store.save_order_workflow(order,{},pue_confirmation=pue_values(store,inv))
    assert len(store.all(Payment))==1


def test_pue_manual_confirmation_required_and_ppd_cannot_use_shortcut(store,quote,xml_factory):
    order=order_id(store,quote);inv,_=store.import_xml(xml_factory(method='PUE'),order)
    data=pue_values(store,inv);data['confirmed']=False
    with pytest.raises(ValueError,match='confirmación'):store.confirm_pue_paid(order,data)
    other,_=store.import_xml(xml_factory(),order)
    with pytest.raises(ValueError,match='PUE'):store.confirm_pue_paid(order,pue_values(store,other))
    assert not store.all(Payment)


def test_pue_reuses_order_cash_preserves_bank_and_date(store,quote,xml_factory):
    order=order_id(store,quote);payment=store.add_payment(dict(order_id=order,date='31-08-2026',amount='1147.50',bank='Caja',movement='EF-1'))
    inv,_=store.import_xml(xml_factory(method='PUE'),order)
    store.save_order_workflow(order,{},pue_confirmation=pue_values(store,inv,payment_id=payment))
    p=store.get(Payment,payment)
    assert p['invoice_id']==inv and p['bank']=='Caja' and p['movement']=='EF-1' and len(store.all(Payment))==1


def test_pue_blocks_duplicate_unallocated_cash_and_future_payment(store,quote,xml_factory):
    order=order_id(store,quote);inv,_=store.import_xml(xml_factory(method='PUE'),order)
    data=pue_values(store,inv);data['date']='01-01-2099'
    with pytest.raises(ValueError,match='futura'):store.save_order_workflow(order,{},pue_confirmation=data)
    store.add_payment(dict(order_id=order,date='31-08-2026',amount='1147.50'))
    with pytest.raises(ValueError,match='abonos sin factura'):store.save_order_workflow(order,{},pue_confirmation=pue_values(store,inv))
    assert len(store.all(Payment))==1 and store.get(Order,order)['state']==STATES[0]


def test_pue_import_and_cash_rollback_when_state_validation_fails(store,quote,xml_factory):
    order=order_id(store,quote);file=xml_factory(method='PUE');bundle=inspect_files([file])['groups'][0]
    data=dict(confirmed=True,uuid=bundle['uuid'],date='31-08-2026',bank='Efectivo',mark_paid=False)
    with pytest.raises(ValueError,match='orden de compra'):
        store.save_order_workflow(order,dict(state=STATES[2],requires_po=True),bundles=[bundle],pue_confirmation=data)
    assert not store.all(Invoice) and not store.all(Payment)
    store.save_order_workflow(order,{},bundles=[bundle],pue_confirmation={**data,'mark_paid':True})
    assert store.get(Order,order)['state']==STATES[5]


def test_pue_completes_only_remaining_balance_and_keeps_other_invoice_due(store,quote,xml_factory):
    order=order_id(store,quote);a,_=store.import_xml(xml_factory(method='PUE'),order);b,_=store.import_xml(xml_factory(),order)
    store.add_payment(dict(invoice_id=a,date='30-08-2026',amount='500'))
    store.save_order_workflow(order,{},pue_confirmation=pue_values(store,a))
    assert sum(p['amount'] for p in store.all(Payment) if p['invoice_id']==a)==D('1147.50')
    assert store.get(Order,order)['state']==STATES[0] and store.orders()[0]['balance']==D('1147.50')
    assert not any(p['invoice_id']==b for p in store.all(Payment))


def test_pue_two_confirmations_do_not_duplicate_money(store,quote,xml_factory):
    order=order_id(store,quote);inv,_=store.import_xml(xml_factory(method='PUE'),order);values=pue_values(store,inv)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:store.confirm_pue_paid(order,values),range(2)))
    assert sum(r is not None for r in results)==1 and len(store.all(Payment))==1


@pytest.mark.parametrize('raw,expected',[
 ('23121612 - Agujas',('23121612','Agujas')),('72153609 – Instalación - equipo',('72153609','Instalación - equipo')),
 ('81101605 — Servicios',('81101605','Servicios')),('01010101',('01010101','')),('',('',''))])
def test_sat_reference_preserves_code_and_description(raw,expected):assert sat_reference(raw)==expected


@pytest.mark.parametrize('raw',['1234567 - Corta','123456789 - Larga','ABCDEFGH - Letras','23121612 sin guion'])
def test_sat_reference_rejects_bad_product_code(raw):
    with pytest.raises(ValueError,match='8 dígitos'):sat_reference(raw)


def test_sat_history_persists_old_codes_after_product_changes(store):
    ident=store.save_product(product());p=store.get(Product,ident)
    assert p['sat_code']=='23121612' and p['sat_description']=='Agujas para máquina de coser'
    store.save_product({**p,'sat_code':'15121520 - Lubricantes de propósito general','sat_description':''},ident)
    entries=dict(store.sat_code_options())
    assert any(v.startswith('23121612 - Agujas') for v in entries) and any(v.startswith('15121520 - Lubricantes') for v in entries)
    assert len(store.all(SatCodeHistory))==2
    store.save_product({**store.get(Product,ident),'sat_code':'15121520'},ident)
    assert len(store.all(SatCodeHistory))==2


def test_legacy_catalog_history_is_available_without_rewriting_products(store):
    ident=store.save_product(product())
    with store.engine.begin() as conn:
        conn.exec_driver_sql('UPDATE products SET sat_code=?,sat_description=?,sat_unit=? WHERE id=?',('72153609 – Servicios de instalación','', 'E48 - Unidad de Servicio',ident))
    before=store.get(Product,ident)
    assert any(text.startswith('72153609 - Servicios de instalación') for text,_ in store.sat_code_options())
    assert store.get(Product,ident)==before


@pytest.mark.parametrize('code,name',[('E48','Unidad de servicio'),('C62','Uno'),('XPK','Paquete'),('A76','Galón'),('KGM','Kilogramo')])
def test_common_units_normalize_to_key(code,name):
    result=normalize_sat_fields(dict(sat_unit=code+' - '+name,unit=name))
    assert result['sat_unit']==code and result['unit']==name


def test_known_units_reject_mismatches_without_rewriting_catalog(store):
    with pytest.raises(ValueError,match='E48'):store.save_product({**product(),'unit':'Unidad de servicio','sat_unit':'H48 - Unidad de servicio'})
    with pytest.raises(ValueError,match='KGM'):store.save_product({**product(),'unit':'Kilogramo'})
    assert not store.all(Product) and not store.all(SatCodeHistory)


def test_quote_sat_codes_join_history_only_when_saved(store,client):
    item=dict(name='Servicio nuevo',unit='Unidad de servicio',sat_unit='E48 - Unidad de servicio',sat_code='81101605 - Servicios Electromecánicos',quantity='1',price='1000',vat_rate='.16')
    totals=quote_totals([item]);assert totals['items'][0]['sat_code']=='81101605' and not store.all(SatCodeHistory)
    q=store.create_quote(client,[item],dict(date='2026-09-01',valid_until='2026-12-31'))
    assert store.get(Quote,q)['items'][0]['sat_description']=='Servicios Electromecánicos'
    assert any(x.startswith('81101605 - Servicios') for x,_ in store.sat_code_options())


def test_migration_adds_description_and_history_without_altering_old_fields(store):
    ident=store.save_product(product());before=store.get(Product,ident);folder=store.directory;store.engine.dispose()
    with sqlite3.connect(folder/'financial.sqlite3') as db:
        db.execute('DROP TABLE sat_code_history');db.execute('ALTER TABLE products DROP COLUMN sat_description')
    reopened=Store(folder)
    try:
        after=reopened.get(Product,ident)
        assert after['sat_description']=='' and all(after[k]==v for k,v in before.items() if k!='sat_description')
        assert not reopened.all(SatCodeHistory)
    finally:reopened.engine.dispose()


def test_product_form_accepts_new_sat_entry_and_unit_selection(app,store):
    d=FormDialog(None,'Producto',product_fields(store=store),validator=store.save_product)
    assert isinstance(d.widgets['sat_code'],EditableHistoryCombo)
    d.widgets['sku'].setText('NUEVO');d.widgets['name'].setText('Servicio')
    d.widgets['sat_code'].setEditText('81101605 - Servicios Electromecánicos')
    units=d.widgets['sat_unit'];units.setCurrentIndex(units.findData('E48'));units.activated.emit(units.currentIndex())
    assert d.widgets['unit'].currentText()=='Unidad de servicio'
    d.save();assert d.result()==1 and store.all(Product)[0]['sat_code']=='81101605'
    other=FormDialog(None,'Otro',product_fields(store=store));combo=other.widgets['sat_code']
    assert any('81101605' in combo.itemText(i) for i in range(combo.count()))
    combo.setEditText('23121612 - Agujas nuevas');assert combo.currentData()=='23121612 - Agujas nuevas'
    other.reject();d.close()


def test_pue_checkbox_in_tracking_is_explicit_and_idempotent(app,store,quote,xml_factory):
    order=order_id(store,quote);inv,_=store.import_xml(xml_factory(method='PUE'),order)
    d=OrderWorkflowDialog(None,store,store.get(Order,order))
    assert d.tabs.currentIndex()==2 and not d.pue_confirm.isChecked() and not store.all(Payment)
    d.pue_confirm.setChecked(True);d.pue_date.setText('31-08-2026');d.save()
    assert d.result()==1 and store.get(Order,order)['state']==STATES[5] and len(store.all(Payment))==1
    again=OrderWorkflowDialog(None,store,store.get(Order,order));again.pue_confirm.setChecked(True);again.save()
    assert again.result()==1 and len(store.all(Payment))==1
    d.close();again.close()


def test_tracking_staged_pue_updates_payment_tab_before_save(app,store,quote,xml_factory):
    order=order_id(store,quote);d=OrderWorkflowDialog(None,store,store.get(Order,order))
    d.stage_files([xml_factory(method='PUE')]);assert d.pue_invoice.count()==1 and not store.all(Invoice)
    d.document_kind.setCurrentIndex(d.document_kind.findData('Factura'))
    d.pue_confirm.setChecked(True);d.pue_date.setText('31-08-2026');d.save()
    assert d.result()==1 and len(store.all(Payment))==1 and store.get(Order,order)['state']==STATES[5]
    d.close()
