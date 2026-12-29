from copy import deepcopy
from pathlib import Path
import json
import sqlite3
import pytest
from financial.tracking_map import grouped_events,tracking_snapshot,map_model,archify_candidate,render_map,COMBINED
from financial.models import Quote,Invoice,Event,Order
from financial.validation import STATES
from financial.timeline import TimelineView


def event(ident,state,created,order=1,notes=''):
    return dict(id=ident,action=state,created=created,order_id=order,notes=notes)


def test_only_same_day_zero_to_one_is_grouped_and_source_is_immutable():
    rows=[event(1,STATES[0],'2026-10-25T08:00:00-06:00',notes='Cotización'),
          event(2,'Documento adjunto','2026-10-25T09:00:00-06:00'),
          event(3,STATES[1],'2026-10-25T10:00:00-06:00',notes='Envío')]
    before=deepcopy(rows);result=grouped_events(rows)
    assert rows==before and len(result)==2 and result[0]['source_ids']==[1,3]
    assert result[0]['action']==COMBINED and '08:00:00' in result[0]['notes'] and '10:00:00' in result[0]['notes']
    assert result[1]['action']=='Documento adjunto'


@pytest.mark.parametrize('rows',[
    [event(1,STATES[0],'2026-10-24T23:00:00-06:00'),event(2,STATES[1],'2026-10-25T00:00:00-06:00')],
    [event(1,STATES[0],'2026-10-25T08:00:00-06:00',1),event(2,STATES[1],'2026-10-25T09:00:00-06:00',2)],
    [event(1,STATES[0],'2026-10-25T08:00:00-06:00'),event(2,STATES[2],'2026-10-25T09:00:00-06:00'),event(3,STATES[1],'2026-10-25T10:00:00-06:00')],
    [event(1,STATES[1],'2026-10-25T08:00:00-06:00'),event(2,STATES[0],'2026-10-25T09:00:00-06:00')],
    [event(1,STATES[0],'sin fecha'),event(2,STATES[1],'sin fecha')]])
def test_different_day_other_order_and_intervening_state_are_never_merged(rows):
    assert len(grouped_events(rows))==len(rows)


def test_grouping_uses_mexico_day_even_if_utc_date_changes():
    rows=[event(1,STATES[0],'2026-10-25T23:00:00Z'),event(2,STATES[1],'2026-10-26T01:00:00Z')]
    assert grouped_events(rows)[0]['source_ids']==[1,2]


def test_repeated_pairs_stay_distinct():
    rows=[event(i,STATES[(i-1)%2],f'2026-10-25T0{i}:00:00-06:00') for i in range(1,5)]
    result=grouped_events(rows)
    assert [e['source_ids'] for e in result]==[[1,2],[3,4]]


def test_model_shows_all_quotes_real_revision_parent_invoices_and_complements(store,client,quote,xml_factory):
    q=store.get(Quote,quote);oid=q['order_id']
    revision=store.create_quote(client,q['items'],dict(date='25-10-2026',valid_until='31-12-2026'),quote)
    inv,_=store.import_xml(xml_factory(),oid);uid=store.get(Invoice,inv)['uuid']
    rep,_=store.import_xml(xml_factory(kind='P',subtotal='0',total='0',vat='0',isr='0',docs=[dict(uuid=uid,amount='100',before='1147.50',after='1047.50',date='2026-09-15')]))
    store.apply_rep(rep)
    before=store.all(Event);data=tracking_snapshot(store);model=map_model(data);nodes={n['id']:n for n in model['nodes']}
    assert nodes['quote_'+str(revision)]['parent']=='quote_'+str(quote)
    assert nodes[f'o{oid}_invoice_{inv}']['parent']=='order_'+str(oid)
    assert nodes[f'o{oid}_invoice_{rep}']['parent']==f'o{oid}_invoice_{inv}'
    assert [n for n in nodes.values() if n['kind']=='payment'] and 'No representa otro cobro' in nodes[f'o{oid}_invoice_{rep}']['detail']
    assert store.all(Event)==before and not data['fulfillment'][oid]['has_deliveries']


def test_quote_creation_and_sent_become_one_visual_node_but_keep_both_database_events(store,quote):
    oid=store.get(Quote,quote)['order_id'];store.update_order(oid,dict(state=STATES[1]))
    before=store.all(Event);model=map_model(tracking_snapshot(store));matching=[n for n in model['nodes'] if n.get('source_ids')]
    combined=next(n for n in matching if COMBINED in n['title'])
    assert combined['id']=='quote_'+str(quote) and len(combined['source_ids'])==2 and model['grouped_count']==1
    assert len({i for n in matching for i in n['source_ids']})==len([e for e in before if e['order_id']==oid])
    assert store.all(Event)==before and store.get(Order,oid)['state']==STATES[1]


