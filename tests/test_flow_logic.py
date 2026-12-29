from copy import deepcopy
from pathlib import Path
from decimal import Decimal as D
import pytest
from financial.models import Quote,Order,DeliveryLine,Invoice,Payment,OperationDocument
from financial.timeline_board import board_model,archify_board_layout
from financial.flow_logic import quote_branches
from financial.fulfillment_ui import DeliveryDialog

BASE=Path(__file__).resolve().parents[1]


def revision(store,q,mode='edit',quantity='2'):
    old=store.get(Quote,q);items=deepcopy(old['items']);items[0]['quantity']=quantity
    return store.create_quote(old['client_snapshot']['id'],items,dict(date='2026-09-03',valid_until='2026-12-31',flow_mode=mode,nickname='Prueba '+mode),q,activate_revision=True)


def test_edit_and_correction_are_linear_but_only_explicit_split_forks(store,quote,tmp_path):
    a=revision(store,quote);b=revision(store,a,'correct');child=revision(store,a,'split')
    oid=store.get(Quote,quote)['order_id'];model=board_model(store,oid);nodes={n['id']:n for n in model['nodes']}
    assert nodes['quote_'+str(a)]['parent']=='quote_'+str(quote)
    assert nodes['quote_'+str(b)]['parent']=='quote_'+str(a)
    assert nodes['quote_'+str(child)]['parent']=='quote_'+str(a)
    assert not any(n['kind']=='lifecycle' for n in model['nodes'])
    assert nodes['quote_'+str(quote)]['status']=='Informativa'
    archify_board_layout(model,tmp_path,BASE)


def test_latest_version_preserves_delivery_identity_and_quantity(store,quote):
    oid=store.get(Quote,quote)['order_id'];delivery=store.create_delivery(oid,[dict(quote_id=quote,item_index=0,quantity=1)],'2026-09-02')
    before=store.all(DeliveryLine);new=revision(store,quote)
    after=store.all(DeliveryLine)
    assert store.get(Quote,new)['accepted'] and not store.get(Quote,quote)['accepted']
    assert after[0]['id']==before[0]['id'] and after[0]['quantity']==before[0]['quantity'] and after[0]['snapshot']==before[0]['snapshot']
    assert after[0]['quote_id']==new and store.order_fulfillment(oid)['progress'][0]['delivered']==1
    pending=revision(store,new,quantity='.5')
    assert not store.get(Quote,pending)['accepted'] and store.get(Quote,new)['accepted']
    assert any(r['quote_id']==pending for r in store.flow_audit() if r.get('quote_id'))


