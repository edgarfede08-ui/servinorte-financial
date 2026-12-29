from pathlib import Path
from copy import deepcopy
import pytest
from PySide6.QtCore import Qt
from financial.models import Quote,Invoice,Payment,Event,TimelineReference,Order
from financial.timeline_board import board_model,archify_board_layout,add_board_note,add_board_reference
from financial.calendar_invoice_detail import invoice_forecast_detail
from financial.google_calendar import export_events,event_body,SCOPES
from financial.ui import MainWindow

BASE=Path(__file__).resolve().parents[1]


def forecast(invoice,amount=500):return dict(date='2026-11-13',amount=amount)


def test_forecast_prices_and_tax_totals_are_xml_values_not_partial_estimates(store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id'];ident,_=store.import_xml(xml_factory(),oid);inv=store.get(Invoice,ident)
    before=deepcopy(inv);title,detail=invoice_forecast_detail(inv,forecast(inv))
    assert 'Prueba' in title and '$500.00' in title
    assert 'Precio unitario: $1,000.00' in detail and 'Importe: $1,000.00' in detail
    assert 'Subtotal de la factura: $1,000.00' in detail and 'IVA trasladado: +$160.00' in detail
    assert 'ISR retenido: −$12.50' in detail and 'IVA retenido:' not in detail
    assert 'Total neto de la factura: $1,147.50' in detail and 'Pendiente de ESTA fecha: $500.00' in detail
    assert inv==before


def test_only_present_taxes_and_bounded_description_keep_totals(store,xml_factory):
    ident,_=store.import_xml(xml_factory(vat_ret='106.67',total='1040.83'));inv=store.get(Invoice,ident)
    inv['data']['items']=[dict(Descripcion='Producto muy largo '*15,Cantidad='1',ValorUnitario='100',Importe='100') for _ in range(150)]
    title,detail=invoice_forecast_detail(inv,forecast(inv))
    assert 'IVA retenido: −$106.67' in detail and 'conceptos adicionales' in detail
    assert len(detail)<6500 and 'Total neto de la factura: $1,040.83' in detail
    inv.update(vat=0,withheld_vat=0,withheld_isr=0)
    assert 'IVA trasladado:' not in invoice_forecast_detail(inv,forecast(inv))[1]


def test_export_updates_details_without_new_scope_or_mutating_cash(store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id'];inv,_=store.import_xml(xml_factory(),oid)
    store.update_order(oid,dict(state='A. Pedido en proceso'))
    store.save_invoice_schedule(inv,[dict(due_date='13-11-2026',amount=500),dict(due_date='30-11-2026',amount='647.50')])
    before=store.all(Event);events=[e for e in export_events(store)['events'] if e['kind']=='expected']
    assert len(events)==2 and all('PRODUCTOS / SERVICIOS DEL XML' in e['details'] for e in events)
    assert len({e['id'] for e in events})==2 and not store.all(Payment) and store.all(Event)==before
    assert SCOPES==['https://www.googleapis.com/auth/calendar.app.created','openid','https://www.googleapis.com/auth/userinfo.email']
    assert all('Subtotal de la factura' in event_body(e,'test')['description'] for e in events)


def test_board_preserves_sources_and_points_payments_to_their_invoice(store,quote,xml_factory,tmp_path):
    oid=store.get(Quote,quote)['order_id'];inv,_=store.import_xml(xml_factory(),oid)
    payment=store.add_payment(dict(invoice_id=inv,amount=200,date='25-10-2026',bank='Efectivo'))
    before=store.all(Event);model=board_model(store,oid)
    node=next(n for n in model['nodes'] if n['record_type']=='payment')
    invoice=next(n for n in model['nodes'] if n['record_type']=='invoice')
    assert any(e['source']==invoice['id'] and e['target']==node['id'] for e in model['edges'])
    assert node['amount']=='$200.00 MXN' and 'XML' in invoice['formats']
    layout=archify_board_layout(model,tmp_path,BASE)
    assert layout['engine']=='Archify' and set(n['id'] for n in model['nodes'])==set(layout['positions'])
    assert store.all(Event)==before and len(store.all(Payment))==1


def test_notes_and_cross_quote_references_do_not_merge_accounts(store,quote,client):
    oid=store.get(Quote,quote)['order_id']
    q2=store.create_quote(client,[dict(name='Otra',quantity=1,price=20)],dict(date='25-10-2026',valid_until='31-12-2026'))
    before=store.all(Order)
    add_board_note(store,oid,'quote',quote,'Falta confirmar la entrega')
    add_board_reference(store,oid,'quote',quote,'quote',q2,'Ampliación del pedido original')
    model=board_model(store,oid)
    assert any(n['kind']=='note' and 'Falta confirmar' in n['detail'] for n in model['nodes'])
    assert any(e['kind']=='reference' for e in model['edges']) and store.all(Order)==before
    assert len(store.all(TimelineReference))==1
    with pytest.raises(ValueError):add_board_reference(store,oid,'quote',quote,'quote',quote,'Igual')
    with pytest.raises(ValueError):add_board_note(store,999,'quote',quote,'Orden equivocada')


def test_shell_has_recent_quotes_bubbles_and_reopens_same_section(app,store,quote):
    host=MainWindow(store,BASE);host.show();app.processEvents()
    assert host.workspace_stack.currentWidget() is host.timeline_board
    assert host.timeline_board.recent.count()==1 and host.settings_bubble.menu()
    host.show_section(4);assert host.stack.currentIndex()==4 and host.workspace_stack.currentWidget() is host.stack
    host.show_timeline();host.show_section(4);assert host.workspace_stack.currentWidget() is host.stack
    host.burger_button.click();assert host.timeline_board.drawer.isVisible()
    host.burger_button.click();assert not host.timeline_board.drawer.isVisible()
    host.toast('Guardado');assert host.board_toast.isVisible()
    host.close()


def test_document_click_opens_verified_xml_directly(app,store,quote,xml_factory,monkeypatch):
    from PySide6.QtGui import QDesktopServices
    oid=store.get(Quote,quote)['order_id'];ident,_=store.import_xml(xml_factory(),oid)
    host=MainWindow(store,BASE);node=next(n for n in board_model(store,oid)['nodes'] if n['record_type']=='invoice')
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toLocalFile()) or True)
    host.timeline_board.open_document(node,'XML')
    assert len(opened)==1 and Path(opened[0]).is_file()
    doc=store.invoice_documents(ident)[0];(store.attachments/doc['path']).write_text('alterado')
    host.timeline_board.open_document(node,'XML')
    assert len(opened)==1 and 'cambió' in host.timeline_board.status.text()
    host.close()


