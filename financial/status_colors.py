"""Paleta compartida: el texto del estado siempre permanece visible."""
import unicodedata
from PySide6.QtGui import QColor

PALETTE={
 'blue':('#1456bd','#e7efff'), 'cyan':('#006b83','#dff5fa'),
 'purple':('#7143a5','#f0e8fa'), 'teal':('#006b61','#dff4ee'),
 'green':('#17643b','#e2f3e7'), 'amber':('#865100','#fff0cc'),
 'red':('#a32630','#fde7e9'), 'gray':('#536170','#edf0f3')}
STATUS_KEYS={'state','status','quote_status','po_status','document_state','correction_state','level','isr_status','iva_status','payment_status','reported_isr','reported_iva','delivery_status','collection_status','billing_status','rep_status','application'}

def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFD',str(value)).casefold() if not unicodedata.combining(c))

def category(value):
    text=normalized(value).strip()
    if any(x in text for x in ('no presentada','no presentad','cancelad','anulad','excluid','error','vencida','vencido')):return 'red'
    if any(x in text for x in ('extemporan','fuera de plazo','refactur','correccion','complementaria','revision / alternativa','alternativa / revision')):return 'purple'
    if any(x in text for x in ('exenta','excenta','sin importe a pagar','saldo a favor')):return 'teal'
    if any(x in text for x in ('pendiente','por cobrar','no pagada','no pagado','parcial','revisar','por confirmar','en proceso','autorizada')):return 'amber'
    if any(x in text for x in ('pagada','pagado','cumplida','completado','complemento de pago subido','c. de pago subido')):return 'green'
    if 'pago recibido' in text:return 'green'
    if any(x in text for x in ('borrador','sin registro','sin presentacion','no aplica','sustituida','informativa')):return 'gray'
    if any(x in text for x in ('entregada','mercancia entregada','entrega realizada')):return 'teal'
    if any(x in text for x in ('orden de compra','autorizacion')):return 'purple'
    if 'enviada' in text:return 'cyan'
    if text in ('ok','correcto','activa','activo','aplicada','confirmado'):return 'green'
    return 'blue'

def style_item(item,key,value,row):
    cat=None
    if key in STATUS_KEYS:cat=category(value)
    elif key=='active':cat='green' if value else 'gray'
    elif key=='accepted':cat='blue' if value else 'gray'
    elif key=='direction':cat='blue' if value=='Emitida' else 'red' if value=='Recibida' else None
    elif key=='kind' and value in ('Ingreso','Egreso'):cat='blue' if value=='Ingreso' else 'red'
    elif key in ('captured_isr','captured_iva','source_total') and value is not None and value<0:cat='teal'
    elif key in ('isr_favor','iva_favor','vat_favor') and value:cat='teal'
    if cat:
        foreground,background=PALETTE[cat];item.setForeground(QColor(foreground));item.setBackground(QColor(background))
        font=item.font();font.setBold(True);item.setFont(font)
        item.setToolTip(item.toolTip()+'\nColor de estado; consulta el texto y la evidencia del registro.')

LEGEND='Colores: <span style="color:#1456bd">● Generada / presentada</span> · <span style="color:#006b83">● Enviada</span> · <span style="color:#17643b">● Pagada / cumplida</span> · <span style="color:#006b61">● Entregada / sin cargo</span> · <span style="color:#865100">● Pendiente</span> · <span style="color:#7143a5">● Corrección / revisión</span> · <span style="color:#a32630">● Cancelada / vencida / error</span> · <span style="color:#536170">● Borrador / sin registro</span>'
