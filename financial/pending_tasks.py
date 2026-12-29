"""Pendientes derivados de datos reales; resolverlos requiere completar el registro de origen."""
from .models import QuoteDraft,Quote,Invoice,Payment,QuoteFlow
from .validation import today,PARTIAL_DELIVERY


def pending_tasks(store):
    tasks=[]
    def add(ident,title,detail,category,priority=1,**target):
        tasks.append(dict(id=ident,title=title,detail=detail,category=category,priority=priority,**target))
    for draft in store.all(QuoteDraft):
        if draft['active']:add('draft:'+str(draft['id']),draft['title'],'Borrador guardado: retoma cliente, partidas y condiciones. No genera saldo ni PDF.','Cotizaciones',0,action='draft',draft_id=draft['id'])
    quotes=store.all(Quote);invoices=store.all(Invoice);payments=store.all(Payment)
    from .flow_logic import quote_branches
    flows=store.all(QuoteFlow);split_ids={f['quote_id'] for f in flows if f['mode']=='split'}
    for rows in quote_branches(quotes,flows).values():
        ids={r['id'] for r in rows};last=rows[-1]
        superseded=any(q['parent_id'] in ids and q['id'] in split_ids and q['accepted'] for q in quotes)
        if not last['accepted'] and not superseded:
            add('quote-review:'+str(last['id']),last['folio']+' · Última revisión pendiente','Revisa cantidades y comprobantes antes de continuar con nuevas entregas.','Cotizaciones',0,action='flow_audit',order_id=last['order_id'],quote_id=last['id'])
    applied={p['rep_key'] for p in payments if p['active'] and p['rep_key']}
    for oid,data in store.fulfillment_overview().items():
        order=data['order'];state=order['state'];code=order['code']
        if state.startswith('D.'):continue
        if data['tracking']['reopened']:add('reopened:'+str(oid),code+' · Seguimiento reabierto',data['tracking']['reason'],'Seguimiento',0,action='fulfillment',order_id=oid,tab=1)
        if state.startswith(('0.','1.')) and not data['tracking']['closed']:
            quote=next((q for q in quotes if q['order_id']==oid and q['accepted']),None)
            expired=bool(quote and quote['valid_until']<today())
            add('quote:'+str(oid),code+' · '+('Cotización vencida sin cerrar' if expired else 'Cotización por completar / confirmar'),order['concept'],'Cotizaciones',1,action='quote' if quote else 'order',order_id=oid,quote_id=quote['id'] if quote else None)
        active=[i for i in data['invoices'] if i['active']]
        if data['has_deliveries'] and not data['delivery_complete']:
            pending=[r for r in data['progress'] if r['remaining']]
            add('delivery:'+str(oid),code+' · Mercancía parcialmente entregada','; '.join(f'{r["remaining"]:g} {r["unit"]} · {r["name"]}' for r in pending),'Entregas',1,action='fulfillment',order_id=oid,tab=0)
        elif not data['has_deliveries'] and not data['assumed_deliveries'] and data['progress'] and (state.startswith(('2.','4.','A.')) or state==PARTIAL_DELIVERY):
            add('delivery-detail:'+str(oid),code+' · Registrar desglose de entregas','Faltan cantidades y fechas verificadas. El estado histórico se conserva; no se presume una entrega.','Entregas',2,action='fulfillment',order_id=oid,tab=0)
        for inv in active:
            if inv['delivery_inferred']:add('receipt-confirm:'+str(inv['id']),code+' · Confirmar mercancía del XML',inv['uuid']+' · cantidades y fecha real pendientes de confirmación.','Entregas',1,action='delivery_compare',order_id=oid,invoice_id=inv['id'])
            if not inv['tracking_closed'] and inv['unplanned'] and (len(active)>1 or not order['due_date'] or inv['schedule_revision']):
                add('due:'+str(inv['id']),code+' · Programar pago por factura',f'{inv["uuid"]} · saldo sin fecha propia: {inv["unplanned"]:.2f} {inv["currency"]}','Facturas',1,action='fulfillment',order_id=oid,tab=1,invoice_id=inv['id'])
            late=[d for d in data['dues'] if not inv['tracking_closed'] and d['invoice_id']==inv['id'] and d['balance'] and d['due_date']<today()]
            if late:add('overdue:'+str(inv['id']),code+' · Cobro estimado vencido',inv['uuid']+' · '+', '.join(d['due_date'] for d in late),'Cobros',0,action='fulfillment',order_id=oid,tab=1,invoice_id=inv['id'])
            if inv['rep_status']=='Complementos pendientes':add('rep-needed:'+str(inv['id']),code+' · Complemento pendiente',inv['uuid']+' tiene cobros PPD sin complemento activo aplicado.','Complementos',0,action='fulfillment',order_id=oid,tab=2,invoice_id=inv['id'])
        if data['unallocated'] and active:add('unallocated:'+str(oid),code+' · Vincular cobro existente',f'{data["unallocated"]:.2f} {order["currency"]} sin CFDI vinculado. Evita registrar el mismo dinero otra vez.','Cobros',0,action='fulfillment',order_id=oid,tab=1)
        if data['tracking']['po_ambiguous']:add('po:'+str(oid),code+' · Relacionar factura con OC del cliente','Hay varias órdenes de compra: selecciona a cuál pertenece cada entrega o factura.','Entregas',1,action='fulfillment',order_id=oid,tab=0)
        uuids={i['uuid'] for i in active}
        for rep in invoices:
            if not rep['active'] or rep['kind']!='P':continue
            keys={rep['uuid']+':'+d['index'] for d in rep['data'].get('payments',[]) if d['invoice_uuid'] in uuids}
            if keys-applied:add(f'apply:{oid}:{rep["id"]}',code+' · Conciliar complemento registrado',rep['uuid']+' contiene pagos todavía sin aplicar a esta orden.','Complementos',0,action='fulfillment',order_id=oid,tab=2)
    return sorted(tasks,key=lambda t:(t['priority'],t['category'],t['title'],t['id']))
