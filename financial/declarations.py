"""Expedientes de declaraciones: importes SAT capturados y pagos bancarios reales.

Los borradores no sustituyen declaraciones presentadas. No se compensan impuestos
entre sí ni se calcula una anual ficticia a partir de tasas mensuales.
"""
from pathlib import Path
from decimal import Decimal as D
from datetime import date
import hashlib
from defusedxml import ElementTree as ET
from sqlalchemy import select
from .models import TaxPeriod, TaxDeclaration, TaxPayment, TaxDocument, TaxEvent, Expense, TaxImport, Setting
from .validation import day, today, number, money, required

RMF_SOURCE = 'https://www.sat.gob.mx/minisitio/NormatividadRMFyRGCE/documentos2026/rmf/rmf/RMF_2026-DOF-28122025.pdf'
ANNUAL_BASES = ['Por confirmar', 'Relevado / solo consolidado', 'Supuesto específico RESICO',
                'Otros ingresos / revisión', 'Histórico 2022-2023']
AMOUNT_MODES = ['Acumulado del periodo', 'Adicional de esta declaración']
REPORTED_STATUSES=['Por confirmar','Presentada','Presentada exenta de pago','Pagada','No presentada','Presentada y no pagada','Presentada y pago extemporáneo']
DECLARATION_KINDS=['Normal','Complementaria','Corrección por pago vencido','Complementaria: Modificación de obligaciones','Complementaria: Dejar sin efecto obligación','Complementaria: Obligación no presentada']
AMOUNTS = ('isr_due','iva_due','isr_favor','iva_favor','surcharges','adjustment','other_charges')


def json_values(value):
    if isinstance(value, D): return str(value)
    if isinstance(value, dict): return {k: json_values(v) for k,v in value.items()}
    if isinstance(value, list): return [json_values(v) for v in value]
    return value


def period_label(p):
    return f'01-{p["month"]:02d}-{p["year"]}' if p['frequency']=='Mensual' else str(p['year'])


def annual_adjustment(values):
    keys=('determined','monthly_credits','withholding_credits','other_credits')
    result={k:money(number(values.get(k,0),k)) for k in keys}
    result['enabled']=bool(values.get('enabled',False))
    net=result['determined']-sum((result[k] for k in keys[1:]),D(0))
    result.update(net=money(net),due=max(net,D(0)),favor=max(-net,D(0)))
    return result