def test_same_grouping_in_legacy_graph_only_changes_presentation(app,store,quote):
    oid=store.get(Quote,quote)['order_id'];store.update_order(oid,dict(state=STATES[1]));graph=store.order_graph(oid)
    view=TimelineView(graph);ids=[e['id'] for e in graph['events']]
    assert view.nodes['event:'+str(ids[0])] is view.nodes['event:'+str(ids[1])]
    assert len(store.history(oid))==2 and COMBINED in view.nodes['event:'+str(ids[0])].toolTip()
    view.close()


def test_search_cancellation_and_empty_map_do_not_hide_data_in_sql(store,client,quote):
    oid=store.get(Quote,quote)['order_id'];data=tracking_snapshot(store)
    assert map_model(data,order_id=oid)['order_count']==1
    assert map_model(data,search='no existe')['order_count']==0
    assert archify_candidate(map_model(data,search='no existe'))['nodes'][1]['id']=='empty'
    store.update_order(oid,dict(state='D. Cotización cancelada'));data=tracking_snapshot(store)
    assert map_model(data)['order_count']==1 and map_model(data,include_cancelled=False)['order_count']==0
    assert len(store.all(Quote))==1


def test_render_with_real_archify_escapes_html_and_has_all_source_ids(store,quote,tmp_path):
    data=tracking_snapshot(store);model=map_model(data);node=next(n for n in model['nodes'] if n['kind']=='quote')
    node['title']='Producto <script>alert("x")</script> & revisión'
    path=render_map(model,tmp_path/'render','tree');text=path.read_text()
    assert '&lt;script&gt;' in text and '<script>alert("x")</script>' not in text
    assert all('data-node-id="'+n['id']+'"' in text for n in model['nodes'])
    assert 'Archify' in text and path.stat().st_mode&0o777==0o600


def test_timeline_refuses_undated_instead_of_inventing_a_date():
    with pytest.raises(ValueError,match='fecha'):archify_candidate(dict(nodes=[],order_count=0),'timeline')


def test_timeline_says_dates_are_day_positions_and_retains_order_lanes(store,quote):
    model=map_model(tracking_snapshot(store));candidate=archify_candidate(model,'timeline')
    assert candidate['meta']['timezone']=='America/Mexico_City'
    assert candidate['events'][0]['at'].endswith('T00:00:00-06:00') and 'no es la hora' in candidate['events'][0]['detail']
    assert candidate['lanes'][0]['id'].startswith('order_')
    assert {e['id'] for e in candidate['events']}=={n['id'] for n in model['nodes'] if n['kind']!='order' and n['date']}


def test_cyclic_legacy_relationships_fail_explicitly():
    nodes=[dict(id='a',parent='b',kind='quote',title='a',date='',detail='',order_id=1),dict(id='b',parent='a',kind='quote',title='b',date='',detail='',order_id=1)]
    with pytest.raises(ValueError,match='cíclicas'):archify_candidate(dict(nodes=nodes,order_count=1))


def test_timeline_renderer_uses_spanish_full_dates(store,quote,tmp_path):
    model=map_model(tracking_snapshot(store));path=render_map(model,tmp_path/'timeline','timeline')
    text=path.read_text();from financial.validation import display_date
    for node in model['nodes']:
        if node['date']:assert display_date(node['date']) in text
    import re
    visible=re.findall(r'<text[^>]*class="[^"]*tl-tick[^>]*>(.*?)</text>',text)
    assert all(re.fullmatch(r'\d{2}-\d{2}-\d{4}',label) for label in visible)


def test_hide_auxiliary_only_changes_visual_projection(store,quote,tmp_path):
    model=map_model(tracking_snapshot(store));model['nodes'].append(dict(id='aux',parent=model['nodes'][0]['id'],kind='history',title='Dato auxiliar',date='2026-09-01',detail='Conservar',order_id=model['nodes'][0]['order_id']))
    before=deepcopy(model);brief=render_map(model,tmp_path/'brief',full_history=False).read_text()
    complete=render_map(model,tmp_path/'full',full_history=True).read_text()
    assert 'data-node-id="aux"' not in brief and 'data-node-id="aux"' in complete and model==before
