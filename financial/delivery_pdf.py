"""Relación de cantidades confirmadas; nunca representa un cobro."""
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate,Paragraph,Table,TableStyle,Spacer
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from .validation import display_date


def delivery_pdf(data,target,assets):
    batch=data['batch']
    if not batch or not batch['active']:raise ValueError('El PDF requiere una recepción real y vigente.')
    target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    if 'DeliverySans' not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont('DeliverySans',str(Path(assets)/'fonts/DejaVuSans.ttf')))
    style=ParagraphStyle('Entrega',fontName='DeliverySans',fontSize=9,leading=13)
    p=lambda text:Paragraph(escape(str(text)),style)
    flow=[p('SERVINORTE · RELACIÓN DE MERCANCÍA ENTREGADA'),Spacer(1,14),p('Folio: ENT-'+str(batch['id']).zfill(6)),p('Emisor: '+data['issuer']['name']),p('Cliente: '+data['client']['name']+' · RFC: '+data['client']['rfc']),p('Grupo: '+data['order']['code']),p('Fecha real: '+display_date(batch['date'])),p('Cotización de referencia: '+', '.join(data['latest'])),Spacer(1,15)]
    rows=[[p(x) for x in ('Producto','Referencia','Cotizado','Entregado','Unidad')]]
    for row in data['rows']:
        if row['delivered']:rows.append([p(row['name']),p(row['reference']),p(row['quoted']),p(row['delivered']),p(row['unit'])])
    table=Table(rows,colWidths=[215,105,65,65,65],repeatRows=1)
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e5eff5')),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8),('LINEBELOW',(0,0),(-1,-1),.4,colors.HexColor('#c4d3df'))]))
    flow+=[table,Spacer(1,16),p('Factura(s): '+(', '.join(i['uuid'] for i in data['invoices']) or 'Por adjuntar')),p(batch['notes']),Spacer(1,16),p('Comprobante administrativo de entrega. No acredita un pago ni constituye un CFDI. Recibió: ____________________ Firma: ____________________')]
    SimpleDocTemplate(str(target),leftMargin=36,rightMargin=36,topMargin=36,bottomMargin=45).build(flow);target.chmod(0o600);return target
