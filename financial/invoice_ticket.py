"""Ticket de lectura del XML verificado; conserva importes y desglose originales."""
from copy import deepcopy
from decimal import Decimal,InvalidOperation
from html import escape
from .cfdi import parse_cfdi
from .models import Invoice
from .validation import display_date

TAXES={'001':'ISR','002':'IVA','003':'IEPS'}


def decimal_value(value):
    try:
        result=Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation,ValueError,TypeError):return None


def amount(value,currency='',precise=False):
    number=decimal_value(value)
    if number is None:return 'Sin dato'
    places=max(2,min(16,-number.as_tuple().exponent)) if precise else 2
    return f'${number:,.{places}f}'+(' '+currency if currency else '')


def tax_label(tax):
    name=TAXES.get(tax.get('Impuesto'),tax.get('Impuesto') or 'Impuesto sin clave')
    retained=tax.get('node')=='Retencion'
    return name+(' retenido' if retained else ' trasladado')


def tax_rate(tax):
    if tax.get('TipoFactor')=='Exento':return 'Exento'
    rate=decimal_value(tax.get('TasaOCuota'))
    if rate is None:return ''
    return format((rate*100 if tax.get('TipoFactor')=='Tasa' else rate).normalize(),'f')+('%' if tax.get('TipoFactor')=='Tasa' else ' por unidad')


def ticket_model(store,invoice_id):
    saved=store.get(Invoice,invoice_id)
    if saved['kind'] not in ('I','E'):raise ValueError('El ticket de conceptos corresponde a una factura o nota de crédito.')
    invoice=deepcopy(saved);source='Registro guardado';warnings=[];failures=[]
    xmls=[d for d in store.invoice_documents(invoice_id) if d['kind']=='XML']
    for doc in xmls:
        try:
            parsed=parse_cfdi(store.tax_document_path(doc))
            if parsed['uuid']!=saved['uuid'] or parsed['kind']!=saved['kind']:raise ValueError('El XML no corresponde al folio de esta factura.')
            if any(decimal_value(parsed[k])!=decimal_value(saved[k]) for k in ('subtotal','discount','vat','withheld_isr','withheld_vat','total')):
                warnings.append('Hay diferencias con el resumen guardado; este ticket muestra los valores del XML original.')
            invoice.update(parsed);source='XML adjunto verificado';break
        except Exception as exc:failures.append(str(exc))
    else:
        warnings.append('Vista del registro guardado: '+('el XML no está disponible o no supera la verificación.' if xmls else 'no hay XML adjunto.'))
        if failures:warnings.append(failures[0])
    rows=[]
    for index,item in enumerate(invoice['data'].get('items',[]),1):
        rows.append(dict(index=index,name=str(item.get('Descripcion') or 'Sin descripción'),sat_code=str(item.get('ClaveProdServ') or 'Sin dato'),
            quantity=str(item.get('Cantidad') or 'Sin dato'),unit=' - '.join(str(item[k]) for k in ('ClaveUnidad','Unidad') if item.get(k)) or 'Sin dato',
            price=item.get('ValorUnitario'),subtotal=item.get('Importe'),discount=item.get('Descuento'),taxes=deepcopy(item.get('taxes',[]))))
    taxes=invoice['data'].get('global_taxes')
    if taxes is None:
        taxes=[dict(node=node,Impuesto=code,Importe=str(invoice[key])) for node,code,key in
            [('Traslado','002','vat'),('Retencion','001','withheld_isr'),('Retencion','002','withheld_vat')] if decimal_value(invoice[key])]
    warnings.extend(invoice['data'].get('warnings',[]))
    return dict(invoice=invoice,source=source,rows=rows,taxes=taxes,warnings=warnings)


