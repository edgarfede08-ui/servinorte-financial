"""Tabla de cálculo y evidencia: cifras declaradas no sustituyen los cobros reales."""
from decimal import Decimal,ROUND_FLOOR
from .models import Invoice,Payment,TaxPeriod
from .validation import money,display_date

D=Decimal
ROUNDING_SOURCE='https://wwwmat.sat.gob.mx/articulo/22109/articulo-20'

def payment_pesos(value):
    """CFF 20: pago positivo, 01–50 centavos abajo, 51–99 arriba."""
    amount=money(value)
    if amount<0:raise ValueError('El ajuste de pago requiere un importe no negativo.')
    whole=amount.to_integral_value(rounding=ROUND_FLOOR)
    return whole+(1 if amount-whole>D('.50') else 0)


def document_differences(document,declaration):
    meta=document['metadata_json'];rows=[]
    if not meta.get('format') or not declaration:return rows
    for key,title in [('due_date','Vencimiento'),('filed_date','Presentación'),('capture_expires','Vigencia línea'),('operation','Operación SAT')]:
        if meta.get(key) and declaration.get(key)!=meta[key]:rows.append((title,declaration.get(key,''),meta[key]))
    for key,value in meta.get('amounts',{}).items():
        if key in ('isr_due','iva_due','isr_favor','iva_favor') and money(value)!=declaration[key]:rows.append((key,declaration[key],money(value)))
    for key,value in meta.get('charges',{}).items():
        if key in ('surcharges','adjustment') and money(value)!=declaration[key]:rows.append((key,declaration[key],money(value)))
    kind=meta.get('declaration_type')
    if kind and (declaration['kind']=='Normal')!=(kind=='Normal'):rows.append(('Tipo de declaración',declaration['kind'],kind))
    return rows


