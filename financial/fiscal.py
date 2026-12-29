"""Estimaciones RESICO PF basadas en movimientos efectivamente confirmados."""
from decimal import Decimal
from .models import Invoice, Payment, Order, Expense, TaxPeriod
from .validation import money, day, number, period
from .fiscal_periods import month_period,year_period,confirmed_payments,period_documents,REVIEWED_ON,SOURCES

D = Decimal

def rate_for(income, policy):
    for limit, rate in policy['brackets']:
        if income <= D(limit):
            return D(rate)
    return D(policy['brackets'][-1][1])

def components(inv, amount):
    if inv['total'] <= 0:
        return {k: D(0) for k in ('base','vat','withheld_isr','withheld_vat')}
    ratio = D(amount) / inv['total']
    return dict(base=(inv['subtotal']-inv['discount'])*ratio, vat=inv['vat']*ratio,
                withheld_isr=inv['withheld_isr']*ratio, withheld_vat=inv['withheld_vat']*ratio)

def monthly(store, month, extra_income='0', extra_vat='0'):
    month=period(month)
    extra_income=number(extra_income,'Ingreso adicional'); extra_vat=number(extra_vat,'IVA adicional')
    invoices={i['id']:i for i in store.all(Invoice)}
    payments,invalid_payments=confirmed_payments(store)
    orders={o['id']:o for o in store.all(Order)}
    totals=dict(income=D(0), vat=D(0), withheld_isr=D(0), withheld_vat=D(0), credit_vat=D(0),
                paid_expenses=D(0), investment=D(0), projected_income=D(0), projected_vat=D(0),
                projected_isr_ret=D(0), projected_vat_ret=D(0), annual_income=D(0))
    evidence=[]; warnings=[];bounds=month_period(month)
    for pay in invalid_payments:
        try:assigned=day(pay['date'])
        except ValueError:assigned=''
        if not assigned or assigned.startswith(month):
            warnings.append(f'Pago {pay["id"]}: fecha ausente, inválida o futura; excluido hasta confirmar la fecha efectiva.')
    for i in invoices.values():
        if i['active'] and i['kind']=='E' and i['date'].startswith(month):
            warnings.append(f'Nota de crédito {i["uuid"]}: ajuste fiscal manual pendiente de revisión.')
        if i['active'] and i['currency'] not in ('MXN','XXX') and i['date'].startswith(month):
            warnings.append(f'{i["uuid"]}: moneda extranjera excluida.')
    for p in payments:
        inv=invoices.get(p['invoice_id'])
        if not inv:
            if p['date'].startswith(month):
                warnings.append(f'Pago {p["id"]} sin CFDI: excluido de la estimación fiscal automática; regularizar y conciliar, no implica exención.')
            continue
        if not inv['active'] or inv['currency']!='MXN' or inv['kind']!='I':
            continue
        parts=components(inv,p['amount'])
        # Los impuestos DR son específicos del pago; la base ISR usa proporción del CFDI.
        rep=invoices.get(p['complement_id'])
        if rep and rep['active']:
            doc=next((x for x in rep['data']['payments'] if rep['uuid']+':'+x['index']==p['rep_key']),None)
            if doc and doc['taxes']:
                parts['vat']=sum((D(x.get('ImporteDR','0')) for x in doc['taxes'] if x['node']=='TrasladoDR' and x.get('ImpuestoDR')=='002'),D(0))
                parts['withheld_vat']=sum((D(x.get('ImporteDR','0')) for x in doc['taxes'] if x['node']=='RetencionDR' and x.get('ImpuestoDR')=='002'),D(0))
                parts['withheld_isr']=sum((D(x.get('ImporteDR','0')) for x in doc['taxes'] if x['node']=='RetencionDR' and x.get('ImpuestoDR')=='001'),D(0))
        if p['date'][:4]==month[:4] and p['date'][:7]<=month and inv['direction']=='Emitida':
            totals['annual_income']+=parts['base']
        if not p['date'].startswith(month):
            continue
        evidence.append(dict(date=p['date'],uuid=inv['uuid'],direction=inv['direction'],amount=p['amount'],
                             payment_id=p['id'],invoice_date=inv['date'][:10],method=inv['method'],
                             complement_uuid=rep['uuid'] if rep and rep['active'] else '',
                             source=p['source'],**{k:money(v) for k,v in parts.items()}))
        if inv['direction']=='Emitida':
            totals['income']+=parts['base'];totals['vat']+=parts['vat']
            totals['withheld_isr']+=parts['withheld_isr'];totals['withheld_vat']+=parts['withheld_vat']
            if inv['method']=='PPD' and not (rep and rep['active']):
                warnings.append(f'{inv["uuid"]}: pago confirmado sin complemento activo; impuestos prorrateados para estimación.')
        if inv['method']=='PUE' and inv['date'][:7]!=p['date'][:7]:
            warnings.append(f'{inv["uuid"]}: PUE con pago en mes distinto de emisión; cotejar precarga SAT y posible corrección.')
        if inv['direction']=='Recibida' and inv['creditable']:
            if inv['withheld_vat'] or inv['withheld_isr']:
                warnings.append(f'{inv["uuid"]}: gasto con retenciones; IVA excluido hasta revisar entero y acreditamiento.')
            else:
                totals['credit_vat']+=parts['vat']
        elif inv['direction']=='Recibida':
            warnings.append(f'{inv["uuid"]}: IVA del gasto pendiente de revisión de acreditamiento.')
    for i in invoices.values():
        if not i['active'] or i['direction']!='Emitida' or i['kind']!='I' or i['currency']!='MXN':
            continue
        o=orders.get(i['order_id'])
        if not o or not o['due_date'].startswith(month) or o['state'].startswith('D.'):
            continue
        received=sum((p['amount'] for p in payments if p['invoice_id']==i['id']),D(0))
        remaining=max(D(0),i['total']-received)
        parts=components(i,remaining)
        totals['projected_income']+=parts['base'];totals['projected_vat']+=parts['vat']
        totals['projected_isr_ret']+=parts['withheld_isr'];totals['projected_vat_ret']+=parts['withheld_vat']
    for e in store.all(Expense):
        if e['active'] and e['date'].startswith(month):
            totals['paid_expenses']+=e['amount']
            if e['kind']=='Inversión':totals['investment']+=e['amount']
    policy=store.settings('tax'); rate=rate_for(totals['income'],policy)
    totals['isr_rate']=rate;totals['isr_gross']=money(totals['income']*rate)
    totals['isr_net']=totals['isr_gross']-totals['withheld_isr']
    totals['isr_due']=max(D(0),totals['isr_net'])
    totals['isr_retention_excess']=max(D(0),-totals['isr_net'])
    totals['vat_balance']=totals['vat']-totals['withheld_vat']-totals['credit_vat']
    totals['vat_due']=max(D(0),totals['vat_balance'])
    totals['vat_favor']=max(D(0),-totals['vat_balance'])
    projected_base=totals['income']+totals['projected_income']+extra_income
    projected_rate=rate_for(projected_base,policy)
    totals['forecast_income']=projected_base
    totals['forecast_isr']=max(D(0),money(projected_base*projected_rate)-totals['withheld_isr']-totals['projected_isr_ret'])
    totals['forecast_vat']=totals['vat_balance']+totals['projected_vat']-totals['projected_vat_ret']+extra_vat
    if totals['annual_income']>D(policy['annual_limit']):
        warnings.append('Ingresos registrados superan límite anual RESICO: esta tabla puede dejar de aplicar.')
    if month<policy['effective_from']:
        warnings.append('Mes anterior a la vigencia de la política fiscal configurada.')
    warnings.extend(['Estimación administrativa: no consulta vigencia/cancelación SAT ni presenta declaraciones.',
                     'ISR calculado sin deducir gastos. Base e impuestos parciales prorrateados, salvo impuestos DR disponibles.',
                     'Proyección supone cobrar saldos de facturas con fecha estimada en el mes; no incluye gastos futuros.',
                     'Notas de crédito, saldos fiscales previos, moneda extranjera y ajustes de declaración requieren revisión.'])
    documents=period_documents(store,bounds['start'],bounds['end'])
    for row in documents:
        if row['state'] in ('PUE sin pago confirmado','Complemento pendiente de aplicar'):
            warnings.append(f'{row["uuid"]}: {row["state"]}; revisar CFDI y conciliación del periodo.')
    from .tax_reconciliation import payment_pesos
    return dict(month=month, totals={k:money(v) if k!='isr_rate' else v for k,v in totals.items()},
                payment_reference=dict(isr=payment_pesos(totals['isr_due']),iva=payment_pesos(totals['vat_due'])),
                evidence=evidence,warnings=list(dict.fromkeys(warnings)),policy=policy,period=bounds,
                documents=documents,reviewed_on=REVIEWED_ON,sources=SOURCES)


