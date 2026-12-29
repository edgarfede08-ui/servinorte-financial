"""Agenda de lectura: acuerdos, cargas documentales y dinero real no se confunden."""
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
from .models import Invoice,InvoiceDocument,Payment,Event,Attachment
from .validation import day,today,receivable_order,display_date

KINDS={'expected':('Pago estimado','#a36200'),'delivery':('Entrega','#157b83'),'invoice':('Factura','#1769aa'),
       'rep':('Complemento','#7546ae'),'payment':('Cobro / pago real','#147d59')}


def local_day(value):
    """Un sello con zona se muestra en México; las fechas civiles no se desplazan."""
    try:
        text=str(value)
        if len(text)>10:
            instant=datetime.fromisoformat(text.replace('Z','+00:00'))
            if instant.tzinfo:return instant.astimezone(ZoneInfo('America/Mexico_City')).date().isoformat()
            return instant.date().isoformat()
        return day(text)
    except (ValueError,TypeError):return ''


def calendar_events(store,document_dates='uploaded',include_history=False):
    if document_dates not in ('uploaded','issued'):raise ValueError('Seleccione fecha de carga o de emisión.')
    orders={o['id']:o for o in store.orders()};invoices={i['id']:i for i in store.all(Invoice)}
    by_uuid={i['uuid']:i for i in invoices.values()};docs=defaultdict(list)
    for doc in store.all(InvoiceDocument):docs[doc['invoice_id']].append(doc)
    uploads=defaultdict(set)
    for e in store.all(Event):
        if e['action'] not in ('CFDI importado','Complemento importado'):continue
        uuid=e['notes'].split(' ',1)[0];dated=local_day(e['created'])
        if uuid in by_uuid and dated:uploads[uuid].add(dated)
    events=[];undated=[];linked_files=set()
    def add(ident,dated,kind,title,order_ids=(),**extra):
        if not dated:return
        linked=[orders[i] for i in sorted(set(order_ids)) if i in orders]
        entry=dict(id=ident,date=dated,kind=kind,type=KINDS[kind][0],title=title,
            order_ids=[o['id'] for o in linked],order_id=linked[0]['id'] if len(linked)==1 else None,
            order_code=', '.join(o['code'] for o in linked),client=' / '.join(dict.fromkeys(o['client'] for o in linked)),
            invoice_id=None,attachment_id=None,amount=None,currency='',active=True,state='',reference='',details='')
        entry.update(extra);events.append(entry)
    fulfillment=store.fulfillment_overview(list(orders));invoice_scheduled_orders=set();pending_forecasts=[]
    for oid,data in fulfillment.items():
        order=orders[oid]
        active_invoices=[i for i in data['invoices'] if i['active']]
        if len(active_invoices)>1 or any(i['schedule_revision'] for i in active_invoices):invoice_scheduled_orders.add(oid)
        for inv in active_invoices:
            if not inv['tracking_closed'] and receivable_order(order) and inv['unplanned'] and (len(active_invoices)>1 or inv['schedule_revision']):pending_forecasts.append(inv['uuid'])
        for due in data['dues']:
            if due.get('tracking_closed') or not receivable_order(order) or not due['invoice_active'] or not due['balance']:continue
            note=f'Vencimiento de esta factura. Neto programado: {due["amount"]:.2f}; aplicado después de programar: {due["received"]:.2f}. '
            if data['unallocated']:note+=f'Hay {data["unallocated"]:.2f} en abonos de esta orden sin factura asignada; concilie antes de solicitar otro pago. '
            if due['reported_amount'] is not None:note+=f'Importe informado de referencia: {due["reported_amount"]:.2f}. '
            note+=due['notes']+' No crea cobros ni cambia el XML.'
            if due.get('product_summary'):note+='\nProductos recibidos: '+due['product_summary']
            if due.get('receipt_summary'):note+='\nCobros asignados: '+due['receipt_summary']
            title=(due['products'][0]['name']+' · ' if due.get('products') else 'Factura · ')+due['uuid'][:8]
            add('invoice-due:'+str(due['id']),local_day(due['due_date']),'expected',title,[oid],invoice_id=due['invoice_id'],due_id=due['id'],
                amount=due['balance'],currency=due['currency'],state=due['state'],reference=due['uuid'],details=note)
        for batch in data['deliveries']:
            if (not batch['active'] or order['state'].startswith('D.')) and not include_history:continue
            add('delivery:'+str(batch['id']),local_day(batch['date']),'delivery','Entrega #'+str(batch['id']),[oid],
                invoice_id=batch['invoice_ids'][0] if len(batch['invoice_ids'])==1 else None,attachment_id=batch['proof_id'],
                active=batch['active'],state=batch['state'],reference=order['code'],
                details=batch['concepts']+'\nFacturas relacionadas: '+(batch['invoice_uuids'] or 'por vincular')+'\n'+batch['notes'])
    installments=store.payment_calendar();planned={r['order_id'] for r in installments if r['active']}
    for row in installments:
        order=orders.get(row['order_id'])
        if not order or not receivable_order(order) or not row['active'] or not row['balance']:continue
        add('installment:'+str(row['id']),local_day(row['due_date']),'expected',f'Cuota {row["sequence"]} · {row["code"]}',[row['order_id']],
            amount=row['balance'],currency=order['currency'],state=row['state'],reference=row['code'],
            details=f'Cuota programada: {row["amount"]:.2f}; aplicado: {row["received"]:.2f}; pendiente: {row["balance"]:.2f}. {row["label"]}. Acuerdo estimado: no registra dinero ni determina el periodo fiscal.')
    for order in orders.values():
        data=fulfillment[order['id']];active=[i for i in data['invoices'] if i['active']]
        if data['tracking']['closed'] or (active and all(i['tracking_closed'] for i in active)):continue
        if order['id'] in planned or order['id'] in invoice_scheduled_orders or not receivable_order(order) or order['balance']<=0 or not order['due_date']:continue
        add('expected:'+str(order['id']),local_day(order['due_date']),'expected',order['concept'] or order['code'],[order['id']],
            amount=order['balance'],currency=order['currency'],reference=order['code'],
            state='Vencido' if order['due_date']<today() else 'Pendiente',details='Fecha estimada de pago de la operación. Se muestra el saldo actual pendiente; al registrar un abono se actualiza. No representa dinero recibido.')
    for inv in invoices.values():
        if inv['kind'] not in ('I','E','P') or not inv['active'] and not include_history:continue
        related={inv['order_id']} if inv['order_id'] else set()
        if inv['kind']=='P':
            related.update(by_uuid[d['invoice_uuid']]['order_id'] for d in inv['data'].get('payments',[]) if d.get('invoice_uuid') in by_uuid and by_uuid[d['invoice_uuid']]['order_id'])
        linked_files.update((oid,doc['sha256']) for oid in related for doc in docs[inv['id']])
        kind='rep' if inv['kind']=='P' else 'invoice';dates=defaultdict(list)
        if document_dates=='issued':dates[local_day(inv['date'])]=docs[inv['id']]
        else:
            for doc in docs[inv['id']]:
                dated=local_day(doc['created'])
                if dated:dates[dated].append(doc)
            for dated in uploads[inv['uuid']]:dates.setdefault(dated,[])
        if not dates:undated.append(inv['uuid'])
        rep_dates=sorted({d.get('date','') for d in inv['data'].get('payments',[]) if d.get('date')})
        for dated,files in dates.items():
            formats=' + '.join(sorted({d['kind'] for d in files}))
            title=('Complemento' if kind=='rep' else 'Nota de crédito' if inv['kind']=='E' else 'Factura')+' · '+(inv['folio'] or inv['uuid'][:8])
            note=('Carga a la aplicación' if document_dates=='uploaded' else 'Emisión del CFDI')+'. '+inv['direction']+'. '
            note+='Emitido '+display_date(inv['date'])+'. '
            if kind=='rep':note+='FechaPago: '+(', '.join(display_date(d) for d in rep_dates) or 'por revisar')+'. Un REP no crea otro cobro. '
            note+='Archivos de este evento: '+(', '.join(d['name'] for d in files) or 'XML importado; consulta los documentos del folio')+'. '
            if not inv['active']:note+='Documento excluido o sustituido; se conserva como historial. '
            # El Total de un REP es cero: no se presenta como si fuera el monto cobrado.
            amount=None if kind=='rep' else inv['total']
            add(f'invoice:{inv["id"]}:{dated}',dated,kind,title,related,invoice_id=inv['id'],amount=amount,currency=inv['currency'],active=inv['active'],
                state='Vigente' if inv['active'] else 'Excluido / sustituido',reference=inv['uuid'],details=note,formats=formats,
                counterparty=inv['receiver_name'] if inv['direction']=='Emitida' else inv['issuer_name'])
    # Evidencia PDF/ZIP de seguimiento sin XML: visible, sin atribuir UUID o timbrado.
    for doc in store.all(Attachment) if document_dates=='uploaded' else []:
        if doc['kind'] not in ('Factura timbrada / XML pendiente','Complemento de pago / XML pendiente'):continue
        if (doc['order_id'],doc['sha256']) in linked_files:continue
        order=orders.get(doc['order_id'])
        if not order or order['state'].startswith('D.') and not include_history:continue
        kind='rep' if doc['kind'].startswith('Complemento') else 'invoice'
        add('attachment:'+str(doc['id']),local_day(doc['created']),'rep' if kind=='rep' else 'invoice',doc['name'],[doc['order_id']],
            attachment_id=doc['id'],state='Evidencia sin XML',reference=doc['name'],details='Adjunto de seguimiento. '+doc['kind']+'. No acredita por sí solo timbrado ni pago.',active=not order['state'].startswith('D.'))
    for pay in store.all(Payment):
        if not pay['active'] and not include_history:continue
        inv=invoices.get(pay['invoice_id']);ids={pay['order_id']} if pay['order_id'] else {inv['order_id']} if inv and inv['order_id'] else set()
        add('payment:'+str(pay['id']),local_day(pay['date']),'payment','Pago a proveedor' if inv and inv['direction']=='Recibida' else 'Cobro recibido',ids,
            invoice_id=pay['invoice_id'],payment_id=pay['id'],amount=pay['amount'],currency=inv['currency'] if inv else orders.get(pay['order_id'],{}).get('currency','MXN'),
            active=pay['active'],state='Confirmado' if pay['active'] else 'Anulado',reference=pay['movement'] or (inv['uuid'] if inv else ''),
            details=f'Medio: {pay["bank"] or "Por confirmar"}. Movimiento: {pay["movement"] or "Sin referencia"}. {pay["notes"]}. Fecha del movimiento real; la carga de archivos es un evento diferente.')
    return dict(events=sorted(events,key=lambda e:(e['date'],e['kind'],e['id'])),undated=undated,pending_forecasts=pending_forecasts)
