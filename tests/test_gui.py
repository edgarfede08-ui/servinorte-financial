import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
from decimal import Decimal as D
import pytest
from PySide6.QtWidgets import QApplication, QTableWidget, QCheckBox
from financial.ui import MainWindow, QuoteDialog, FormDialog, table, fill, selected, STYLE
from financial.models import Quote, Order, Invoice, Payment
from financial.cfdi import parse_cfdi
from financial.fiscal import monthly

def test_all_views_render_and_calculate(app,store,quote):
    window=MainWindow(store,Path(__file__).resolve().parents[1]);window.show();app.processEvents()
    assert window.stack.count()==12
    for index in range(window.stack.count()):
        window.nav.setCurrentRow(index);app.processEvents()
        assert not window.grab().isNull()
    window.diagnose();assert window.diagnostics.rowCount()>=2
    window.close()

def test_form_validation_preserves_dialog(app):
    def check(data):
        if not data['name']:raise ValueError('Nombre requerido')
    d=FormDialog(None,'Test',[('name','Nombre','text','')],validator=check)
    d.save();assert d.error.text()=='Nombre requerido' and d.result()==0
    d.widgets['name'].setText('Cliente');d.save();assert d.result()==1

def test_quote_rows_preserve_order_when_editing(app,store,client):
    d=QuoteDialog(None,store)
    d.items=[dict(name='Zeta',quantity='1',price='200',vat_rate='.16'),dict(name='Alfa',quantity='1',price='300',vat_rate='.16')]
    d.refresh_items()
    assert d.rows.item(0,0).text()=='Zeta' and not d.rows.isSortingEnabled()
    d.rows.selectRow(0);d.remove_item()
    assert len(d.items)==1 and d.items[0]['name']=='Alfa'

def test_quote_dialog_saves_immutable_revision(app,store,client,quote):
    previous=store.get(Quote,quote);d=QuoteDialog(None,store,previous)
    assert d.client.isEnabled()
    d.date.setText('2026-10-01');d.valid.setText('2026-12-31');d.items[0]['price']='700';d.save()
    assert d.created_id
    revision=store.get(Quote,d.created_id)
    assert revision['accepted']
    assert store.get(Quote,quote)['items']==previous['items']
    assert store.get(Order,revision['order_id'])['total']==revision['total']
    store.accept_quote(revision['id'])
    assert store.get(Order,revision['order_id'])['total']==revision['total']
    assert not store.get(Quote,quote)['accepted']

def test_table_selection_survives_sort(app):
    t=table(['ID','Nombre']);fill(t,[dict(id=1,name='Zeta'),dict(id=2,name='Alfa')],['id','name'])
    t.sortItems(1);t.selectRow(0)
    assert selected(t)['id']==2

def test_link_existing_abono_to_cfdi(store,quote,xml_factory):
    o=store.get(Quote,quote)['order_id'];p=store.add_payment(dict(order_id=o,date='2026-09-15',amount='573.75'))
    i,_=store.import_xml(xml_factory(),o);store.link_payment(p,i)
    assert len(store.all(Payment))==1 and store.get(Payment,p)['invoice_id']==i
    assert monthly(store,'2026-09')['totals']['income']==D('500')

def test_quote_total_restored_after_invoice_exclusion(store,quote,xml_factory):
    q=store.get(Quote,quote);o=q['order_id'];i,_=store.import_xml(xml_factory(subtotal='2000',vat='320',isr='25',total='2295'),o)
    assert store.get(Order,o)['total']==D('2295')
    store.invoice_flags(i,False,False,'Sustitución administrativa')
    assert store.get(Order,o)['total']==q['total']

def test_real_user_cfdi_samples_read_only(store):
    folder=Path('/home/usuario/Descargas/facturas-demo')
    if not folder.exists():pytest.skip('Muestras locales no disponibles')
    paths=list(folder.glob('*.xml'));assert len(paths)>=4
    for path in paths:
        parsed=parse_cfdi(path);i,new=store.import_xml(path)
        assert new and parsed['issuer_rfc']=='XAXX010101000'
        assert store.get(Invoice,i)['total']==D(parsed['total'])
    assert monthly(store,'2026-09')['totals']['income']==0
