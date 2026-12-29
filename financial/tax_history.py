"""Importación revisable de tablas fiscales TSV/CSV; conserva estados reportados.

No inventa fechas de presentación, originales de complementarias ni pagos de banco.
"""
import csv
import hashlib
import io
import re
from decimal import Decimal as D
from pathlib import Path
from sqlalchemy import select
from .models import TaxPeriod,TaxDeclaration,TaxImport,TaxEvent
from .declarations import REPORTED_STATUSES
from .validation import money,day
from .status_colors import normalized

MONTHS={name:i for i,name in enumerate(['enero','febrero','marzo','abril','mayo','junio','julio','agosto','septiembre','octubre','noviembre','diciembre'],1)}
MONTHS.update({k[:3]:v for k,v in list(MONTHS.items())});MONTHS['setiembre']=9;MONTHS['sep']=9

def amount(value):
    if not str(value).strip():return D(0)
    return money(str(value).replace('$','').replace(',','').replace('\u00a0','').replace(' ',''))

def spanish_date(value):
    value=' '.join(str(value).split())
    if not value:return ''
    try:return day(value)
    except ValueError:pass
    match=re.search(r'(\d{1,2})\s+de\s+([a-záéíóú]+)\s+del?\s+(\d{2,4})',value.casefold())
    if not match:raise ValueError('Fecha histórica no reconocida: '+value)
    dd,mm,yy=match.groups();month=MONTHS.get(normalized(mm));year=int(yy);year=year+2000 if year<100 else year
    if not month:raise ValueError('Mes de fecha no reconocido: '+mm)
    return day(f'{int(dd):02d}-{month:02d}-{year}')

def reported_status(value):
    text=normalized(value).replace('excenta','exenta').replace('extemporaneo','extemporáneo')
    for status in REPORTED_STATUSES:
        if normalized(status)==normalized(text):return status
    if not text.strip():return 'Por confirmar'
    raise ValueError('Estado histórico desconocido: '+str(value))

def read_history(path):
    path=Path(path)
    if not path.is_file() or path.stat().st_size>5*1024*1024:raise ValueError('El archivo debe existir y pesar menos de 5 MB.')
    text=path.read_text(encoding='utf-8-sig');delimiter='\t' if '\t' in text.splitlines()[0] else ','
    rows=list(csv.DictReader(io.StringIO(text),delimiter=delimiter));results=[];seen=set()
    for index,raw in enumerate(rows,2):
        row={normalized(k or '').strip():v or '' for k,v in raw.items() if k is not None}
        title=row.get('mes','').strip()
        if not title:continue
        match=re.fullmatch(r'(\d{4})\s+([\wáéíóú]+)',title)
        if not match:raise ValueError(f'Fila {index}: mes / ejercicio inválido.')
        year,name=match.groups();year=int(year);frequency='Anual' if normalized(name)=='anual' else 'Mensual';month=0 if frequency=='Anual' else MONTHS.get(normalized(name))
        if month is None or not 2022<=year<=2100:raise ValueError(f'Fila {index}: periodo inválido.')
        key=(frequency,year,month)
        if key in seen:raise ValueError(f'Fila {index}: periodo repetido; importe las revisiones por separado.')
        seen.add(key);isr=amount(row.get('isr',''));iva=amount(row.get('iva',''));total=amount(row.get('total a pagar',''))
        status=reported_status(row.get('estatus isr',''));due=spanish_date(row.get('fecha limite de pago',''))
        notes=row.get('notas','');kind=row.get('declaracion','');issues=[]
        if frequency=='Anual' and iva:raise ValueError(f'Fila {index}: IVA anual no admitido; registre el impuesto en su mes.')
        if total>0 and total!=max(isr,D(0))+max(iva,D(0)):issues.append('El total de la fuente difiere de los cargos ISR + IVA; confirme créditos / cargos antes de conciliar.')
        if 'dejar sin efecto' in normalized(kind):issues.append('La fuente menciona dejar sin efecto y complementaria: faltan los acuses para reconstruir las revisiones; los importes no se anulan automáticamente.')
        if year==2026 and month==8 and '18 ago 2026' in normalized(notes):issues.append('La nota de agosto indica presentación el 18-08-2026, antes del cierre del mes: confirme fecha / periodo con el acuse.')
        placeholder=not any(row.get(k,'').strip() for k in ('declaracion','isr','iva','estatus isr','no. operacion','linea de captura'))
        results.append(dict(frequency=frequency,year=year,month=month,label=title,isr=isr,iva=iva,total=total,isr_status=status,due_date=due,
            operation=row.get('no. operacion','').strip(),capture_line=row.get('linea de captura','').strip(),digital_seal=row.get('sello digital','').strip(),
            kind=kind,notes=notes,placeholder=placeholder,issues=issues,raw=raw))
    if not results:raise ValueError('No hay periodos fiscales en el archivo.')
    return results


