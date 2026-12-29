from pathlib import Path
from decimal import Decimal as D
import shutil
import pytest
from sqlalchemy import select
from financial.validation import day,display_date,display_dates_text,period,quote_totals
from financial.models import Quote,Order,Supplier,Expense,ExpenseAttachment,Invoice,Event
from financial.service import Store
from financial.ui import FormDialog,QuoteDialog,ExpenseDialog,MainWindow,client_fields,table,fill,selected,SearchCombo
from financial.timeline import TimelineView
from financial.catalogs import USES,REGIMES,EXPENSE_CATEGORIES

@pytest.mark.parametrize('entry,canonical',[('13-10-2026','2026-10-13'),('29-02-2024','2024-02-29'),('2026-01-02','2026-01-02')])
def test_dates_compatible(entry,canonical):assert day(entry)==canonical

def test_dates_render_and_period():
 assert display_date('2026-10-13T15:32:00-06:00')=='13-10-2026 15:32:00-06:00'
 assert display_dates_text('Generada 2026-10-13')=='Generada 13-10-2026'
 assert period('21-09-2026')=='2026-09'
 with pytest.raises(ValueError):day('31-02-2026')

def test_service_retention_only_marked_items():
 items=[dict(name='Instalación',quantity='1',price='1000',vat_rate='.16',vat_retention_service=True),
        dict(name='Equipo',quantity='1',price='2000',vat_rate='.16',vat_retention_service=False)]
 t=quote_totals(items,'.0125','0',True)
 assert t['subtotal']==3000 and t['vat']==480 and t['withheld_isr']==D('37.50')
 assert t['withheld_vat']==D('106.67') and t['total']==D('3335.83')
 with pytest.raises(ValueError):quote_totals(items,'.0125','.106666',True)
 assert quote_totals(items,0,0,False)['withheld_vat']==0

def test_service_quote_snapshot(store,client):
 q=store.create_quote(client,[dict(name='Instalación',quantity=1,price=1000,vat_rate='.16',vat_retention_service=True)],
    dict(date='13-10-2026',valid_until='13-11-2026',isr_rate='.0125',service_retention=True))
 value=store.get(Quote,q)
 assert value['date']=='2026-10-13' and value['withheld_vat']==D('106.67') and value['total']==D('1040.83')

def supplier(store,rfc='DEM010101AA1'):
 return store.save_supplier(dict(name='Proveedor de prueba',rfc=rfc,phone='8441234567',email='proveedor@example.com',address='Saltillo',notes='',active=True))

def expense(**extra):
 return dict(date='15-09-2026',kind='Gasto',category='Adquisición de mercancía',concept='Compra de agujas',amount='1160',**extra)

def test_supplier_and_expense_documents_atomic(store,xml_factory,tmp_path):
 sid=supplier(store);xml=xml_factory(direction='Recibida',isr='0',total='1160')
 pdf=tmp_path/'factura.pdf';pdf.write_bytes(b'%PDF-1.4\nDemostracion')
 e=store.save_expense(expense(supplier_id=sid),documents=[xml,pdf])
 assert store.get(Expense,e)['supplier']=='Proveedor de prueba'
 assert store.get(Expense,e)['invoice_id']
 assert len(store.all(ExpenseAttachment))==2
 store.save_expense(expense(supplier_id=sid,invoice_id=store.get(Expense,e)['invoice_id']),e,documents=[xml,pdf])
 assert len(store.all(ExpenseAttachment))==2

def test_bad_expense_xml_does_not_commit(store,xml_factory):
 sid=supplier(store,'AAA010101AAA');xml=xml_factory(direction='Recibida',isr='0',total='1160')
 with pytest.raises(ValueError,match='proveedor'):store.save_expense(expense(supplier_id=sid),documents=[xml])
 assert not store.all(Expense) and not store.all(Invoice) and not store.all(ExpenseAttachment)

def test_expense_rejects_issued_xml(store,xml_factory):
 with pytest.raises(ValueError,match='recibido'):store.save_expense(expense(),documents=[xml_factory()])
 assert not store.all(Invoice)

