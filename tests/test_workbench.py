"""Regresiones de selección y lecturas de operaciones; sin escribir en datos reales."""
from pathlib import Path
from decimal import Decimal as D
import pytest
from sqlalchemy import event
from financial.models import Order,Quote,Invoice,Payment
from financial.ui import table,fill,selected,MainWindow

BASE=Path(__file__).resolve().parents[1]


def test_refresh_keeps_record_after_sort_and_reorder(app):
    t=table(['ID','Nombre']);rows=[dict(id=1,name='Alfa'),dict(id=2,name='Zeta'),dict(id=3,name='Beta')]
    fill(t,rows,['id','name']);t.sortItems(1)
    for row in range(t.rowCount()):
        if t.item(row,0).data(__import__('PySide6.QtCore',fromlist=['Qt']).Qt.ItemDataRole.UserRole)['id']==2:t.selectRow(row)
    assert selected(t)['id']==2
    fill(t,[dict(id=3,name='Beta'),dict(id=2,name='Zeta actualizada'),dict(id=1,name='Alfa')],['id','name'])
    assert selected(t)['id']==2
    t.close()


def test_removed_selection_does_not_target_another_record(app):
    t=table(['ID']);fill(t,[dict(id=1),dict(id=2)],['id'])
    chosen=selected(t)['id'];fill(t,[dict(id=3)],['id'])
    with pytest.raises(ValueError):selected(t)
    t.close()


def test_orders_read_query_count_does_not_grow_per_operation(store,client):
    with store.transaction() as s:
        s.add_all([Order(client_id=client,code=f'LOAD-{n}',concept='Prueba',total=100,budget_total=100) for n in range(100)])
    calls=[]
    def count(conn,cursor,statement,*args):
        if statement.lstrip().upper().startswith('SELECT'):calls.append(statement)
    event.listen(store.engine,'before_cursor_execute',count)
    try:rows=store.orders()
    finally:event.remove(store.engine,'before_cursor_execute',count)
    assert len(rows)==100 and len(calls)<=10
    assert all(r['balance']==100 and r['received']==0 for r in rows)


def test_orders_preserve_active_money_and_cfdi_associations(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];inv,_=store.import_xml(xml_factory(),order)
    one=store.add_payment(dict(invoice_id=inv,date='15-09-2026',amount=200))
    store.add_payment(dict(order_id=order,date='16-09-2026',amount=100))
    store.save_expense(dict(order_id=order,date='17-09-2026',kind='Gasto',category='Consumibles',concept='Insumos',amount=50))
    row=store.orders()[0]
    assert row['received']==300 and row['balance']==D('847.50') and row['investment']==50
    assert row['invoice_uuids']==store.get(Invoice,inv)['uuid']
    store.void_payment(one,'Captura equivocada');row=store.orders()[0]
    assert row['received']==100 and row['balance']==D('1047.50')
    store.invoice_flags(inv,False,False,'Exclusión de prueba')
    assert store.orders()[0]['received']==100 and not store.orders()[0]['invoice_uuids']


def test_bulk_read_keeps_complement_and_correction_tracking(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];first,_=store.import_xml(xml_factory(),order)
    inv=store.get(Invoice,first)
    rep,_=store.import_xml(xml_factory(kind='P',subtotal='0',vat='0',isr='0',total='0',docs=[dict(uuid=inv['uuid'],amount='300',before='1147.50',after='847.50')]))
    store.apply_rep(rep)
    row=store.orders()[0]
    assert row['rep_uuids']==store.get(Invoice,rep)['uuid'] and row['received']==300
    replacement,_=store.import_xml(xml_factory(relations=[inv['uuid']]))
    correction=store.register_correction(first,replacement,'Ajuste de concepto')
    assert 'Registrada' in store.orders()[0]['correction_status']
    store.apply_correction(correction,True)
    row=store.orders()[0]
    assert 'Aplicada' in row['correction_status'] and row['received']==300
    assert row['invoice_uuids']==store.get(Invoice,replacement)['uuid']