def monthly_reconciliation(store,result):
    from .fiscal import components
    from .fiscal_periods import confirmed_payments,month_period
    month=result['month'];t=result['totals'];rows=[];period=next((p for p in store.all(TaxPeriod) if p['frequency']=='Mensual' and f'{p["year"]}-{p["month"]:02d}'==month),None)
    case=store.tax_case(period['id']) if period else None
    def add(concept,calculated=None,declared=None,note='',status='',**extra):
        delta=money(calculated-declared) if isinstance(calculated,D) and isinstance(declared,D) else None
        rows.append(dict(id=str(len(rows)),concept=concept,calculated=calculated,declared=declared,difference=delta,
            status=status or ('Coincide' if delta==0 else 'Diferencia' if delta is not None else 'Desglose'),note=note,**extra))
    def declared(tax,favor=False):
        if not case or not any(tax.upper() in scope for scope in case['currents']):return None
        return case['favor' if favor else 'expected'][tax]
    bounds=month_period(month)
    add('Periodo de los cobros',calculated=bounds['label'],status='Por fecha de cobro',note=f'Del {display_date(bounds["start"])} al {display_date(bounds["end"])}. Una factura PPD emitida antes se reconoce por el pago efectivo, documentado en FechaPago del complemento; emitir el REP no vuelve a generar ingreso.')
    add('Presentación: fecha base',calculated=display_date(bounds['due_base']),status='Mes siguiente',note=bounds['note']+' La declaración presentada en un mes puede corresponder a cobros del mes anterior; consulta el periodo del acuse.')
    if case and case['current']:
        add('Importes declarados del mes',status='Acuse / captura SAT',note='Los importes de la columna Declarado corresponden a '+bounds['label']+'. Se conservan independientemente del cálculo local. Una diferencia requiere conciliar el detalle de determinación, CFDI y cobros; no demuestra que el SAT haya incluido cobros de otro mes.')
    add('Ingresos cobrados sin IVA',t['income'],note='CFDI de ingreso activos vinculados a cobros confirmados del mes; no usa solo fecha de emisión.')
    add('Tasa ISR',str(t['isr_rate']*100)+'%',note='Tarifa RESICO configurada, sobre la base cobrada del mes.')
    add('ISR determinado',t['isr_gross'],note='Base cobrada × tasa ISR. No se deducen los gastos.')
    add('ISR retenido en cobros',t['withheld_isr'],note='Retenciones de CFDI / impuestos DR de complementos aplicados.')
    add('ISR estimado a cargo',t['isr_due'],declared('isr'),note='Máximo de ISR determinado menos retenido y cero.')
    add('Exceso de retención ISR',t['isr_retention_excess'],declared('isr',True),note='Referencia del cálculo; no constituye devolución autorizada ni compensación con IVA.')
    add('ISR a cargo: pago en pesos',payment_pesos(t['isr_due']),declared('isr'),note='Ajuste de pago a pesos, CFF 20; no se redondean cada factura ni las retenciones. '+ROUNDING_SOURCE)
    add('IVA trasladado cobrado',t['vat'],note='IVA de los cobros efectivos incluidos en el mes.')
    add('Menos IVA retenido',t['withheld_vat'],note='Retenciones relacionadas con los cobros de este periodo.')
    add('Menos IVA acreditable revisado',t['credit_vat'],note='Solo pagos de CFDI recibidos y acreditamiento revisado; no se extrae IVA de gastos sin XML.')
    add('IVA estimado a cargo',t['vat_due'],declared('iva'),note='IVA cobrado − retenido − acreditable revisado, si es positivo.')
    add('IVA estimado a favor',t['vat_favor'],declared('iva',True),note='Importe negativo del balance IVA, expresado positivo.')
    add('IVA a cargo: pago en pesos',payment_pesos(t['vat_due']),declared('iva'),note='Ajuste final de pago CFF 20. No se convierte una diferencia en acreditamiento sin evidencia.')
    if not case or not case['current']:add('Declaración del periodo',status='Pendiente',note='No hay presentación vigente registrada para el mes seleccionado.')
    else:
        for scope,dec in case['currents'].items():
            add('Presentación '+scope,declared=dec['filed_date'],note='La fecha de presentación no determina el mes de los cobros. Periodo: '+month)
            if dec['due_date']:add('Vencimiento obligación '+scope,declared=display_date(dec['due_date']),status='Confirmado' if dec['due_confirmed'] else 'Por confirmar',note='Fecha registrada para esta obligación. Puede diferir de la fecha base legal por los plazos aplicables; cotejar el acuse. No es el mes de los cobros ni la vigencia de la línea de captura.')
            if dec['capture_expires']:add('Vigencia línea de captura '+scope,declared=display_date(dec['capture_expires']),status='Línea de captura',note='Vigencia del documento de pago, distinta del vencimiento de obligación. No confirma que se haya pagado en banco.')
            docs=[d for d in case['documents'] if d['active'] and d['declaration_id']==dec['id'] and d['kind'] in ('Declaración / acuse','Corrección / complementaria')]
            if not docs:add('Acuse '+scope,status='Documento pendiente',note='Adjunta el PDF/XML de esta revisión desde el botón de análisis mensual.')
            for doc in docs:
                for title,captured,observed in document_differences(doc,dec):
                    add(title+' · registro / PDF',captured,observed,note=doc['name']+'. Revisar la captura; el PDF no sobrescribe el registro automáticamente.',status='Revisar captura',document_id=doc['id'])
                if doc['metadata_json'].get('summary_only'):add('Alcance del acuse '+scope,status='Resumen SAT',note='El acuse confirma importes finales; no contiene las bases ni el detalle de acreditamientos de la declaración completa.')
    invoices={i['id']:i for i in store.all(Invoice)};payments,_=confirmed_payments(store)
    for p in payments:
        if not p['active'] or p['invoice_id'] or not p['date'].startswith(month):continue
        matches=[]
        for inv in invoices.values():
            if not inv['active'] or inv['kind']!='I' or inv['direction']!='Emitida' or inv['currency']!='MXN' or not p['order_id'] or inv['order_id']!=p['order_id']:continue
            received=sum((v['amount'] for v in payments if v['active'] and v['invoice_id']==inv['id']),D(0))
            if p['amount']<=inv['total']-received:matches.append(inv)
        if len(matches)==1:
            inv=matches[0];parts=components(inv,p['amount'])
            add('Cobro sin CFDI vinculado #'+str(p['id']),p['amount'],status='Vínculo pendiente',note=f'{display_date(p["date"])} · {inv["method"]} · {inv["uuid"]}. Base potencial {money(parts["base"]):.2f}, IVA {money(parts["vat"]):.2f}, ISR retenido {money(parts["withheld_isr"]):.2f}. No incluido hasta confirmar el vínculo.',action='link_payment',payment_id=p['id'],invoice_id=inv['id'])
        else:add('Cobro sin CFDI vinculado #'+str(p['id']),p['amount'],status='Por conciliar',note='No hay una coincidencia única de factura y orden. Revisa Cobros y pagos; no se vincula por similitud de importe.')
    for inv in invoices.values():
        if not inv['active'] or inv['kind']!='I' or inv['direction']!='Emitida' or inv['method']!='PPD':continue
        related=[p for p in payments if p['invoice_id']==inv['id']]
        if inv['date'][:7]==month:
            other_dates=sorted({p['date'] for p in related if p['date'][:7]!=month})
            if other_dates:
                periods=', '.join(month_period(m)['label'] for m in sorted({d[:7] for d in other_dates}))
                add('PPD: cobro en otro mes',status='Fuera de este periodo',note=f'CFDI {inv["uuid"]}, emitido {display_date(inv["date"][:10])}. Cobros: '+', '.join(display_date(d) for d in other_dates)+f'. Corresponden a {periods}; esos movimientos no se suman a {bounds["label"]}.',invoice_id=inv['id'])
        elif any(p['date'][:7]==month for p in related):
            dated=sorted({p['date'] for p in related if p['date'][:7]==month})
            add('PPD: factura de mes anterior' if inv['date'][:7]<month else 'PPD: revisar fecha de factura',status='Periodo del cobro',note=f'CFDI {inv["uuid"]}, emitido {display_date(inv["date"][:10])}. Cobros del mes: '+', '.join(display_date(d) for d in dated)+'. Se reconoce solo el importe de estos movimientos, una vez, en '+bounds['label']+'.',invoice_id=inv['id'])
    return dict(rows=rows,case=case,period_id=period['id'] if period else None,source=ROUNDING_SOURCE)