def test_native_chip_and_context_actions_receive_the_selected_record(app,store,quote,xml_factory,tmp_path,monkeypatch):
    from PySide6.QtCore import QPointF,QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMenu
    oid=store.get(Quote,quote)['order_id'];ident,_=store.import_xml(xml_factory(),oid)
    host=MainWindow(store,BASE);host.show();app.processEvents();board=host.timeline_board;board.shutdown()
    model=board_model(store,oid);layout=archify_board_layout(model,tmp_path,BASE);board.model=model
    board.view.render_model(model,layout);node=next(n for n in model['nodes'] if n['record_type']=='invoice');card=board.view.cards[node['id']]
    board.view.resetTransform();board.view.centerOn(card);app.processEvents()
    opened=[];monkeypatch.setattr(QDesktopServices,'openUrl',lambda url:opened.append(url.toLocalFile()) or True)
    point=board.view.mapFromScene(card.mapToScene(QPointF(40,163)))
    QTest.mouseClick(board.view.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point);app.processEvents()
    assert len(opened)==1
    menu=board.context_menu(node,QPoint(20,20));actions=[a.text() for a in menu.actions()]
    assert 'Cambiar estatus / seguimiento' in actions and 'Registrar cobro' in actions and 'Abrir XML' in actions
    menu.close()
    host.close()


def test_bubble_menu_actions_preserve_their_page_number(app,store):
    host=MainWindow(store,BASE)
    next(a for a in host.shop_bubble.menu().actions() if a.text()=='Productos y servicios').trigger()
    assert host.nav.currentRow()==5 and host.workspace_stack.currentWidget() is host.stack
    host.show_timeline()
    next(a for a in host.money_bubble.menu().actions() if a.text()=='Cobros y pagos').trigger()
    assert host.nav.currentRow()==8
    host.close()


def test_grouped_quotes_do_not_invent_an_invoice_to_quote_assignment(store,quote,client,xml_factory):
    oid=store.get(Quote,quote)['order_id'];inv,_=store.import_xml(xml_factory(),oid)
    other=store.create_quote(client,[dict(name='Ampliación',quantity=1,price=100)],dict(date='25-10-2026',valid_until='31-12-2026'))
    store.link_quote(other,oid)
    node=next(n for n in board_model(store,oid)['nodes'] if n['record_type']=='invoice' and n['record_id']==inv)
    model=board_model(store,oid);branch=next(n for n in model['nodes'] if n['id']==node['parent'])
    assert branch['kind']=='delivery_assumed'
    unassigned=next(n for n in model['nodes'] if n['id']==branch['parent'])
    assert unassigned['kind']=='reference' and unassigned['parent']=='order_'+str(oid) and unassigned['record_type']=='order'
