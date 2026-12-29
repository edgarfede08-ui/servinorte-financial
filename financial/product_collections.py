"""Relación explícita recepción → vencimiento → cobro, sin modificar CFDI."""
from collections import defaultdict
from decimal import Decimal as D
from sqlalchemy import select
from .models import (Invoice,Order,Delivery,DeliveryLine,InvoiceDue,InvoiceDueProduct,
    InvoiceDueContext,Payment,PaymentDueAllocation,Event)
from .validation import number,money,required,display_date

ZERO=D(0)


class ProductCollectionsStore:
    def _save_due_products(self,s,inv,due,products):
        if len(products)>500:raise ValueError('Seleccione como máximo 500 productos por vencimiento.')
        seen=set()
        for entry in products:
            line=s.get(DeliveryLine,entry['delivery_line_id'])
            batch=s.get(Delivery,line.delivery_id) if line else None
            qty=number(entry['quantity'],'Cantidad recibida relacionada',D('.0001'))
            if qty!=qty.quantize(D('.0001')):raise ValueError('Las cantidades admiten hasta cuatro decimales.')
            if not batch or not batch.active or batch.order_id!=inv.order_id:
                raise ValueError('El producto debe proceder de una entrega vigente de esta misma cotización.')
            if line.id in seen or qty>line.quantity:
                raise ValueError('No repita productos de una recepción ni exceda su cantidad recibida.')
            seen.add(line.id)
            # El usuario confirma la correspondencia en el selector; no se infiere del nombre.
            self._link_delivery_invoice(s,batch,inv.id,'Productos confirmados al programar este vencimiento')
            s.add(InvoiceDueProduct(due_id=due.id,delivery_line_id=line.id,quantity=qty))

    def _collection_context(self,s,dues,lines,deliveries):
        ids=[d.id for d in dues]
        contexts={c.due_id:c for c in s.scalars(select(InvoiceDueContext).where(InvoiceDueContext.due_id.in_(ids)))}
        scopes=defaultdict(list);line_map={line.id:line for line in lines}
        for entry in s.scalars(select(InvoiceDueProduct).where(InvoiceDueProduct.due_id.in_(ids))):
            line=line_map.get(entry.delivery_line_id)
            if not line:continue
            batch=deliveries[line.delivery_id]
            scopes[entry.due_id].append(dict(delivery_line_id=line.id,delivery_id=batch.id,date=batch.date,
                quantity=entry.quantity,name=line.snapshot['name'],unit=line.snapshot.get('unit',''),
                active=batch.active,quote_id=line.quote_id,item_index=line.item_index))
        allocations=list(s.scalars(select(PaymentDueAllocation).where(PaymentDueAllocation.due_id.in_(ids),PaymentDueAllocation.active==True)))
        return contexts,scopes,allocations

    def _distribute_due_cash(self,paid,active_due,contexts,allocations):
        """Prioriza el destino elegido; solo el remanente utiliza orden de fechas."""
        if not active_due:return {},{}
        first=active_due[0];context=contexts.get(first.id)
        baseline=set(context.baseline_payment_ids) if context else set()
        eligible={p.id:p for p in paid if p.id not in baseline}
        # Si se anula un cobro anterior, los nuevos abonos primero reponen esa base.
        # Conserva la semántica de los calendarios existentes y hace visible saldo sin fecha.
        pool=max(ZERO,sum((p.amount for p in paid),ZERO)-first.paid_baseline)
        assigned=defaultdict(lambda:ZERO);details=defaultdict(list)
        remaining={p.id:p.amount for p in eligible.values()};due_ids={d.id for d in active_due}
        for link in sorted(allocations,key=lambda a:a.id):
            if link.due_id not in due_ids or link.payment_id not in eligible:continue
            due=next(d for d in active_due if d.id==link.due_id)
            amount=min(link.amount,remaining[link.payment_id],max(ZERO,due.amount-assigned[due.id]),pool)
            if amount<=0:continue
            assigned[due.id]+=amount;remaining[link.payment_id]-=amount;pool-=amount
            p=eligible[link.payment_id]
            details[due.id].append(dict(payment_id=p.id,amount=amount,date=p.date,bank=p.bank,movement=p.movement,complement_id=p.complement_id))
        for due in active_due:
            automatic=min(max(ZERO,due.amount-assigned[due.id]),pool)
            assigned[due.id]+=automatic;pool-=automatic
        return assigned,details

    def assign_payment_due(self,payment_id,due_id,amount,reason,session=None):
        """Asignar todo o parte de un cobro existente no cambia su fecha ni importe."""
        reason=required(reason,'Motivo / correspondencia del cobro')
        amount=money(number(amount,'Importe a aplicar',D('.01')))
        with self.transaction_or_existing(session) as s:
            if session is None:s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            p=s.get(Payment,payment_id);due=s.get(InvoiceDue,due_id)
            inv=s.get(Invoice,due.invoice_id) if due else None
            order=s.get(Order,inv.order_id) if inv and inv.order_id else None
            if not p or not p.active or not due or not due.active or not inv or not inv.active or not order or order.state.startswith('D.'):
                raise ValueError('Seleccione un cobro y un vencimiento vigentes de una operación activa.')
            if p.invoice_id!=inv.id or p.order_id!=order.id:
                raise ValueError('El cobro y el vencimiento deben pertenecer a la misma factura y cotización.')
            context=s.get(InvoiceDueContext,due.id)
            if (context and p.id in context.baseline_payment_ids) or (not context and due.paid_baseline):
                raise ValueError('Este cobro ya estaba incluido antes de programar el saldo. No se vuelve a aplicar al vencimiento; revise el historial de reprogramación.')
            if context:
                baseline=sum(s.scalars(select(Payment.amount).where(Payment.id.in_(context.baseline_payment_ids),Payment.active==True,Payment.invoice_id==inv.id)),ZERO)
                if baseline<due.paid_baseline:raise ValueError('Se anuló o cambió un cobro anterior al calendario. Reprograme el saldo antes de asignar nuevos destinos.')
            links=list(s.scalars(select(PaymentDueAllocation).where(PaymentDueAllocation.active==True)))
            live={d.id for d in s.scalars(select(InvoiceDue).where(InvoiceDue.active==True))}
            used=sum((a.amount for a in links if a.payment_id==p.id and a.due_id in live and a.due_id!=due.id),ZERO)
            if used+amount>p.amount:raise ValueError('La distribución excede el importe del cobro; quite o ajuste su asignación anterior.')
            others={x.id:x for x in s.scalars(select(Payment).where(Payment.active==True,Payment.invoice_id==inv.id))}
            already=sum((a.amount for a in links if a.due_id==due.id and a.payment_id!=p.id and a.payment_id in others),ZERO)
            if already+amount>due.amount:raise ValueError('La asignación excede el importe programado de este vencimiento.')
            link=s.scalar(select(PaymentDueAllocation).where(PaymentDueAllocation.payment_id==p.id,PaymentDueAllocation.due_id==due.id))
            previous=link.amount if link and link.active else ZERO
            if not link:link=PaymentDueAllocation(payment_id=p.id,due_id=due.id);s.add(link)
            link.amount=amount;link.active=True;link.notes=reason
            s.add(Event(order_id=order.id,action='Cobro asignado a vencimiento',notes=f'{inv.uuid} · Cobro #{p.id} → vencimiento #{due.id} ({display_date(due.due_date)}): {previous:.2f} → {amount:.2f}. {reason}'))

    def clear_payment_due(self,payment_id,due_id,reason):
        reason=required(reason,'Motivo de corrección de la asignación')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            link=s.scalar(select(PaymentDueAllocation).where(PaymentDueAllocation.payment_id==payment_id,PaymentDueAllocation.due_id==due_id,PaymentDueAllocation.active==True))
            if not link:raise ValueError('Esta asignación ya no está vigente.')
            link.active=False;p=s.get(Payment,payment_id)
            s.add(Event(order_id=p.order_id,action='Asignación de cobro retirada',notes=f'Cobro #{payment_id} · Vencimiento #{due_id}. {reason}. El cobro permanece registrado.'))

    def collection_diagnostics(self):
        findings=[]
        with self.sessions() as s:
            for context in s.scalars(select(InvoiceDueContext).join(InvoiceDue,InvoiceDue.id==InvoiceDueContext.due_id).where(InvoiceDue.active==True,InvoiceDue.sequence==1)):
                due=s.get(InvoiceDue,context.due_id);inv=s.get(Invoice,due.invoice_id)
                baseline=sum(s.scalars(select(Payment.amount).where(Payment.id.in_(context.baseline_payment_ids),Payment.active==True,Payment.invoice_id==inv.id)),ZERO)
                if inv.active and baseline<due.paid_baseline:
                    findings.append(('REVISAR',inv.uuid,'Se anuló o cambió un cobro anterior a la programación. Revise el saldo sin fecha y reprograme los vencimientos.'))
            for entry in s.scalars(select(InvoiceDueProduct).join(InvoiceDue,InvoiceDue.id==InvoiceDueProduct.due_id).where(InvoiceDue.active==True)):
                due=s.get(InvoiceDue,entry.due_id);inv=s.get(Invoice,due.invoice_id)
                if not inv.active:continue
                line=s.get(DeliveryLine,entry.delivery_line_id);batch=s.get(Delivery,line.delivery_id)
                if not batch.active or batch.order_id!=inv.order_id or entry.quantity>line.quantity:
                    findings.append(('REVISAR',inv.uuid,f'Vencimiento #{due.id}: producto asociado a una recepción anulada o inconsistente. Reprograme sus referencias.'))
            for link in s.scalars(select(PaymentDueAllocation).where(PaymentDueAllocation.active==True)):
                due=s.get(InvoiceDue,link.due_id);p=s.get(Payment,link.payment_id)
                if due.active and p.active and p.invoice_id!=due.invoice_id:
                    findings.append(('REVISAR',f'Cobro #{p.id}','Su factura cambió y ya no coincide con el vencimiento asignado. Revise la corrección y retire la asignación anterior.'))
        return findings
