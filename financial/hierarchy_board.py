"""Jerarquía visual: cotización → OC → entrega → factura → REP → pago."""
from copy import deepcopy
from .validation import display_date,cash


def apply_hierarchy(data,result,sources,anchor,invoice_docs):
    nodes=result['nodes'];oid=nodes[0]['order_id'];f=data['fulfillment'][oid];order=f['order'];by_id={n['id']:n for n in nodes}
    lookup={(n['record_type'],n['record_id']):n['id'] for n in nodes if n['kind']!='reference'};extra=[]
    def add(ident,parent,kind,title,record_type,record_id,caption='',date='',status='',detail='',**more):
        node=dict(id=ident,parent=parent,kind=kind,title=title,record_type=record_type,record_id=record_id,order_id=oid,caption=caption,
            date=date,status=status,amount='',formats=[],detail=detail or caption,**more)
        nodes.append(node);by_id[ident]=node;return node
    def quote_parent(po):
        ident='quote_'+str(po['quote_id']) if po.get('quote_id') else anchor
        return ident if ident in by_id else anchor
    po_nodes={};active_po_nodes={}
    for po in f['purchase_orders']:
        ident='customer_po_'+str(oid)+'_'+str(po['id']);po_nodes[po['id']]=ident
        if po['active']:active_po_nodes[po['id']]=ident
        node=add(ident,quote_parent(po),'purchase_order','OC · '+po['number'],'order' if po['legacy'] else 'purchase_order',oid if po['legacy'] else po['id'],
            caption=(po['requisition']+' · '+po['notes']).strip(' ·'),date=po['issued_date'],status='Vigente' if po['active'] else 'Anulada',
            detail='Orden de compra del cliente: '+po['number']+'\nRequisición: '+po['requisition']+'\n'+po['notes']+'\n'+('Fecha de emisión por confirmar.' if not po['issued_date'] else 'Emitida: '+display_date(po['issued_date'])),purchase_order_key=po['id'])
        node['formats']=sorted({d['name'].rsplit('.',1)[-1].upper() for d in po['documents'] if '.' in d['name']})
        node['stage_label']='Orden del cliente'
    def po_parent(keys,default,direct=False):
        if direct:return default
        available=[po_nodes[k] for k in keys if k in po_nodes]
        if len(available)==1:return available[0]
        if active_po_nodes:
            ident='po_pending_'+str(oid)
            if ident not in by_id:add(ident,anchor,'purchase_order','OC por relacionar','order',oid,'Selecciona la OC correspondiente o registra una entrega directa a la cotización interna.',status='Pendiente')
            return ident
        return default
    for batch in f['deliveries']:
        node=by_id.get('delivery_'+str(batch['id']))
        if node:node['parent']=po_parent(batch['purchase_order_ids'],node['parent'],batch['po_direct'])
    income=[n for n in list(nodes) if n['kind']=='invoice' and sources['invoice'][n['record_id']]['kind']=='I']
    invoice_rows={i['id']:i for i in f['invoices']};real_batches={b['id']:b for b in f['deliveries']}
    for invoice in income:
        inv=invoice_rows[invoice['record_id']];parents=['delivery_'+str(d) for d in inv['delivery_ids'] if 'delivery_'+str(d) in by_id]
        parents.sort(key=lambda p:(real_batches[int(p.split('_')[-1])]['date'],p))
        if parents:
            invoice['parent']=parents[0]
            for parent in parents[1:]:
                alias=deepcopy(invoice);alias.update(id=invoice['id']+'_under_'+parent,parent=parent,kind='reference',stage_label='Factura compartida',amount='',status='Referencia',
                    title='Misma factura · '+(inv['folio'] or inv['uuid'][:8]),detail='Esta factura incluye también esta entrega. Es una referencia al mismo UUID; no duplica su importe.\n'+invoice['detail'])
                nodes.append(alias);by_id[alias['id']]=alias;extra.append(dict(source=alias['id'],target=invoice['id'],kind='reference'))
        else:
            ident='assumed_delivery_'+str(inv['id']);parent=po_parent(inv['purchase_order_ids'],anchor)
            if parent=='order_'+str(oid) and len([q for q in data['Quote'] if q['order_id']==oid and not q['parent_id']])>1:
                pending='unassigned_quote_'+str(oid)
                if pending not in by_id:
                    place=add(pending,parent,'reference','Cotización por relacionar','order',oid,'Hay varias líneas. Confirma la recepción y la partida cotizada en Ver.',status='Por confirmar');place['formats']=['VER']
                parent=pending
            delivery=add(ident,parent,'delivery_assumed','Mercancía entregada · folio: '+(inv['folio'] or inv['uuid'][:8]) if inv['active'] else 'Entrega histórica · '+inv['uuid'][:8],'invoice',inv['id'],
                caption=invoice['caption'],status='Cantidades por confirmar' if inv['active'] else 'CFDI archivado',
                detail='Productos y cantidades precargados del XML. Pulsa Ver para comparar y confirmar las cantidades y la fecha de recepción.\nFactura: '+inv['uuid']+'\nFecha de factura (no de entrega): '+display_date(inv['date'])+'\n'+invoice['caption'])
            delivery['formats']=['VER']
            invoice['parent']=ident
        invoice['status']=inv['tracking_status'] if inv['active'] else 'Archivada / sustituida'
        invoice['detail']+='\n\nSeguimiento: '+inv['tracking_status']+'\nOrigen del cierre: '+(inv['tracking_basis'] or 'rama pendiente')
        if inv['payment_to_reconcile']:invoice['detail']+='\nPago documentado en XML pendiente de conciliar en Cobros: '+cash(inv['payment_to_reconcile'],inv['currency'])
    for due in f['dues']:
        if not due['tracking_closed'] or not due['balance']:continue
        pending=next((n for n in nodes if n['record_type']=='due' and n['record_id']==due['id']),None)
        if pending:
            pending.update(kind='reference',title='Fecha estimada · pago documentado',stage_label='Vencimiento histórico',status='Conciliar cobro del XML',amount='')
            pending['detail']+='\nLa factura ya tiene pago completo documentado. Esta fecha conserva el acuerdo original; no es un nuevo cobro pendiente.'
    # Las ramas sin factura conservan su etapa pendiente bajo la entrega, no delante de ella.
    relevant_deliveries=[n for n in list(nodes) if n['kind']=='delivery' and real_batches.get(n['record_id'],{}).get('active')]
    for node in relevant_deliveries:
        batch=real_batches[node['record_id']];refs=[i['folio'] or i['uuid'][:8] for i in f['invoices'] if i['id'] in batch['invoice_ids'] and i['active']]
        supports=[d for d in data.get('OperationDocument',[]) if d['delivery_id']==batch['id']]
        refs+= [d['folio'] for d in supports if d['kind'] in ('Recibo','Confirmación manual','Factura') and not d['invoice_id']]
        quantities={}
        for line in batch['items']:
            key=(line['quote_id'],line['item_index']);quantities[key]=quantities.get(key,0)+line['quantity']
        quote_ids={line['quote_id'] for line in batch['items']};progress=[p for p in f['progress'] if p['quote_id'] in quote_ids]
        partial=any(quantities.get((p['quote_id'],p['item_index']),0)<p['ordered'] for p in progress)
        node['title']=('Mercancía parcialmente entregada' if partial else 'Mercancía entregada')+' · folio: '+(', '.join(dict.fromkeys(refs)) or 'comprobante pendiente')
        node['formats']+=['VER','LISTA']
        node['delivery_folio']=True
        for support in supports:
            if support['kind'] not in ('Recibo','Confirmación manual','Factura') or support['invoice_id']:continue
            receipt=add('receipt_'+str(support['id']),node['id'],'reference',support['kind']+' · '+support['folio'],'delivery',batch['id'],caption=support['notes'],date=support['date'],status='Administrativo')
            if support['attachment_id']:receipt['formats']=['PDF'];receipt['support_attachment_id']=support['attachment_id']
    for doc in data.get('OperationDocument',[]):
        if doc['order_id']!=oid or doc['delivery_id'] or doc['invoice_id'] or doc['kind'] not in ('Factura','Recibo','Confirmación manual'):continue
        pending=add('evidence_delivery_'+str(doc['id']),anchor,'delivery_pending','Mercancía pendiente de confirmación · folio: '+doc['folio'],'order',oid,doc['notes'],status='Capturar cantidades')
        pending.update(formats=['VER'],operation_document_id=doc['id'])
        proof=add('document_evidence_'+str(doc['id']),pending['id'],'reference',doc['kind']+' · '+doc['folio'],'order',oid,doc['notes'],date=doc['date'],status='Administrativo / XML pendiente' if doc['kind']=='Factura' else 'Administrativo')
        if doc['attachment_id']:proof.update(formats=['PDF'],support_attachment_id=doc['attachment_id'])
    if f['has_deliveries'] and not f['delivery_complete']:
        rows=[p for p in f['progress'] if p['remaining']]
        for qid in sorted({p['quote_id'] for p in rows}):
            pending=add('delivery_remaining_'+str(oid)+'_'+str(qid),'quote_'+str(qid),'delivery_pending','Mercancía pendiente de entrega','order',oid,
                caption='; '.join(f'{p["remaining"]:g} {p["unit"]} · {p["name"]}' for p in rows if p['quote_id']==qid),status='Pendiente')
            pending['formats']=['VER'];pending['comparison_quote_id']=qid
    no_cfdi=order['fiscal_mode']=='Sin comprobante fiscal'
    relevant_deliveries.extend(n for n in nodes if n['kind']=='delivery_pending' and n.get('operation_document_id'))
    if not income:
        if not relevant_deliveries:
            parents=list(active_po_nodes.values()) or [anchor]
            for index,parent in enumerate(parents):
                ident=f'delivery_pending_{oid}_{index}'
                pending=add(ident,parent,'delivery_pending','Mercancía pendiente de entrega','order',oid,'Registra una recepción o adjunta su factura para precargar la comparación.',status='Cancelada' if order['state'].startswith('D.') else 'Pendiente')
                pending['formats']=['VER']
                relevant_deliveries.append(by_id[ident])
    for delivery in relevant_deliveries:
        if not any(n['parent']==delivery['id'] and (n['record_type']=='invoice' or n['kind']=='reference') for n in nodes):
            add('invoice_pending_'+delivery['id'],delivery['id'],'billing','Comprobante por adjuntar','order',oid,'Declara y adjunta la factura, el recibo o la confirmación manual de esta entrega con clic derecho.',status='Pendiente')
    invoice_by_uuid={i['uuid']:i for i in data['Invoice']};payments={p['id']:p for p in data['Payment']}
    for node in list(nodes):
        if node['kind']=='payment':
            pay=payments[node['record_id']];rep=lookup.get(('invoice',pay['complement_id']))
            if rep:node['parent']=rep
    for rep_node in [n for n in list(nodes) if n['kind']=='rep']:
        rep=sources['invoice'][rep_node['record_id']]
        docs=[d for d in rep['data'].get('payments',[]) if d['invoice_uuid'] in invoice_by_uuid and invoice_by_uuid[d['invoice_uuid']]['order_id']==oid]
        targets={lookup.get(('invoice',invoice_by_uuid[d['invoice_uuid']]['id'])) for d in docs};targets.discard(None)
        if len(targets)==1:rep_node['parent']=next(iter(targets))
        elif targets:
            # El documento es único; las referencias bajo otras facturas explican el cruce.
            rep_node['parent']=sorted(targets)[0]
            for target in sorted(targets)[1:]:
                alias=deepcopy(rep_node);alias.update(id=rep_node['id']+'_under_'+target,parent=target,kind='reference',stage_label='Complemento compartido',status='Referencia',amount='')
                nodes.append(alias);by_id[alias['id']]=alias;extra.append(dict(source=alias['id'],target=rep_node['id'],kind='reference'))
        rep_node['caption']='; '.join(cash(d['amount'],invoice_by_uuid[d['invoice_uuid']]['currency'])+' · '+d['invoice_uuid'][:8] for d in docs)
        for doc in docs:
            key=rep['uuid']+':'+doc['index']
            if any(p['active'] and p['rep_key']==key for p in payments.values()):continue
            node=add('xml_payment_'+str(rep['id'])+'_'+doc['index'],rep_node['id'],'payment_documented','Pago documentado en XML','invoice',rep['id'],
                caption='Evidencia XML; no es otro ingreso. Factura '+doc['invoice_uuid'][:8],date=doc['date'],status='Por conciliar' if rep['active'] else 'XML excluido',
                detail='FechaPago e importe del XML. Esta tarjeta no registra otro movimiento de dinero.\nFactura: '+doc['invoice_uuid']+'\nUsa Documentos y conciliación para aplicar o reutilizar el cobro existente.')
            if not rep['active']:node['detail']+='\nDocumento excluido: se conserva como historial; no concluye el seguimiento.'
            node['amount']=cash(doc['amount'],invoice_by_uuid[doc['invoice_uuid']]['currency'])
    result['tracking']=f['tracking']
    result['tracking_display']='Recepciones por confirmar' if f['assumed_deliveries'] else f['tracking']['status']
    return extra
