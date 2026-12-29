"""Proyección visual de seguimiento. No escribe en SQL ni cambia la bitácora."""
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import os
import shutil
import subprocess
from .activity_calendar import local_day
from .models import Quote, Invoice, InvoiceDocument, Payment, Event, Delivery, DeliveryInvoice, InvoiceDue, Correction, InvoiceProgress,QuoteFlow,OperationDocument
from .validation import STATES, display_date, display_dates_text, cash

COMBINED = '0-1. Cotización generada y enviada el mismo día'
TITLES = dict(order='Operación', quote='Cotización', revision='Recotización', state='Estado',
              invoice='Factura', rep='Complemento', payment='Cobro / pago', delivery='Entrega',
              expected='Pago estimado', correction='Corrección', history='Bitácora', reference='Vínculo')
TITLES['billing']='Facturación'
TITLES.update(purchase_order='OC del cliente',delivery_assumed='Entrega asumida',delivery_pending='Entrega pendiente',payment_documented='Pago del XML',lifecycle='Seguimiento')


def event_sort(row):
    try:
        value = datetime.fromisoformat(str(row.get('created','')).replace('Z', '+00:00'))
        if value.tzinfo is None: value = value.replace(tzinfo=ZoneInfo('America/Mexico_City'))
        return value.timestamp(), row['id']
    except (ValueError, KeyError): return float('inf'), row.get('id', 0)


def grouped_events(events):
    """Une solo transiciones 0→1 contiguas en la secuencia de estados de una orden.
    La bitácora de entrada permanece intacta; cada proyección conserva sus IDs.
    """
    ordered = sorted(events, key=event_sort); states = defaultdict(list); pairs = {}; consumed = set()
    for event in ordered:
        if event['action'] in STATES: states[event.get('order_id')].append(event)
    for sequence in states.values():
        for first, second in zip(sequence, sequence[1:]):
            if first['action'] == STATES[0] and second['action'] == STATES[1] and local_day(first['created']) and local_day(first['created']) == local_day(second['created']):
                pairs[first['id']] = second; consumed.add(second['id'])
    result = []
    for event in ordered:
        if event['id'] in consumed: continue
        second = pairs.get(event['id']); row = dict(event); row['source_ids'] = [event['id']]
        if second:
            row.update(action=COMBINED, source_ids=[event['id'], second['id']],
                notes='\n\n'.join(display_dates_text(e['created'])+' · '+e['action']+'\n'+e['notes'] for e in (event,second)))
        result.append(row)
    return result


def tracking_snapshot(store):
    """Lecturas en una transacción para que el mapa no mezcle cambios concurrentes."""
    from sqlalchemy import select
    from .service import record
    from .models import Order, Client
    with store.sessions() as session:
        session.connection().exec_driver_sql('BEGIN')
        data = {model.__name__: [record(x) for x in session.scalars(select(model))] for model in
                (Order, Client, Quote, Invoice, InvoiceDocument, Payment, Event, Delivery, DeliveryInvoice, InvoiceDue, Correction, InvoiceProgress,QuoteFlow,OperationDocument)}
        # Incluye cantidades y aplicaciones por factura desde la misma vista SQL.
        data['fulfillment'] = store._fulfillment_snapshot(session)
    return data