def annual(store, year):
    """Consolidado de doce estimaciones mensuales; no determina deuda anual ISR."""
    year=int(year)
    if not 2022<=year<=2100: raise ValueError('Ejercicio inválido.')
    keys=('income','vat','withheld_isr','withheld_vat','credit_vat','vat_due','vat_favor','isr_gross','isr_due','isr_retention_excess')
    totals={k:D(0) for k in keys};rows=[];warnings=[];documents={};bounds=year_period(year)
    cases={p['month']:store.tax_case(p['id']) for p in store.all(TaxPeriod)
           if p['frequency']=='Mensual' and p['year']==year}
    from .validation import today
    for month in range(1,13):
        result=monthly(store,f'{year}-{month:02d}');t=result['totals'];c=cases.get(month)
        for doc in result['documents']:documents[doc['id']]=doc
        for k in keys: totals[k]+=t[k]
        rows.append(dict(month=f'01-{month:02d}-{year}',month_number=month,period_start=result['period']['start'],
                         period_end=result['period']['end'],due_base=result['period']['due_base'],**{k:t[k] for k in keys},
                         declared_isr=c['expected']['isr'] if c else D(0),declared_iva=c['expected']['iva'] if c else D(0),
                         bank_isr=c['paid']['isr'] if c else D(0),bank_iva=c['paid']['iva'] if c else D(0),
                         bank_total=c['paid_total'] if c else D(0),isr_status=c['isr_status'] if c else 'Por confirmar',iva_status=c['iva_status'] if c else 'Por confirmar',status=c['status'] if c else 'Sin registro'))
        common=('Estimación administrativa:','ISR calculado sin','Proyección supone','Notas de crédito, saldos fiscales')
        for w in result['warnings']:
            if w.startswith(common): continue
            global_warning=w.startswith(('Nota de crédito ', 'Ingresos registrados superan')) or 'moneda extranjera excluida' in w
            warnings.append(w if global_warning else f'01-{month:02d}-{year}: {w}')
        if result['evidence'] and f'{year}-{month:02d}'<today()[:7] and (not c or not c['current']):
            warnings.append(f'01-{month:02d}-{year}: hay actividad fiscal y no hay presentación registrada. Adjunte el acuse si ya declaró.')
    totals.update(bank_isr=sum((r['bank_isr'] for r in rows),D(0)),bank_iva=sum((r['bank_iva'] for r in rows),D(0)))
    warnings.append('El consolidado suma cálculos mensuales: no constituye un ajuste anual. '+bounds['annual_note'])
    return dict(year=year,rows=rows,totals=totals,warnings=list(dict.fromkeys(warnings)),period=bounds,
                documents=sorted(documents.values(),key=lambda d:(d['date'],str(d['id']))),sources=SOURCES,reviewed_on=REVIEWED_ON)
