"""Proyección de fuentes reales y geometría Archify para el lienzo nativo."""
from copy import deepcopy
from pathlib import Path
import json,subprocess,os
from sqlalchemy import select
from .models import (Quote,Order,Invoice,Payment,Delivery,InvoiceDue,Event,Attachment,
    TimelineReference,AdministrativeReceipt,CustomerPurchaseOrder,QuoteFlow)
from .tracking_map import tracking_snapshot,map_model,archify_candidate,node_runtime,TITLES
from .validation import required,cash,display_date
from .activity_calendar import local_day
from decimal import Decimal,InvalidOperation

SOURCE_MODELS=dict(order=Order,quote=Quote,invoice=Invoice,payment=Payment,delivery=Delivery,due=InvoiceDue,purchase_order=CustomerPurchaseOrder)


def recent_board_entries(store):
    """Identifica siempre la orden y sus palabras clave, aunque no tenga PDF cotizado."""
    orders={o['id']:o for o in store.orders()};entries=[];covered=set()
    invoices_by_order={}
    for invoice in store.all(Invoice):
        if invoice.get('order_id'):
            invoices_by_order.setdefault(invoice['order_id'],[]).append(invoice)
    def invoice_search(order_id):
        invoices=invoices_by_order.get(order_id,[])
        return ' '.join(str(value or '') for invoice in invoices for value in (invoice.get('folio'),invoice.get('uuid')))
    def activity_key(entry):
        return str(entry.get('created') or entry.get('date') or '')
    from .flow_logic import quote_branches
    all_quotes=store.all(Quote);flow_rows=store.all(QuoteFlow);meta={f['quote_id']:f for f in flow_rows}
    latest_ids={rows[-1]['id'] for rows in quote_branches(all_quotes,flow_rows).values()}
    for quote in all_quotes:
        if quote['id'] not in latest_ids:continue
        order=orders.get(quote['order_id'])
        if not order:continue
        name=meta.get(quote['id'],{}).get('nickname',order['concept']).strip() or ', '.join(i.get('name','') for i in quote['items'][:3]) or 'Sin nombre'
        entries.append(dict(quote,entry_key='quote:'+str(quote['id']),quote_id=quote['id'],order_code=order['code'],display_name=name,
            invoice_search=invoice_search(order['id']),activity_date=activity_key(quote) or activity_key(order)))
        covered.add(order['id'])
    for order in orders.values():
        if order['id'] in covered:continue
        entries.append(dict(id=None,quote_id=None,entry_key='order:'+str(order['id']),order_id=order['id'],order_code=order['code'],
            display_name=order['concept'].strip() or 'Sin nombre',folio='Sin cotización PDF registrada',date=local_day(order['created']),
            currency=order['currency'],total=order['total'],client_snapshot=dict(name=order['client']),
            invoice_search=invoice_search(order['id']),activity_date=activity_key(order)))
    return sorted(entries,key=lambda r:r.get('activity_date',''),reverse=True)


def invoice_product_lines(invoice):
    lines=[]
    for item in invoice['data'].get('items',[]):
        qty=str(item.get('Cantidad','')).strip()
        try:qty=format(Decimal(qty).normalize(),'f')
        except (InvalidOperation,ValueError):pass
        unit=str(item.get('Unidad','')).strip()
        if unit.casefold() in ('uno','unidad','pieza','piezas'):unit=''
        quantity=' '.join(x for x in (qty,unit) if x)
        lines.append((quantity+' · ' if quantity else '')+str(item.get('Descripcion') or 'Descripción no registrada'))
    return lines


def source_order(store,kind,ident,session):
    model=SOURCE_MODELS.get(kind);obj=session.get(model,ident) if model else None
    if not obj:raise ValueError('El registro ya no existe.')
    if kind=='order':return obj.id
    if kind=='due':return session.get(Invoice,obj.invoice_id).order_id
    if kind=='invoice' and obj.kind=='P':
        ids={i.order_id for i in session.scalars(select(Invoice)) if i.uuid in {d['invoice_uuid'] for d in obj.data.get('payments',[])} and i.order_id}
        return ids
    return obj.order_id