def map_model(data, order_id=None, search='', include_cancelled=True):
    from .service import normalize
    clients = {c['id']: c for c in data['Client']}; orders = data['Order']; raw_events = data['Event']
    quotes = data['Quote']; invoices = data['Invoice']; payments = data['Payment']; fulfillment = data['fulfillment']
    token = normalize(search).strip(); all_nodes = []; grouped_count = 0
    def add(ident, parent, kind, title, dated='', detail='', order=None, **meta):
        if len(str(dated))>10:detail='Registro: '+str(dated)+'\n'+detail
        row = dict(id=ident,parent=parent,kind=kind,title=title,date=local_day(dated),
                   detail=display_dates_text(detail),order_id=order,**meta)
        all_nodes.append(row); return row
    selected = []
    for order in orders:
        oid = order['id']; client = clients.get(order['client_id'], {})
        if order_id is not None and oid != order_id: continue
        if not include_cancelled and order['state'].startswith('D.'): continue
        order_quotes = [q for q in quotes if q['order_id']==oid]
        own_invoices = [i for i in invoices if i['order_id']==oid]
        haystack = ' '.join([str(order), str(client), *(str(q) for q in order_quotes), *(str(i) for i in own_invoices)])
        if token and not all(t in normalize(haystack) for t in token.split()): continue
        selected.append((order,client,order_quotes,own_invoices))
    selected.sort(key=lambda item:(local_day(item[0]['created']) or '9999',item[0]['id']))
    for order,client,order_quotes,own_invoices in selected:
        oid=order['id']; root='order_'+str(oid); own_events=[e for e in raw_events if e['order_id']==oid]
        grouped=grouped_events(own_events); used=set(); node_by_quote={}; data_f=fulfillment[oid]
        add(root,None,'order',order['code'],order['created'],
            client.get('name','')+'\n'+order['concept']+'\nEstado general: '+order['state']+'\nEntrega: '+data_f['delivery_status']+'\nCobro: '+data_f['collection_status'],oid,
            client=client.get('name',''),record_type='order',record_id=oid)
        for q in sorted(order_quotes,key=lambda row:row['id']):
            event = next((e for e in grouped if e['action'] in (STATES[0],COMBINED,'Revisión de cotización') and e['notes'].startswith(q['folio']+'.')),None)
            # Una agrupación conserva dos entradas con marcas de tiempo delante de las notas.
            if not event:
                event=next((e for e in grouped if e['action']==COMBINED and any(raw['id'] in e['source_ids'] and raw['notes'].startswith(q['folio']+'.') for raw in own_events)),None)
            if event:used.update(event['source_ids'])
            title=('Recotización ' if q['parent_id'] else 'Cotización ')+q['folio']
            if event and event['action']==COMBINED:title=COMBINED+' · '+q['folio'];grouped_count+=1
            ident='quote_'+str(q['id']);node_by_quote[q['id']]=ident
            parent='quote_'+str(q['parent_id']) if q['parent_id'] in {p['id'] for p in order_quotes} else root
            add(ident,parent,'revision' if q['parent_id'] else 'quote',title,event['created'] if event else q['date'],
                'Fecha del documento: '+display_date(q['date'])+'\n'+cash(q['total'],q['currency'])+'\n'+('Vigente' if q['accepted'] else 'Revisión / alternativa')+'\n'+q['notes']+('\n\n'+event['notes'] if event else '\nSin sello de generación en bitácora; se usa la fecha del documento.'),oid,
                record_type='quote',record_id=q['id'],source_ids=event['source_ids'] if event else [])
        for event in grouped:
            if set(event['source_ids']) & used:continue
            if event['action']==COMBINED:grouped_count+=1
            add('event_'+str(event['id']),root,'state' if event['action'] in STATES or event['action']==COMBINED else 'history',
                event['action'],event['created'],event['notes'],oid,record_type='event',record_id=event['id'],source_ids=event['source_ids'])
        docs=defaultdict(list)
        for d in data['InvoiceDocument']:docs[d['invoice_id']].append(d)
        applicable=list(own_invoices)
        for rep in invoices:
            if rep['kind']=='P' and rep not in applicable and any(doc.get('invoice_uuid') in {i['uuid'] for i in own_invoices} for doc in rep['data'].get('payments',[])):applicable.append(rep)
        inv_by_uuid={i['uuid']:i for i in applicable}
        for inv in applicable:
            is_rep=inv['kind']=='P';kind='rep' if is_rep else 'invoice';ident=f'o{oid}_invoice_{inv["id"]}'
            loaded=min((local_day(d['created']) for d in docs[inv['id']] if local_day(d['created'])),default='')
            title=('Complemento ' if is_rep else 'Nota de crédito ' if inv['kind']=='E' else 'Factura ')+(inv['folio'] or inv['uuid'][:8])
            state=next((i for i in data_f['invoices'] if i['id']==inv['id']),None)
            detail=inv['uuid']+'\n'+inv['direction']+' · '+('Vigente' if inv['active'] else 'Excluido / sustituido')+'\nEmisión: '+display_date(inv['date'])
            detail+='\n'+('Carga: '+display_date(loaded) if loaded else 'Sin fecha de carga; la posición usa la emisión.')
            if not is_rep: detail+='\nTotal neto: '+cash(inv['total'],inv['currency'])
            if state:detail+='\nRecibido: '+cash(state['received'],inv['currency'])+' · Saldo CFDI: '+cash(state['balance'],inv['currency'])+'\n'+state['rep_status']
            if is_rep:detail+='\nNo representa otro cobro. Ver relaciones por UUID y pagos registrados.\n'+'\n'.join(display_dates_text(str(d)) for d in inv['data'].get('payments',[]))
            # Un REP de varias facturas depende de la orden; sus referencias son hijos.
            related=[inv_by_uuid[d['invoice_uuid']] for d in inv['data'].get('payments',[]) if d.get('invoice_uuid') in inv_by_uuid]
            unique={i['id'] for i in related}
            parent=f'o{oid}_invoice_{next(iter(unique))}' if is_rep and len(unique)==1 else root
            add(ident,parent,kind,title,loaded or inv['date'],detail,oid,record_type='invoice',record_id=inv['id'])
            if is_rep and len(unique)>1:
                for target in sorted(unique):
                    add(f'o{oid}_rep_{inv["id"]}_ref_{target}',ident,'reference','Factura relacionada · '+next(i['uuid'][:8] for i in related if i['id']==target),loaded or inv['date'],
                        'Referencia de este complemento. El importe cobrado solo se contabiliza en Cobros y pagos.',oid,record_type='invoice',record_id=target)
        applicable_ids={i['id'] for i in applicable}
        for pay in payments:
            if pay['order_id']!=oid and pay['invoice_id'] not in applicable_ids:continue
            parent=f'o{oid}_invoice_{pay["invoice_id"]}' if pay['invoice_id'] in applicable_ids else root
            inv=next((i for i in applicable if i['id']==pay['invoice_id']),None);currency=inv['currency'] if inv else order['currency']
            payment_label=('Pago a proveedor' if inv and inv['direction']=='Recibida' else 'Cobro')+(' confirmado' if pay['active'] else ' anulado')
            add(f'o{oid}_payment_{pay["id"]}',parent,'payment',payment_label+' · '+cash(pay['amount'],currency),pay['date'],
                'Medio: '+pay['bank']+'\nMovimiento: '+pay['movement']+'\n'+pay['notes']+'\n'+('REP #'+str(pay['complement_id']) if pay['complement_id'] else 'Sin complemento asignado'),oid,record_type='payment',record_id=pay['id'])
        for batch in data_f['deliveries']:
            add('delivery_'+str(batch['id']),root,'delivery','Entrega #'+str(batch['id'])+' · '+batch['state'],batch['date'],batch['concepts']+'\n'+batch['notes']+'\nCFDI: '+batch['invoice_uuids'],oid,record_type='delivery',record_id=batch['id'])
            for inv_id in batch['invoice_ids']:
                if inv_id in applicable_ids:
                    add(f'o{oid}_delivery_{batch["id"]}_ref_{inv_id}',f'o{oid}_invoice_{inv_id}','reference','Entrega relacionada #'+str(batch['id']),batch['date'],
                        batch['concepts']+'\nReferencia a la misma entrega registrada; no duplica cantidades.',oid,record_type='delivery',record_id=batch['id'])
        for due in data_f['dues']:
            if not due['invoice_active'] or order['state'].startswith('D.'):continue
            ident='due_'+str(due['id'])
            add(ident,f'o{oid}_invoice_{due["invoice_id"]}','expected' if due['balance'] else 'reference',('Pago estimado · '+cash(due['balance'],due['currency'])) if due['balance'] else 'Vencimiento cubierto',due['due_date'],
                due['uuid']+'\n'+due.get('product_summary','')+'\n'+due.get('receipt_summary','')+'\n'+due['notes']+('\nPrevisión pendiente: no confirma dinero recibido.' if due['balance'] else '\nCubierto con cobros registrados; esta referencia no crea otro ingreso.'),oid,record_type='due',record_id=due['id'])
            for batch_id in sorted({p['delivery_id'] for p in due.get('products',[])}):
                add(f'due_{due["id"]}_delivery_{batch_id}',ident,'reference','Productos de recepción #'+str(batch_id),due['due_date'],
                    due['product_summary'],oid,record_type='delivery',record_id=batch_id)
            for payment in due.get('assigned_payments',[]):
                add(f'due_{due["id"]}_payment_{payment["payment_id"]}',ident,'reference','Cobro asignado · '+cash(payment['amount'],due['currency']),payment['date'],
                    'Referencia al cobro #'+str(payment['payment_id'])+'. No duplica dinero.',oid,record_type='payment',record_id=payment['payment_id'])
        for correction in data['Correction']:
            if correction['original_id'] not in applicable_ids and correction['replacement_id'] not in applicable_ids:continue
            old=next((i for i in invoices if i['id']==correction['original_id']),None);new=next((i for i in invoices if i['id']==correction['replacement_id']),None)
            parent=f'o{oid}_invoice_{old["id"]}' if old and old['id'] in applicable_ids else root
            add(f'o{oid}_correction_{correction["id"]}',parent,'correction','Corrección · '+correction['status'],correction['created'],
                (old['uuid'] if old else '')+'\n→ '+(new['uuid'] if new else '')+'\n'+correction['reason'],oid,record_type='invoice',record_id=correction['replacement_id'])
    by_id={n['id']:n for n in all_nodes}
    for node in all_nodes:
        if node['parent'] and node['parent'] not in by_id:node['parent']='order_'+str(node['order_id']);node['detail']+='\nOrigen fuera de esta vista; se muestra bajo su orden.'
    return dict(nodes=all_nodes,order_count=len(selected),grouped_count=grouped_count,
                source_event_count=sum(1 for e in raw_events if e['order_id'] in {o[0]['id'] for o in selected}))


