from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET
from decimal import Decimal as D
import pytest
from PySide6.QtCore import Qt,QPointF
from PySide6.QtWidgets import QTextEdit,QTabWidget
from PySide6.QtTest import QTest
from financial.models import Invoice,Quote,Event,Payment
from financial.validation import STATES
from financial.cfdi import parse_cfdi
from financial.invoice_ticket import ticket_model,ticket_html
from financial.timeline_board import board_model,archify_board_layout
from financial.ui import MainWindow

BASE=Path(__file__).resolve().parents[1]


def detailed_xml(make,version='4.0'):
    path=make(version=version);tree=ET.parse(path);ns='http://www.sat.gob.mx/cfd/4' if version=='4.0' else 'http://www.sat.gob.mx/cfd/3'
    tag=lambda name:'{'+ns+'}'+name
    item=tree.find('.//'+tag('Concepto'));item.set('Descripcion','Agujas <especiales> & repuestos');item.set('ClaveProdServ','53141600');item.set('ClaveUnidad','C62');item.set('Unidad','Uno');item.set('Cantidad','2');item.set('ValorUnitario','500.000000')
    taxes=ET.SubElement(item,tag('Impuestos'));transfers=ET.SubElement(taxes,tag('Traslados'))
    ET.SubElement(transfers,tag('Traslado'),dict(Base='1000',Impuesto='002',TipoFactor='Tasa',TasaOCuota='0.160000',Importe='160'))
    retained=ET.SubElement(taxes,tag('Retenciones'));ET.SubElement(retained,tag('Retencion'),dict(Base='1000',Impuesto='001',TipoFactor='Tasa',TasaOCuota='0.012500',Importe='12.50'))
    tree.write(path,encoding='utf-8',xml_declaration=True);return path


@pytest.mark.parametrize('version',['3.3','4.0'])
def test_ticket_reads_original_xml_for_older_records_without_writing_totals(store,xml_factory,version):
    path=detailed_xml(xml_factory,version);ident=store.import_xml(path)[0]
    # Reproduce un registro importado por la versión anterior sin impuestos por partida.
    with store.transaction() as session:
        inv=session.get(Invoice,ident);data=deepcopy(inv.data);data.pop('global_taxes',None)
        for item in data['items']:item.pop('taxes',None)
        inv.data=data
    before=store.get(Invoice,ident);events=store.all(Event);ticket=ticket_model(store,ident);row=ticket['rows'][0]
    assert ticket['source']=='XML adjunto verificado' and row['sat_code']=='53141600' and row['price']=='500.000000'
    assert row['unit']=='C62 - Uno' and len(row['taxes'])==2
    html=ticket_html(ticket)
    for value in ['Precio unitario','Clave SAT','Subtotal partida','IVA trasladado 16%','ISR retenido 1.25%','$1,147.50 MXN','$500.000000']:
        assert value in html
    assert '&lt;especiales&gt; &amp;' in html and '<especiales>' not in html
    assert store.get(Invoice,ident)==before and store.all(Event)==events and not store.all(Payment)


def test_ticket_hash_failure_uses_saved_data_with_visible_warning(store,xml_factory):
    ident=store.import_xml(detailed_xml(xml_factory))[0];doc=store.invoice_documents(ident)[0]
    (store.attachments/doc['path']).write_text('<xml>alterado</xml>')
    before=store.get(Invoice,ident);ticket=ticket_model(store,ident)
    assert ticket['source']=='Registro guardado' and any('verificación' in w for w in ticket['warnings'])
    assert ticket['invoice']==before and store.get(Invoice,ident)==before


def test_missing_concept_taxes_are_not_prorated_from_global_totals(store,xml_factory):
    ident=store.import_xml(xml_factory())[0];ticket=ticket_model(store,ident);html=ticket_html(ticket)
    assert not ticket['rows'][0]['taxes'] and 'Sin desglose por concepto en XML' in html
    assert 'IVA trasladado' in html and 'ISR retenido' in html


def test_exact_portal_is_a_perpendicular_annotation_on_its_invoice(store,quote,xml_factory,tmp_path):
    oid=store.get(Quote,quote)['order_id'];ident=store.import_xml(xml_factory(),oid)[0]
    store.set_invoice_portal(ident,'30-10-2026','Carga confirmada por el usuario')
    before=store.all(Event);model=board_model(store,oid)
    invoice=next(n for n in model['nodes'] if n['kind']=='invoice');bubble=next(n for n in model['nodes'] if n['kind']=='portal')
    assert bubble['parent']==invoice['id'] and bubble['date']=='2026-10-30'
    assert any(e==dict(source=invoice['id'],target=bubble['id'],kind='annotation') for e in model['edges'])
    assert not any(n['parent']==bubble['id'] for n in model['nodes'])
    layout=archify_board_layout(model,tmp_path,BASE);a=layout['positions'][invoice['id']];b=layout['positions'][bubble['id']]
    assert a['x']+155==b['x']+122 and b['y']+b['height']<a['y']
    assert not any(n['id']==bubble['id'] for n in layout['report']['nodes'])
    assert store.all(Event)==before


