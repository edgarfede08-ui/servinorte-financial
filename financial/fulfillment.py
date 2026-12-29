"""Entregas por cantidad y vencimientos por CFDI; los cobros siguen siendo movimientos reales."""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
import json
from sqlalchemy import select
from .models import (Order,Quote,Invoice,Payment,Attachment,Event,Delivery,DeliveryLine,
    DeliveryInvoice,InvoiceDue,InvoiceProgress,QuoteDraft,stamp)
from .validation import day,today,number,money,required,PARTIAL_DELIVERY,STATES
from .product_collections import ProductCollectionsStore
from .order_hierarchy import OrderHierarchyStore
from .models import InvoiceDueContext

ZERO=D(0)


class FulfillmentStore(OrderHierarchyStore,ProductCollectionsStore):
    def save_quote_draft(self,payload,source_quote_id=None,draft_id=None,expected_revision=None):
        # Un borrador incompleto no crea una orden, un folio ni una cuenta por cobrar.
        raw=json.dumps(payload,ensure_ascii=False,default=str)
        if len(raw.encode('utf-8'))>1_000_000:raise ValueError('El borrador supera 1 MB; reduzca las notas o las partidas.')
        payload=json.loads(raw)
        if not isinstance(payload,dict) or not isinstance(payload.get('items',[]),list):raise ValueError('Datos de borrador inválidos.')
        if len(payload.get('items',[]))>500 or any(not isinstance(item,dict) for item in payload.get('items',[])):raise ValueError('El borrador admite hasta 500 partidas con sus propiedades.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            if source_quote_id and not s.get(Quote,source_quote_id):raise ValueError('La cotización de origen ya no existe.')
            draft=s.get(QuoteDraft,draft_id) if draft_id else None
            if draft_id and (not draft or not draft.active):raise ValueError('El borrador ya fue completado o descartado.')
            if draft and expected_revision!=draft.revision:raise ValueError('El borrador cambió en otra ventana. Ábralo de nuevo antes de guardar.')
            if draft and draft.source_quote_id!=source_quote_id:raise ValueError('El borrador pertenece a otra revisión de origen.')
            if not draft:draft=QuoteDraft(source_quote_id=source_quote_id,revision=0);s.add(draft)
            draft.payload=payload;draft.title=(str(payload.get('concept') or '').strip() or 'Cotización sin completar')[:250]
            draft.revision+=1;draft.updated=stamp();s.flush()
            s.add(Event(action='Borrador de cotización guardado',notes=f'Borrador #{draft.id}: {draft.title}'))
            return draft.id

    def discard_quote_draft(self,draft_id,reason):
        reason=required(reason,'Motivo para descartar el borrador')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');draft=s.get(QuoteDraft,draft_id)
            if not draft or not draft.active:raise ValueError('Borrador inexistente o ya cerrado.')
            draft.active=False;draft.updated=stamp()
            s.add(Event(action='Borrador descartado',notes=f'Borrador #{draft.id}: {reason}'))

    def _fulfillment_snapshot(self,s,order_ids=None):
        from .service import record
        query=select(Order)
        if order_ids is not None:query=query.where(Order.id.in_(order_ids))
        orders={o.id:o for o in s.scalars(query)};ids=list(orders)
        quotes={q.id:q for q in s.scalars(select(Quote).where(Quote.order_id.in_(ids)))}
        deliveries={d.id:d for d in s.scalars(select(Delivery).where(Delivery.order_id.in_(ids)))}
        lines=list(s.scalars(select(DeliveryLine).where(DeliveryLine.delivery_id.in_(list(deliveries)))))
        links=list(s.scalars(select(DeliveryInvoice).where(DeliveryInvoice.delivery_id.in_(list(deliveries)))))
        invoices={i.id:i for i in s.scalars(select(Invoice))}
        relevant={i.id:i for i in invoices.values() if i.order_id in orders and i.direction=='Emitida' and i.kind=='I'}
        invoice_quantities=defaultdict(dict)
        for inv in relevant.values():
            if not inv.active:continue
            for key,quantity in self._quote_lines_by_identity(inv.data.get('items',[]),invoice=True).items():
                invoice_quantities[inv.order_id][key]=invoice_quantities[inv.order_id].get(key,ZERO)+quantity
        payments=list(s.scalars(select(Payment).where(Payment.order_id.in_(ids) | Payment.invoice_id.in_(list(relevant)))))
        dues=list(s.scalars(select(InvoiceDue).where(InvoiceDue.invoice_id.in_(list(relevant))).order_by(InvoiceDue.revision,InvoiceDue.sequence)))
        contexts,scopes,allocations=self._collection_context(s,dues,lines,deliveries)
        portals={p.invoice_id:p for p in s.scalars(select(InvoiceProgress))}
        delivered=defaultdict(lambda:ZERO);by_delivery=defaultdict(list);invoice_links=defaultdict(list)
        for line in lines:
            if deliveries[line.delivery_id].active:delivered[(line.quote_id,line.item_index)]+=line.quantity
            by_delivery[line.delivery_id].append(line)
        for link in links:
            if link.active and deliveries[link.delivery_id].active:invoice_links[link.invoice_id].append(link.delivery_id)
        result={}
        for oid,order in orders.items():
            progress=[];batches=[];invoice_rows=[];due_rows=[]
            quoted_by_identity=defaultdict(lambda:ZERO);item_identities={}
            for quote in quotes.values():
                if quote.order_id!=oid or not quote.accepted:continue
                for index,item in enumerate(quote.items):
                    key=next(iter(self._quote_lines_by_identity([item])))
                    item_identities[(quote.id,index)]=key;quoted_by_identity[key]+=number(item['quantity'],'Cantidad')
            extra_capacity={key:max(ZERO,invoice_quantities[oid].get(key,ZERO)-qty) for key,qty in quoted_by_identity.items()}
            extended=set()
            for quote in quotes.values():
                if quote.order_id!=oid or not quote.accepted:continue
                for index,item in enumerate(quote.items):
                    qty=number(item['quantity'],'Cantidad');sent=delivered[(quote.id,index)]
                    key=item_identities[(quote.id,index)];extra=extra_capacity.get(key,ZERO) if key not in extended else ZERO;extended.add(key)
                    limit=qty+extra
                    progress.append(dict(id=f'{quote.id}:{index}',quote_id=quote.id,item_index=index,folio=quote.folio,
                        name=item['name'],sku=item.get('sku',''),unit=item.get('unit',''),ordered=qty,delivery_limit=limit,
                        delivered=sent,remaining=max(ZERO,limit-sent),snapshot=deepcopy(item)))
            for batch in sorted(deliveries.values(),key=lambda d:(d.date,d.id),reverse=True):
                if batch.order_id!=oid:continue
                rows=[dict(id=line.id,quote_id=line.quote_id,item_index=line.item_index,quantity=line.quantity,snapshot=deepcopy(line.snapshot)) for line in by_delivery[batch.id]]
                linked=[invoices[l.invoice_id] for l in links if l.delivery_id==batch.id and l.active]
                batches.append(dict(record(batch),items=rows,invoice_ids=[i.id for i in linked],invoice_uuids=', '.join(i.uuid+(' [excluida]' if not i.active else '') for i in linked),
                    concepts='; '.join(f'{line.quantity:g} {line.snapshot.get("unit","")} · {line.snapshot["name"]}' for line in by_delivery[batch.id]),state='Registrada' if batch.active else 'Anulada'))
            for inv in relevant.values():
                if inv.order_id!=oid:continue
                paid=[p for p in payments if p.active and p.invoice_id==inv.id];received=sum((p.amount for p in paid),ZERO);balance=max(ZERO,inv.total-received)
                covered=[p for p in paid if self._payment_has_rep(s,p,inv)];rep_ids=sorted({p.complement_id for p in covered})
                active_due=[d for d in dues if d.invoice_id==inv.id and d.active]
                if len({d.revision for d in active_due})>1:raise ValueError('Hay más de un calendario vigente para una factura; revise el diagnóstico.')
                due_cash,due_payments=self._distribute_due_cash(paid,active_due,contexts,allocations)
                remaining_cap=balance;planned=ZERO
                for due in active_due:
                    allocated=due_cash.get(due.id,ZERO)
                    remaining=min(max(ZERO,due.amount-allocated),remaining_cap);remaining_cap-=remaining;planned+=remaining
                    products=scopes[due.id]
                    due_rows.append(dict(record(due),order_id=oid,uuid=inv.uuid,currency=inv.currency,invoice_active=inv.active,
                        received=allocated,balance=remaining,state='Pagada' if not remaining else 'Vencida' if due.due_date<today() else 'Pendiente',
                        products=products,product_items=[dict(delivery_line_id=p['delivery_line_id'],quantity=str(p['quantity'])) for p in products],
                        product_summary='; '.join(f'{p["quantity"]:g} {p["unit"]} · {p["name"]} (recepción #{p["delivery_id"]}, {p["date"]})'+(' [recepción anulada]' if not p['active'] else '') for p in products),
                        assigned_payments=due_payments.get(due.id,[]),
                        receipt_summary='; '.join(f'Cobro #{p["payment_id"]}: {p["amount"]:.2f}' for p in due_payments.get(due.id,[])),
                        discrepancy=money(due.reported_amount-due.amount) if due.reported_amount is not None else ZERO))
                portal=portals.get(inv.id)
                status='Liquidada' if not balance else 'Pago parcial' if received else 'Por cobrar'
                rep_status='No aplica (PUE)' if inv.method=='PUE' else 'Sin cobros' if not paid else 'Complementos completos' if len(covered)==len(paid) else 'Complementos pendientes'
                invoice_rows.append(dict(record(inv),received=received,balance=balance,payment_status=status,rep_status=rep_status,
                    rep_uuids=', '.join(invoices[i].uuid for i in rep_ids),rep_ids=rep_ids,
                    rep_portal_dates=', '.join(portals[i].portal_date for i in rep_ids if i in portals and portals[i].portal_date),
                    portal_date=portal.portal_date if portal else '',delivery_ids=sorted(set(invoice_links[inv.id])),
                    deliveries=', '.join('#'+str(i) for i in sorted(set(invoice_links[inv.id]))),
                    due_dates=', '.join(d.due_date for d in active_due),scheduled=planned,unplanned=max(ZERO,balance-planned),
                    schedule_revision=max((d.revision for d in dues if d.invoice_id==inv.id),default=0),
                    paid_baseline=active_due[0].paid_baseline if active_due else ZERO,
                    concepts='; '.join(f'{item.get("Cantidad","")} {item.get("Unidad","")} · {item.get("Descripcion","")}' for item in inv.data.get('items',[]))))
            any_delivered=any(p['delivered'] for p in progress);complete=bool(progress) and all(not p['remaining'] for p in progress)
            delivery_status='Mercancía entregada' if complete else 'Mercancía parcialmente entregada' if any_delivered else 'Sin desglose de cantidades'
            active=[i for i in invoice_rows if i['active']];total=sum((i['total'] for i in active),ZERO);balance=sum((i['balance'] for i in active),ZERO)
            quote_invoice_warnings=[]
            if active:
                quoted_lines=self._quote_lines_by_identity([p['snapshot'] for p in progress])
                invoiced_lines={}
                for inv in active:
                    source=invoices[inv['id']]
                    if source.kind!='I':continue
                    for key,quantity in self._quote_lines_by_identity(source.data.get('items',[]),invoice=True).items():
                        invoiced_lines[key]=invoiced_lines.get(key,ZERO)+quantity
                for key in set(quoted_lines)|set(invoiced_lines):
                    quoted=quoted_lines.get(key,ZERO);invoiced=invoiced_lines.get(key,ZERO)
                    if quoted!=invoiced:
                        label=key[1] if key[0]=='sku' else key[3] or key[1]
                        quote_invoice_warnings.append(f'{label}: cotizado {quoted:g}, facturado {invoiced:g}')
            unallocated=sum((p.amount for p in payments if p.active and p.order_id==oid and not p.invoice_id),ZERO)
            collection='Sin facturas' if not active else 'Facturas liquidadas' if not balance else 'Cobro parcial' if any(i['received'] for i in active) else 'Por cobrar'
            rep_status='Complementos pendientes' if any(i['rep_status']=='Complementos pendientes' for i in active) else 'Complementos completos' if any(i['rep_status']=='Complementos completos' for i in active) else 'Sin cobros PPD documentados'
            result[oid]=dict(order=record(order),progress=progress,deliveries=batches,invoices=invoice_rows,dues=due_rows,
                delivery_status=delivery_status,delivery_complete=complete,has_deliveries=any_delivered,
                quote_invoice_warnings=quote_invoice_warnings,
                billing_status=f'{len(active)} facturas vigentes',collection_status=collection,rep_status=rep_status,
                invoiced_total=total,invoice_balance=balance,unallocated=unallocated,
                scheduled=sum((i['scheduled'] for i in active),ZERO),unplanned=sum((i['unplanned'] for i in active),ZERO))
        return self._hierarchy_snapshot(s,result)

    def fulfillment_overview(self,order_ids=None):
        with self.sessions() as s:
            s.connection().exec_driver_sql('BEGIN')
            return self._fulfillment_snapshot(s,order_ids)

    def order_fulfillment(self,order_id):
        result=self.fulfillment_overview([order_id])
        if order_id not in result:raise ValueError('Operación inexistente.')
        return result[order_id]

    def create_delivery(self,order_id,lines,date,notes='',invoice_ids=(),proof=None,purchase_order_id=None,purchase_order_explicit=False):
        dated=day(date)
        if dated>today():raise ValueError('Una entrega real no puede estar en el futuro; use Entrega programada para una previsión.')
        if not lines:raise ValueError('Indique al menos una cantidad entregada.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            order=s.get(Order,order_id)
            if not order or order.state.startswith('D.'):raise ValueError('Seleccione una operación activa.')
            snapshot=self._fulfillment_snapshot(s,[order_id])[order_id];available={(r['quote_id'],r['item_index']):r for r in snapshot['progress']}
            clean=[];seen=set()
            for row in lines:
                key=(row['quote_id'],row['item_index']);qty=number(row['quantity'],'Cantidad entregada',D('.0001'))
                if qty!=qty.quantize(D('.0001')):raise ValueError('Las cantidades admiten hasta cuatro decimales.')
                if key not in available or key in seen:raise ValueError('Seleccione una partida vigente de esta orden una sola vez.')
                if qty>available[key]['remaining']:raise ValueError(f'{available[key]["name"]}: la entrega supera la cantidad pendiente ({available[key]["remaining"]:g}).')
                clean.append((key,qty,available[key]['snapshot']));seen.add(key)
            batch=Delivery(order_id=order_id,date=dated,notes=str(notes).strip());s.add(batch);s.flush()
            for key,qty,item in clean:s.add(DeliveryLine(delivery_id=batch.id,quote_id=key[0],item_index=key[1],quantity=qty,snapshot=deepcopy(item)))
            if purchase_order_id is not None or purchase_order_explicit:self._set_delivery_po(s,batch,purchase_order_id)
            for invoice_id in set(invoice_ids):self._link_delivery_invoice(s,batch,invoice_id,'Vínculo confirmado al registrar la entrega')
            if proof:
                relative,digest=self.save_attachment(proof);doc=Attachment(order_id=order_id,kind='Acuse de entrega',name=Path(proof).name,path=relative,sha256=digest)
                s.add(doc);s.flush();batch.proof_id=doc.id
            s.flush();after=self._fulfillment_snapshot(s,[order_id])[order_id]
            if order.state in (STATES[0],STATES[1],STATES[2],STATES[3],PARTIAL_DELIVERY,STATES[7],STATES[9]):
                order.state=STATES[3] if after['delivery_complete'] else PARTIAL_DELIVERY;order.state_date=stamp()
            detail='; '.join(f'{qty:g} {item.get("unit","")} · {item["name"]}' for _,qty,item in clean)
            s.add(Event(order_id=order_id,action='Entrega registrada',notes=f'Entrega #{batch.id} · {dated}: {detail}. {notes}. {after["delivery_status"]}'))
            return batch.id

    def _link_delivery_invoice(self,s,batch,invoice_id,notes):
        inv=s.get(Invoice,invoice_id)
        if not batch.active or not inv or not inv.active or inv.kind!='I' or inv.direction!='Emitida' or inv.order_id!=batch.order_id:
            raise ValueError('La entrega y la factura activa deben pertenecer a la misma orden.')
        from .models import InvoicePurchaseOrder,DeliveryPurchaseOrder
        inv_po=s.get(InvoicePurchaseOrder,inv.id);batch_po=s.get(DeliveryPurchaseOrder,batch.id)
        if inv_po:
            if batch_po and batch_po.purchase_order_id!=inv_po.purchase_order_id:raise ValueError('La factura corresponde a otra OC del cliente.')
            if not batch_po:self._set_delivery_po(s,batch,inv_po.purchase_order_id)
        link=s.scalar(select(DeliveryInvoice).where(DeliveryInvoice.delivery_id==batch.id,DeliveryInvoice.invoice_id==invoice_id))
        if link and link.active:
            self._match_delivery_invoice_lines(s,batch.id,inv);return
        if not link:link=DeliveryInvoice(delivery_id=batch.id,invoice_id=invoice_id);s.add(link)
        link.active=True;link.notes=notes
        self._match_delivery_invoice_lines(s,batch.id,inv)
        s.add(Event(order_id=batch.order_id,action='Factura relacionada con entrega',notes=f'Entrega #{batch.id} → {inv.uuid}. {notes}'))

    def link_delivery_invoice(self,delivery_id,invoice_id,notes):
        notes=required(notes,'Confirmación de correspondencia / motivo')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');batch=s.get(Delivery,delivery_id)
            if not batch:raise ValueError('Entrega inexistente.')
            self._link_delivery_invoice(s,batch,invoice_id,notes)

    def unlink_delivery_invoice(self,delivery_id,invoice_id,reason):
        reason=required(reason,'Motivo para corregir el vínculo')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            link=s.scalar(select(DeliveryInvoice).where(DeliveryInvoice.delivery_id==delivery_id,DeliveryInvoice.invoice_id==invoice_id,DeliveryInvoice.active==True))
            if not link:raise ValueError('Vínculo inexistente o ya excluido.')
            batch=s.get(Delivery,delivery_id);link.active=False;link.notes+='\nVínculo excluido: '+reason
            s.add(Event(order_id=batch.order_id,action='Vínculo entrega / factura excluido',notes=f'Entrega #{delivery_id} · CFDI #{invoice_id}. {reason}'))

    def void_delivery(self,delivery_id,reason):
        reason=required(reason,'Motivo de anulación de entrega')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');batch=s.get(Delivery,delivery_id)
            if not batch or not batch.active:raise ValueError('Entrega inexistente o ya anulada.')
            batch.active=False;batch.void_reason=reason;s.flush();order=s.get(Order,batch.order_id)
            after=self._fulfillment_snapshot(s,[order.id])[order.id]
            if order.state in (STATES[3],PARTIAL_DELIVERY):
                order.state=PARTIAL_DELIVERY if after['has_deliveries'] else STATES[9];order.pending='Revisar entregas después de anular un registro.';order.state_date=stamp()
            s.add(Event(order_id=order.id,action='Entrega anulada',notes=f'Entrega #{batch.id}; las cantidades vuelven a pendientes. {reason}. Facturas y cobros se conservan.'))

    def save_invoice_schedule(self,invoice_id,rows,reason='',expected_revision=None):
        if not rows or len(rows)>361:raise ValueError('Indique de 1 a 361 vencimientos.')
        clean=[]
        for row in rows:
            amount=money(number(row['amount'],'Importe neto programado',D('.01')))
            reported=money(number(row['reported_amount'],'Importe informado',D('.01'))) if row.get('reported_amount') not in (None,'') else None
            clean.append(dict(due_date=day(row['due_date']),amount=amount,reported_amount=reported,notes=str(row.get('notes','')).strip()))
        if [r['due_date'] for r in clean]!=sorted(r['due_date'] for r in clean):raise ValueError('Ordene los vencimientos por fecha.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');inv=s.get(Invoice,invoice_id)
            if not inv or not inv.active or inv.kind!='I' or inv.direction!='Emitida' or not inv.order_id:raise ValueError('Seleccione una factura emitida activa vinculada a una orden.')
            if s.get(Order,inv.order_id).state.startswith('D.'):raise ValueError('La operación está cancelada.')
            received=sum(s.scalars(select(Payment.amount).where(Payment.invoice_id==invoice_id,Payment.active==True)),ZERO)
            remaining=max(ZERO,inv.total-received)
            if sum((r['amount'] for r in clean),ZERO)>remaining:raise ValueError(f'El calendario supera el saldo neto del CFDI ({remaining:.2f}). Registre importes antes de retenciones en Importe informado, sin aumentar el saldo fiscal.')
            old=list(s.scalars(select(InvoiceDue).where(InvoiceDue.invoice_id==invoice_id)));revision=max((r.revision for r in old),default=0)
            if expected_revision is not None and expected_revision!=revision:raise ValueError('Los vencimientos cambiaron desde que abrió el formulario. Actualice y revise de nuevo.')
            if any(r.active for r in old):reason=required(reason,'Motivo de reprogramación')
            for row in old:
                if row.active:row.active=False;row.cancellation='Reprogramado: '+reason
            baseline=list(s.scalars(select(Payment.id).where(Payment.invoice_id==invoice_id,Payment.active==True)))
            for index,row in enumerate(clean,1):
                due=InvoiceDue(invoice_id=invoice_id,revision=revision+1,sequence=index,paid_baseline=received,**row);s.add(due);s.flush()
                s.add(InvoiceDueContext(due_id=due.id,baseline_payment_ids=baseline))
                self._save_due_products(s,inv,due,rows[index-1].get('products',[]))
            audit=[dict(row,products=rows[index].get('products',[])) for index,row in enumerate(clean)]
            s.add(Event(order_id=inv.order_id,action='Vencimientos de factura registrados',notes=json.dumps(dict(uuid=inv.uuid,revision=revision+1,paid_baseline=str(received),rows=audit,reason=reason),ensure_ascii=False,default=str)))
            return revision+1

    def cancel_invoice_schedule(self,invoice_id,reason):
        reason=required(reason,'Motivo de cancelación del calendario')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');inv=s.get(Invoice,invoice_id)
            rows=list(s.scalars(select(InvoiceDue).where(InvoiceDue.invoice_id==invoice_id,InvoiceDue.active==True)))
            if not inv or not rows:raise ValueError('Esta factura no tiene vencimientos vigentes.')
            for row in rows:row.active=False;row.cancellation=reason
            s.add(Event(order_id=inv.order_id,action='Vencimientos de factura cancelados',notes=inv.uuid+'. '+reason))

    def set_invoice_portal(self,invoice_id,date,notes):
        dated=day(date,optional=True);notes=required(notes,'Fuente / motivo de la actualización')
        if dated and dated>today():raise ValueError('La fecha de carga al portal no puede estar en el futuro.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');inv=s.get(Invoice,invoice_id)
            if not inv or not inv.active or inv.direction!='Emitida' or inv.kind not in ('I','P'):raise ValueError('Seleccione una factura o complemento emitido activo.')
            obj=s.get(InvoiceProgress,invoice_id)
            if not obj:obj=InvoiceProgress(invoice_id=invoice_id);s.add(obj)
            before=obj.portal_date or '';obj.portal_date=dated;obj.notes=notes;obj.updated=stamp()
            for oid in self._invoice_orders(s,inv):s.add(Event(order_id=oid,action='Carga al portal por folio',notes=f'{inv.uuid}: {before or "sin fecha"} → {dated or "por confirmar"}. {notes}'))

    def fulfillment_diagnostics(self):
        findings=self.collection_diagnostics()
        for oid,data in self.fulfillment_overview().items():
            code=data['order']['code']
            if data['tracking']['reopened']:findings.append(('INFO',code,'Seguimiento reabierto: '+data['tracking']['reason']))
            if data['tracking']['po_ambiguous']:findings.append(('REVISAR',code,'Hay varias OC: relaciona cada factura o entrega con su OC del cliente.'))
            for assumed in data['assumed_deliveries']:
                findings.append(('INFO',assumed['basis_uuid'],'Entrega asumida por factura; fecha real, cantidades contra cotización y acuse no capturados. Puedes registrar la entrega real sin duplicar la factura.'))
            for row in data['progress']:
                if row['delivered']>row.get('delivery_limit',row['ordered']):findings.append(('ERROR',code,'La cantidad entregada supera el límite respaldado por cotización y CFDI: '+row['name']))
            if data['unallocated'] and any(i['active'] and i['balance'] for i in data['invoices']):findings.append(('REVISAR',code,'Hay cobros sin factura vinculada y CFDI con saldo. Asigne cada cobro a su factura; no se distribuye por suposición.'))
            for inv in data['invoices']:
                if not inv['active']:continue
                if not inv['tracking_closed'] and inv['unplanned'] and inv['due_dates']:findings.append(('REVISAR',inv['uuid'],f'Hay saldo neto sin fecha de pago programada: {inv["unplanned"]:.2f}. Revise cobros anulados o la reprogramación.'))
                if inv['payment_to_reconcile']:findings.append(('REVISAR',inv['uuid'],'Pago documentado en complemento pendiente de conciliar con Cobros; no se ha duplicado el ingreso.'))
                if inv['rep_status']=='Complementos pendientes':findings.append(('REVISAR',inv['uuid'],'Cobros PPD sin complemento activo aplicado; las facturas todavía no cobradas se siguen por separado.'))
            for due in data['dues']:
                if due['invoice_active'] and due['balance'] and not due['products']:findings.append(('INFO',due['uuid'],f'Vencimiento #{due["id"]}: fecha registrada sin productos recibidos relacionados. Puede añadirlos desde Programar pagos.'))
                if due['invoice_active'] and due['discrepancy']:findings.append(('INFO',due['uuid'],f'Importe informado {due["reported_amount"]:.2f} vs neto programado {due["amount"]:.2f}; diferencia {due["discrepancy"]:.2f}. No incrementa el total del XML.'))
        return findings
