"""Indicadores de recepción fuera del flujo principal; no modifican entregas."""
import re
from .validation import STATES,display_date


def apply_delivery_bubbles(data,result,anchor):
    nodes=result['nodes'];oid=nodes[0]['order_id']
    batches={b['id']:b for b in data['fulfillment'][oid]['deliveries'] if b['active']}
    cards={n['record_id']:n for n in nodes if n['kind']=='delivery' and n['record_id'] in batches}
    historical=[n for n in nodes if n['kind']=='state' and n['title']==STATES[3]]
    groups={}
    for event in historical:
        explicit={int(i) for i in re.findall(r'entrega\s*#\s*(\d+)\b',event['detail'],re.I)}
        matches=explicit.intersection(cards)
        dated={i for i,b in batches.items() if b['date']==event['date'] and i in cards}
        ident=next(iter(matches)) if len(matches)==1 else next(iter(dated)) if not explicit and len(dated)==1 else next(iter(cards)) if not explicit and len(cards)==1 else None
        groups.setdefault(ident,[]).append(event)
    nodes[:]=[n for n in nodes if n not in historical]
    for ident in sorted(set(cards)|set(groups),key=lambda i:-1 if i is None else i):
        events=groups.get(ident,[]);batch=batches.get(ident)
        dated=batch['date'] if batch else events[0]['date']
        detail=('Recepción registrada: entrega #'+str(ident)+'.\nFecha real: '+display_date(dated)+'\n'+batch['concepts']+
            '\nConfirma solo las cantidades de esta recepción; el resto del pedido conserva su seguimiento.') if batch else (
            'Estado histórico general de mercancía entregada. No identifica una recepción concreta.\nNo se inventan cantidades, fecha real ni correspondencia con una entrega.')
        if events:detail+='\n\nRegistros conservados:\n'+'\n\n'.join(display_date(e['date'])+' · '+e['detail'] for e in events)
        if batch and not cards[ident].get('delivery_folio'):cards[ident].update(title='Entrega #'+str(ident)+' · Entregada',status='Entregada')
        nodes.append(dict(id='delivery_status_'+str(oid)+'_'+('general' if ident is None else str(ident)),
            parent=cards[ident]['id'] if batch else anchor,kind='delivery_status',bubble=True,title='Mercancía entregada',
            date=dated,order_id=oid,record_type='delivery' if batch else 'order',record_id=ident if batch else oid,
            status='Recepción registrada' if batch else 'Estado general',amount='',formats=[],
            source_ids=[sid for e in events for sid in e.get('source_ids',[])],
            caption=('Entrega #'+str(ident)+' · '+display_date(dated)) if batch else 'Registro: '+display_date(dated)+' · Entrega por identificar',detail=detail))
