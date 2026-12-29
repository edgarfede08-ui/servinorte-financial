from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from financial.models import Quote,Product
from financial.quote_history import quote_item_history,item_properties
from financial.quote_history_ui import ItemHistoryDialog
from financial.workbench import search_entries
from financial.ui import MainWindow,QuoteDialog

BASE=Path(__file__).resolve().parents[1]


def free_quote(store,client,price='100',parent=None):
    return store.create_quote(client,[dict(name='Instalación especial',sku='SERV-X',description='Instalación eléctrica de equipo de costura',quantity='2',price=price,vat_rate='.16',
        unit='Unidad de servicio',sat_unit='E48',sat_code='81101605 - Servicios electromecánicos',vat_retention_service=True)],
        dict(date='2026-10-01',valid_until='2026-12-31',currency='MXN',isr_rate='.0125'),parent)


def test_free_history_preserves_each_revision_and_never_registers_a_product(store,client):
    one=free_quote(store,client);two=free_quote(store,client,'250',one)
    rows=quote_item_history(store);assert len(rows)==2 and not store.all(Product)
    assert {r['price'] for r in rows}=={D('100'),D('250')}
    assert all(r['sat_code']=='81101605' and r['sat_description']=='Servicios electromecánicos' and r['sat_unit']=='E48' for r in rows)
    store.accept_quote(two);assert len(quote_item_history(store))==2 and not store.get(Quote,one)['accepted']
    original=deepcopy(store.get(Quote,one));rows[0]['item']['price']='999'
    assert store.get(Quote,one)==original


def test_history_searches_sat_unit_description_reference_dates_and_client(store,client):
    ident=free_quote(store,client)
    for query in ('81101605','E48','electromecánicos','SERV-X','01-10-2026','CLIENTE DEMOSTRACIÓN','instalacion electrica'):
        assert quote_item_history(store,query)[0]['quote_id']==ident
    assert not quote_item_history(store,'no-existe')


def test_catalog_link_controls_history_not_similarity_of_product_names(store,client):
    product=store.save_product(dict(name='Instalación especial',sku='SERV-X',price=100,cost=0,vat_rate='.16',unit='Unidad de servicio',sat_unit='E48',sat_code='81101605'))
    free=free_quote(store,client)
    linked=store.create_quote(client,[dict(product_id=product,name='Instalación especial',quantity=1,price=200,unit='Unidad de servicio',sat_unit='E48',sat_code='81101605')],dict(date='2026-10-02',valid_until='2026-12-31'))
    assert [r['quote_id'] for r in quote_item_history(store)]==[free]
    assert len(quote_item_history(store,unregistered_only=False))==2
    store.save_product({**store.get(Product,product),'price':800},product)
    assert quote_item_history(store,unregistered_only=False,quote_id=linked)[0]['price']==200


def test_legacy_missing_sat_fields_remain_unknown(store,quote):
    before=store.get(Quote,quote);row=quote_item_history(store)[0];properties=item_properties(row)
    assert 'Por confirmar' in properties and row['unit_label']=='Por confirmar'
    assert store.get(Quote,quote)==before


def test_history_reuse_keeps_properties_and_source_without_modifying_original(app,store,client):
    ident=free_quote(store,client);before=store.get(Quote,ident)
    dialog=ItemHistoryDialog(None,store,reuse=True);dialog.use_item()
    assert dialog.result_item['sat_code']=='81101605' and dialog.result_item['sat_description']=='Servicios electromecánicos' and dialog.result_item['sat_unit']=='E48'
    assert dialog.result_item['source_quote_folio']==before['folio']
    dialog.result_item['price']='300';assert store.get(Quote,ident)==before;dialog.close()


def test_quote_table_and_global_search_show_free_item_properties(app,store,client,monkeypatch):
    ident=free_quote(store,client);window=MainWindow(store,BASE)
    assert window.quote_items.rowCount()==1 and window.quote_items.item(0,1).text().startswith('81101605')
    assert 'E48' in window.quote_items.item(0,2).text()
    found=next(e for e in search_entries(store,'81101605') if e['kind']=='Partida sin catálogo')
    seen=[];monkeypatch.setattr(window,'item_history',lambda **kw:seen.append(kw));window.open_search_result(found)
    assert seen==[dict(selected_id=f'{ident}:0')]
    dialog=QuoteDialog(window,store,store.get(Quote,ident))
    columns={dialog.rows.horizontalHeaderItem(c).text():c for c in range(dialog.rows.columnCount())}
    assert dialog.rows.item(0,columns['Clave SAT']).text().startswith('81101605') and dialog.rows.item(0,columns['Unidad SAT']).text()=='E48'
    dialog.close();window.close()


def test_pdf_sat_fields_survive_multiple_pages_and_keep_amounts(store,client,tmp_path):
    from financial.pdf import quote_pdf
    from pypdf import PdfReader
    ident=free_quote(store,client);source=store.get(Quote,ident)
    many=store.create_quote(client,source['items']*28,dict(date='2026-10-01',valid_until='2026-12-31'))
    before=deepcopy(store.get(Quote,many));file=quote_pdf(before,tmp_path/'quote.pdf',BASE/'assets');reader=PdfReader(file)
    assert len(reader.pages)>1
    text='\n'.join(p.extract_text() for p in reader.pages)
    assert text.count('81101605')==28 and text.count('E48 - Unidad de servicio')==28
    assert 'Clave SAT' in text and 'Unidad SAT' in text and store.get(Quote,many)==before