def test_general_portal_history_does_not_guess_between_multiple_invoices(store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id'];store.import_xml(xml_factory(),oid);store.import_xml(xml_factory(),oid)
    store.update_order(oid,dict(state=STATES[4]));before=store.all(Event);model=board_model(store,oid)
    bubbles=[n for n in model['nodes'] if n['kind']=='portal']
    assert len(bubbles)==1 and bubbles[0]['record_type']=='order' and bubbles[0]['parent']=='quote_'+str(quote)
    assert 'Folio por identificar' in bubbles[0]['caption'] and not any(n['kind']=='state' and n['title']==STATES[4] for n in model['nodes'])
    assert store.all(Event)==before


def test_general_bubble_menu_registers_only_the_invoice_chosen_by_user(app,store,quote,xml_factory,monkeypatch):
    from PySide6.QtCore import QPoint
    from financial.models import InvoiceProgress
    import financial.ui as ui
    oid=store.get(Quote,quote)['order_id'];first=store.import_xml(xml_factory(),oid)[0];second=store.import_xml(xml_factory(),oid)[0]
    store.update_order(oid,dict(state=STATES[4]));history=next(e for e in store.all(Event) if e['action']==STATES[4])
    host=MainWindow(store,BASE);board=host.timeline_board;bubble=next(n for n in board_model(store,oid)['nodes'] if n['kind']=='portal')
    class Capture:
        def __init__(self,parent,title,fields,hint='',validator=None):
            self.result_data=dict(invoice_id=second) if fields[0][0]=='invoice_id' else dict(date='30-10-2026',notes='Usuario confirma este folio')
            self.validator=validator
        def exec(self):
            if self.validator:self.validator(self.result_data)
            return True
    monkeypatch.setattr(ui,'FormDialog',Capture)
    menu=board.context_menu(bubble,QPoint(20,20));action=next(a for a in menu.actions() if a.text()=='Identificar factura / registrar carga al portal');action.trigger();menu.close()
    rows=store.all(InvoiceProgress)
    assert len(rows)==1 and rows[0]['invoice_id']==second and rows[0]['portal_date']=='2026-10-30'
    assert store.get(Event,history['id'])==history and not any(p['invoice_id']==first for p in rows)
    host.close()


def test_single_invoice_history_combines_with_exact_portal_without_losing_source_events(store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id'];ident=store.import_xml(xml_factory(),oid)[0]
    store.update_order(oid,dict(state=STATES[4]));store.set_invoice_portal(ident,'30-10-2026','Fecha real confirmada')
    original=next(e for e in store.all(Event) if e['action']==STATES[4]);model=board_model(store,oid)
    bubbles=[n for n in model['nodes'] if n['kind']=='portal']
    assert len(bubbles)==1 and original['id'] in bubbles[0]['source_ids']
    assert bubbles[0]['date']=='2026-10-30' and 'Registros conservados' in bubbles[0]['detail']
    assert store.get(Event,original['id'])==original


def test_native_invoice_click_shows_ticket_and_expands_without_blocking(app,store,quote,xml_factory,tmp_path):
    oid=store.get(Quote,quote)['order_id'];ident=store.import_xml(detailed_xml(xml_factory),oid)[0]
    store.set_invoice_portal(ident,'30-10-2026','Prueba de globo')
    host=MainWindow(store,BASE);host.show();app.processEvents();board=host.timeline_board;board.shutdown()
    model=board_model(store,oid);board.model=model;board.view.render_model(model,archify_board_layout(model,tmp_path,BASE))
    invoice=next(n for n in model['nodes'] if n['kind']=='invoice');card=board.view.cards[invoice['id']]
    board.view.resetTransform();board.view.centerOn(card);app.processEvents()
    point=board.view.mapFromScene(card.mapToScene(QPointF(45,65)))
    QTest.mouseClick(board.view.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point);app.processEvents()
    assert board.ticket_expand.isVisible() and 'Clave SAT: 53141600' in board.detail.toPlainText()
    assert 'IVA trasladado 16%' in board.detail.toPlainText()
    board.ticket_expand.click();app.processEvents()
    assert board.ticket_popup.isVisible() and board.ticket_popup.findChild(QTabWidget).count()==2
    assert any('Subtotal partida' in w.toPlainText() for w in board.ticket_popup.findChildren(QTextEdit))
    board.ticket_popup.close();bubble=next(n for n in model['nodes'] if n['kind']=='portal');board.show_card(bubble)
    assert not board.ticket_expand.isVisible() and 'Fecha de carga' in board.detail.toPlainText()
    host.close()