def test_account_statement_no_duplicate_supplier_payment(store,quote,xml_factory):
 order=store.get(Quote,quote)['order_id'];i,_=store.import_xml(xml_factory(),order)
 store.add_payment(dict(invoice_id=i,date='15-09-2026',amount='1147.50'))
 purchase,_=store.import_xml(xml_factory(direction='Recibida',isr='0',total='1160'))
 store.add_payment(dict(invoice_id=purchase,date='15-09-2026',amount='1160'))
 store.save_expense(expense(invoice_id=purchase))
 result=store.account_statement('13-09-2026')
 assert result['income']==D('1147.50') and result['outflow']==1160 and len(result['rows'])==2
 assert result['balance']==D('-12.50')

def test_pdf_only_expense_diagnostic(store,tmp_path):
 path=tmp_path/'factura.pdf';path.write_bytes(b'%PDF-1.4\n')
 store.save_expense(expense(),documents=[path])
 assert any('sin XML fiscal' in x[2] for x in store.diagnostics())

def test_diagnostic_oc_and_quotes(store,quote):
 order=store.get(Quote,quote)['order_id']
 findings=store.diagnostics()
 assert any(x[1]=='Cotizaciones generadas' and x[2]=='1' for x in findings)
 assert any('sin CFDI/XML' in x[2] for x in findings)
 store.update_order(order,dict(state='D. Cotización cancelada'))
 assert any(x[1]=='Cotizaciones canceladas' and x[2]=='1' for x in store.diagnostics())

def test_no_internal_code_in_public_records(store,quote):
 assert 'internal_code' not in store.get(Order,store.get(Quote,quote)['order_id'])
 assert 'internal_code' not in store.orders()[0]

def test_date_fields_and_cfdi_dropdowns(app,store,client):
 d=FormDialog(None,'Cliente',client_fields(store.get(__import__('financial.models',fromlist=['Client']).Client,client)))
 assert isinstance(d.widgets['regime'],SearchCombo) and '601 - ' in d.widgets['regime'].currentText()
 assert 'G03 - Gastos en general'==d.widgets['use_cfdi'].currentText()
 assert d.widgets['use_cfdi'].findData('CP01')>=0
 f=FormDialog(None,'Fecha',[('date','Fecha','date','2026-10-13')]);assert f.widgets['date'].text()=='13-10-2026'
 d.widgets['regime'].setEditText('Sin selección válida')
 with pytest.raises(ValueError):d.values()

def test_quote_search_and_service_controls(app,store,client):
 store.save_product(dict(sku='SER-1',name='Instalación eléctrica',description='Equipo de costura',category='Servicios',unit='Servicio',sat_code='',sat_unit='E48',price='1000',cost='0',vat_rate='.16',vat_retention_service=True,active=True))
 d=QuoteDialog(None,store);assert d.date.text().count('-')==2 and d.date.text().endswith('2026')
 d.client_search.setText('8441234567');assert d.client.count()==1
 d.product_search.setText('costura');assert d.products.count()==1
 d.items=[dict(name='Instalación',quantity=1,price=1000,vat_rate='.16',vat_retention_service=True)]
 d.refresh_items();assert '106.67' in d.total.text() and d.service_retention.isChecked()
 d.product_search.setText('no existe');assert d.products.count()==0

def test_expense_dialog_categories_supplier_and_mode(app,store):
 supplier(store)
 d=ExpenseDialog(None,store,{},[('Sin operación',None)])
 category=d.widgets['category'];assert [category.itemData(i) for i in range(category.count())]==EXPENSE_CATEGORIES
 assert not d.files_area.isEnabled()
 d.widgets['invoice_mode'].setCurrentIndex(1);assert d.files_area.isEnabled()
 assert d.widgets['supplier_id'].count()==2

def test_statement_colors_and_dates(app,store,quote):
 order=store.get(Quote,quote)['order_id'];store.add_payment(dict(order_id=order,date='15-09-2026',amount='500'))
 store.save_expense(expense())
 w=MainWindow(store,Path(__file__).resolve().parents[1]);w.month.setText('13-09-2026');w.calculate()
 assert w.statement.rowCount()==2
 for row in range(w.statement.rowCount()):
  kind=w.statement.item(row,1).text();assert w.statement.item(row,0).text()=='15-09-2026'
  assert w.statement.item(row,2).foreground().color().name()==('#1456bd' if kind=='Ingreso' else '#c33434')
 w.close()

