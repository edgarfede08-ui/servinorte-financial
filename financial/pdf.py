from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, KeepTogether
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from .validation import cash, display_date
from .catalogs import label as catalog_label,UNITS

NAVY=colors.HexColor('#18364c'); BLUE=colors.HexColor('#166e96'); LIGHT=colors.HexColor('#edf3f7')

def quote_pdf(quote, target, assets):
    target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    fonts=Path(assets)/'fonts'
    for name,file in [('AppSans','DejaVuSans.ttf'),('AppSans-Bold','DejaVuSans-Bold.ttf'),('AppSans-Italic','DejaVuSans-Oblique.ttf'),('AppSans-BoldItalic','DejaVuSans-BoldOblique.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(name,str(fonts/file)))
    pdfmetrics.registerFontFamily('AppSans',normal='AppSans',bold='AppSans-Bold',italic='AppSans-Italic',boldItalic='AppSans-BoldItalic')
    styles=getSampleStyleSheet()
    for style in styles.byName.values():
        if not hasattr(style,'fontName'):continue
        original=style.fontName
        style.fontName='AppSans-Bold' if 'Bold' in original else ('AppSans-Italic' if 'Italic' in original or 'Oblique' in original else 'AppSans')
    styles.add(ParagraphStyle(name='BodySmall',fontName='AppSans',fontSize=9,leading=13,spaceAfter=4))
    styles.add(ParagraphStyle(name='Tiny',fontName='AppSans',fontSize=8,leading=11))
    styles.add(ParagraphStyle(name='RightSmall',fontName='AppSans',fontSize=9,leading=13,alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name='Header',parent=styles['Tiny'],textColor=colors.white))
    def p(text,style='BodySmall'):
        return Paragraph(escape(str(text)).replace('\n','<br/>'),styles[style])
    issuer=quote['issuer_snapshot'];client=quote['client_snapshot'];flow=[]
    logo=Path(assets)/'Logo.png'
    if logo.exists():
        width,height=ImageReader(str(logo)).getSize()
        w=min(155,width*60/height);image=Image(str(logo),width=w,height=w*height/width)
    else:
        image=p('SERVINORTE','Heading1')
    heading=Table([[image,p('COTIZACIÓN\n'+quote['folio'],'Heading2')]],colWidths=[300,223])
    heading.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('ALIGN',(1,0),(1,0),'RIGHT')]))
    flow+=[heading,Spacer(1,12),p(issuer['name'],'Heading3'),p(issuer['address']),
           p(f"RFC: {issuer['rfc']}  |  Régimen: {issuer['regime']} - RESICO"),
           p(f"Razón social: {issuer['legal_name']}"),p(f"Tel. {issuer['phone']}  |  {issuer['email']}"),Spacer(1,10)]
    info=Table([[p('CLIENTE','Heading4'),p('CONDICIONES','Heading4')],
                [p(f"{client['name']}\nRFC: {client['rfc'] or 'Por confirmar'}\nC.P.: {client['postal_code'] or 'Por confirmar'}\nRégimen: {client['regime'] or 'Por confirmar'}\nUso CFDI: {client.get('use_cfdi') or 'G03'} - {('Gastos en general' if (client.get('use_cfdi') or 'G03')=='G03' else '')}\n{client['address']}"),
                 p(f"Fecha: {display_date(quote['date'])}\nVigencia: {display_date(quote['valid_until'])}\nMoneda: {quote['currency']}\nPago: {quote['terms']}\nCotizó: {issuer['contact']}")],
                [p(f"Contacto: {client['contact']}\nTeléfono: {client['phone']}\nCorreo: {client['email']}"),p('')]],colWidths=[280,243])
    info.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),LIGHT),('VALIGN',(0,0),(-1,-1),'TOP'),
                             ('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10)]))
    flow+=[info,Spacer(1,17)]
    rows=[[p(h,'Header') for h in ['#','Producto / datos SAT','Referencia','Cant.','P. unitario','Importe']]]
    for index,item in enumerate(quote['items'],1):
        detail=item['name']+'\n'+item.get('description','')
        if item.get('discount_pct','0')!='0':detail+=f"\nDescuento: {item['discount_pct']}%"
        detail+=f"\nIVA: {float(item['vat_rate'])*100:g}% | {item.get('unit','Pieza')}"
        detail+='\nClave SAT: '+(item.get('sat_code') or 'Por confirmar')
        detail+='\nUnidad SAT: '+(catalog_label(item['sat_unit'],UNITS) if item.get('sat_unit') else 'Por confirmar')
        rows.append([p(index,'Tiny'),p(detail,'Tiny'),p(item.get('sku',''),'Tiny'),p(item['quantity'],'Tiny'),
                     p(cash(item['price'],''),'Tiny'),p(cash(item['amount'],''),'Tiny')])
    table=Table(rows,colWidths=[32,209,78,39,80,85],repeatRows=1,hAlign='LEFT')
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),NAVY),('TEXTCOLOR',(0,0),(-1,0),colors.white),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,LIGHT]),('VALIGN',(0,0),(-1,-1),'TOP'),
        ('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8),
        ('LINEBELOW',(0,0),(-1,0),1,BLUE),('LINEBELOW',(0,1),(-1,-1),.3,colors.HexColor('#dbe4eb'))]))
    totals=[]
    for label,key in [('Subtotal','subtotal'),('IVA trasladado','vat'),('Retención ISR','withheld_isr'),('Retención IVA','withheld_vat'),('TOTAL','total')]:
        totals.append([p(label),p(cash(quote[key],quote['currency']),'RightSmall')])
    summary=Table(totals,colWidths=[150,155],hAlign='RIGHT')
    summary.setStyle(TableStyle([('BACKGROUND',(0,-1),(-1,-1),LIGHT),('LINEABOVE',(0,-1),(-1,-1),1,BLUE),
                                ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
    flow+=[table,Spacer(1,14),KeepTogether([summary,Spacer(1,14),p(quote['notes']),
           p('Documento administrativo de cotización. No es un CFDI timbrado.','Tiny')])]
    def footer(canvas,doc):
        canvas.saveState();canvas.setStrokeColor(BLUE);canvas.line(36,39,A4[0]-36,39)
        canvas.setFont('AppSans',8);canvas.setFillColor(NAVY)
        canvas.drawString(36,25,quote['folio']);canvas.drawRightString(A4[0]-36,25,f'Página {doc.page}')
        canvas.restoreState()
    doc=SimpleDocTemplate(str(target),pagesize=A4,rightMargin=36,leftMargin=36,topMargin=32,bottomMargin=54,
                          title='Cotización '+quote['folio'],author=issuer['name'])
    doc.build(flow,onFirstPage=footer,onLaterPages=footer)
    return target


def payment_receipt_pdf(receipt, target, assets):
    """Recibo de abono sin CFDI; los importes se toman de la instantánea inmutable."""
    target = Path(target); target.parent.mkdir(parents=True, exist_ok=True)
    for name, file in [('ReceiptSans', 'DejaVuSans.ttf'), ('ReceiptSans-Bold', 'DejaVuSans-Bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(Path(assets) / 'fonts' / file)))
    pdfmetrics.registerFontFamily('ReceiptSans', normal='ReceiptSans', bold='ReceiptSans-Bold')
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='ReceiptBody', fontName='ReceiptSans', fontSize=9, leading=13, spaceAfter=5))
    styles.add(ParagraphStyle(name='ReceiptTitle', fontName='ReceiptSans-Bold', fontSize=19, leading=24, textColor=NAVY))
    styles.add(ParagraphStyle(name='ReceiptSection', fontName='ReceiptSans-Bold', fontSize=11, leading=16, textColor=BLUE, spaceAfter=7))
    def p(value, style='ReceiptBody'):
        # Rompe cadenas extensas (referencias bancarias) sin perder ni interpretar caracteres.
        return Paragraph(escape(str(value)).replace('\n', '<br/>'), styles[style])
    data = receipt['snapshot']; issuer = data['issuer']; client = data['client']; currency = data['currency']
    flow = []
    logo = Path(assets) / 'Logo.png'
    if logo.exists():
        width, height = ImageReader(str(logo)).getSize()
        flow += [Image(str(logo), width=min(160, width * 48 / height), height=min(160, width * 48 / height) * height / width, hAlign='LEFT'), Spacer(1, 12)]
    flow += [p('RECIBO DE ABONO', 'ReceiptTitle'), p('COMPROBANTE ADMINISTRATIVO - SIN EFECTOS FISCALES', 'ReceiptSection')]
    if not receipt['active']:
        flow += [p('ANULADO - Este abono ya no se aplica al saldo.', 'ReceiptSection')]
    flow += [p(f'Folio: {receipt["folio"]}  |  Fecha de pago: {display_date(data["date"])}'),
             p(f'Emisión: {display_date(receipt["created"])}'), Spacer(1, 10), p(issuer['name'], 'ReceiptSection'),
             p(f'{issuer["legal_name"]}\nRFC: {issuer["rfc"]}\n{issuer["address"]}\nTel. {issuer["phone"]} | {issuer["email"]}'), Spacer(1, 10)]
    details = Table([[p('RECIBIMOS DE', 'ReceiptSection'), p('OPERACIÓN', 'ReceiptSection')],
                     [p(f'{client["name"]}\nRFC: {client["rfc"] or "No proporcionado"}\nTel. {client["phone"]}\n{client["address"]}'),
                      p(f'{data["code"]}\n{data["concept"]}\nSin comprobante fiscal\nMoneda: {currency}')]], colWidths=[263, 260])
    details.setStyle(TableStyle([('BACKGROUND', (0,0),(-1,-1), LIGHT), ('VALIGN',(0,0),(-1,-1),'TOP'),
                                ('LEFTPADDING',(0,0),(-1,-1),10), ('RIGHTPADDING',(0,0),(-1,-1),10)]))
    flow += [details, Spacer(1, 16), p('DATOS DEL ABONO', 'ReceiptSection'),
             p(f'Medio de pago: {data["bank"]}\nReferencia / movimiento: {data["movement"] or "No proporcionada"}'),
             Spacer(1, 8)]
    rows = [[p(label), p(cash(data[key], currency))] for label, key in [
        ('Total de la operación', 'total'), ('Saldo anterior al registro', 'balance_before'),
        ('ABONO RECIBIDO', 'amount'), ('Acumulado recibido al registro', 'received'), ('SALDO RESTANTE AL REGISTRO', 'balance_after')]]
    totals = Table(rows, colWidths=[315, 208])
    totals.setStyle(TableStyle([('BACKGROUND',(0,2),(-1,2),LIGHT), ('BACKGROUND',(0,-1),(-1,-1),LIGHT),
        ('LINEABOVE',(0,-1),(-1,-1),1,BLUE), ('VALIGN',(0,0),(-1,-1),'TOP'),
        ('TOPPADDING',(0,0),(-1,-1),7), ('BOTTOMPADDING',(0,0),(-1,-1),7)]))
    flow += [totals, Spacer(1, 14)]
    if data['notes']: flow += [p('Observaciones', 'ReceiptSection'), p(data['notes'])]
    flow += [Spacer(1, 10), p('Este recibo documenta un abono registrado en SERVINORTE. No es una factura ni un CFDI timbrado. '
                             'Los saldos corresponden al momento del registro; consulta el estado de cuenta para conocer el saldo actual.')]
    def footer(canvas, doc):
        canvas.saveState(); canvas.setStrokeColor(BLUE); canvas.line(36, 39, A4[0]-36, 39)
        canvas.setFont('ReceiptSans', 8); canvas.setFillColor(NAVY)
        canvas.drawString(36,25,receipt['folio'] + (' - ANULADO' if not receipt['active'] else ''))
        canvas.drawRightString(A4[0]-36,25,f'Página {doc.page}'); canvas.restoreState()
    doc = SimpleDocTemplate(str(target), pagesize=A4, rightMargin=36, leftMargin=36, topMargin=32, bottomMargin=54,
                            title='Recibo administrativo ' + receipt['folio'], author=issuer['name'])
    doc.build(flow, onFirstPage=footer, onLaterPages=footer)
    return target