def archify_candidate(model, mode='tree', output='mapa.html'):
    nodes=model['nodes'];lookup={n['id']:n for n in nodes}
    meta=dict(title='SERVINORTE · Mapa de cotizaciones' if mode=='tree' else 'SERVINORTE · Cronología',
              locale='es',output=output,quality_profile='showcase')
    if mode=='timeline':
        meta.update(evidence='observed',timezone='America/Mexico_City')
        events=[]
        for n in nodes:
            if n['kind']=='order' or not n['date']:continue
            events.append(dict(id=n['id'],at=datetime.fromisoformat(n['date']).replace(tzinfo=ZoneInfo('America/Mexico_City')).isoformat(timespec='seconds'),title=n['title'],
                detail=TITLES[n['kind']]+' · '+display_date(n['date'])+'\n'+n['detail']+'\nEje por día: la hora 00:00 solo sitúa la fecha, no es la hora del movimiento.',
                lane='order_'+str(n['order_id']),kind='change' if n['kind'] in ('state','revision') else 'alert' if n['kind']=='correction' else 'default'))
        if not events:raise ValueError('No hay movimientos con fecha para construir la cronología.')
        return dict(schema_version=1,diagram_type='timeline',meta=meta,layout=dict(width=1100,breaks='auto'),
                    lanes=[dict(id=n['id'],label=n['title']) for n in nodes if n['kind']=='order'],events=events)
    # Cada parentesco es una relación registrada, no una inferencia de producto/factura.
    children=defaultdict(list)
    for n in nodes:children[n['parent']].append(n)
    ordered=[]
    seen=set();stack=list(reversed(sorted(children[None],key=lambda x:(x['date'] or '9999',x['id']))))
    while stack:
        n=stack.pop()
        if n['id'] in seen:continue
        seen.add(n['id']);ordered.append(n)
        stack.extend(reversed(sorted(children[n['id']],key=lambda x:(x['date'] or '9999',x['id']))))
    if len(ordered)!=len(nodes):raise ValueError('Hay relaciones cíclicas en el seguimiento. Revisa Diagnóstico antes de generar el mapa.')
    projected=[dict(id='servinorte',label='SERVINORTE',sublabel=f'{model["order_count"]} operaciones · fechas por rama')]
    for n in ordered:
        projected.append(dict(id=n['id'],parent=n['parent'] or 'servinorte',label=n['title'],
            sublabel=(display_date(n['date'])+' · ' if n['date'] else 'Fecha pendiente · ')+TITLES[n['kind']]))
    if not nodes:projected.append(dict(id='empty',parent='servinorte',label='Sin coincidencias',sublabel='Prueba otra orden o búsqueda.'))
    return dict(schema_version=1,diagram_type='tree',meta=meta,
                layout=dict(direction='right',nodeW=170,nodeMaxW=230,gapX=40,gapY=28),nodes=projected)


