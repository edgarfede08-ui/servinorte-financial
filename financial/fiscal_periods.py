"""Periodos de calendario y trazabilidad de CFDI/pagos para la conciliación local."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from .models import Invoice,Payment
from .validation import day,period,today,display_date,money

REVIEWED_ON='2026-10-17'
SOURCES={
 'ISR':'https://wwwmat.sat.gob.mx/articulo/58780/articulo-113-e',
 'IVA':'https://wwwmat.sat.gob.mx/articulo/73134/articulo-5-d',
 'COBRO':'https://wwwmat.sat.gob.mx/articulo/09020/articulo-1-b',
 'RMF2026':'https://www.sat.gob.mx/minisitio/NormatividadRMFyRGCE/documentos2026/rmf/rmf/RMF_2026-DOF-28122025.pdf',
 'PLAZOS':'https://wwwmatnp.sat.gob.mx/declaracion/53359/simulador-de-declaraciones-de-pagos-mensuales-y-definitivos'}
ZERO=Decimal(0)
MONTH_NAMES=('Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre')


def month_period(value):
    value=period(value);year,month=map(int,value.split('-'))
    next_year,next_month=(year+1,1) if month==12 else (year,month+1)
    return dict(month=value,label=f'{MONTH_NAMES[month-1]} {year}',start=f'{year:04d}-{month:02d}-01',end=f'{year:04d}-{month:02d}-{monthrange(year,month)[1]:02d}',
                due_base=date(next_year,next_month,17).isoformat(),
                note='Fecha base legal; verificar días inhábiles, facilidad por sexto dígito del RFC y vigencia de línea en SAT. No cambia los vencimientos confirmados.')


def year_period(year):
    year=int(year)
    if not 2022<=year<=2100:raise ValueError('Ejercicio inválido.')
    return dict(year=year,start=f'{year}-01-01',end=f'{year}-12-31',
                annual_filing_start=f'{year+1}-04-01',annual_filing_end=f'{year+1}-04-30',
                annual_note=('RESICO PF: pagos mensuales definitivos y relevo de anual por esos ingresos (RMF 3.13.7); revisar otros ingresos y supuestos particulares.' if year in (2025,2026) else
                'Revisar obligación anual y normativa correspondiente a este ejercicio; no aplicar reglas de otro año automáticamente.'))


def confirmed_payments(store):
    """No convierte CFDI PUE ni cuotas programadas en movimientos de caja."""
    result=[];invalid=[]
    for pay in store.all(Payment):
        if not pay['active']:continue
        try:dated=day(pay['date'])
        except ValueError:invalid.append(pay);continue
        if dated>today():invalid.append(pay);continue
        result.append(dict(pay,date=dated))
    return result,invalid


def period_documents(store,start,end):
    """Evidencia incluida y pendiente: el periodo fiscal se asigna por cobro/pago efectivo."""
    start=day(start);end=day(end)
    if end<start:raise ValueError('Rango fiscal inválido.')
    invoices={i['id']:i for i in store.all(Invoice)};payments,invalid=confirmed_payments(store)
    rows=[];paid_ids=set();applied_keys={p['rep_key'] for p in payments if p['rep_key']}
    def document_row(inv,dated,status,reason,amount=ZERO,source='',payment_id=None,complement='',included=False):
        return dict(id=f'{inv["id"]}:{payment_id or source}:{dated}',invoice_id=inv['id'],date=dated,
                    invoice_date=inv['date'][:10],uuid=inv['uuid'],direction=inv['direction'],kind=inv['kind'],
                    method=inv['method'],amount=money(amount),document_total=inv['total'],state=status,reason=reason,
                    source=source,payment_id=payment_id,complement_uuid=complement,included=included)
    for pay in payments:
        if not start<=pay['date']<=end:continue
        inv=invoices.get(pay['invoice_id'])
        if inv is None:
            rows.append(dict(id=f'pay:{pay["id"]}',date=pay['date'],invoice_date='',uuid='',direction='Emitida',kind='Sin CFDI',
                method='',amount=pay['amount'],state='Pendiente de XML',reason='Cobro real sin XML relacionado: regularizar y conciliar obligaciones; el recibo administrativo no determina exención.',source=pay['source'],payment_id=pay['id'],included=False));continue
        paid_ids.add(inv['id']);rep=invoices.get(pay['complement_id'])
        usable=inv['active'] and inv['kind']=='I' and inv['currency']=='MXN'
        status='Incluido' if usable and inv['direction']=='Emitida' else 'IVA acreditable' if usable and inv['creditable'] and not(inv['withheld_isr'] or inv['withheld_vat']) else 'Pendiente de revisión'
        reason='Fecha efectiva de cobro/pago; se reconoce solo el importe de este movimiento.'
        if not usable:reason='CFDI excluido/sustituido, tipo no admitido o moneda extranjera: no entra en la estimación.'
        elif inv['direction']=='Recibida' and status!='IVA acreditable':reason='Acreditamiento pendiente de revisar o gasto con retenciones que requiere conciliación.'
        if usable and inv['method']=='PUE' and inv['date'][:7]!=pay['date'][:7]:
            reason+=' PUE cobrado en mes distinto de emisión: cotejar XML, visor y posible corrección.'
        if usable and inv['method']=='PPD' and not(rep and rep['active']):reason+=' Sin complemento activo aplicado: estimación proporcional pendiente de conciliar.'
        rows.append(document_row(inv,pay['date'],status,reason,pay['amount'],pay['source'],pay['id'],rep['uuid'] if rep and rep['active'] else '',status in ('Incluido','IVA acreditable')))
    for inv in invoices.values():
        if inv['kind']=='P':
            for doc in inv['data'].get('payments',[]):
                if not start<=doc['date']<=end or inv['uuid']+':'+doc['index'] in applied_keys:continue
                if not inv['active']:continue
                rows.append(document_row(inv,doc['date'],'Complemento pendiente de aplicar',
                    'FechaPago del XML; conciliar/aplicar en Facturas y XML. No se vuelve a sumar si ya existe un abono manual.',Decimal(doc['amount']),'XML de pago sin aplicar',complement=doc['invoice_uuid']))
            continue
        if not start<=inv['date'][:10]<=end:continue
        if inv['id'] in paid_ids:continue
        if not inv['active']:status='Excluido / sustituido';reason='Estado administrativo local: se conserva el historial; no entra en el cálculo.'
        elif inv['currency']!='MXN':status='Pendiente de moneda';reason='Requiere conciliación cambiaria.'
        elif inv['kind']=='E':status='Nota de crédito por revisar';reason='No se resta automáticamente: conciliar devolución y operación relacionada.'
        elif inv['method']=='PUE':status='PUE sin pago confirmado';reason='Emitido en el periodo. Cotejar precarga SAT y confirmar fecha e importe del cobro/pago; no crea caja automáticamente.'
        else:
            status='PPD sin cobro del periodo';reason='Emitir la factura no genera cobro. Revisar FechaPago del complemento y abonos efectivos.'
            dates=sorted({p['date'] for p in payments if p['invoice_id']==inv['id']})
            if dates:reason+=' Cobros registrados fuera de este periodo: '+', '.join(display_date(d) for d in dates)+'. Se reconocen en sus respectivos meses de cobro.'
        rows.append(document_row(inv,inv['date'][:10],status,reason,source='XML emitido en el periodo'))
    for pay in invalid:
        try:assigned=day(pay['date'])
        except ValueError:assigned=''
        if assigned and not start<=assigned<=end:continue
        inv=invoices.get(pay['invoice_id'])
        rows.append(dict(id=f'invalid:{pay["id"]}',date=pay['date'],invoice_date=inv['date'][:10] if inv else '',uuid=inv['uuid'] if inv else '',
            direction=inv['direction'] if inv else '',kind='Pago',method='',amount=pay['amount'],state='Fecha pendiente / futura',
            reason='Confirmar fecha real antes de incluir el movimiento en un periodo fiscal.',source=pay['source'],payment_id=pay['id'],included=False))
    return sorted(rows,key=lambda r:(r['date'],str(r['id'])))