class DeclarationStore:
    def ensure_tax_period(self, frequency, year, month=0, annual_basis='Por confirmar', notes=''):
        if frequency not in ('Mensual','Anual'): raise ValueError('Periodicidad inválida.')
        try: year=int(year);month=int(month)
        except (TypeError,ValueError): raise ValueError('Año / mes inválido.')
        if not 2022<=year<=2100: raise ValueError('Seleccione un ejercicio entre 2022 y 2100.')
        if frequency=='Mensual' and not 1<=month<=12: raise ValueError('Mes inválido.')
        if frequency=='Anual': month=0
        if annual_basis not in ANNUAL_BASES: raise ValueError('Supuesto anual inválido.')
        with self.transaction() as s:
            obj=s.scalar(select(TaxPeriod).where(TaxPeriod.frequency==frequency,TaxPeriod.year==year,TaxPeriod.month==month))
            if obj is None:
                obj=TaxPeriod(frequency=frequency,year=year,month=month,annual_basis=annual_basis,notes=str(notes).strip());s.add(obj);s.flush()
                s.add(TaxEvent(period_id=obj.id,action='Expediente creado',notes=f'{frequency} {year} / {month}'))
            return obj.id

    def update_tax_period(self, ident, annual_basis, notes):
        if annual_basis not in ANNUAL_BASES: raise ValueError('Supuesto anual inválido.')
        with self.transaction() as s:
            obj=s.get(TaxPeriod,ident)
            if not obj: raise ValueError('Expediente inexistente.')
            obj.annual_basis=annual_basis;obj.notes=str(notes).strip()
            s.add(TaxEvent(period_id=ident,action='Contexto actualizado',notes=annual_basis+'; '+obj.notes))

    def save_tax_declaration(self, period_id, data, ident=None):
        p=self.get(TaxPeriod,period_id);data=({**self.get(TaxDeclaration,ident),**data} if ident else dict(data))
        vals={k:money(number(data.get(k,0),k)) for k in AMOUNTS}
        for tax in ('isr','iva'):
            if vals[tax+'_due'] and vals[tax+'_favor']: raise ValueError(f'{tax.upper()}: capture a cargo o a favor, no ambos.')
        if p['frequency']=='Anual' and (vals['iva_due'] or vals['iva_favor']):
            raise ValueError('El IVA se controla por mes; el expediente anual es de ISR.')
        for k in ('filed_date','due_date','capture_expires'): vals[k]=day(data.get(k,''),optional=True)
        state=data.get('state','Borrador')
        historical=bool(data.get('historical',False))
        if state not in ('Borrador','Presentada','No presentada','Por confirmar'): raise ValueError('Estado inválido.')
        if state=='Presentada' and not vals['filed_date'] and not historical: raise ValueError('Indique la fecha de presentación.')
        if vals['filed_date'] and vals['filed_date']>today(): raise ValueError('La presentación no puede estar en el futuro.')
        obligation=data.get('obligation','ISR' if p['frequency']=='Anual' else 'ISR e IVA')
        if obligation not in ('ISR','IVA','ISR e IVA') or p['frequency']=='Anual' and obligation!='ISR':
            raise ValueError('Obligación inválida para el expediente.')
        for tax in ('ISR','IVA'):
            if tax not in obligation and (vals[tax.lower()+'_due'] or vals[tax.lower()+'_favor']):
                raise ValueError('Este acuse corresponde solo a '+obligation+'; capture el otro impuesto en su declaración.')
        reported=dict(data.get('reported_statuses',{}))
        if any(k not in ('ISR','IVA') or v not in REPORTED_STATUSES for k,v in reported.items()): raise ValueError('Estado reportado inválido.')
        vals.update(historical=historical,reported_statuses=reported,digital_seal=str(data.get('digital_seal','')).strip(),source_data=json_values(data.get('source_data',{})))
        vals['obligation']=obligation
        vals['state']=state;vals['due_confirmed']=bool(data.get('due_confirmed',False))
        if vals['due_confirmed'] and not vals['due_date']: raise ValueError('Indique el vencimiento confirmado.')
        vals['kind']=data.get('kind','Normal')
        if vals['kind'] not in DECLARATION_KINDS: raise ValueError('Tipo inválido.')
        vals['amount_mode']=data.get('amount_mode',AMOUNT_MODES[0])
        if vals['amount_mode'] not in AMOUNT_MODES: raise ValueError('Interpretación de importes inválida.')
        for k in ('operation','capture_line','reason','notes'): vals[k]=str(data.get(k,'')).strip()
        a=annual_adjustment(data.get('annual_data',{}));vals['annual_data']=json_values(a)
        if p['frequency']=='Anual' and a['enabled']:
            if p['annual_basis'] in ('Por confirmar','Relevado / solo consolidado'):
                raise ValueError('Confirme primero el supuesto que requiere declaración anual en «Contexto anual».')
            if vals['amount_mode']!=AMOUNT_MODES[0]: raise ValueError('El ajuste anual detallado requiere importes acumulados.')
            if vals['isr_due']!=a['due'] or vals['isr_favor']!=a['favor']:
                raise ValueError(f'El ajuste anual resulta a cargo {a["due"]:.2f} / a favor {a["favor"]:.2f}; concilie los importes capturados.')
        from .fiscal import monthly, annual
        estimate=monthly(self,f'{p["year"]}-{p["month"]:02d}')['totals'] if p['frequency']=='Mensual' else annual(self,p['year'])['totals']
        vals['estimate_snapshot']=json_values(estimate);vals['issuer_snapshot']=self.settings('issuer')
        with self.transaction() as s:
            revisions=list(s.scalars(select(TaxDeclaration).where(TaxDeclaration.period_id==period_id).order_by(TaxDeclaration.revision)))
            incompatible=[r for r in revisions if r.state=='Presentada' and r.obligation!=obligation and ('ISR e IVA' in (r.obligation,obligation))]
            if incompatible:
                raise ValueError('El expediente usa acuses conjuntos o separados. Conserve ese formato para evitar cargos duplicados.')
            scoped=[r for r in revisions if r.obligation==obligation]
            if ident:
                obj=s.get(TaxDeclaration,ident)
                if not obj or obj.period_id!=period_id or obj.state!='Borrador' or obj.obligation!=obligation: raise ValueError('Solo se pueden editar borradores del expediente.')
            else:
                live=[r for r in scoped if r.state=='Presentada'];parent=live[-1] if live else None
                if parent and vals['kind']=='Normal': raise ValueError('Ya hay una declaración presentada: registre una complementaria.')
                if not parent and vals['kind']!='Normal' and not historical: raise ValueError('Registre primero la declaración normal presentada.')
                if vals['kind']!='Normal': required(vals['reason'],'Motivo de la corrección')
                obj=TaxDeclaration(period_id=period_id,obligation=obligation,revision=max((r.revision for r in revisions),default=0)+1,parent_id=parent.id if parent else None)
                s.add(obj)
            if vals['kind']=='Normal' and obj.parent_id is not None or vals['kind']!='Normal' and obj.parent_id is None and not historical:
                raise ValueError('El tipo de declaración no coincide con su revisión original.')
            if vals['kind']!='Normal': required(vals['reason'],'Motivo de la corrección')
            if vals['kind']=='Normal' and vals['amount_mode']!=AMOUNT_MODES[0]:
                raise ValueError('La declaración normal debe contener el importe acumulado del periodo.')
            if vals['amount_mode']==AMOUNT_MODES[1] and (vals['isr_favor'] or vals['iva_favor']):
                raise ValueError('Para corregir saldos a favor use importes acumulados del periodo.')
            if vals['kind']=='Complementaria: Dejar sin efecto obligación':
                if any(vals[k] for k in AMOUNTS) or vals['amount_mode']!=AMOUNT_MODES[0]:
                    raise ValueError('Dejar sin efecto debe registrar cargos/favor en cero e importes acumulados; los pagos previos se conservan como exceso para revisión.')
            # Un borrador antiguo no puede sustituir la última revisión por accidente.
            if state=='Presentada':
                latest=next((r for r in reversed(scoped) if r.state=='Presentada'),None)
                if (latest.id if latest else None)!=obj.parent_id: raise ValueError('El borrador quedó desactualizado. Cree una corrección de la última presentación.')
                if latest and obj.revision<=latest.revision: raise ValueError('La revisión es anterior a la vigente.')
                if latest and vals['filed_date'] and latest.filed_date and vals['filed_date']<latest.filed_date: raise ValueError('La corrección no puede preceder a su declaración original.')
            for k,v in vals.items(): setattr(obj,k,v)
            s.flush();s.add(TaxEvent(period_id=period_id,declaration_id=obj.id,action='Declaración '+state.lower(),notes=f'Revisión {obj.revision}: {obj.kind}. {obj.reason}'))
            return obj.id

    def set_tax_evidence(self, ident, data):
        filed=day(data.get('filed_date',''),optional=True)
        if filed and filed>today():raise ValueError('La presentación no puede estar en el futuro.')
        reported={tax:data.get(tax,'Por confirmar') for tax in ('ISR','IVA')}
        if any(value not in REPORTED_STATUSES for value in reported.values()):raise ValueError('Estado reportado inválido.')
        reason=required(data.get('reason',''),'Motivo / fuente de actualización')
        with self.transaction() as s:
            dec=s.get(TaxDeclaration,ident)
            if not dec or dec.state=='Anulada':raise ValueError('Declaración inexistente o excluida.')
            if data.get('confirm_presented') and dec.state!='Presentada':
                if not filed:raise ValueError('Indique la fecha del acuse para confirmar la presentación.')
                others=list(s.scalars(select(TaxDeclaration).where(TaxDeclaration.period_id==dec.period_id,TaxDeclaration.id!=ident,TaxDeclaration.state=='Presentada')))
                if any(set(d.obligation.split()) & set(dec.obligation.split()) & {'ISR','IVA'} for d in others):raise ValueError('Ya hay una presentación de esta obligación; registre una corrección de la vigente.')
                dec.state='Presentada'
            if filed:
                parent=s.get(TaxDeclaration,dec.parent_id) if dec.parent_id else None
                if parent and parent.filed_date and filed<parent.filed_date:raise ValueError('La fecha precede a la declaración original.')
                if s.scalar(select(TaxDeclaration.id).where(TaxDeclaration.parent_id==ident,TaxDeclaration.state=='Presentada',TaxDeclaration.filed_date!='',TaxDeclaration.filed_date<filed)):
                    raise ValueError('La fecha es posterior a una corrección presentada; revise el acuse original.')
                if s.scalar(select(TaxPayment.id).where(TaxPayment.declaration_id==ident,TaxPayment.active==True,TaxPayment.date<filed)):
                    raise ValueError('La fecha de presentación es posterior a un pago activo relacionado.')
                dec.filed_date=filed
            dec.reported_statuses=reported
            if 'digital_seal' in data:dec.digital_seal=str(data['digital_seal']).strip()
            s.add(TaxEvent(period_id=dec.period_id,declaration_id=ident,action='Estados / evidencia actualizados',notes=reason+'; '+str(reported)))

    def add_tax_payment(self, period_id, data, proof=None):
        self.get(TaxPeriod,period_id);data=dict(data)
        vals={k:money(number(data.get(k,0),k)) for k in ('amount','isr_amount','iva_amount','charges_amount')}
        if vals['amount']<=0: raise ValueError('El pago real debe ser mayor que cero.')
        if sum((vals[k] for k in ('isr_amount','iva_amount','charges_amount')),D(0))>vals['amount']:
            raise ValueError('La distribución ISR + IVA + cargos supera el pago bancario.')
        vals['date']=day(data.get('date',''))
        if vals['date']>today(): raise ValueError('Un pago real no puede estar en el futuro.')
        for k in ('bank','movement','notes'): vals[k]=str(data.get(k,'')).strip()
        if not vals['movement'] and not proof: raise ValueError('Indique el movimiento bancario o adjunte un comprobante.')
        declaration_id=data.get('declaration_id') or None
        with self.transaction() as s:
            dec=s.get(TaxDeclaration,declaration_id) if declaration_id else None
            if not dec or dec.period_id!=period_id or dec.state!='Presentada': raise ValueError('Seleccione una declaración presentada del expediente para el pago.')
            if dec.filed_date and vals['date']<dec.filed_date: raise ValueError('El pago no puede preceder a la declaración relacionada.')
            if vals['movement'] and any(''.join(p.bank.casefold().split())==''.join(vals['bank'].casefold().split()) and p.movement.casefold()==vals['movement'].casefold() for p in s.scalars(select(TaxPayment).where(TaxPayment.active==True))):
                raise ValueError('Este banco / movimiento ya está registrado. Anule el registro incorrecto antes de corregirlo.')
            obj=TaxPayment(period_id=period_id,declaration_id=declaration_id,**vals);s.add(obj);s.flush()
            if proof: self._tax_document(s,period_id,proof,'Comprobante bancario',declaration_id,obj.id)
            s.add(TaxEvent(period_id=period_id,payment_id=obj.id,declaration_id=declaration_id,action='Pago bancario registrado',notes=f'{vals["amount"]:.2f} MXN; {vals["movement"]}'))
            return obj.id

    def void_tax_payment(self, ident, reason):
        reason=required(reason,'Motivo de anulación')
        with self.transaction() as s:
            obj=s.get(TaxPayment,ident)
            if not obj or not obj.active: raise ValueError('Pago inexistente o ya anulado.')
            obj.active=False;s.add(TaxEvent(period_id=obj.period_id,payment_id=ident,action='Pago anulado',notes=reason))

    def void_tax_declaration(self, ident, reason):
        reason=required(reason,'Motivo de exclusión')
        with self.transaction() as s:
            obj=s.get(TaxDeclaration,ident)
            if not obj or obj.state=='Anulada': raise ValueError('Declaración inexistente o ya excluida.')
            if s.scalar(select(TaxDeclaration.id).where(TaxDeclaration.parent_id==ident,TaxDeclaration.state!='Anulada')):
                raise ValueError('Tiene revisiones posteriores: exclúyalas primero.')
            if s.scalar(select(TaxPayment.id).where(TaxPayment.declaration_id==ident,TaxPayment.active==True)):
                raise ValueError('Anule primero sus pagos activos si este registro es incorrecto.')
            obj.state='Anulada';s.add(TaxEvent(period_id=obj.period_id,declaration_id=ident,action='Declaración excluida del cálculo',notes=reason))

    def tax_document_path(self, document):
        original=self.attachments/document['path'];path=original.resolve()
        if path.parent!=self.attachments.resolve() or original.is_symlink(): raise ValueError('Ruta de adjunto inválida.')
        if not path.is_file(): raise ValueError('El adjunto no existe.')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=document['sha256']: raise ValueError('El adjunto cambió: restaure el archivo desde un respaldo.')
        return path

    def _tax_document(self, s, period_id, source, kind, declaration_id=None, payment_id=None):
        source=Path(source);suffix=source.suffix.lower()
        allowed=('.pdf','.xml','.png','.jpg','.jpeg') if kind=='Comprobante bancario' else ('.pdf','.xml')
        if suffix not in allowed: raise ValueError('Adjunte PDF / XML; el comprobante bancario también admite PNG / JPG.')
        if not source.is_file() or source.stat().st_size>30*1024*1024: raise ValueError('Archivo inexistente o mayor que 30 MB.')
        raw=source.read_bytes();meta={}
        if suffix=='.pdf' and not raw.lstrip().startswith(b'%PDF-'): raise ValueError('El archivo no tiene una cabecera PDF válida.')
        if suffix=='.pdf' and kind!='Comprobante bancario':
            from .tax_pdf import extract_tax_pdf
            meta=extract_tax_pdf(source)
            if meta.get('format') and kind in ('Declaración / acuse','Corrección / complementaria','Línea de captura'):
                p=s.get(TaxPeriod,period_id);issuer=s.get(Setting,'issuer').value['rfc']
                if meta.get('rfc') and issuer not in meta['rfc']:raise ValueError('El RFC del acuse no coincide con el emisor.')
                if meta.get('year') and str(p.year) not in meta['year']:raise ValueError('El ejercicio del acuse no coincide con el expediente.')
                if meta.get('frequency') and meta['frequency']!=p.frequency:raise ValueError('La periodicidad del acuse no coincide con el expediente.')
                if p.frequency=='Mensual' and meta.get('month') and str(p.month) not in meta['month']:raise ValueError('El mes del acuse no coincide con el expediente.')
                dec=s.get(TaxDeclaration,declaration_id) if declaration_id else None
                if dec and dec.operation and meta.get('operation') and meta['operation']!=dec.operation:
                    raise ValueError('La operación SAT del acuse no coincide con la revisión elegida. Selecciona su revisión o registra la corrección.')
        if suffix=='.xml':
            try: root=ET.fromstring(raw,forbid_dtd=True,forbid_entities=True,forbid_external=True)
            except Exception as exc: raise ValueError('XML ilegible o inseguro: '+str(exc)) from exc
            meta['root']=root.tag.rsplit('}',1)[-1]
            # Solo etiquetas inequívocas. No inferir montos fiscales de un esquema desconocido.
            names={'rfc':'rfc','ejercicio':'year','anio':'year','año':'year','mes':'month'}
            for node in root.iter():
                fields=dict(node.attrib)
                if not len(node) and node.text: fields[node.tag.rsplit('}',1)[-1]]=node.text.strip()
                for k,v in fields.items():
                    target=names.get(k.rsplit('}',1)[-1].casefold())
                    if target: meta.setdefault(target,[]);meta[target]=sorted(set(meta[target]+[str(v).strip()]))
        digest=hashlib.sha256(raw).hexdigest()
        if s.scalar(select(TaxDocument.id).where(TaxDocument.period_id==period_id,TaxDocument.sha256==digest,TaxDocument.kind==kind,
                TaxDocument.declaration_id==declaration_id,TaxDocument.payment_id==payment_id,TaxDocument.active==True)):
            raise ValueError('El mismo documento ya está adjunto en este registro.')
        if payment_id and s.scalar(select(TaxDocument.id).join(TaxPayment,TaxDocument.payment_id==TaxPayment.id).where(
                TaxDocument.sha256==digest,TaxPayment.active==True,TaxDocument.active==True)):
            raise ValueError('Este comprobante ya respalda otro pago activo; revise antes de duplicarlo.')
        dest=self.attachments/(digest+suffix)
        if dest.exists() and (dest.is_symlink() or hashlib.sha256(dest.read_bytes()).hexdigest()!=digest):
            raise ValueError('El archivo archivado está alterado. Restaure el respaldo antes de adjuntarlo.')
        relative,sha=self.save_attachment(source)
        if sha!=digest: raise ValueError('El archivo cambió mientras se adjuntaba. Selecciónelo de nuevo.')
        doc=TaxDocument(period_id=period_id,declaration_id=declaration_id,payment_id=payment_id,kind=kind,name=source.name,path=relative,sha256=sha,metadata_json=meta)
        s.add(doc);s.flush();s.add(TaxEvent(period_id=period_id,declaration_id=declaration_id,payment_id=payment_id,action='Documento adjunto',notes=kind+': '+source.name))
        return doc.id

    def attach_tax_document(self, period_id, source, kind, declaration_id=None, payment_id=None):
        if kind not in ('Declaración / acuse','Corrección / complementaria','Línea de captura','Comprobante bancario','Otro documento'):
            raise ValueError('Tipo de documento inválido.')
        with self.transaction() as s:
            if not s.get(TaxPeriod,period_id): raise ValueError('Expediente inexistente.')
            if payment_id:
                pay=s.get(TaxPayment,payment_id)
                if not pay or pay.period_id!=period_id: raise ValueError('Pago ajeno al expediente.')
                declaration_id=pay.declaration_id
            if declaration_id:
                dec=s.get(TaxDeclaration,declaration_id)
                if not dec or dec.period_id!=period_id: raise ValueError('Declaración ajena al expediente.')
            if kind=='Comprobante bancario' and not payment_id: raise ValueError('Seleccione el pago correspondiente.')
            if kind in ('Declaración / acuse','Corrección / complementaria','Línea de captura') and not declaration_id:
                raise ValueError('Seleccione la revisión de la declaración correspondiente.')
            return self._tax_document(s,period_id,source,kind,declaration_id,payment_id)

    def exclude_tax_document(self, ident, reason):
        reason=required(reason,'Motivo de exclusión')
        with self.transaction() as s:
            obj=s.get(TaxDocument,ident)
            if not obj or not obj.active: raise ValueError('Documento inexistente o excluido.')
            if obj.payment_id:
                p=s.get(TaxPayment,obj.payment_id)
                remaining=s.scalar(select(TaxDocument.id).where(TaxDocument.payment_id==p.id,TaxDocument.id!=ident,TaxDocument.active==True,TaxDocument.kind=='Comprobante bancario'))
                if p.active and not p.movement and not remaining: raise ValueError('El pago quedaría sin comprobante ni movimiento; anule el pago o adjunte el documento correcto primero.')
            obj.active=False;s.add(TaxEvent(period_id=obj.period_id,declaration_id=obj.declaration_id,payment_id=obj.payment_id,action='Documento excluido',notes=obj.name+': '+reason))

    def tax_case(self, period_id, as_of=None):
        p=self.get(TaxPeriod,period_id);as_of=day(as_of or today())
        decs=sorted([d for d in self.all(TaxDeclaration) if d['period_id']==period_id],key=lambda d:d['revision'])
        pays=sorted([d for d in self.all(TaxPayment) if d['period_id']==period_id],key=lambda d:(d['date'],d['id']))
        docs=[d for d in self.all(TaxDocument) if d['period_id']==period_id]
        events=sorted([d for d in self.all(TaxEvent) if d['period_id']==period_id],key=lambda d:d['id'])
        live=[d for d in decs if d['state']=='Presentada' and (d['filed_date'] and d['filed_date']<=as_of or not d['filed_date'] and d['historical'])]
        current=live[-1] if live else None
        expected=dict(isr=D(0),iva=D(0),charges=D(0));favor=dict(isr=D(0),iva=D(0));charges_by_scope={};currents={}
        for d in live:
            scope=d['obligation'];currents[scope]=d
            taxes=[tax for tax in ('isr','iva') if tax.upper() in scope]
            charges=d['surcharges']+d['adjustment']+d['other_charges']
            if d['amount_mode']==AMOUNT_MODES[0]:
                for tax in taxes:expected[tax]=d[tax+'_due'];favor[tax]=d[tax+'_favor']
                charges_by_scope[scope]=charges
            else:
                for tax in taxes:expected[tax]+=d[tax+'_due'];favor[tax]+=d[tax+'_favor']
                charges_by_scope[scope]=charges_by_scope.get(scope,D(0))+charges
        expected['charges']=sum(charges_by_scope.values(),D(0))
        active=[v for v in pays if v['active'] and v['date']<=as_of]
        paid={k:sum((v[k+'_amount'] for v in active),D(0)) for k in ('isr','iva','charges')}
        paid_total=sum((v['amount'] for v in active),D(0));unallocated=paid_total-sum(paid.values(),D(0))
        outstanding={k:max(expected[k]-paid[k],D(0)) for k in expected}
        excess={k:max(paid[k]-expected[k],D(0)) for k in expected}
        paid_charges={scope:sum((v['charges_amount'] for v in active if any(d['id']==v['declaration_id'] and d['obligation']==scope for d in decs)),D(0)) for scope in charges_by_scope}
        outstanding['charges']=sum((max(charges_by_scope[scope]-paid_charges[scope],D(0)) for scope in charges_by_scope),D(0))
        excess['charges']=sum((max(paid_charges[scope]-charges_by_scope[scope],D(0)) for scope in charges_by_scope),D(0))
        debt=sum(outstanding.values(),D(0));overdue=False;late=False
        for scope,dec in currents.items():
            deadlines=[dec['due_date']] if dec['due_confirmed'] and dec['due_date'] else []
            if dec['capture_expires']: deadlines.append(dec['capture_expires'])
            scope_debt=sum((outstanding[tax] for tax in ('isr','iva') if tax.upper() in scope),D(0))
            scope_payments=[v for v in active if any(d['id']==v['declaration_id'] and d['obligation']==scope for d in decs)]
            scope_debt+=max(charges_by_scope.get(scope,D(0))-sum((v['charges_amount'] for v in scope_payments),D(0)),D(0))
            overdue=overdue or bool(scope_debt and deadlines and min(deadlines)<as_of)
            late=late or bool(dec['due_confirmed'] and dec['due_date'] and any(v['date']>dec['due_date'] for v in scope_payments))
        status='Sin presentación registrada' if not current else ('Sin importe a pagar' if not sum(expected.values(),D(0)) else ('Pago pendiente' if not paid_total else 'Pago parcial'))
        if current and not debt and sum(expected.values(),D(0)): status='Pagada'
        if current and unallocated: status='Conciliación de pago pendiente'
        if overdue: status='Vencida: revisar complementaria'
        if current and not debt and late: status='Pagada fuera de plazo: revisar cargos'
        if not current and any(d['state']=='Borrador' for d in decs): status='Borrador'
        reported={};tax_currents={};last_records={}
        for tax in ('ISR','IVA'):
            tax_currents[tax]=next((d for scope,d in currents.items() if tax in scope),None)
            last_records[tax]=tax_currents[tax] or next((d for d in reversed(decs) if tax in d['obligation'] and d['state'] not in ('Anulada','Borrador')),None)
            record=last_records[tax]
            value=record['reported_statuses'].get(tax,'Por confirmar') if record else 'Por confirmar'
            if value!='Por confirmar':reported[tax]=value
        report_pending=any(value in ('Pagada','Presentada y pago extemporáneo') and outstanding[tax.lower()]>0 for tax,value in reported.items())
        if report_pending:status='Pago reportado: pendiente conciliación'
        if not current and any(d['state']=='No presentada' for d in decs):status='No presentada'
        if not current and any(d['state']=='Por confirmar' for d in decs):status='Por confirmar'
        statuses={}
        for tax in ('ISR','IVA'):
            key=tax.lower();record=last_records[tax];tax_current=tax_currents[tax]
            if tax=='IVA' and p['frequency']=='Anual':value='No aplica'
            elif expected[key]>0 and not outstanding[key]:value='Presentada y pago extemporáneo' if late else 'Pagada'
            elif tax in reported:value=reported[tax]
            elif not tax_current:value='No presentada' if record and record['state']=='No presentada' else 'Por confirmar'
            elif tax_current['historical']:value='Por confirmar'
            else:value='Presentada exenta de pago' if not expected[key] else 'Presentada y no pagada'
            statuses[tax]=value
        return dict(period=p,period_label=period_label(p),declarations=decs,payments=pays,documents=docs,events=events,current=current,currents=currents,
            expected=expected,favor=favor,paid=paid,paid_total=paid_total,unallocated=unallocated,outstanding=outstanding,
            excess=excess,balance=debt,total=sum(expected.values(),D(0)),status=status,overdue=overdue,late=late,reported=reported,isr_status=statuses['ISR'],iva_status=statuses['IVA'],report_pending=report_pending)

    def tax_cases(self, year=None, frequency=None):
        rows=[]
        for p in self.all(TaxPeriod):
            if year and p['year']!=int(year) or frequency and p['frequency']!=frequency: continue
            c=self.tax_case(p['id']);cur=c['current']
            historical=next((d for d in reversed(c['declarations']) if d['state']!='Anulada' and d['source_data']),None)
            source=historical['source_data'] if historical and (not cur or cur['id']==historical['id']) else {}
            rows.append(dict(id=p['id'],frequency=p['frequency'],period=c['period_label'],year=p['year'],month=p['month'],
                captured_isr=D(source['isr']) if 'isr' in source else c['expected']['isr']-c['favor']['isr'],captured_iva=D(source['iva']) if 'iva' in source else c['expected']['iva']-c['favor']['iva'],source_total=D(source['total']) if 'total' in source else c['total'],capture_line=cur['capture_line'] if cur else (historical['capture_line'] if historical else ''),annual_basis=p['annual_basis'],isr_status=c['isr_status'],iva_status=c['iva_status'],status=c['status'],isr=c['expected']['isr'],iva=c['expected']['iva'],charges=c['expected']['charges'],
                total=c['total'],paid=c['paid_total'],balance=c['balance'],unallocated=c['unallocated'],
                revision=cur['revision'] if cur else '',operation=cur['operation'] if cur else '',due_date='; '.join(scope+': '+d['due_date'] for scope,d in c['currents'].items() if d['due_date'])))
        return sorted(rows,key=lambda r:(r['frequency'],r['year'],r['month']),reverse=True)

    def tax_diagnostics(self, year=None):
        findings=[]
        from .fiscal import monthly
        def add(level,ref,detail): findings.append((level,ref,detail))
        for p in self.all(TaxPeriod):
            if year and p['year']!=int(year): continue
            c=self.tax_case(p['id']);ref=p['frequency']+' '+c['period_label'];cur=c['current']
            if p['frequency']=='Anual' and p['annual_basis']=='Por confirmar': add('REVISAR',ref,'Confirme si corresponde anual de ISR; los pagos mensuales RESICO PF pueden ser definitivos (RMF 3.13.7).')
            if c['report_pending']: add('REVISAR',ref,'El histórico indica pago; falta registrar su fecha, importe y movimiento / comprobante para conciliar el banco.')
            if c['overdue'] and not c['report_pending']: add('REVISAR',ref,'Saldo pendiente con vencimiento confirmado / línea caducada: revise complementaria y cargos según SAT.')
            if c['late']: add('REVISAR',ref,'Pago posterior al vencimiento confirmado; verifique actualización, recargos y acuse.')
            if c['unallocated']: add('REVISAR',ref,f'Pago bancario sin distribución fiscal: {c["unallocated"]:.2f} MXN.')
            if any(c['excess'].values()): add('REVISAR',ref,'Pago distribuido superior al impuesto declarado: revise exceso; no se compensa automáticamente.')
            if any(not dec['due_confirmed'] for dec in c['currents'].values()) and c['balance']: add('REVISAR',ref,'Vencimiento de obligación por confirmar; no se presume mora por la fecha sugerida.')
            if cur and p['frequency']=='Mensual' and 'ISR e IVA' not in c['currents'] and len(c['currents'])==1:
                add('REVISAR',ref,'Solo hay acuse de '+cur['obligation']+': registre el otro impuesto si corresponde.')
            for dec in c['declarations']:
                if dec['state']=='Anulada':continue
                if dec['historical'] and dec['state']=='Presentada' and not dec['filed_date']:add('REVISAR',ref,f'Revisión {dec["revision"]}: falta fecha de presentación / acuse del histórico.')
                if dec['kind']!='Normal' and not dec['parent_id']:add('REVISAR',ref,'Complementaria histórica sin declaración original documentada; conserve la cadena al adjuntar acuses.')
                if p['frequency']=='Anual' and dec['due_date'] and dec['due_date']<=f'{p["year"]}-12-31':add('REVISAR',ref,'Vencimiento anual anterior al cierre del ejercicio declarado. El año se conservó conforme a tu indicación; verifica el acuse.')
                source=dec['source_data']
                if source.get('total') and float(source['total'])<0:add('INFO',ref,'El total negativo del histórico se conserva como saldo a favor, no como pago bancario negativo.')
                if source.get('issues'):
                    for message in source['issues']:add('REVISAR',ref,message)
                for tax,status_reported in dec['reported_statuses'].items():
                    if status_reported=='Presentada exenta de pago' and dec[tax.lower()+'_due']>0:
                        add('REVISAR',ref,f'{tax}: estatus sin pago pero importe a cargo positivo. Confirma estado e importe del acuse.')
                    if status_reported=='Presentada y no pagada' and dec[tax.lower()+'_favor']>0:
                        add('REVISAR',ref,f'{tax}: el histórico dice no pagada y registra importe a favor; confirma si el estado corresponde al otro impuesto o al pago total.')
                if any(value=='Presentada y pago extemporáneo' for value in dec['reported_statuses'].values()):
                    descendants={dec['id']}
                    while True:
                        extra={d['id'] for d in c['declarations'] if d['parent_id'] in descendants}
                        if extra<=descendants:break
                        descendants.update(extra)
                    corrections={d['id'] for d in c['declarations'] if d['id'] in descendants and d['state']=='Presentada' and d['kind']!='Normal'}
                    documented=any(doc['active'] and doc['declaration_id'] in corrections and doc['kind'] in ('Corrección / complementaria','Declaración / acuse') for doc in c['documents'])
                    add('INFO' if documented else 'REVISAR',ref,'Pago extemporáneo reportado: corrección documentada; conserva la conciliación bancaria.' if documented else 'Pago extemporáneo reportado: adjunta y relaciona la corrección; selecciona el tipo que figure en el acuse SAT.')
            for scope,dec in c['currents'].items():
                docs=[d for d in c['documents'] if d['active'] and d['declaration_id']==dec['id'] and d['kind'] in ('Declaración / acuse','Corrección / complementaria')]
                if not docs: add('REVISAR',ref,scope+': declaración presentada sin PDF / XML de declaración o acuse de la revisión vigente.')
                if p['frequency']=='Mensual':
                    est=monthly(self,f'{p["year"]}-{p["month"]:02d}')['totals']
                    for key,tax in [('isr_due','isr'),('vat_due','iva')]:
                        if tax.upper() not in scope: continue
                        actual=c['expected'][tax]
                        if abs(est[key]-actual)>D('.01'):
                            add('REVISAR',ref,f'{tax.upper()}: conciliación pendiente, declarado {actual:.2f} vs estimación local {est[key]:.2f}, solo con cobros del mes y evidencia registrada. Falta cotejar la determinación completa; esto no atribuye cobros de otro mes a esta declaración.')
                    if dec['estimate_snapshot'] and json_values(est)!=dec['estimate_snapshot']: add('INFO',ref,scope+': la evidencia fiscal cambió desde la captura; conserve la conciliación del expediente.')
                elif dec['annual_data'].get('enabled'):
                    a=annual_adjustment(dec['annual_data'])
                    if dec['isr_due']!=a['due'] or dec['isr_favor']!=a['favor']: add('ERROR',ref,'El ajuste anual detallado no coincide con el ISR capturado.')
                    from .fiscal import annual
                    totals=annual(self,p['year'])['totals']
                    if a['monthly_credits']>totals['bank_isr']+D('.01'): add('REVISAR',ref,'Créditos mensuales del ajuste superiores al ISR mensual bancario registrado; adjunte o concilie la evidencia faltante.')
                    if a['withholding_credits']>totals['withheld_isr']+D('.01'): add('REVISAR',ref,'Retenciones del ajuste superiores al ISR retenido registrado en CFDI cobrados; concilie su procedencia.')
                if p['frequency']=='Anual' and p['annual_basis']=='Relevado / solo consolidado':
                    add('REVISAR',ref,'Hay una presentación anual registrada en un expediente marcado como relevado; revise el supuesto y el documento.')
                if dec['issuer_snapshot'].get('rfc')!=self.settings('issuer')['rfc']: add('REVISAR',ref,scope+': el emisor actual difiere del RFC al capturarse.')
            for pay in c['payments']:
                if not pay['active']: continue
                related=next((d for d in c['declarations'] if d['id']==pay['declaration_id']),None)
                if related and related['capture_expires'] and pay['date']>related['capture_expires']:
                    add('REVISAR',ref,f'Pago {pay["id"]} posterior a la vigencia de su línea: revise aceptación bancaria y complementaria.')
                if not pay['movement'] and not any(d['active'] and d['payment_id']==pay['id'] and d['kind']=='Comprobante bancario' for d in c['documents']): add('ERROR',ref,f'Pago {pay["id"]} sin movimiento ni comprobante.')
                if sum((pay[k] for k in ('isr_amount','iva_amount','charges_amount')),D(0))>pay['amount']: add('ERROR',ref,f'Pago {pay["id"]}: distribución superior al importe.')
                for e in self.all(Expense):
                    if e['active'] and e['category'].casefold()=='impuestos' and e['date']==pay['date'] and e['amount']==pay['amount']:
                        add('REVISAR',ref,f'Posible egreso duplicado: pago fiscal {pay["id"]} y gasto {e["id"]}; revise antes de anular.')
            for doc in c['documents']:
                if not doc['active']: continue
                try: self.tax_document_path(doc)
                except ValueError as exc: add('ERROR',ref,doc['name']+': '+str(exc))
                meta=doc['metadata_json']
                if meta.get('format'):
                    related=next((d for d in c['declarations'] if d['id']==doc['declaration_id']),None)
                    if not related:add('REVISAR',ref,doc['name']+': acuse archivado sin revisión compatible; concilie tipo, operación e importes del registro histórico.')
                    else:
                        from .tax_reconciliation import document_differences
                        for title,captured,observed in document_differences(doc,related):
                            add('REVISAR',ref,f'{doc["name"]}: {title}, capturado {captured} vs PDF {observed}. Revisar la captura; no se sobrescribe automáticamente.')
                if meta.get('root')=='Comprobante': add('REVISAR',ref,doc['name']+': es un CFDI, no acredita por sí mismo la presentación de la declaración.')
                if meta.get('rfc') and self.settings('issuer')['rfc'].upper() not in [x.upper() for x in meta['rfc']]: add('REVISAR',ref,doc['name']+': RFC XML distinto al emisor.')
                for key,value in [('year',p['year']),('month',p['month'])]:
                    if meta.get(key) and (key!='month' or p['frequency']=='Mensual'):
                        if not any(x.isdigit() and int(x)==value for x in meta[key]): add('REVISAR',ref,doc['name']+': ejercicio / mes XML distinto al expediente.')
        for imported in self.all(TaxImport):
            if year and not any(p['id'] in imported['data'].get('period_ids',[]) and p['year']==int(year) for p in self.all(TaxPeriod)):continue
            try:self.tax_document_path(imported)
            except ValueError as exc:add('ERROR','Fuente del histórico',imported['name']+': '+str(exc))
        return findings
