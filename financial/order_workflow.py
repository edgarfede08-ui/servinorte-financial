"""Preparación y guardado atómico de documentos/conciliación desde Seguimiento."""
from decimal import Decimal
import hashlib
from sqlalchemy import select,func
from .models import Order,Client,Invoice,Payment,Attachment,Event
from .validation import STATES,money,display_date,day,today,required
from .library import materialize_bundle

EVIDENCE_KINDS={STATES[4]:'Factura timbrada / XML pendiente',STATES[6]:'Complemento de pago / XML pendiente'}

class OrderWorkflowStore:
    def _payment_has_rep(self,s,p,inv):
        rep=s.get(Invoice,p.complement_id) if p.complement_id else None
        return bool(rep and rep.active and rep.kind=='P' and rep.direction==inv.direction and
            rep.issuer_rfc==inv.issuer_rfc and rep.receiver_rfc==inv.receiver_rfc and
            any(p.rep_key==rep.uuid+':'+d['index'] and d['invoice_uuid']==inv.uuid and
                d['date']==p.date and money(d['amount'])==p.amount for d in rep.data.get('payments',[])))

    def order_fiscal_choices(self,order_id):
        from .service import record
        with self.sessions() as s:
            order=s.get(Order,order_id)
            if not order:raise ValueError('Operación inexistente.')
            rfc=s.get(Client,order.client_id).rfc
            invoices=[record(i) for i in s.scalars(select(Invoice).where(Invoice.active==True,Invoice.direction=='Emitida',Invoice.receiver_rfc==rfc))]
            eligible={i['uuid'] for i in invoices if i['kind']=='I' and i['order_id'] in (None,order_id) and i['currency']==order.currency}
            rows=[]
            from .models import InvoiceDocument
            formats={}
            for doc in s.scalars(select(InvoiceDocument)):
                formats.setdefault(doc.invoice_id,set()).add(doc.kind)
            for inv in invoices:
                if inv['kind'] in ('I','E'):
                    if inv['order_id'] not in (None,order_id) or inv['currency']!=order.currency:continue
                    relevant=inv['order_id']==order_id
                elif inv['kind']=='P':
                    if not any(d['invoice_uuid'] in eligible for d in inv['data'].get('payments',[])):continue
                    relevant=any(d['invoice_uuid'] in {i['uuid'] for i in invoices if i['order_id']==order_id and i['kind']=='I'} for d in inv['data']['payments'])
                else:continue
                rows.append(dict(inv,token='invoice:'+str(inv['id']),invoice_id=inv['id'],attachment_id=None,
                    type='Complemento' if inv['kind']=='P' else 'Factura' if inv['kind']=='I' else 'Nota de crédito',
                    formats=' + '.join(sorted(formats.get(inv['id'],{'XML'}))),
                    relation='Relacionado con esta orden' if relevant else 'Disponible para vincular',recommended=relevant))
            for a in s.scalars(select(Attachment).where(Attachment.order_id==order_id)):
                if not a.name.lower().endswith(('.pdf','.zip')):continue
                rows.append(dict(id=a.id,token='attachment:'+str(a.id),invoice_id=None,attachment_id=a.id,uuid='',folio=a.name,
                    date=a.created[:10],type='Evidencia sin XML',formats=a.name.rsplit('.',1)[-1].upper(),
                    relation='Adjunto de esta orden',recommended=False,total=Decimal(0),receiver_name='',name=a.name))
            return sorted(rows,key=lambda r:(not r['recommended'],r['type'],r['date'],r['token']))

    def suggested_order_folios(self,order_id):
        return [r['invoice_id'] for r in self.order_fiscal_choices(order_id) if r['recommended']]

    def workflow_documents(self,order_id,invoice_ids=(),bundles=()):
        """Vista previa sin escribir archivos ni modificar la base."""
        order=self.get(Order,order_id);client=self.get(Client,order['client_id'])
        registered={i['id']:i for i in self.all(Invoice)}
        selected={i['uuid']:i for i in registered.values() if i['order_id']==order_id and i['active'] and i['kind'] in ('I','E')}
        for ident in invoice_ids:
            if ident not in registered:raise ValueError('El folio seleccionado ya no existe.')
            inv=registered[ident];selected[inv['uuid']]=inv
        for bundle in bundles:
            if bundle.get('problem'):raise ValueError(bundle['problem'])
            parsed=bundle.get('parsed')
            if not parsed:continue
            known=next((i for i in registered.values() if i['uuid']==parsed['uuid']),None)
            inv=known or dict(parsed,id=None,active=True,order_id=None,direction='Emitida' if parsed['issuer_rfc']==self.settings('issuer')['rfc'] else 'Recibida')
            selected[inv['uuid']]=inv
        income_uuids={i['uuid'] for i in selected.values() if i['kind']=='I'}
        for rep in registered.values():
            if rep['active'] and rep['kind']=='P' and rep['direction']=='Emitida' and rep['receiver_rfc']==client['rfc'] and any(d['invoice_uuid'] in income_uuids for d in rep['data']['payments']):
                selected.setdefault(rep['uuid'],rep)
        # Un REP de varias órdenes no debe trasladar todas sus facturas a esta operación.
        for rep in list(selected.values()):
            if rep['kind']!='P':continue
            unassigned={}
            for doc in rep['data']['payments']:
                inv=next((i for i in registered.values() if i['uuid']==doc['invoice_uuid']),None)
                if inv and inv['active'] and inv['kind']=='I':
                    if inv['order_id']==order_id:selected.setdefault(inv['uuid'],inv)
                    elif inv['order_id'] is None:unassigned[inv['uuid']]=inv
            if not any(i['kind']=='I' for i in selected.values()):
                if len(unassigned)>1:
                    raise ValueError('El complemento contiene varias facturas sin orden asignada. Selecciona primero la factura de esta operación; no se agrupan por suposición.')
                if unassigned:selected.update(unassigned)
        for inv in selected.values():
            if not inv['active'] or inv['direction']!='Emitida' or inv['receiver_rfc']!=client['rfc']:
                raise ValueError('Selecciona un folio emitido activo del RFC de este cliente.')
            if inv['kind']!='P' and (inv['currency']!=order['currency'] or inv['order_id'] not in (None,order_id)):
                raise ValueError('El folio pertenece a otra orden o no coincide con su moneda.')
        income={i['uuid']:i for i in selected.values() if i['kind']=='I'}
        for rep in selected.values():
            if rep['kind']=='P' and not any(d['invoice_uuid'] in income for d in rep['data']['payments']):
                raise ValueError('Este complemento no contiene el UUID de una factura de esta orden. Importa o selecciona primero la factura relacionada.')
        payments=self.all(Payment);rows=[]
        for rep in selected.values():
            if rep['kind']!='P':continue
            for doc in rep['data']['payments']:
                inv=income.get(doc['invoice_uuid'])
                if not inv:continue  # No conciliar otras órdenes incluidas en un mismo REP.
                key=rep['uuid']+':'+doc['index']
                existing=next((p for p in payments if p['rep_key']==key),None)
                candidates=[p for p in payments if p['active'] and not p['rep_key'] and p['order_id']==order_id and
                    (p['invoice_id'] is None or inv['id'] is not None and p['invoice_id']==inv['id']) and p['amount']==money(doc['amount'])]
                exact=[p for p in candidates if p['date']==doc['date']]
                suggestion=exact[0]['id'] if len(exact)==1 else candidates[0]['id'] if len(candidates)==1 else None
                rows.append(dict(key=key,rep_uuid=rep['uuid'],invoice_uuid=inv['uuid'],date=doc['date'],amount=money(doc['amount']),
                    existing=existing,candidates=candidates,suggested=suggestion,
                    action='Ya conciliado' if existing and existing['active'] else 'Revisar pago anulado' if existing else 'Reutilizar cobro' if suggestion else 'Revisar coincidencias' if candidates else 'Registrar cobro del XML'))
        immediate=[]
        for inv in income.values():
            if inv['method']!='PUE':continue
            received=sum((p['amount'] for p in payments if p['active'] and inv['id'] is not None and p['invoice_id']==inv['id']),Decimal(0))
            remaining=max(Decimal(0),money(inv['total'])-received)
            candidates=[p for p in payments if p['active'] and p['order_id']==order_id and p['invoice_id'] is None and not p['rep_key'] and p['amount']==remaining]
            immediate.append(dict(uuid=inv['uuid'],invoice_id=inv['id'],folio=inv['folio'],date=inv['date'][:10],
                total=money(inv['total']),received=received,remaining=remaining,candidates=candidates,currency=inv['currency']))
        return dict(documents=list(selected.values()),payments=rows,immediate=immediate)

    def confirm_pue_paid(self,order_id,values,session=None):
        if values.get('confirmed') is not True:raise ValueError('Marca la confirmación manual de pago PUE recibido.')
        with self.transaction_or_existing(session) as s:
            if session is None:s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            inv=s.scalar(select(Invoice).where(Invoice.uuid==values.get('uuid')))
            if not inv or not inv.active or inv.kind!='I' or inv.method!='PUE' or inv.direction!='Emitida' or inv.order_id!=order_id or inv.currency!='MXN':
                raise ValueError('Selecciona una factura PUE emitida activa, en MXN y de esta orden.')
            received=s.scalar(select(func.coalesce(func.sum(Payment.amount),0)).where(Payment.invoice_id==inv.id,Payment.active==True))
            remaining=money(inv.total-received)
            if remaining<=0:return None  # Confirmar de nuevo no vuelve a crear el cobro.
            date=day(values.get('date',''))
            if date>today():raise ValueError('La fecha del pago recibido no puede ser futura.')
            bank=required(values.get('bank',''),'Medio de pago (puede ser Efectivo)')
            chosen=values.get('payment_id')
            if chosen:
                p=s.get(Payment,chosen)
                if not p or not p.active or p.order_id!=order_id or p.invoice_id is not None or p.rep_key or p.amount!=remaining:
                    raise ValueError('El abono elegido no corresponde al saldo PUE de esta orden.')
                if date!=p.date:raise ValueError('Para reutilizar el cobro conserva su fecha real registrada; no se cambia automáticamente.')
                self.link_payment(p.id,inv.id,session=s)
                if not p.bank:p.bank=bank
            else:
                if s.scalar(select(Payment.id).where(Payment.order_id==order_id,Payment.invoice_id==None,Payment.active==True)):
                    raise ValueError('Hay abonos sin factura en esta orden. Selecciona el existente o vincúlalo antes de confirmar PUE, para no duplicar dinero.')
                ident=self.add_payment(dict(invoice_id=inv.id,date=date,amount=remaining,bank=bank,
                    movement=str(values.get('movement','')).strip(),notes='Pago PUE declarado manualmente por el usuario. '+str(values.get('notes','')).strip()),session=s)
                p=s.get(Payment,ident);p.source='Manual PUE'
            if self._received(s,order_id)>s.get(Order,order_id).total:
                raise ValueError('El cobro PUE excedería el total de la orden. Revisa abonos y facturas vinculadas.')
            s.add(Event(order_id=order_id,action='Pago PUE confirmado manualmente',notes=f'{inv.uuid} · Cobro {p.id} · {date} · {remaining} · {p.bank}. Confirmación del usuario; no requiere comprobante bancario ni crea complemento PPD.'))
            return p.id

    def save_order_workflow(self,order_id,data,invoice_ids=(),bundles=(),payment_matches=None,
                            reconcile=False,confirm_date_changes=False,attachment_ids=(),confirm_evidence=False,pue_confirmation=None,document_kind=None):
        from .service import record
        payment_matches=payment_matches or {}
        preview=self.workflow_documents(order_id,invoice_ids,bundles)
        if document_kind:
            if document_kind not in ('Factura','Complemento de pago','Recibo'):raise ValueError('Tipo de documento inválido; los corregidos se registran en Refacturación.')
            for bundle in bundles:
                parsed=bundle.get('parsed')
                if parsed and (document_kind=='Recibo' or parsed['kind']!=('P' if document_kind=='Complemento de pago' else 'I')):raise ValueError('El tipo declarado no coincide con el XML.')
        # El plan queda preparado en memoria; todo el guardado SQL comparte una transacción.
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            order=s.get(Order,order_id)
            data=dict(data)
            if 'fiscal_mode' in data and data['fiscal_mode']!=order.fiscal_mode:
                self.update_order(order_id,{'fiscal_mode':data['fiscal_mode']},session=s)
            for bundle in sorted(bundles,key=lambda b:not bool(b.get('parsed'))):
                with materialize_bundle(bundle) as files:
                    result=self._import_materialized(s,bundle,files,order_id)
                    if document_kind:
                        path=None if result['invoice_id'] else next((f['path'] for f in files if f['source']['kind']=='PDF'),files[0]['path'])
                        self.declare_operation_document(order_id,document_kind,folio=bundle['folio'],invoice_id=result['invoice_id'],path=path,notes='Tipo declarado en Seguimiento por el usuario.',session=s)
            for inv in preview['documents']:
                obj=s.scalar(select(Invoice).where(Invoice.uuid==inv['uuid']))
                if not obj:raise ValueError('No se encuentra el XML del folio seleccionado.')
                if obj.kind in ('I','E'):self.link_invoice(obj.id,order_id,session=s)
            if pue_confirmation:
                if data.get('state',order.state).startswith('D.'):
                    raise ValueError('Selecciona un estado vigente antes de confirmar el pago PUE de una orden cancelada.')
                self.confirm_pue_paid(order_id,pue_confirmation,session=s)
                if pue_confirmation.get('mark_paid') and self._received(s,order_id)>=order.total:
                    data['state']=STATES[5]
            # Los adjuntos sin XML solo habilitan un estado administrativo explícito.
            state=data.get('state',order.state);evidence_kind=EVIDENCE_KINDS.get(state)
            if confirm_evidence:
                if not evidence_kind:raise ValueError('La confirmación de evidencia corresponde a factura o complemento subido.')
                ids=set(attachment_ids)
                for bundle in bundles:
                    if bundle.get('parsed'):continue
                    with materialize_bundle(bundle) as files:
                        ids.update(a.id for a in s.scalars(select(Attachment).where(Attachment.order_id==order_id,Attachment.sha256.in_([f['sha256'] for f in files]))))
                if not ids:raise ValueError('Selecciona o adjunta un PDF/ZIP de evidencia sin XML.')
                for ident in ids:
                    a=s.get(Attachment,ident)
                    if not a or a.order_id!=order_id or not a.name.lower().endswith(('.pdf','.zip')):
                        raise ValueError('La evidencia debe ser un PDF/ZIP de esta orden.')
                    file=self.attachments/a.path
                    if not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest()!=a.sha256:
                        raise ValueError('La evidencia archivada falta o fue alterada; adjunta una copia correcta.')
                    # Copia de la referencia; el tipo original y el archivo permanecen.
                    if not s.scalar(select(Attachment.id).where(Attachment.order_id==order_id,Attachment.sha256==a.sha256,Attachment.kind==evidence_kind)):
                        s.add(Attachment(order_id=order_id,kind=evidence_kind,name=a.name,path=a.path,sha256=a.sha256))
                s.add(Event(order_id=order_id,action='Etapa confirmada con evidencia',notes=f'{state}. Confirmación administrativa del usuario; XML fiscal pendiente. No crea cobros ni impuestos.'))
                s.flush()
            if reconcile:
                plan_keys={p['key'] for p in preview['payments']}
                if set(payment_matches)-plan_keys:raise ValueError('La selección de cobros ya no corresponde a los complementos.')
                for rep in preview['documents']:
                    if rep['kind']!='P':continue
                    obj=s.scalar(select(Invoice).where(Invoice.uuid==rep['uuid']))
                    keys={p['key'] for p in preview['payments'] if p['rep_uuid']==rep['uuid']}
                    self.apply_rep(obj.id,session=s,document_keys=keys,payment_matches=payment_matches,confirm_date_changes=confirm_date_changes)
            self.update_order(order_id,data,session=s)
            return dict(order=record(s.get(Order,order_id)),reconciled=reconcile)
