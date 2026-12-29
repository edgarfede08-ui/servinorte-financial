from pathlib import Path
from financial.models import Quote,Event,Delivery
from financial.timeline_board import board_model,archify_board_layout
from financial.validation import STATES

BASE=Path(__file__).resolve().parents[1]


def test_delivery_badges_do_not_interrupt_invoice_flow_or_modify_records(store,quote,xml_factory,tmp_path):
    oid=store.get(Quote,quote)['order_id'];inv=store.import_xml(xml_factory(),oid)[0]
    ids=[store.create_delivery(oid,[dict(quote_id=quote,item_index=0,quantity=1)],date,invoice_ids=[inv] if index==0 else []) for index,date in enumerate(('28-10-2026','29-10-2026'))]
    before=[store.all(Event),store.all(Delivery)];model=board_model(store,oid)
    badges=[n for n in model['nodes'] if n['kind']=='delivery_status'];assert {n['record_id'] for n in badges}==set(ids)
    layout=archify_board_layout(model,tmp_path,BASE)
    for badge in badges:
        card=next(n for n in model['nodes'] if n['id']==badge['parent'])
        assert card['kind']=='delivery' and 'folio:' in card['title'] and 'VER' in card['formats']
        assert not any(n['parent']==badge['id'] for n in model['nodes'])
        assert dict(source=card['id'],target=badge['id'],kind='annotation') in model['edges']
        pos=layout['positions'];assert pos[badge['id']]['x']+122==pos[card['id']]['x']+155
        assert pos[badge['id']]['y']+80<pos[card['id']]['y']
    assert next(n for n in model['nodes'] if n['kind']=='invoice')['parent']=='delivery_'+str(ids[0])
    assert [store.all(Event),store.all(Delivery)]==before


def test_delivered_state_is_folded_into_the_corresponding_delivery(store,quote):
    oid=store.get(Quote,quote)['order_id'];ident=store.create_delivery(oid,[dict(quote_id=quote,item_index=0,quantity=2)],'28-10-2026')
    with store.transaction() as s:s.add(Event(order_id=oid,action=STATES[3],notes='Confirmada Entrega #'+str(ident)))
    before=store.all(Event);model=board_model(store,oid)
    assert not any(n['kind']=='state' and n['title']==STATES[3] for n in model['nodes'])
    badge=next(n for n in model['nodes'] if n['kind']=='delivery_status')
    assert badge['record_id']==ident and badge['date']=='2026-10-28'
    assert next(e['id'] for e in before if e['action']==STATES[3]) in badge['source_ids']
    assert store.all(Event)==before


def test_unidentified_history_stays_general_without_overlapping_portal_bubble(store,quote,xml_factory,tmp_path):
    oid=store.get(Quote,quote)['order_id'];store.import_xml(xml_factory(),oid);store.import_xml(xml_factory(),oid)
    with store.transaction() as s:
        for state in (STATES[3],STATES[4]):s.add(Event(order_id=oid,action=state,notes='Registro histórico general'))
    model=board_model(store,oid);badges=[n for n in model['nodes'] if n.get('bubble')]
    assert len(badges)==2 and all(n['record_type']=='order' for n in badges)
    layout=archify_board_layout(model,tmp_path,BASE);a,b=[layout['positions'][n['id']] for n in badges]
    assert a['y']+80<=b['y'] or b['y']+80<=a['y']
    assert not store.all(Delivery)
