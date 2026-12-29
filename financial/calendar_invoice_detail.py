"""Descripción de vencimientos basada en la factura original, sin prorrateos fiscales."""
from decimal import Decimal,InvalidOperation
from .validation import cash,display_date


def value(text):
    try:
        result=Decimal(str(text))
        return result if result.is_finite() else None
    except (InvalidOperation,ValueError,TypeError):return None


def invoice_forecast_detail(invoice,event):
    currency=invoice['currency'];items=invoice['data'].get('items',[]);lines=[];names=[]
    used=0;omitted=0
    for index,item in enumerate(items,1):
        name=' '.join(str(item.get('Descripcion') or 'Concepto sin descripción').split())
        names.append(name)
        qty=item.get('Cantidad','?');unit=item.get('Unidad') or item.get('ClaveUnidad') or ''
        price=value(item.get('ValorUnitario'));amount=value(item.get('Importe'));discount=value(item.get('Descuento'))
        line=f'{index}. {name[:300]}\n   {qty} {unit} · Precio unitario: '+(cash(price,currency) if price is not None else 'no disponible en el registro')
        line+=' · Importe: '+(cash(amount,currency) if amount is not None else 'no disponible en el registro')
        if discount:line+=' · Descuento: '+cash(discount,currency)
        if used+len(line)>4100:omitted+=1;continue
        used+=len(line);lines.append(line)
    if omitted:lines.append(f'… {omitted} conceptos adicionales. Consulta el XML completo en SERVINORTE.')
    if not lines:lines=['El registro no contiene detalle de conceptos; consulta el XML.']
    totals=['Subtotal de la factura: '+cash(invoice['subtotal'],currency)]
    if invoice['discount']:totals.append('Descuento: −'+cash(invoice['discount'],currency))
    for key,label,sign in [('vat','IVA trasladado','+'),('withheld_isr','ISR retenido','−'),('withheld_vat','IVA retenido','−')]:
        if invoice[key]:totals.append(label+': '+sign+cash(invoice[key],currency))
    totals.append('Total neto de la factura: '+cash(invoice['total'],currency))
    if invoice['data'].get('warnings'):totals.append('Revisión XML: '+'; '.join(invoice['data']['warnings'])[:400])
    totals.extend(['','Fecha estimada: '+display_date(event['date']),
        'Pendiente de ESTA fecha: '+cash(event['amount'],currency),
        'El subtotal e impuestos anteriores corresponden a la factura completa. Esta previsión no registra un cobro ni vuelve a sumar impuestos.'])
    detail='FACTURA '+(invoice['folio'] or invoice['uuid'])+'\nUUID: '+invoice['uuid']+'\n\nPRODUCTOS / SERVICIOS DEL XML\n'+'\n'.join(lines)+'\n\n'+'\n'.join(totals)
    title=', '.join(names) or 'Factura'
    return title[:220]+' · '+cash(event['amount'],currency),detail