def test_timeline_branches_and_events(app,store,quote,client):
 original=store.get(Quote,quote)
 revision=store.create_quote(client,original['items'],dict(date='02-10-2026',valid_until='30-12-2026'),quote)
 graph=store.order_graph(original['order_id']);view=TimelineView(graph)
 assert 'quote:'+str(quote) in view.nodes and 'quote:'+str(revision) in view.nodes
 assert len(view.nodes)==len(graph['quotes'])+len(graph['events'])
 assert '01-09-2026' in view.nodes['quote:'+str(quote)].toolTip()

def test_date_sort_uses_canonical_date(app):
 t=table(['Fecha']);fill(t,[dict(date='2026-01-31'),dict(date='2026-02-01')],['date'])
 t.sortItems(0);t.selectRow(0);assert selected(t)['date']=='2026-01-31'

def test_upgrade_preserves_legacy_expenses(tmp_path):
 import sqlite3
 folder=tmp_path/'legacy';first=Store(folder)
 eid=first.save_expense(expense(supplier='Proveedor anterior'))
 first.engine.dispose()
 with sqlite3.connect(folder/'financial.sqlite3') as db:
  # Reproduce la tabla original sin FK de proveedor.
  db.execute('CREATE TABLE expenses_old (id INTEGER PRIMARY KEY, order_id INTEGER, invoice_id INTEGER, date VARCHAR(10) NOT NULL, kind VARCHAR(30) NOT NULL, category VARCHAR(100) NOT NULL, concept TEXT NOT NULL, supplier VARCHAR(250) NOT NULL, amount NUMERIC(18,2) NOT NULL, notes TEXT NOT NULL, active BOOLEAN NOT NULL)')
  columns='id,order_id,invoice_id,date,kind,category,concept,supplier,amount,notes,active'
  db.execute(f'INSERT INTO expenses_old SELECT {columns} FROM expenses')
  db.execute('DROP TABLE expenses')
  db.execute('ALTER TABLE expenses_old RENAME TO expenses')
  db.execute('ALTER TABLE products DROP COLUMN vat_retention_service')
 updated=Store(folder)
 assert updated.get(Expense,eid)['supplier']=='Proveedor anterior'
 assert updated.get(Expense,eid)['supplier_id']
 assert len(updated.all(Supplier))==1
 updated.engine.dispose()
 again=Store(folder);assert len(again.all(Supplier))==1;again.engine.dispose()

def test_pdf_visible_dates(store,quote,tmp_path):
 from pypdf import PdfReader
 from financial.pdf import quote_pdf
 q=store.get(Quote,quote);pdf=quote_pdf(q,tmp_path/'dates.pdf',Path(__file__).resolve().parents[1]/'assets')
 text=''.join(p.extract_text() for p in PdfReader(pdf).pages)
 assert '01-09-2026' in text and '31-12-2026' in text and '2026-09-01' not in text

def test_register_catalog_product_inside_quote(app,store,client,monkeypatch):
 from financial.models import Product
 dialog=QuoteDialog(None,store)
 calls=[]
 def complete(form):
  if 'sat_unit' in form.widgets:
   form.widgets['sku'].setText('NUEVO-1');form.widgets['name'].setText('Instalación de equipo')
   form.widgets['price'].setText('1000');form.widgets['vat_retention_service'].setChecked(True)
  form.save();calls.append(form.windowTitle());return form.result()
 monkeypatch.setattr(FormDialog,'exec',complete)
 dialog.new_catalog_product()
 assert len(calls)==2 and len(store.all(Product))==1
 assert len(dialog.items)==1 and dialog.items[0]['product_id']==store.all(Product)[0]['id']
 assert dialog.items[0]['vat_retention_service']

def test_register_supplier_inside_expense(app,store,monkeypatch):
 dialog=ExpenseDialog(None,store,{},[('Sin operación',None)])
 def complete(form):
  form.widgets['name'].setText('Proveedor nuevo');form.widgets['phone'].setText('8449990000')
  form.save();return form.result()
 monkeypatch.setattr(FormDialog,'exec',complete)
 dialog.new_supplier()
 assert len(store.all(Supplier))==1
 assert dialog.widgets['supplier_id'].currentData()==store.all(Supplier)[0]['id']
