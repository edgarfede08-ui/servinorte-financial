"""Identidad visible de órdenes y ramificación explícita de facturas adjuntas."""
from pathlib import Path
from copy import deepcopy
from decimal import Decimal
from xml.etree import ElementTree as ET
from PySide6.QtCore import Qt
from financial.models import Quote,Order,Invoice,InvoiceDocument,Payment,Event
from financial.timeline_board import board_model,recent_board_entries,archify_board_layout
from financial.tracking_map import tracking_snapshot
from financial.ui import MainWindow

BASE=Path(__file__).resolve().parents[1]


def test_list_labels_include_order_and_keywords_even_when_quote_folio_differs(app,store,quote,client):
    original=store.get(Quote,quote)
    store.create_quote(client,original['items'],dict(date='28-10-2026',valid_until='31-12-2026'),quote)
    other=store.create_quote(client,[dict(name='Carretes',quantity=10,price=20)],dict(date='28-10-2026',valid_until='31-12-2026',concept='10Carretes'))
    order=store.get(Order,store.get(Quote,other)['order_id']);assert order['code'].split('-')[-1]!=store.get(Quote,other)['folio'].split('-')[-1]
    host=MainWindow(store,BASE);board=host.timeline_board;board.search.setText(order['code'])
    assert board.recent.count()==1 and '10Carretes' in board.recent.item(0).text() and order['code'] in board.recent.item(0).text()
    board.search.setText('10Carretes');assert board.recent.count()==1
    assert board.recent.item(0).data(Qt.ItemDataRole.UserRole)['order_id']==order['id']
    assert '10Carretes' in board.heading.text();host.close()


def test_orders_without_quote_are_visible_without_creating_a_quote(app,store,client):
    with store.transaction() as s:
        order=Order(client_id=client,code='ORD-2026-00012',concept='12Tijeras12in-trapo');s.add(order);s.flush();oid=order.id
    before=store.all(Quote);host=MainWindow(store,BASE);host.timeline_board.search.setText('ORD-2026-00012')
    entry=host.timeline_board.recent.item(0).data(Qt.ItemDataRole.UserRole)
    assert entry['quote_id'] is None and host.timeline_board.selected_id=='order_'+str(oid)
    assert '12Tijeras12in-trapo' in host.timeline_board.recent.item(0).text()
    assert store.all(Quote)==before and not store.all(Invoice);host.close()


def import_product(store,make,oid,name,qty,unit,**values):
    path=make(**values);tree=ET.parse(path);concept=tree.find('.//{http://www.sat.gob.mx/cfd/4}Concepto')
    concept.set('Descripcion',name);concept.set('Cantidad',str(qty));concept.set('Unidad',unit)
    concept.set('ValorUnitario',str(Decimal(values['subtotal'])/Decimal(str(qty))));tree.write(path,encoding='utf-8',xml_declaration=True)
    return store.import_xml(path,oid)[0]


def test_two_invoice_uploads_branch_with_real_product_quantities_and_files(store,quote,xml_factory,tmp_path):
    oid=store.get(Quote,quote)['order_id']
    a=import_product(store,xml_factory,oid,'Kg de trapo industrial',25,'Uno',subtotal='565.50',vat='90.48',isr='7.07',total='648.91')
    b=import_product(store,xml_factory,oid,'Tijeras de corte tipo sastre 6 pulgadas',12,'Uno',subtotal='2160',vat='345.60',isr='27',total='2478.60')
    pdf=tmp_path/'factura-trapo.pdf';pdf.write_bytes(b'%PDF-1.4\n%%EOF')
    with store.transaction() as s:store._archive_invoice_file(s,a,pdf,kind='PDF')
    before=[store.all(Invoice),store.all(Payment),store.all(Event)]
    model=board_model(store,oid);deliveries=[n for n in model['nodes'] if n['kind']=='delivery_assumed']
    invoices=[n for n in model['nodes'] if n['kind']=='invoice']
    assert len(invoices)==2 and {n['parent'] for n in invoices}=={d['id'] for d in deliveries}
    assert len(deliveries)==2 and all(not d['date'] for d in deliveries)
    trapo=next(n for n in invoices if n['record_id']==a);tijeras=next(n for n in invoices if n['record_id']==b)
    assert '25 · Kg de trapo industrial' in trapo['caption'] and '12 · Tijeras' in tijeras['caption']
    assert trapo['stage_label']=='Factura adjuntada' and {'PDF','XML'}==set(trapo['formats'])
    assert tijeras['formats']==['XML'] and trapo['date'] and tijeras['date']
    assert 'Archivos adjuntos:' in trapo['detail'] and 'Total neto' in trapo['detail']
    layout=archify_board_layout(model,tmp_path/'layout',BASE)
    assert trapo['id'] in layout['positions'] and tijeras['id'] in layout['positions']
    assert [store.all(Invoice),store.all(Payment),store.all(Event)]==before


def test_no_invoice_shows_pending_step_without_fabricating_an_upload(store,quote):
    oid=store.get(Quote,quote)['order_id'];before=deepcopy(store.all(Event))
    stage=next(n for n in board_model(store,oid)['nodes'] if n['kind']=='billing')
    assert stage['title']=='Comprobante por adjuntar' and not stage['date'] and stage['formats']==[]
    assert store.all(Event)==before and not store.all(Invoice)


def test_invoice_without_document_metadata_does_not_claim_uploaded_date(store,quote,xml_factory,monkeypatch):
    import financial.timeline_board as module
    oid=store.get(Quote,quote)['order_id'];store.import_xml(xml_factory(),oid)
    data=tracking_snapshot(store);data['InvoiceDocument']=[]
    monkeypatch.setattr(module,'tracking_snapshot',lambda store:data)
    model=board_model(store,oid);invoice=next(n for n in model['nodes'] if n['kind']=='invoice')
    assert invoice['stage_label']=='Factura registrada' and 'sin confirmar' in invoice['detail']
    assert not next(n for n in model['nodes'] if n['kind']=='delivery_assumed')['date']


def test_shared_complement_keeps_links_to_both_invoice_branches_without_cash_duplication(store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id'];a,_=store.import_xml(xml_factory(),oid);b,_=store.import_xml(xml_factory(),oid)
    docs=[dict(uuid=store.get(Invoice,i)['uuid'],amount='100',before='1147.50',after='1047.50',date='2026-10-30') for i in (a,b)]
    rep,_=store.import_xml(xml_factory(kind='P',subtotal='0',vat='0',isr='0',total='0',docs=docs))
    model=board_model(store,oid);node=next(n for n in model['nodes'] if n['kind']=='rep')
    targets={n['id'] for n in model['nodes'] if n['kind']=='invoice'}
    references=[n for n in model['nodes'] if n.get('stage_label')=='Complemento compartido']
    assert targets=={node['parent']}|{n['parent'] for n in references}
    assert len(references)==1 and references[0]['record_id']==rep
    assert len([n for n in model['nodes'] if n['kind']=='payment_documented'])==2
    assert len({(e['source'],e['target']) for e in model['edges']})==len(model['edges'])
    assert not store.all(Payment)