def test_comparison_xml_is_proposal_without_creating_delivery(app,store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id'];ident=store.import_xml(xml_factory(),oid)[0]
    before=store.all(DeliveryLine);data=store.delivery_comparison(oid,invoice_id=ident)
    assert any(r['documented']==1 and r['delivered'] is None for r in data['rows'])
    assert store.all(DeliveryLine)==before
    model=board_model(store,oid);node=next(n for n in model['nodes'] if n['kind']=='delivery_assumed')
    assert node['formats']==['VER'] and 'folio:' in node['title'] and 'asumida' not in node['title']


def test_preloaded_xml_quantity_requires_confirmation(app,store,quote,xml_factory):
    from xml.etree import ElementTree as ET
    oid=store.get(Quote,quote)['order_id'];path=xml_factory();tree=ET.parse(path)
    item=tree.find('.//{http://www.sat.gob.mx/cfd/4}Concepto');item.set('NoIdentificacion','DEM-001');tree.write(path)
    ident=store.import_xml(path,oid)[0];dialog=DeliveryDialog(None,store,store.order_fulfillment(oid))
    dialog.invoice.setCurrentIndex(dialog.invoice.findData(ident))
    assert next(iter(dialog.entries.values()))[1].text()=='1'
    dialog.save();assert dialog.delivery_id is None and 'Confirme' in dialog.error.text()
    dialog.confirm.setChecked(True);dialog.save();assert dialog.delivery_id
    dialog.close()


def test_manual_confirmation_and_receipt_do_not_create_money(store,quote,tmp_path):
    oid=store.get(Quote,quote)['order_id'];before=store.get(Order,oid)['total']
    receipt=tmp_path/'recibo.pdf';receipt.write_bytes(b'%PDF-1.4\n%%EOF')
    store.register_classified_documents(oid,'Recibo',[str(receipt)],folio='REC-TEST',notes='Recepción administrativa')
    store.register_classified_documents(oid,'Confirmación manual',folio='CONF-1',notes='Entrega confirmada por el cliente')
    assert len(store.all(OperationDocument))==2 and not store.all(Payment) and not store.all(Invoice)
    assert store.get(Order,oid)['total']==before


def test_wrong_declared_xml_kind_rolls_back(store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id']
    with pytest.raises(ValueError,match='tipo declarado'):store.register_classified_documents(oid,'Complemento de pago',[str(xml_factory())])
    assert not store.all(Invoice) and not store.all(OperationDocument)


def test_manual_delivery_repair_is_exact_and_refuses_two_candidates(store,quote,xml_factory):
    from xml.etree import ElementTree as ET
    oid=store.get(Quote,quote)['order_id'];store.create_delivery(oid,[dict(quote_id=quote,item_index=0,quantity=1)],'2026-09-02')
    path=xml_factory();tree=ET.parse(path);tree.find('.//{http://www.sat.gob.mx/cfd/4}Concepto').set('NoIdentificacion','DEM-001');tree.write(path)
    ident=store.import_xml(path,oid)[0];result=store.repair_flow_history()
    assert store.order_fulfillment(oid)['deliveries'][0]['invoice_ids']==[ident]
    assert any('Entrega #' in s for s in result['changes'])


def test_split_replaces_parent_budget_instead_of_doubling_it(store,quote):
    child=revision(store,quote,'split',quantity='1');parent=store.get(Quote,quote);new=store.get(Quote,child)
    assert not parent['accepted'] and new['accepted']
    assert store.get(Order,parent['order_id'])['budget_total']==new['total']


def test_manual_line_correspondence_and_unit_conversion_are_explicit(store,quote,xml_factory):
    from xml.etree import ElementTree as ET
    oid=store.get(Quote,quote)['order_id'];delivery=store.create_delivery(oid,[dict(quote_id=quote,item_index=0,quantity=1)],'2026-09-02')
    path=xml_factory();tree=ET.parse(path);item=tree.find('.//{http://www.sat.gob.mx/cfd/4}Concepto')
    item.set('NoIdentificacion','OTRA-REFERENCIA');item.set('Cantidad','10');item.set('ValorUnitario','100');tree.write(path)
    ident=store.import_xml(path,oid)[0];line=store.all(DeliveryLine)[0]
    store.link_delivery_invoice_line(line['id'],ident,0,1,10,'Una caja recibida contiene diez piezas facturadas; confirmado por usuario.')
    row=next(r for r in store.delivery_comparison(oid,delivery)['rows'] if r['documented'])
    assert row['delivered']==1 and row['documented']==10 and row['documented_equivalent']==1
    assert 'conversión confirmada' in row['status'] and 'diferencia con XML' not in row['status']
    assert not store.all(Payment)


def test_corrected_invoice_keeps_original_in_sequence_and_accepts_ack(store,quote,xml_factory,tmp_path):
    from financial.models import Correction
    oid=store.get(Quote,quote)['order_id'];original=store.import_xml(xml_factory(),oid)[0]
    batch=store.create_delivery(oid,[dict(quote_id=quote,item_index=0,quantity=1)],'2026-09-02',invoice_ids=[original])
    ack=tmp_path/'acuse.pdf';ack.write_bytes(b'%PDF-1.4\n%%EOF')
    corrected=xml_factory(relations=[store.get(Invoice,original)['uuid']])
    store.register_classified_documents(oid,'Factura corregida',[str(corrected)],original_id=original,notes='Corrige datos de la factura',ack=str(ack))
    correction=store.all(Correction)[0];replacement=correction['replacement_id'];assert not store.get(Invoice,replacement)['active']
    store.apply_correction(correction['id']);model=board_model(store,oid)
    source=next(n for n in model['nodes'] if n['kind']=='invoice' and n['record_id']==original)
    target=next(n for n in model['nodes'] if n['kind']=='invoice' and n['record_id']==replacement)
    stage=next(n for n in model['nodes'] if n['kind']=='correction')
    assert source['parent']=='delivery_'+str(batch) and stage['parent']==source['id'] and target['parent']==stage['id']
    assert 'ACUSE' in stage['formats'] and not store.all(Payment)


def test_comparison_and_classification_dialogs_open_without_writing(app,store,quote,xml_factory):
    from financial.flow_ui import DeliveryComparisonDialog,ClassifiedDocumentDialog,FlowAuditDialog
    from financial.models import Event
    oid=store.get(Quote,quote)['order_id'];ident=store.import_xml(xml_factory(),oid)[0];before=store.all(Event)
    comparison=DeliveryComparisonDialog(None,store,oid,invoice_id=ident);assert comparison.rows.rowCount()>0;comparison.close()
    document=ClassifiedDocumentDialog(None,store,oid);assert document.kind.currentData()=='';document.close()
    audit=FlowAuditDialog(None,store);assert audit.rows.rowCount()>0;audit.close()
    assert store.all(Event)==before and not store.all(OperationDocument)


def test_pending_balance_subtracts_previous_receipts_after_revision(app,store,client,xml_factory):
    from xml.etree import ElementTree as ET
    from financial.flow_ui import DeliveryComparisonDialog
    from financial.models import Event
    items=[dict(name=name,sku=sku,quantity=qty,price='500',vat_rate='.16',unit='Pieza')
           for name,sku,qty in [('Tijeras','TIJ','2'),('Discos Eastman','DIS','3'),('Guantes','GUA','5'),('Aceite','ACE','4')]]
    q=store.create_quote(client,items,dict(date='2026-09-01',valid_until='2026-12-31'))
    oid=store.get(Quote,q)['order_id']
    batch=store.create_delivery(oid,[dict(quote_id=q,item_index=i,quantity=n) for i,n in [(0,2),(2,1),(3,4)]],'2026-09-02')
    latest=store.create_quote(client,items,dict(date='2026-09-03',valid_until='2026-12-31',flow_mode='edit'),q,activate_revision=True)
    path=xml_factory();tree=ET.parse(path);item=tree.find('.//{http://www.sat.gob.mx/cfd/4}Concepto');item.set('NoIdentificacion','GUA');tree.write(path)
    invoice=store.import_xml(path,oid)[0];store.link_delivery_invoice(batch,invoice,'Factura de los productos recibidos.')
    before=store.all(Event);balance=store.delivery_comparison(oid,quote_id=latest)
    by_sku={r['reference']:r for r in balance['rows']}
    assert {k:r['remaining'] for k,r in by_sku.items()}==dict(TIJ=0,DIS=3,GUA=4,ACE=0)
    assert {k:r['delivered'] for k,r in by_sku.items()}==dict(TIJ=2,DIS=0,GUA=1,ACE=4)
    assert by_sku['GUA']['documented']==1
    assert balance['latest']==[store.get(Quote,latest)['folio']]
    node=next(n for n in board_model(store,oid)['nodes'] if n['id'].startswith('delivery_remaining_'))
    assert node['comparison_quote_id']==latest
    dialog=DeliveryComparisonDialog(None,store,oid,quote_id=node['comparison_quote_id'])
    assert dialog.rows.horizontalHeaderItem(4).text()=='Recibido acumulado'
    assert {r['reference']:r['remaining'] for r in dialog.data['rows']}==dict(TIJ=0,DIS=3,GUA=4,ACE=0)
    dialog.close();assert store.all(Event)==before
    second=store.create_delivery(oid,[dict(quote_id=latest,item_index=2,quantity=1)],'2026-09-04')
    assert next(r for r in store.delivery_comparison(oid)['rows'] if r['reference']=='GUA')['remaining']==3
    # Una recepción histórica conserva sus cantidades; el pendiente es acumulado.
    old=next(r for r in store.delivery_comparison(oid,batch)['rows'] if r['reference']=='GUA')
    assert old['delivered']==1 and old['delivered_total']==2 and old['remaining']==3
    store.void_delivery(second,'Se registró por error; conservar la primera recepción.')
    assert next(r for r in store.delivery_comparison(oid)['rows'] if r['reference']=='GUA')['remaining']==4


def test_pending_balance_keeps_split_quotes_with_same_sku_independent(store,quote):
    a=revision(store,quote,'split','2');b=revision(store,quote,'split','3');oid=store.get(Quote,quote)['order_id']
    first=store.create_delivery(oid,[dict(quote_id=a,item_index=0,quantity=1)],'2026-09-04')
    store.create_delivery(oid,[dict(quote_id=b,item_index=0,quantity=2)],'2026-09-05')
    overall=store.delivery_comparison(oid)
    assert len(overall['rows'])==2
    assert {r['quote_id']:(r['quoted'],r['delivered'],r['remaining']) for r in overall['rows']}=={a:(2,1,1),b:(3,2,1)}
    for q in (a,b):
        rows=store.delivery_comparison(oid,quote_id=q)['rows']
        assert len(rows)==1 and rows[0]['quote_id']==q and rows[0]['remaining']==1
    receipt=store.delivery_comparison(oid,first)
    assert len(receipt['rows'])==1 and receipt['rows'][0]['quoted']==2 and receipt['rows'][0]['remaining']==1


def test_pending_balance_never_counts_invoice_as_received(store,quote,xml_factory):
    oid=store.get(Quote,quote)['order_id'];store.import_xml(xml_factory(method='PUE'),oid)
    row=store.delivery_comparison(oid)['rows'][0]
    assert row['quoted']==2 and row['delivered']==0 and row['remaining']==2
