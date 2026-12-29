from pathlib import Path
import pytest
from financial.models import QuoteDraft,Quote,Order,Invoice,InvoiceDue,Payment,Delivery
from financial.ui import MainWindow,QuoteDialog
from financial.fulfillment_ui import FulfillmentDialog,DeliveryDialog,InvoiceScheduleDialog
from financial.pending_tasks import pending_tasks
from financial.validation import PARTIAL_DELIVERY
from financial.timeline import TimelineView

BASE=Path(__file__).resolve().parents[1]


def test_draft_is_permanent_incomplete_and_does_not_create_financial_records(store):
    ident=store.save_quote_draft(dict(client_id=None,items=[],concept='Pedido por confirmar',date='falta fecha'))
    assert store.get(QuoteDraft,ident)['active'] and not store.all(Quote) and not store.all(Order) and not store.all(Payment)
    task=pending_tasks(store)[0];assert task['action']=='draft' and task['draft_id']==ident
    store.discard_quote_draft(ident,'Cliente canceló la solicitud')
    assert not store.get(QuoteDraft,ident)['active'] and not pending_tasks(store)


def test_draft_publish_is_atomic_and_cannot_be_repeated(store,client):
    payload=dict(client_id=client,items=[dict(name='Producto',quantity=1,price=100)],concept='Pedido',date='01-09-2026',valid_until='31-12-2026')
    ident=store.save_quote_draft(payload);draft=store.get(QuoteDraft,ident)
    with pytest.raises(ValueError):store.create_quote(None,payload['items'],{**payload,'draft_id':ident,'draft_revision':draft['revision']})
    assert store.get(QuoteDraft,ident)['active'] and not store.all(Quote)
    quote=store.create_quote(client,payload['items'],{**payload,'draft_id':ident,'draft_revision':draft['revision']})
    assert store.get(QuoteDraft,ident)['published_quote_id']==quote and not store.get(QuoteDraft,ident)['active']
    with pytest.raises(ValueError,match='publicado'):store.create_quote(client,payload['items'],{**payload,'draft_id':ident,'draft_revision':draft['revision']})
    assert len(store.all(Quote))==1


def test_draft_rejects_stale_editor_and_retains_original_source(store,client,quote):
    ident=store.save_quote_draft(dict(items=[],concept='Revisión pendiente'),source_quote_id=quote)
    store.save_quote_draft(dict(items=[],concept='Revisión completándose'),quote,ident,1)
    with pytest.raises(ValueError,match='otra ventana'):store.save_quote_draft(dict(items=[]),quote,ident,1)
    before=store.get(QuoteDraft,ident)
    with pytest.raises(ValueError):store.save_quote_draft(dict(items=[]),None,ident,2)
    assert store.get(QuoteDraft,ident)==before


def test_quote_dialog_saves_and_reopens_draft_with_all_properties(app,store,client):
    dialog=QuoteDialog(None,store);dialog.concept.setText('Pedido incompleto');dialog.notes.setPlainText('Falta confirmar cantidades');dialog.date.setText('sin fecha todavía')
    dialog.save_draft();draft=store.all(QuoteDraft)[0];assert not store.all(Quote)
    reopened=QuoteDialog(None,store,draft=draft)
    assert reopened.concept.text()=='Pedido incompleto' and reopened.date.text()=='sin fecha todavía' and reopened.notes.toPlainText()=='Falta confirmar cantidades'
    assert not reopened.items and reopened.draft_revision==1
    dialog.close();reopened.close()


def test_draft_dialog_can_finish_and_close_pending_without_creating_pdf_early(app,store,client):
    payload=dict(client_id=client,items=[dict(name='Producto',quantity=1,price=100)],concept='Pedido',date='01-09-2026',valid_until='31-12-2026')
    ident=store.save_quote_draft(payload);dialog=QuoteDialog(None,store,draft=store.get(QuoteDraft,ident));dialog.save()
    assert dialog.created_id and not store.get(QuoteDraft,ident)['active']
    assert not [t for t in pending_tasks(store) if t['action']=='draft'] and not list(store.pdfs.glob('*.pdf'))
    dialog.close()


def test_pending_task_bar_routes_exact_draft_and_updates_count(app,store,monkeypatch):
    ident=store.save_quote_draft(dict(items=[],concept='Borrador especial'));window=MainWindow(store,BASE)
    window.show();app.processEvents()
    assert '1' in window.pending_button.text();window.pending_button.click();app.processEvents();assert window.pending_tasks.isVisible()
    seen=[];monkeypatch.setattr(window,'resume_quote_draft',lambda i:seen.append(i));window.pending_tasks.open_current()
    assert seen==[ident] and window.pending_tasks.isHidden()
    store.discard_quote_draft(ident,'Ya no aplica');window.refresh_all();assert window.pending_button.text()=='Pendientes · 0';window.close()


def test_partial_delivery_ui_and_invoice_schedule_fit_and_preserve_ledger(app,store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id'];first,_=store.import_xml(xml_factory(),order);second,_=store.import_xml(xml_factory(),order)
    host=MainWindow(store,BASE);host.resize(1024,600);host.show()
    dialog=FulfillmentDialog(host,store,order);dialog.resize(1000,570);dialog.show();app.processEvents()
    assert dialog.tabs.count()==3 and dialog.invoices.rowCount()==2 and dialog.progress.rowCount()==1
    delivery=DeliveryDialog(dialog,store,dialog.data);delivery.date.setText('01-09-2026');delivery.entries[0][1].setText('1');delivery.save()
    assert delivery.delivery_id and store.order_fulfillment(order)['delivery_status']=='Mercancía parcialmente entregada'
    dialog.refresh();inv=next(i for i in dialog.data['invoices'] if i['id']==first);plan=InvoiceScheduleDialog(dialog,store,inv,dialog.data['dues'])
    plan.rows.item(0,0).setText('13-11-2026');plan.save();assert plan.saved and not store.all(Payment)
    host.refresh_all();host.state_filter.setCurrentText(PARTIAL_DELIVERY);assert host.orders.rowCount()==1
    graph=store.order_graph(order);view=TimelineView(graph);assert 'delivery:'+str(delivery.delivery_id) in view.nodes and 'invoice:'+str(first) in view.nodes
    plan.close();delivery.close();dialog.close();view.close();host.close()


def test_multiple_invoice_pending_routes_to_its_own_record(app,store,quote,xml_factory,monkeypatch):
    order=store.get(Quote,quote)['order_id'];one,_=store.import_xml(xml_factory(),order);two,_=store.import_xml(xml_factory(),order)
    window=MainWindow(store,BASE);window.pending_tasks.category.setCurrentText('Facturas');window.pending_tasks.refresh()
    target=next(t for t in window.pending_tasks.rows if t['id']=='due:'+str(two))
    for row in range(window.pending_tasks.list.count()):
        item=window.pending_tasks.list.item(row)
        from PySide6.QtCore import Qt
        if item.data(Qt.ItemDataRole.UserRole)['id']==target['id']:window.pending_tasks.list.setCurrentRow(row);break
    seen=[];monkeypatch.setattr(window,'open_fulfillment',lambda *args:seen.append(args));window.pending_tasks.open_current()
    assert seen==[(order,1,two)] and not store.all(InvoiceDue);window.close()