def add_board_note(store,order_id,kind,ident,text):
    text=required(text,'Nota')
    if len(text)>4000:raise ValueError('La nota admite hasta 4000 caracteres.')
    with store.transaction() as s:
        owner=source_order(store,kind,ident,s)
        matches=order_id in owner if isinstance(owner,set) else order_id==owner
        if not matches:raise ValueError('La nota debe corresponder a esta operación.')
        s.add(Event(order_id=order_id,action='Nota en el mapa',notes=json.dumps(dict(kind=kind,id=ident,text=text),ensure_ascii=False)))


def add_board_reference(store,order_id,source_type,source_id,target_type,target_id,notes):
    notes=required(notes,'Motivo de la referencia')
    if (source_type,source_id)==(target_type,target_id):raise ValueError('Selecciona dos registros distintos.')
    with store.transaction() as s:
        s.connection().exec_driver_sql('BEGIN IMMEDIATE')
        owner=source_order(store,source_type,source_id,s);target=source_order(store,target_type,target_id,s)
        matches=order_id in owner if isinstance(owner,set) else order_id==owner
        if not matches:raise ValueError('El origen no pertenece a esta operación.')
        targets=target if isinstance(target,set) else {target}
        original=s.get(Order,order_id)
        if not targets or not all((o:=s.get(Order,t)) and o.client_id==original.client_id and o.currency==original.currency for t in targets):
            raise ValueError('Relaciona registros del mismo cliente y moneda. Los CFDI sin operación deben vincularse primero.')
        link=TimelineReference(order_id=order_id,source_type=source_type,source_id=source_id,target_type=target_type,target_id=target_id,notes=notes)
        s.add(link);s.flush()
        s.add(Event(order_id=order_id,action='Referencia visual añadida',notes=f'Referencia #{link.id}: {source_type} #{source_id} → {target_type} #{target_id}. {notes}. No modifica saldos ni relaciones fiscales.'))
        return link.id


