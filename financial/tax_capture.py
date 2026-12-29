"""Reparación de captura local contra un acuse vinculado, con valores anteriores auditados.

No presenta declaraciones ni transforma una diferencia de estimación en un ajuste SAT.
"""
import json
from sqlalchemy import select
from .models import TaxDocument,TaxDeclaration,TaxPeriod,TaxPayment,TaxEvent,Setting
from .declarations import json_values
from .validation import day,today,money,required
from .tax_pdf import extract_tax_pdf

LABELS=dict(filed_date='Presentación',due_date='Vencimiento de obligación',due_confirmed='Vencimiento confirmado',
    capture_expires='Vigencia de línea',operation='Operación SAT',isr_due='ISR a cargo',iva_due='IVA a cargo',
    isr_favor='ISR a favor',iva_favor='IVA a favor',surcharges='Recargos',adjustment='Actualización')


def _plan(store,session,document_id):
    doc=session.get(TaxDocument,document_id)
    if not doc or not doc.active or doc.kind not in ('Declaración / acuse','Corrección / complementaria'):
        raise ValueError('Seleccione un acuse activo vinculado a una declaración presentada.')
    dec=session.get(TaxDeclaration,doc.declaration_id) if doc.declaration_id else None
    if not dec or dec.state!='Presentada' or dec.period_id!=doc.period_id:
        raise ValueError('El acuse debe tener una revisión presentada compatible; concilie primero su relación.')
    meta=extract_tax_pdf(store.tax_document_path(dict(path=doc.path,sha256=doc.sha256)))
    p=session.get(TaxPeriod,dec.period_id);issuer=session.get(Setting,'issuer').value['rfc']
    if not meta.get('format') or meta.get('rfc')!=[issuer] or meta.get('year')!=[str(p.year)] or meta.get('frequency')!=p.frequency or p.frequency=='Mensual' and meta.get('month')!=[str(p.month)]:
        raise ValueError('El PDF no identifica de forma única el RFC, ejercicio y periodo del registro.')
    kind=meta.get('declaration_type')
    if kind not in ('Normal','Complementaria') or (dec.kind=='Normal')!=(kind=='Normal'):
        raise ValueError('El tipo del acuse no coincide con la revisión. No se cambia la cadena de declaraciones.')
    operation=meta.get('operation','')
    if not operation or dec.operation and dec.operation!=operation:
        raise ValueError('La operación SAT está ausente o corresponde a otra presentación.')
    if session.scalar(select(TaxDeclaration.id).where(TaxDeclaration.period_id==p.id,TaxDeclaration.id!=dec.id,TaxDeclaration.operation==operation,TaxDeclaration.state!='Anulada')):
        raise ValueError('Otra revisión ya tiene esta operación SAT; concilie el posible duplicado.')
    amounts=meta.get('amounts',{});taxes={k.split('_')[0].upper() for k in amounts}
    if taxes!={tax for tax in ('ISR','IVA') if tax in dec.obligation}:
        raise ValueError('Los impuestos del acuse no coinciden con las obligaciones del registro.')
    values={k:meta[k] for k in ('filed_date','due_date','capture_expires','operation') if meta.get(k)}
    if not values.get('filed_date') or day(values['filed_date'])>today():raise ValueError('La fecha de presentación del PDF está ausente o es futura.')
    for key in ('filed_date','due_date','capture_expires'):
        if key in values:values[key]=day(values[key])
    if 'due_date' in values:values['due_confirmed']=True
    for key in ('isr_due','iva_due','isr_favor','iva_favor'):
        if key in amounts:values[key]=money(amounts[key])
    for tax in taxes:
        prefix=tax.lower()
        # Un total explícitamente cero descarta un cargo; no se reconstruyen bases.
        if prefix+'_total' in amounts and money(amounts[prefix+'_total'])==0:values[prefix+'_due']=money(0)
    values.update({k:money(v) for k,v in meta.get('charges',{}).items() if k in ('surcharges','adjustment')})
    if any(values.get(k,getattr(dec,k))<0 for k in ('isr_due','iva_due','isr_favor','iva_favor','surcharges','adjustment')):
        raise ValueError('El PDF contiene importes negativos no admitidos.')
    for tax in ('isr','iva'):
        if values.get(tax+'_due',getattr(dec,tax+'_due')) and values.get(tax+'_favor',getattr(dec,tax+'_favor')):
            raise ValueError('La captura dejaría cargo y favor simultáneos; requiere revisión manual.')
    changes={k:dict(label=LABELS[k],before=json_values(getattr(dec,k)),after=json_values(v)) for k,v in values.items() if getattr(dec,k)!=v}
    if any(k in changes for k in ('isr_due','iva_due','isr_favor','iva_favor','surcharges','adjustment')):
        if dec.amount_mode!='Acumulado del periodo' or dec.annual_data.get('enabled'):
            raise ValueError('Hay un ajuste detallado o importes adicionales: concilie manualmente antes de cambiar la captura.')
    parent=session.get(TaxDeclaration,dec.parent_id) if dec.parent_id else None
    if parent and parent.filed_date and values['filed_date']<parent.filed_date:raise ValueError('La fecha del PDF precede a la declaración original.')
    if session.scalar(select(TaxDeclaration.id).where(TaxDeclaration.parent_id==dec.id,TaxDeclaration.state=='Presentada',TaxDeclaration.filed_date!='',TaxDeclaration.filed_date<values['filed_date'])):
        raise ValueError('La fecha del PDF es posterior a una corrección relacionada.')
    if session.scalar(select(TaxPayment.id).where(TaxPayment.declaration_id==dec.id,TaxPayment.active==True,TaxPayment.date<values['filed_date'])):
        raise ValueError('Un pago bancario activo precede a la fecha del PDF; concilie primero ese pago.')
    for other in session.scalars(select(TaxDocument).where(TaxDocument.declaration_id==dec.id,TaxDocument.active==True,TaxDocument.id!=doc.id)):
        if other.kind not in ('Declaración / acuse','Corrección / complementaria'):continue
        other_meta=extract_tax_pdf(store.tax_document_path(dict(path=other.path,sha256=other.sha256)))
        if not other_meta.get('format'):continue
        for k,v in values.items():
            observed=other_meta.get('amounts',{}).get(k,other_meta.get('charges',{}).get(k,other_meta.get(k)))
            if observed is not None and str(observed)!=str(v):raise ValueError('Hay acuses vinculados con datos distintos; concilie los documentos antes de modificar la captura.')
    preview=dict(document_id=doc.id,declaration_id=dec.id,period_id=p.id,name=doc.name,sha256=doc.sha256,changes=changes)
    return preview,values,meta,dec,doc


def tax_capture_preview(store,document_id):
    with store.sessions() as session:return _plan(store,session,document_id)[0]


def reconcile_tax_capture(store,document_id,reason,expected=None):
    reason=required(reason,'Motivo / fuente de la reparación de captura')
    with store.transaction() as session:
        session.connection().exec_driver_sql('BEGIN IMMEDIATE')
        plan,values,meta,dec,doc=_plan(store,session,document_id)
        if expected is not None and expected!=plan:raise ValueError('La captura cambió desde la vista previa. Revise los cambios de nuevo.')
        if not plan['changes']:return plan
        for key in plan['changes']:setattr(dec,key,values[key])
        doc.metadata_json=meta
        history=list(dec.source_data.get('capture_repairs',[]))
        history.append(dict(document_id=doc.id,sha256=doc.sha256,reason=reason,changes=plan['changes']))
        dec.source_data={**dec.source_data,'capture_repairs':history}
        session.add(TaxEvent(period_id=dec.period_id,declaration_id=dec.id,action='Captura conciliada con acuse',notes=json.dumps(dict(reason=reason,**plan),ensure_ascii=False)))
        return plan