def import_history(store,path,paid_scope='ISR',annual_year_mode='Ejercicio declarado'):
    if paid_scope not in ('ISR','ISR e IVA'):raise ValueError('Alcance del pago inválido.')
    if annual_year_mode not in ('Ejercicio declarado','Año de presentación'):raise ValueError('Interpretación anual inválida.')
    rows=read_history(path);sha=hashlib.sha256(Path(path).read_bytes()).hexdigest()
    with store.transaction() as s:
        previous=s.scalar(select(TaxImport).where(TaxImport.sha256==sha))
        if previous:
            if previous.data['paid_scope']!=paid_scope or previous.data['annual_year_mode']!=annual_year_mode:
                raise ValueError('El archivo ya se importó con otras opciones. Revise «Estados / fecha» del expediente; no se cambia su interpretación ni se duplica automáticamente.')
            return dict(**previous.data,repeated=True)
        for row in rows:
            year=row['year']-(row['frequency']=='Anual' and annual_year_mode=='Año de presentación')
            existing=s.scalar(select(TaxPeriod).where(TaxPeriod.frequency==row['frequency'],TaxPeriod.year==year,TaxPeriod.month==row['month']))
            if existing and s.scalar(select(TaxDeclaration.id).where(TaxDeclaration.period_id==existing.id)):
                raise ValueError(f'{row["label"]}: ya tiene declaraciones. Revise el expediente; no se sobrescribe el historial.')
        relative,archived_sha=store.save_attachment(path)
        if archived_sha!=sha:raise ValueError('El archivo cambió durante la importación.')
        ids=[];count=0;placeholders=0
        for row in rows:
            year=row['year']-(row['frequency']=='Anual' and annual_year_mode=='Año de presentación')
            p=s.scalar(select(TaxPeriod).where(TaxPeriod.frequency==row['frequency'],TaxPeriod.year==year,TaxPeriod.month==row['month']))
            if not p:p=TaxPeriod(frequency=row['frequency'],year=year,month=row['month'],notes='Histórico importado: '+row['label']);s.add(p);s.flush()
            ids.append(p.id)
            if row['placeholder']:
                placeholders+=1;s.add(TaxEvent(period_id=p.id,action='Periodo sin datos importado',notes='No se presume presentado, pagado ni exento.'));continue
            status=row['isr_status'];state='No presentada' if status=='No presentada' else 'Por confirmar' if status=='Por confirmar' else 'Presentada'
            reported={'ISR':status}
            if row['frequency']=='Mensual' and paid_scope=='ISR e IVA' and status in ('Pagada','Presentada y pago extemporáneo'):reported['IVA']=status
            source=dict(raw=row['raw'],isr=str(row['isr']),iva=str(row['iva']),total=str(row['total']),issues=row['issues'],import_sha=sha,paid_scope=paid_scope)
            d=TaxDeclaration(period_id=p.id,revision=1,obligation='ISR' if row['frequency']=='Anual' else 'ISR e IVA',
                historical=True,state=state,kind='Complementaria' if 'complementaria' in normalized(row['kind']) else 'Normal',
                reported_statuses=reported,due_date=row['due_date'],due_confirmed=bool(row['due_date']),operation=row['operation'],capture_line=row['capture_line'],
                isr_due=max(row['isr'],D(0)),iva_due=max(row['iva'],D(0)),isr_favor=max(-row['isr'],D(0)),iva_favor=max(-row['iva'],D(0)),
                reason='Histórico: original / acuse por adjuntar' if 'complementaria' in normalized(row['kind']) else '',notes=row['notes'],
                digital_seal=row['digital_seal'],source_data=source,issuer_snapshot=store.settings('issuer'),estimate_snapshot={})
            s.add(d);s.flush();count+=1
            s.add(TaxEvent(period_id=p.id,declaration_id=d.id,action='Declaración histórica importada',notes=row['kind']+'; ISR: '+status+'. Sin fecha bancaria inventada.'))
        data=dict(period_ids=ids,declarations=count,placeholders=placeholders,paid_scope=paid_scope,annual_year_mode=annual_year_mode)
        s.add(TaxImport(sha256=sha,name=Path(path).name,path=relative,data=data))
        return dict(**data,repeated=False)
