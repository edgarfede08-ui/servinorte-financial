"""Las cargas al portal se anotan al margen, sin interrumpir el flujo principal."""
from .validation import STATES,display_date
from .activity_calendar import local_day


def apply_portal_bubbles(data,result,anchor):
    nodes=result['nodes'];oid=nodes[0]['order_id'];records={i['id']:i for i in data['Invoice']}
    invoices=[n for n in nodes if n['kind']=='invoice' and records[n['record_id']]['kind']=='I' and records[n['record_id']]['direction']=='Emitida']
    by_invoice={n['record_id']:n for n in nodes if n['kind'] in ('invoice','rep')}
    historical=[n for n in nodes if n['kind']=='state' and n['title']==STATES[4]]
    groups={};exact={p['invoice_id']:p for p in data.get('InvoiceProgress',[]) if p['portal_date'] and p['invoice_id'] in by_invoice}
    for event in historical:
        matched=[n for n in invoices if records[n['record_id']]['uuid'].casefold() in event['detail'].casefold()]
        target=matched[0]['record_id'] if len(matched)==1 else invoices[0]['record_id'] if len(invoices)==1 else None
        groups.setdefault(target,[]).append(event)
    nodes[:]=[n for n in nodes if n not in historical]
    for ident in sorted(set(exact)|set(groups),key=lambda i:-1 if i is None else i):
        events=groups.get(ident,[]);progress=exact.get(ident);parent=by_invoice[ident]['id'] if ident is not None else anchor
        chosen=next((e for e in events if '→ '+STATES[4] in e['detail']),events[0] if events else None)
        dated=progress['portal_date'] if progress else chosen['date']
        kind='Complemento' if ident is not None and records[ident]['kind']=='P' else 'Factura'
        title=kind+' subida al portal' if kind=='Factura' else 'Complemento subido al portal'
        detail=('Carga registrada para el UUID '+records[ident]['uuid']+'.\nFecha de carga: '+display_date(dated)+'\n'+progress['notes']) if progress else (
            'Estado histórico general. Fecha del registro: '+display_date(dated)+'. No confirma una fecha real de carga por folio.\n'+
            ('Hay varias facturas o falta el folio. Identifica la correspondiente desde Registrar carga al portal.' if ident is None else 'Esta operación tiene una única factura registrada.'))
        if events:detail+='\n\nRegistros conservados:\n'+'\n\n'.join(display_date(e['date'])+' · '+e['detail'] for e in events)
        nodes.append(dict(id='portal_'+str(oid)+'_'+('general' if ident is None else str(ident)),parent=parent,kind='portal',bubble=True,
            title=title,date=dated,order_id=oid,record_type='invoice' if ident is not None else 'order',record_id=ident if ident is not None else oid,
            status='Registrada por folio' if progress else 'Estado general',amount='',formats=[],source_ids=[sid for e in events for sid in e.get('source_ids',[])],
            caption=('Carga: ' if progress else 'Registro: ')+display_date(dated)+(' · Folio por identificar' if ident is None else ''),detail=detail))