def node_runtime():
    candidates=[os.environ.get('SERVINORTE_NODE',''),shutil.which('node') or '',
                str(Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node')]
    for value in candidates:
        if value and Path(value).is_file() and os.access(value,os.X_OK):return value
    raise ValueError('No se encuentra Node.js 18 o posterior para Archify. Define SERVINORTE_NODE o instala Node.js.')


def render_map(model, folder, mode='tree', base=None, full_history=True):
    base=Path(base or Path(__file__).resolve().parents[1]);folder=Path(folder);folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    visible={**model,'nodes':[n for n in model['nodes'] if full_history or n['kind']!='history']}
    candidate=archify_candidate(visible,mode);source=folder/'candidate.json';source.write_text(json.dumps(candidate,ensure_ascii=False),encoding='utf-8');source.chmod(0o600)
    renderer=base/f'vendor/archify/archify/renderers/{mode}/render-{mode}.mjs';html=folder/'mapa.html'
    command=[node_runtime(),str(renderer),str(source.resolve()),str(html.resolve())]
    process=subprocess.run(command,cwd=folder,capture_output=True,text=True,timeout=60,
                           env={**os.environ,'ARCHIFY_QUALITY_PROFILE':'showcase'})
    if process.returncode:raise ValueError('Archify no pudo generar el mapa: '+(process.stderr or process.stdout)[-2400:])
    html.chmod(0o600)
    return html
