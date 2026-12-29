"""OC del cliente, inferencias explícitas y cierre administrativo reversible."""
from pathlib import Path
from decimal import Decimal as D
from sqlalchemy import select
from .models import (Order,Quote,Invoice,Payment,Event,Attachment,Delivery,DeliveryLine,DeliveryInvoice,
    CustomerPurchaseOrder,CustomerPODocument,DeliveryPurchaseOrder,InvoicePurchaseOrder,OrderTrackingControl,Correction,stamp)
from .validation import required,day,today,money

ZERO=D(0)


class OrderHierarchyStore:
    def _customer_po(self,s,order_id,ident):
        if ident is None:return None
        if ident==-order_id:
            order=s.get(Order,order_id)
            if not order or not order.document_code:raise ValueError('La OC histórica ya no está disponible.')
            po=s.scalar(select(CustomerPurchaseOrder).where(CustomerPurchaseOrder.order_id==order_id,CustomerPurchaseOrder.number==order.document_code))
            if not po:
                po=CustomerPurchaseOrder(order_id=order_id,number=order.document_code,requisition=order.requisition,notes='OC histórica conservada desde el seguimiento general.')
                s.add(po);s.flush()
                bound=select(CustomerPODocument.attachment_id)
                for doc in s.scalars(select(Attachment).where(Attachment.order_id==order_id,Attachment.kind=='Orden de compra',Attachment.id.not_in(bound))):
                    s.add(CustomerPODocument(purchase_order_id=po.id,attachment_id=doc.id))
            if not po.active:raise ValueError('Esta OC está anulada; selecciona una OC vigente.')
            return po
        po=s.get(CustomerPurchaseOrder,ident)
        if not po or po.order_id!=order_id or not po.active:raise ValueError('Selecciona una OC vigente de esta operación.')
        return po

    def save_customer_po(self,order_id,values,ident=None):
        number=required(values.get('number',''),'Número de OC del cliente').strip().upper()
        if len(number)>150:raise ValueError('El número de OC admite hasta 150 caracteres.')
        dated=day(values.get('issued_date',''),optional=True)
        if dated and dated>today():raise ValueError('La fecha real de la OC no puede ser futura.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');order=s.get(Order,order_id)
            if not order or order.state.startswith('D.'):raise ValueError('Seleccione una operación activa.')
            po=self._customer_po(s,order_id,ident) if ident is not None else None
            duplicate=s.scalar(select(CustomerPurchaseOrder).where(CustomerPurchaseOrder.order_id==order_id,CustomerPurchaseOrder.number==number))
            if duplicate and (not po or duplicate.id!=po.id):raise ValueError('Esta OC ya está registrada en la operación.')
            quote_id=values.get('quote_id')
            if quote_id:
                quote=s.get(Quote,quote_id)
                if not quote or quote.order_id!=order_id or not quote.accepted:raise ValueError('Seleccione una cotización vigente de esta operación.')
                if po:
                    deliveries=s.scalars(select(Delivery.id).join(DeliveryPurchaseOrder,DeliveryPurchaseOrder.delivery_id==Delivery.id).where(DeliveryPurchaseOrder.purchase_order_id==po.id,Delivery.active==True)).all()
                    if s.scalar(select(DeliveryLine.id).where(DeliveryLine.delivery_id.in_(deliveries),DeliveryLine.quote_id!=quote_id)):
                        raise ValueError('La OC ya contiene entregas de otra cotización; corrige primero sus vínculos.')
            if not po:po=CustomerPurchaseOrder(order_id=order_id);s.add(po)
            legacy=bool(po.number and order.document_code.casefold()==po.number.casefold())
            po.number=number;po.quote_id=quote_id;po.requisition=str(values.get('requisition','')).strip();po.issued_date=dated;po.notes=str(values.get('notes','')).strip()
            if legacy:order.document_code=number;order.requisition=po.requisition
            order.requires_po=True;s.flush()
            s.add(Event(order_id=order_id,action='OC del cliente guardada',notes=f'OC #{po.id}: {number}. '+po.notes))
            return po.id

    def attach_customer_po(self,order_id,po_id,path):
        path=Path(path)
        if not path.is_file() or path.stat().st_size>30*1024*1024 or path.suffix.lower() not in ('.pdf','.xml','.zip','.png','.jpg','.jpeg'):
            raise ValueError('Adjunta PDF/XML/ZIP o imagen de hasta 30 MB.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');po=self._customer_po(s,order_id,po_id)
            if not po:raise ValueError('Selecciona una OC.')
            relative,digest=self.save_attachment(path)
            attachment=s.scalar(select(Attachment).where(Attachment.order_id==order_id,Attachment.sha256==digest))
            if not attachment:
                attachment=Attachment(order_id=order_id,kind='Orden de compra',name=path.name,path=relative,sha256=digest);s.add(attachment);s.flush()
            if not s.scalar(select(CustomerPODocument.id).where(CustomerPODocument.purchase_order_id==po.id,CustomerPODocument.attachment_id==attachment.id)):
                s.add(CustomerPODocument(purchase_order_id=po.id,attachment_id=attachment.id))
                s.add(Event(order_id=order_id,action='Documento de OC adjunto',notes=f'{po.number}: {path.name}'))
            return po.id

    def void_customer_po(self,order_id,po_id,reason):
        reason=required(reason,'Motivo para anular la OC')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');po=self._customer_po(s,order_id,po_id)
            if not po:raise ValueError('Seleccione una OC.')
            snapshot=self._fulfillment_snapshot(s,[order_id])[order_id]
            if any(d['active'] and po.id in d['purchase_order_ids'] for d in snapshot['deliveries']) or any(i['active'] and po.id in i['purchase_order_ids'] for i in snapshot['invoices']):
                raise ValueError('Esta OC tiene entregas o facturas vigentes. Corrige primero sus vínculos antes de anularla.')
            if s.scalar(select(Delivery.id).join(DeliveryPurchaseOrder,DeliveryPurchaseOrder.delivery_id==Delivery.id).where(DeliveryPurchaseOrder.purchase_order_id==po.id,Delivery.active==True)) or s.scalar(select(Invoice.id).join(InvoicePurchaseOrder,InvoicePurchaseOrder.invoice_id==Invoice.id).where(InvoicePurchaseOrder.purchase_order_id==po.id,Invoice.active==True)):
                raise ValueError('Corrige primero los vínculos de entregas y facturas vigentes antes de anular la OC.')
            po.active=False;s.add(Event(order_id=order_id,action='OC del cliente anulada',notes=po.number+'. '+reason))

    def _set_delivery_po(self,s,batch,po_id):
        po=self._customer_po(s,batch.order_id,po_id)
        if not batch.active:raise ValueError('La entrega está anulada.')
        if po and po.quote_id and s.scalar(select(DeliveryLine.id).where(DeliveryLine.delivery_id==batch.id,DeliveryLine.quote_id!=po.quote_id)):
            raise ValueError('La entrega contiene productos de otra cotización que la OC seleccionada.')
        for inv_id in s.scalars(select(DeliveryInvoice.invoice_id).where(DeliveryInvoice.delivery_id==batch.id,DeliveryInvoice.active==True)):
            explicit=s.get(InvoicePurchaseOrder,inv_id)
            if explicit and (not po or explicit.purchase_order_id!=po.id):raise ValueError('La factura de esta entrega está asociada a otra OC; corrige primero ese vínculo.')
        link=s.get(DeliveryPurchaseOrder,batch.id)
        if not link:link=DeliveryPurchaseOrder(delivery_id=batch.id);s.add(link)
        link.purchase_order_id=po.id if po else None
        return po

    def link_delivery_po(self,delivery_id,po_id,reason):
        reason=required(reason,'Motivo / correspondencia de entrega y OC')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');batch=s.get(Delivery,delivery_id)
            if not batch:raise ValueError('Entrega inexistente.')
            po=self._set_delivery_po(s,batch,po_id)
            s.add(Event(order_id=batch.order_id,action='Entrega relacionada con OC',notes=f'Entrega #{batch.id} → '+(po.number if po else 'cotización interna')+'. '+reason))

    def link_invoice_po(self,invoice_id,po_id,reason):
        reason=required(reason,'Motivo / correspondencia de factura y OC')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');inv=s.get(Invoice,invoice_id)
            if not inv or not inv.active or inv.kind!='I' or inv.direction!='Emitida' or not inv.order_id:raise ValueError('Selecciona una factura emitida activa vinculada a una operación.')
            po=self._customer_po(s,inv.order_id,po_id)
            real_pos=s.scalars(select(DeliveryPurchaseOrder.purchase_order_id).join(Delivery,Delivery.id==DeliveryPurchaseOrder.delivery_id).join(DeliveryInvoice,DeliveryInvoice.delivery_id==Delivery.id).where(DeliveryInvoice.invoice_id==inv.id,DeliveryInvoice.active==True,Delivery.active==True)).all()
            if po and any(i!=po.id for i in real_pos):raise ValueError('La factura contiene entregas de otra OC. Corrige las entregas antes de elegir una OC distinta.')
            if po:
                for batch in s.scalars(select(Delivery).join(DeliveryInvoice,DeliveryInvoice.delivery_id==Delivery.id).where(DeliveryInvoice.invoice_id==inv.id,DeliveryInvoice.active==True,Delivery.active==True)):
                    self._set_delivery_po(s,batch,po.id)
            link=s.get(InvoicePurchaseOrder,inv.id)
            if po:
                if not link:link=InvoicePurchaseOrder(invoice_id=inv.id);s.add(link)
                link.purchase_order_id=po.id
            elif link:s.delete(link)
            s.add(Event(order_id=inv.order_id,action='Factura relacionada con OC',notes=inv.uuid+' → '+(po.number if po else 'según sus entregas / cotización interna')+'. '+reason))

    def reopen_tracking(self,order_id,reason):
        reason=required(reason,'Motivo para reabrir el seguimiento')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            order=s.get(Order,order_id)
            if not order or order.state.startswith('D.'):raise ValueError('Selecciona una operación activa; una cancelación se corrige desde su estado.')
            control=s.get(OrderTrackingControl,order_id)
            if not control:control=OrderTrackingControl(order_id=order_id);s.add(control)
            control.reopened=True;control.reason=reason;control.updated=stamp()
            s.add(Event(order_id=order_id,action='Seguimiento reabierto',notes=reason))

    def resume_tracking_auto(self,order_id,reason):
        reason=required(reason,'Motivo de finalización de la revisión')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            if not s.get(Order,order_id):raise ValueError('Operación inexistente.')
            control=s.get(OrderTrackingControl,order_id)
            if control:control.reopened=False;control.reason=reason;control.updated=stamp()
            s.add(Event(order_id=order_id,action='Cierre automático de seguimiento habilitado',notes=reason))

    def _hierarchy_snapshot(self,s,result):
        from .service import record
        from .activity_calendar import local_day
        ids=list(result);pos=list(s.scalars(select(CustomerPurchaseOrder).where(CustomerPurchaseOrder.order_id.in_(ids))))
        delivery_pos={p.delivery_id:p.purchase_order_id for p in s.scalars(select(DeliveryPurchaseOrder))}
        invoice_pos={p.invoice_id:p.purchase_order_id for p in s.scalars(select(InvoicePurchaseOrder))}
        documents=list(s.scalars(select(CustomerPODocument)));controls={c.order_id:c for c in s.scalars(select(OrderTrackingControl).where(OrderTrackingControl.order_id.in_(ids)))}
        all_invoices=list(s.scalars(select(Invoice)));corrections=list(s.scalars(select(Correction).where(Correction.status=='Registrada')))
        for oid,data in result.items():
            order=data['order'];purchase_orders=[dict(record(po),legacy=False,documents=[record(s.get(Attachment,d.attachment_id)) for d in documents if d.purchase_order_id==po.id]) for po in pos if po.order_id==oid]
            code=order['document_code']
            if code and not any(p['number'].casefold()==code.casefold() for p in purchase_orders):
                bound={d.attachment_id for d in documents}
                legacy_docs=[record(a) for a in s.scalars(select(Attachment).where(Attachment.order_id==oid,Attachment.kind=='Orden de compra')) if a.id not in bound]
                purchase_orders.append(dict(id=-oid,order_id=oid,quote_id=None,number=code,requisition=order['requisition'],issued_date='',notes='OC del seguimiento general.',active=True,legacy=True,documents=legacy_docs,created=''))
            data['purchase_orders']=purchase_orders;active_pos=[p for p in purchase_orders if p['active']]
            def fallback(quote_ids=None):
                if len(active_pos)!=1:return []
                po=active_pos[0]
                if quote_ids and po['quote_id'] and quote_ids!={po['quote_id']}:return []
                return [po['id']]
            for batch in data['deliveries']:
                scoped=fallback({i['quote_id'] for i in batch['items']})
                batch['purchase_order_ids']=([delivery_pos[batch['id']]] if delivery_pos[batch['id']] is not None else []) if batch['id'] in delivery_pos else scoped
                batch['po_inferred']=batch['id'] not in delivery_pos and bool(batch['purchase_order_ids'])
                batch['po_explicit_direct']=batch['id'] in delivery_pos and delivery_pos[batch['id']] is None
                batch['po_direct']=batch['po_explicit_direct'] or (len(active_pos)==1 and not scoped and batch['id'] not in delivery_pos)
            batches={b['id']:b for b in data['deliveries']};assumed=[];active=[];scoped_reps=set();has_payment_evidence=False;pending=[]
            for inv in data['invoices']:
                explicit=invoice_pos.get(inv['id'])
                inferred={p for batch in inv['delivery_ids'] for p in batches[batch]['purchase_order_ids']}
                inv['purchase_order_ids']=[explicit] if explicit else sorted(inferred) if inv['delivery_ids'] else fallback()
                inv['po_explicit_direct']=bool(inv['delivery_ids']) and all(batches[b]['po_direct'] for b in inv['delivery_ids'])
                inv['po_ambiguous']=len(active_pos)>1 and not inv['purchase_order_ids'] and not inv['po_explicit_direct']
                inv['delivery_inferred']=inv['active'] and not inv['delivery_ids']
                if inv['delivery_inferred']:
                    assumed.append(dict(id='assumed:'+str(inv['id']),invoice_id=inv['id'],invoice_ids=[inv['id']],purchase_order_ids=inv['purchase_order_ids'],date='',
                        basis_date=inv['date'][:10],basis_uuid=inv['uuid'],concepts=inv['concepts'],active=True,state='Asumida por factura',items=inv['data'].get('items',[])))
                rep_total=ZERO;rep_dates=[]
                for rep in all_invoices:
                    if not rep.active or rep.kind!='P' or rep.direction!=inv['direction'] or rep.issuer_rfc!=inv['issuer_rfc'] or rep.receiver_rfc!=inv['receiver_rfc']:continue
                    for d in rep.data.get('payments',[]):
                        if d['invoice_uuid']!=inv['uuid'] or d['date']>today() or d.get('currency')!=inv['currency'] or d.get('payment_currency')!=inv['currency']:continue
                        rep_total+=money(d['amount']);rep_dates.append(d['date']);scoped_reps.add(rep.id)
                money_closed=bool(inv['received']>0 and inv['balance']==0)
                xml_closed=bool(rep_total>0 and abs(rep_total-inv['total'])<=D('.01'))
                inv['tracking_closed']=inv['active'] and (money_closed or xml_closed)
                inv['tracking_status']='Concluida' if inv['tracking_closed'] else 'Cobro parcial' if inv['received'] or rep_total else 'En seguimiento'
                inv['documented_payment']=rep_total;inv['payment_to_reconcile']=max(ZERO,rep_total-inv['received'])
                inv['tracking_basis']='Cobro registrado' if money_closed else 'Complemento XML' if xml_closed else ''
                inv['tracking_date']=max(rep_dates,default='') if xml_closed else ''
                if inv['active']:
                    active.append(inv);has_payment_evidence|=money_closed or xml_closed
                    if inv['payment_to_reconcile']:pending.append('Conciliar cobro del XML: '+inv['uuid'])
                    if inv['tracking_closed'] and inv['method']=='PPD' and inv['rep_status']=='Complementos pendientes':pending.append('Complemento fiscal pendiente: '+inv['uuid'])
            data['assumed_deliveries']=assumed
            real_pending=bool(data['has_deliveries'] and not data['delivery_complete'])
            unbilled=any(b['active'] and not b['invoice_ids'] for b in data['deliveries']) and order['fiscal_mode']!='Sin comprobante fiscal'
            po_pending=any(not any(p['id'] in i['purchase_order_ids'] for i in active) for p in active_pos) if active else False
            ambiguous=any(i['po_ambiguous'] for i in active)
            relevant_ids={i['id'] for i in data['invoices']}|scoped_reps
            correction=any(c.original_id in relevant_ids or c.replacement_id in relevant_ids for c in corrections)
            cash_without=not active and order['fiscal_mode']=='Sin comprobante fiscal' and order['total']>0 and self._received(s,oid)>=order['total']
            ready=(bool(active) and all(i['tracking_closed'] for i in active) and has_payment_evidence or cash_without) and not (real_pending or unbilled or po_pending or ambiguous or correction)
            control=controls.get(oid);cancelled=order['state'].startswith('D.');reopened=bool(control and control.reopened)
            status='Cancelada' if cancelled else 'Reabierta' if reopened else 'Concluida' if ready else 'En seguimiento'
            data['tracking']=dict(status=status,closed=status=='Concluida',ready=bool(ready),reopened=reopened,reason=control.reason if control else '',pending=pending,
                real_delivery_pending=real_pending,unbilled_delivery=unbilled,po_pending=po_pending,po_ambiguous=ambiguous,correction_pending=correction,
                date=local_day(control.updated) if reopened else max((i['tracking_date'] for i in active),default=''))
            if ready and not data['tracking']['date']:
                data['tracking']['date']=s.scalar(select(Payment.date).where(Payment.order_id==oid,Payment.active==True).order_by(Payment.date.desc()).limit(1)) or ''
            for due in data['dues']:
                due['tracking_closed']=next((i['tracking_closed'] for i in data['invoices'] if i['id']==due['invoice_id']),False)
            data['operational_delivery_status']=('Mercancía documentada · cantidades por confirmar' if not data['has_deliveries'] else data['delivery_status']+' · otras facturas por confirmar') if assumed else data['delivery_status']
        return result