def ticket_html(ticket,compact=False):
    inv=ticket['invoice'];currency=inv['currency'];esc=lambda value:escape(str(value))
    text=['<html><body style="font-family:DejaVu Sans;font-size:9pt;color:#283d51">',
        '<h2 style="color:#278c83">'+('Nota de crédito ' if inv['kind']=='E' else 'Factura ')+esc(inv['folio'] or inv['uuid'][:8])+'</h2>',
        '<p><b>UUID:</b> '+esc(inv['uuid'])+'<br><b>Fecha:</b> '+esc(display_date(inv['date']))+' · '+esc(currency)+' · '+esc(inv['method'])+
        '<br><b>Emisor:</b> '+esc(inv['issuer_name'])+' · '+esc(inv['issuer_rfc'])+'<br><b>Cliente:</b> '+esc(inv['receiver_name'])+' · '+esc(inv['receiver_rfc'])+
        '<br><b>Origen:</b> '+esc(ticket['source'])+'</p>']
    for warning in ticket['warnings']:text.append('<p style="color:#a36200">'+esc(warning)+'</p>')
    headers=['Cant.','Producto / servicio','Clave SAT','Unidad','Precio unitario','Subtotal partida','Impuestos de la partida']
    text.append('<table width="100%" border="0" cellspacing="0" cellpadding="7">'+('' if compact else '<tr bgcolor="#edf3f8">'+''.join('<th align="left">'+h+'</th>' for h in headers)+'</tr>'))
    for row in ticket['rows']:
        tax_lines=[]
        for tax in row['taxes']:
            line=('− ' if tax.get('node')=='Retencion' else '+ ')+tax_label(tax)+' '+tax_rate(tax)
            if tax.get('Importe') is not None:line+=': '+amount(tax['Importe'])
            if tax.get('Base') is not None:line+=' (base '+amount(tax['Base'])+')'
            tax_lines.append(esc(line))
        tax_text='<br>'.join(tax_lines) or '<span style="color:#7a8793">Sin desglose por concepto en XML</span>'
        subtotal=esc(amount(row['subtotal']))
        if decimal_value(row['discount']):subtotal+='<br>Descuento: −'+esc(amount(row['discount']))
        if compact:
            text.append('<tr bgcolor="#edf3f8"><td colspan="2"><b>'+str(row['index'])+'. '+esc(row['name'])+'</b><br>Clave SAT: '+esc(row['sat_code'])+'</td></tr>')
            text.append('<tr><td>Cantidad / unidad</td><td>'+esc(row['quantity'])+' · '+esc(row['unit'])+'</td></tr>')
            text.append('<tr><td>Precio unitario</td><td>'+esc(amount(row['price'],precise=True))+'</td></tr><tr><td>Subtotal partida</td><td>'+subtotal+'</td></tr>')
            text.append('<tr><td>Impuestos</td><td>'+tax_text+'</td></tr>')
        else:
            cells=[esc(row['quantity']),esc(row['name']),esc(row['sat_code']),esc(row['unit']),esc(amount(row['price'],precise=True)),subtotal,tax_text]
            text.append('<tr bgcolor="'+('#f6f9fb' if row['index']%2 else '#ffffff')+'">'+''.join('<td valign="top">'+cell+'</td>' for cell in cells)+'</tr>')
    if not ticket['rows']:text.append('<tr><td colspan="7">No se encontraron conceptos en el registro.</td></tr>')
    text.append('</table><p style="color:#788694">Subtotal por partida: importe XML antes del descuento. Precios e impuestos conservan los valores originales.</p>')
    totals=[('Subtotal',inv['subtotal'])]
    if decimal_value(inv['discount']):totals.append(('Descuento (−)',inv['discount']))
    totals.extend((('− ' if tax.get('node')=='Retencion' else '+ ')+tax_label(tax)+((' '+tax_rate(tax)) if tax_rate(tax) else ''),tax.get('Importe')) for tax in ticket['taxes'] if tax.get('Importe') is not None)
    totals.append(('TOTAL NETO',inv['total']))
    text.append('<table align="right" cellspacing="0" cellpadding="7">'+''.join('<tr'+(' bgcolor="#e6f4ef"' if label=='TOTAL NETO' else '')+'><td><b>'+esc(label)+'</b></td><td align="right">'+esc(amount(value,currency))+'</td></tr>' for label,value in totals)+'</table>')
    text.append('</body></html>');return ''.join(text)
