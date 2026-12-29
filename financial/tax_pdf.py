"""Lectura conservadora del resumen de acuses SAT; no reconstruye bases ausentes."""
import re,unicodedata
from pathlib import Path
from .validation import day,money
MONTHS={'ENERO':1,'FEBRERO':2,'MARZO':3,'ABRIL':4,'MAYO':5,'JUNIO':6,'JULIO':7,'AGOSTO':8,'SEPTIEMBRE':9,'SETIEMBRE':9,'OCTUBRE':10,'NOVIEMBRE':11,'DICIEMBRE':12}

def extract_tax_pdf(path):
    from pypdf import PdfReader
    path=Path(path)
    if path.stat().st_size>30*1024*1024:raise ValueError('PDF mayor que 30 MB.')
    try:
        reader=PdfReader(path)
        if reader.is_encrypted:return {'pdf_status':'PDF protegido: revisión manual'}
        if len(reader.pages)>60:return {'pdf_status':'Documento extenso: revisión manual'}
        text='\n'.join(p.extract_text(extraction_mode='layout') or '' for p in reader.pages)
    except Exception:return {'pdf_status':'No se pudo extraer texto: revisión manual'}
    text=unicodedata.normalize('NFKD',text.upper());text=''.join(c for c in text if not unicodedata.combining(c))
    if 'ACUSE DE RECIBO' not in text or 'IMPUESTOS FEDERALES' not in text:
        return {'pdf_status':'Formato no reconocido; no se infieren importes'}
    meta={'format':'Acuse SAT: lectura local','summary_only':True}
    def find(pattern):
        match=re.search(pattern,text)
        return match.group(1).strip() if match else ''
    for key,pattern in [('rfc',r'RFC:\s*([A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3})'),('year',r'EJERCICIO:\s*([0-9]{4})')]:
        val=find(pattern)
        if val:meta[key]=[val]
    frequency=find(r'PERIODICIDAD:\s*(MENSUAL|ANUAL)')
    if not frequency and 'DECLARACION DEL EJERCICIO' in text:frequency='ANUAL'
    if frequency:meta['frequency']=frequency.title()
    kind=find(r'TIPO DE DECLARACION:\s*(NORMAL|COMPLEMENTARIA)')
    if kind:meta['declaration_type']=kind.title()
    correction=find(r'TIPO DE COMPLEMENTARIA:\s*([^\n]+)')
    if correction:meta['correction_type']=correction
    month=find(r'PER[IÍ]ODO DE LA DECLARACION:\s*([A-Z]+)')
    if month in MONTHS:meta['month']=[str(MONTHS[month])]
    for key,pattern in [('filed_date',r'FECHA Y HORA DE PRESENTACION:\s*([0-9]{2}/[0-9]{2}/[0-9]{4})'),
                        ('due_date',r'(?:VENCIMIENTO OBLIGACION|FECHA DE VENCIMIENTO):\s*([0-9]{2}/[0-9]{2}/[0-9]{4})'),
                        ('capture_expires',r'VIGENTE HASTA:\s*([0-9]{2}/[0-9]{2}/[0-9]{4})')]:
        val=find(pattern)
        if val:
            try:meta[key]=day(val.replace('/','-'))
            except ValueError:pass
    operation=find(r'NUMERO DE OPERACION:\s*([0-9]+)')
    if operation:meta['operation']=operation
    amounts={};charges={'surcharges':money(0),'adjustment':money(0)}
    for block in re.split(r'CONCEPTO DE PAGO\s*[0-9]+\s*:',text)[1:]:
        tax='isr' if 'ISR' in block[:180] else 'iva' if 'IVA' in block[:180] else None
        if not tax:continue
        for suffix,pattern in [('favor',r'\bA FAVOR:\s*([0-9,]+(?:\.[0-9]{1,2})?)'),('due',r'(?:^|\n)\s*A CARGO:\s*([0-9,]+(?:\.[0-9]{1,2})?)'),('total',r'\bCANTIDAD A CARGO:\s*([0-9,]+(?:\.[0-9]{1,2})?)')]:
            match=re.search(pattern,block)
            if match:amounts[tax+'_'+suffix]=str(money(match.group(1).replace(',','')))
        for key,pattern in [('surcharges',r'\bRECARGOS:\s*([0-9,]+(?:\.[0-9]{1,2})?)'),('adjustment',r'\b(?:PARTE ACTUALIZADA|ACTUALIZACION):\s*([0-9,]+(?:\.[0-9]{1,2})?)')]:
            match=re.search(pattern,block)
            if match:charges[key]+=money(match.group(1).replace(',',''))
    if amounts:meta['amounts']=amounts
    if any(charges.values()):meta['charges']={k:str(v) for k,v in charges.items()}
    return meta
