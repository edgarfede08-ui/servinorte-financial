from copy import deepcopy
from pathlib import Path
import pytest
from financial.models import Client,Quote,Order,DeliveryLine,Event
from financial.ui import QuoteDialog


def other_client(store,client):
    data=store.get(Client,client);data.pop('id');data.pop('created',None);data.update(name='OTRO CLIENTE',rfc='XAXX010101000',kind='Genérica')
    return store.save_client(data)


def test_client_correction_preserves_real_delivery_and_history_with_snapshot_audit(store,quote,client):
    oid=store.get(Quote,quote)['order_id'];target=other_client(store,client)
    store.create_delivery(oid,[dict(quote_id=quote,item_index=0,quantity=1)],'2026-09-02')
    before=deepcopy(store.get(Quote,quote));lines=store.all(DeliveryLine)
    store.update_quote_header(quote,target,'Pago por definir')
    after=store.get(Quote,quote)
    assert after['client_snapshot']['id']==target and after['terms']=='Pago por definir'
    assert after['items']==before['items'] and after['total']==before['total'] and store.all(DeliveryLine)==lines
    assert store.get(Order,oid)['client_id']==target
    assert any(e['action']=='Cliente de cotizaciones corregido' and 'previous_client_id' in e['notes'] for e in store.history(oid))


def test_requote_changes_client_and_payment_terms_transactionally(store,quote,client):
    target=other_client(store,client);old=store.get(Quote,quote)
    revision=store.create_quote(target,old['items'],dict(date='2026-09-03',valid_until='2026-12-31',terms='Anticipo 50%'),quote,activate_revision=True)
    new=store.get(Quote,revision)
    assert new['accepted'] and new['terms']=='Anticipo 50%' and new['client_snapshot']['id']==target
    assert store.get(Quote,quote)['client_snapshot']['id']==target


def test_client_change_with_invoice_is_rejected_without_header_mutation(store,quote,client,xml_factory):
    oid=store.get(Quote,quote)['order_id'];store.import_xml(xml_factory(),oid);target=other_client(store,client)
    before=store.get(Quote,quote);events=store.all(Event)
    with pytest.raises(ValueError,match='CFDI'):store.create_quote(target,before['items'],dict(date='2026-09-03',valid_until='2026-12-31'),quote,activate_revision=True)
    assert store.get(Quote,quote)==before and store.get(Order,oid)['client_id']==client and store.all(Event)==events


def test_requote_client_picker_and_terms_remain_editable(app,store,quote,client):
    target=other_client(store,client);dialog=QuoteDialog(None,store,store.get(Quote,quote),activate_revision=True)
    assert dialog.client.isEnabled() and dialog.client_search.isEnabled() and dialog.terms.isEnabled()
    dialog.client.setCurrentIndex(dialog.client.findData(target));dialog.terms.setText('Por definir')
    dialog.save();assert dialog.created_id and store.get(Quote,dialog.created_id)['client_snapshot']['id']==target
    dialog.close()