def test_global_search_routes_rfc_phone_folio_uuid_and_parts(store,client,quote,xml_factory):
    from financial.workbench import search_entries
    inv,_=store.import_xml(xml_factory(),store.get(Quote,quote)['order_id'])
    product=store.save_product(dict(sku='AG-135X17',name='Aguja industrial',price=25,cost=10,vat_rate='.16'))
    assert any(x['kind']=='Cliente' and x['ident']==client for x in search_entries(store,'8441234567'))
    assert any(x['kind']=='Cliente' and x['ident']==client for x in search_entries(store,'dem010101aa1'))
    folio=store.get(Quote,quote)['folio']
    assert any(x['kind']=='Cotización' and x['ident']==quote for x in search_entries(store,folio))
    assert any(x['kind']=='CFDI' and x['ident']==inv for x in search_entries(store,store.get(Invoice,inv)['uuid']))
    assert any(x['kind']=='Producto' and x['ident']==product for x in search_entries(store,'aguja industrial'))
    assert len(search_entries(store,''))==12
    assert not search_entries(store,'zz-no-existe-8119')


def test_open_search_preserves_exact_identity_with_duplicate_names(app,store,client,quote):
    from financial.models import Client
    from financial.workbench import search_entries
    second=store.save_client(dict(name=store.get(Client,client)['name'],kind='Genérica',rfc='',phone='1112223333'))
    window=MainWindow(store,BASE)
    entry=next(e for e in search_entries(store,'1112223333') if e['kind']=='Cliente')
    window.open_search_result(entry)
    assert window.nav.currentRow()==4 and selected(window.clients)['id']==second
    order=store.orders()[0]
    window.state_filter.setCurrentText('D. Cotización cancelada')
    window.open_search_result(dict(page=2,ident=order['id'],query=order['code']))
    assert selected(window.orders)['id']==order['id'] and window.state_filter.currentText()=='Todos'
    window.close()


def test_search_recibo_and_receipt_route_do_not_create_new_money(app,store,quote):
    from financial.workbench import search_entries
    from financial.models import AdministrativeReceipt
    order=store.get(Quote,quote)['order_id'];store.update_order(order,dict(fiscal_mode='Sin comprobante fiscal'))
    pay=store.add_payment(dict(order_id=order,date='01-09-2026',amount=100,bank='Efectivo'))
    receipt=store.all(AdministrativeReceipt)[0]
    entry=next(e for e in search_entries(store,receipt['folio']) if e['kind']=='Recibo')
    before=len(store.all(Payment));window=MainWindow(store,BASE);window.open_search_result(entry)
    assert window.nav.currentRow()==8 and window.payment_tabs.currentIndex()==0
    assert selected(window.payments)['id']==pay and window.receipt_pdf_button.isEnabled()
    assert len(store.all(Payment))==before
    window.close()


def test_search_escape_empty_and_timer_flush(app,store,quote):
    from financial.workbench import SearchDialog
    window=MainWindow(store,BASE);dialog=SearchDialog(window)
    assert dialog.results.count()==12
    dialog.search.setText('no-existe-hasta-fin');dialog.choose()
    assert dialog.chosen is None and dialog.results.count()==0
    dialog.search.setText(store.get(Quote,quote)['folio']);dialog.choose()
    assert dialog.chosen['kind']=='Cotización' and dialog.chosen['ident']==quote
    assert not dialog.timer.isActive();dialog.close();window.close()


@pytest.mark.parametrize('index',range(12))
def test_contextual_guide_does_not_mutate_business(app,store,index):
    from PySide6.QtCore import QTimer
    window=MainWindow(store,BASE);window.nav.setCurrentRow(index)
    before=store.orders()
    def close():
        dialog=app.activeModalWidget()
        assert dialog and 'Cómo usar' in dialog.windowTitle()
        dialog.accept()
    QTimer.singleShot(0,close);window.show_guide()
    assert window.nav.currentRow()==index and store.orders()==before
    window.close()