def board_model(store,order_id,history=False):
    data=tracking_snapshot(store);result=map_model(data,order_id=order_id)
    notes=[e for e in data['Event'] if e['order_id']==order_id and e['action']=='Nota en el mapa']
    note_ids={e['id'] for e in notes};nodes=[]
    for node in result['nodes']:
        if node['kind']=='history' and (not history or node['record_id'] in note_ids):continue
        if node['kind']=='reference' and node['record_type']!='due':continue
        nodes.append(deepcopy(node))
    result['nodes']=nodes;by_id={n['id']:n for n in nodes};root='order_'+str(order_id)
    if root not in by_id:return dict(result,edges=[],engine='Archify')
    sources={kind:{r['id']:r for r in data[model.__name__]} for kind,model in SOURCE_MODELS.items() if model.__name__ in data}
    sources['due']={r['id']:r for r in data['fulfillment'][order_id]['dues']}
    sources['delivery']={r['id']:r for r in data['fulfillment'][order_id]['deliveries']}
    progress={r['id']:r for r in data['fulfillment'][order_id]['invoices']}
    accepted=[q for q in data['Quote'] if q['order_id']==order_id and q['accepted']]
    anchor='quote_'+str(accepted[0]['id']) if len(accepted)==1 else root
    lookup={(n['record_type'],n['record_id']):n['id'] for n in nodes}
    invoice_docs={}
    for doc in data['InvoiceDocument']:invoice_docs.setdefault(doc['invoice_id'],[]).append(doc)
    receipts={r['payment_id']:r for r in store.all(AdministrativeReceipt)}
    for node in nodes:
        kind=node['record_type'];record=sources.get(kind,{}).get(node['record_id'],{})
        node['formats']=[];node['caption']='';node['amount']='';node['status']=''
        if kind=='quote':
            node['formats']=['PDF'];node['amount']=cash(record['total'],record['currency']);node['caption']=' · '.join(x for x in (sources['order'][order_id]['concept'],record['client_snapshot']['name']) if x)
            node['status']='Vigente' if record['accepted'] else 'Revisión / alternativa'
        elif kind=='invoice':
            node['formats']=sorted({d['kind'] for d in invoice_docs.get(record['id'],[])})
            products=invoice_product_lines(record)
            node['caption']='; '.join(products) or record['uuid']
            node['detail']+='\n\nProductos y cantidades del XML:\n'+'\n'.join(products)
            documents=invoice_docs.get(record['id'],[])
            if documents:
                node['stage_label']='Complemento adjuntado' if record['kind']=='P' else 'Factura adjuntada' if record['kind']=='I' else 'Nota de crédito adjunta'
                node['detail']+='\n\nArchivos adjuntos:\n'+'\n'.join(display_date(d['created'])+' · '+d['kind']+' · '+d['name'] for d in documents)
            else:
                node['stage_label']='Complemento registrado' if record['kind']=='P' else 'Factura registrada'
                node['detail']+='\nFecha de carga sin confirmar: se muestra la fecha de emisión.'
            if record['kind']!='P':node['amount']=cash(record['total'],record['currency'])
            inv_progress=progress.get(record['id'],{})
            node['status']=inv_progress.get('payment_status') or ('Vigente' if record['active'] else 'Excluido / sustituido')
            if not record['active']:node['status']='Archivada / sustituida'
        elif kind=='payment':
            node['amount']=cash(record['amount']);node['caption']=record['bank']+' · '+record['movement'];node['status']='Confirmado' if record['active'] else 'Anulado'
            node['formats']=sorted({Path(d['name']).suffix[1:].upper() for d in store.payment_documents(record['id']) if d['active']})
            if record['id'] in receipts and 'PDF' not in node['formats']:node['formats'].append('RECIBO')
        elif kind=='delivery':
            node['caption']=record.get('concepts','');node['status']=record.get('state','')
            if record.get('proof_id'):node['formats']=['ACUSE']
            quote_ids={line['quote_id'] for line in record.get('items',[])}
            candidate='quote_'+str(next(iter(quote_ids))) if len(quote_ids)==1 else root
            node['parent']=candidate if candidate in by_id else root
        elif kind=='due':
            node['caption']=record.get('product_summary','') or 'Productos por relacionar';node['amount']=cash(record['balance'],record['currency']);node['status']=record['state']
        elif node['kind']=='state':node['caption']=node['detail'];node['parent']=anchor
        elif kind=='order':
            fulfillment=data['fulfillment'][order_id]
            node['caption']=sources['order'][order_id]['concept'] or fulfillment['delivery_status']+' · '+fulfillment['billing_status']
            node['amount']=cash(fulfillment['invoiced_total'],sources['order'][order_id]['currency']) if fulfillment['invoices'] else ''
            node['status']=sources['order'][order_id]['state']
        if node['parent'] not in by_id and node['parent']:node['parent']=root
    for event in notes:
        try:note=json.loads(event['notes']);parent=lookup.get((note['kind'],note['id']),root)
        except (ValueError,KeyError,TypeError):continue
        node=dict(id='note_'+str(event['id']),parent=parent,kind='note',title='Nota',date=event['created'][:10],detail=note['text'],
            order_id=order_id,record_type=note['kind'],record_id=note['id'],caption=note['text'],amount='',status='',formats=[])
        nodes.append(node);by_id[node['id']]=node
    from .hierarchy_board import apply_hierarchy
    edges=apply_hierarchy(data,result,sources,anchor,invoice_docs)
    from .flow_board import quote_sequence,correction_sequence
    correction_sequence(data,result)
    quote_sequence(data,result)
    from .portal_bubbles import apply_portal_bubbles
    apply_portal_bubbles(data,result,anchor)
    from .delivery_bubbles import apply_delivery_bubbles
    apply_delivery_bubbles(data,result,anchor)
    from .status_bubbles import apply_status_bubbles
    apply_status_bubbles(result,anchor)
    lookup={(n['record_type'],n['record_id']):n['id'] for n in nodes if n['kind'] in ('order','quote','revision','invoice','rep','payment','delivery','expected') or n['record_type']=='due' or n['record_type']=='purchase_order'}
    for node in nodes:
        if node['kind']=='note':node['parent']=lookup.get((node['record_type'],node['record_id']),node['parent'])
        if not node['parent']:continue
        edges.append(dict(source=node['parent'],target=node['id'],kind='annotation' if node.get('bubble') else 'flow'))
    for batch in data['fulfillment'][order_id]['deliveries']:
        for invoice in batch['invoice_ids']:
            source=lookup.get(('delivery',batch['id']));target=lookup.get(('invoice',invoice))
            if source and target and next((n['parent'] for n in nodes if n['id']==target),None)==source and not any(n['id']==target+'_under_'+source for n in nodes):edges.append(dict(source=source,target=target,kind='delivery'))
    for due in data['fulfillment'][order_id]['dues']:
        target=lookup.get(('due',due['id']))
        for pay in due.get('assigned_payments',[]):
            source=lookup.get(('payment',pay['payment_id']))
            if source and target:edges.append(dict(source=target,target=source,kind='allocation'))
    for ref in store.all(TimelineReference):
        if ref['order_id']!=order_id:continue
        source=lookup.get((ref['source_type'],ref['source_id']));target=lookup.get((ref['target_type'],ref['target_id']))
        if not source:continue
        if not target:
            target='reference_'+str(ref['id']);record=store.get(SOURCE_MODELS[ref['target_type']],ref['target_id'])
            node=dict(id=target,parent=source,kind='reference',title='Registro relacionado',date=ref['created'][:10],detail=ref['notes'],order_id=order_id,
                record_type=ref['target_type'],record_id=ref['target_id'],caption=str(record.get('folio') or record.get('uuid') or record.get('code') or '#'+str(record['id'])),amount='',status='Referencia visual',formats=[])
            nodes.append(node);by_id[target]=node
        edges.append(dict(source=source,target=target,kind='reference'))
    return dict(result,nodes=nodes,edges=list({(e['source'],e['target']):e for e in edges}.values()),engine='Archify')