@pytest.mark.parametrize('size',[(1024,600),(1280,720)])
def test_dashboard_viewport_and_navigation_shortcuts(app,store,quote,size):
    from PySide6.QtCore import Qt
    window=MainWindow(store,BASE);window.resize(*size);window.show();app.processEvents()
    assert window.height()==size[1] and window.dashboard.viewport().height()>=220
    assert len(window.workbench_shortcuts)==4
    order=selected(window.dashboard);window.dashboard_open()
    assert window.nav.currentRow()==2 and selected(window.orders)['id']==order['id']
    window.nav.setCurrentRow(0);window.dashboard_search.setText('no-record')
    assert window.dashboard.rowCount()==0
    window.dashboard_open();window.dashboard_abono()
    assert 'Selecciona' in window.statusBar().currentMessage()
    window.close()


def test_empty_hint_and_safe_destruction(app):
    from shiboken6 import delete
    t=table(['ID']);t.show();app.processEvents();assert t._empty_hint.label.isVisible()
    fill(t,[dict(id=1)],['id']);assert not t._empty_hint.label.isVisible()
    fill(t,[],['id']);assert t._empty_hint.label.isVisible()
    hint=t._empty_hint;delete(t);hint.update()


def test_selection_notifications_are_batched(app):
    t=table(['ID']);calls=[];t.itemSelectionChanged.connect(lambda:calls.append(1))
    fill(t,[dict(id=i) for i in range(100)],['id'])
    assert len(calls)==1
    t.close()


def test_render_error_restores_table_interaction(app,monkeypatch):
    import financial.ui as ui
    t=table(['ID']);original=ui.style_item
    def fault(*args):raise RuntimeError('Fallo de render simulado')
    monkeypatch.setattr(ui,'style_item',fault)
    with pytest.raises(RuntimeError,match='simulado'):fill(t,[dict(id=1)],['id'])
    assert t.updatesEnabled() and not t.signalsBlocked()
    monkeypatch.setattr(ui,'style_item',original)
    fill(t,[dict(id=2)],['id']);assert selected(t)['id']==2
    t.close()


def test_search_close_stops_pending_query(app,store):
    from financial.workbench import SearchDialog
    window=MainWindow(store,BASE);dialog=SearchDialog(window)
    dialog.search.setText('prueba');assert dialog.timer.isActive()
    dialog.reject();assert not dialog.timer.isActive() and dialog.chosen is None
    dialog.deleteLater();window.close()


def test_orders_read_is_consistent_during_background_payment(store,quote):
    from concurrent.futures import ThreadPoolExecutor
    order=store.get(Quote,quote)['order_id'];armed=[True]
    def interleave(conn,cursor,statement,*args):
        if armed[0] and 'FROM payments' in statement:
            armed[0]=False
            with ThreadPoolExecutor(max_workers=1) as executor:
                future=executor.submit(store.add_payment,dict(order_id=order,date='15-09-2026',amount=100))
                future.result(timeout=5)
    event.listen(store.engine,'before_cursor_execute',interleave)
    try:row=store.orders()[0]
    finally:event.remove(store.engine,'before_cursor_execute',interleave)
    assert not armed[0] and row['received']==0
    assert store.orders()[0]['received']==100


@pytest.mark.parametrize('kind',['form','quote'])
def test_common_forms_fit_short_screen(app,store,client,kind):
    from PySide6.QtCore import QRect
    from financial.ui import FormDialog,QuoteDialog
    class ShortScreen:
        def availableGeometry(self):return QRect(0,0,1024,600)
    if kind=='form':
        dialog=FormDialog(None,'Formulario',[(f'field{i}','Campo','text','') for i in range(25)])
    else:dialog=QuoteDialog(None,store)
    dialog.screen=lambda:ShortScreen();dialog.show();app.processEvents()
    assert dialog.height()<=524 and dialog.width()<=988
    dialog.close()