def archify_board_layout(model,folder,base):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    # Archify mide y distribuye el árbol; la escena nativa conserva clic, documentos y menús.
    projected=deepcopy(model)
    projected['nodes']=[n for n in projected['nodes'] if not n.get('bubble')]
    for n in projected['nodes']:
        if n['kind']=='note':n['kind']='history'
    candidate=archify_candidate(projected)
    candidate['layout'].update(nodeW=310,nodeMaxW=310,gapX=95,gapY=45)
    source=folder/'lienzo.json';source.write_text(json.dumps(candidate,ensure_ascii=False));source.chmod(0o600)
    command=[node_runtime(),str(Path(base)/'vendor/archify/archify/renderers/tree/render-tree.mjs'),str(source),str(folder/'lienzo.html'),'--layout-json']
    proc=subprocess.run(command,capture_output=True,text=True,timeout=18,cwd=folder,env={**os.environ,'ARCHIFY_QUALITY_PROFILE':'showcase'})
    if proc.returncode:raise ValueError('Archify no pudo distribuir el lienzo. '+(proc.stderr or proc.stdout)[-700:])
    result=json.loads(proc.stdout)
    if not isinstance(result.get('nodes'),list):raise ValueError('Archify no entregó posiciones válidas.')
    from collections import Counter
    counts=Counter(n['parent'] for n in model['nodes'] if n.get('bubble'));scale=4.2+max(0,max(counts.values(),default=0)-2)*1.2
    positions={n['id']:dict(x=n['x']*1.1,y=n['y']*scale,width=310,height=190) for n in result['nodes'] if n['id']!='servinorte'}
    bubble_slots={}
    for node in model['nodes']:
        if not node.get('bubble'):continue
        parent=positions[node['parent']]
        slot=bubble_slots.get(node['parent'],0);bubble_slots[node['parent']]=slot+1
        offset=-105*(slot//2+1) if slot%2==0 else 215+105*(slot//2)
        positions[node['id']]=dict(x=parent['x']+33,y=parent['y']+offset,width=244,height=80)
    return dict(positions=positions,engine='Archify',report=result)
