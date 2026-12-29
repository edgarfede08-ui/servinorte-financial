"""Calendarios y recibos administrativos exclusivos de operaciones sin CFDI."""
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from sqlalchemy import select
from .models import (Order, Client, Invoice, Payment, PaymentPlan, Installment, stamp,
                     AdministrativeReceipt, Event, Setting)
from .validation import day, today, number, money, required, QUOTE_RECEIVABLE

WITHOUT_CFDI = 'Sin comprobante fiscal'
FISCAL_MODES = ['Por definir', 'Con comprobante fiscal', WITHOUT_CFDI]
FREQUENCIES = ['Semanal', 'Quincenal (cada 15 días)', 'Mensual', 'Personalizado']
ZERO = Decimal('0')


def schedule(total, first_date, count, frequency, advance='0', advance_date=None):
    """Cuotas en centavos; mensual conserva el día original (incluido fin de mes)."""
    total = money(number(total, 'Total', Decimal('.01')))
    advance = money(number(advance, 'Anticipo'))
    if advance >= total:
        raise ValueError('El anticipo debe ser menor que el total.')
    try:
        numeric_count = number(count, 'Número de cuotas', Decimal(1), Decimal(360))
        if numeric_count != numeric_count.to_integral_value(): raise ValueError()
        count = int(numeric_count)
    except ValueError:
        raise ValueError('Escribe un número entero de cuotas entre 1 y 360.')
    if frequency not in FREQUENCIES[:-1]:
        raise ValueError('Para fechas personalizadas edita la vista previa del calendario.')
    first = date.fromisoformat(day(first_date)); rows = []
    if advance:
        dated = day(advance_date or today())
        if dated > first.isoformat(): raise ValueError('El anticipo no puede vencer después de la primera cuota.')
        rows.append(dict(due_date=dated, amount=advance, label='Anticipo'))
    cents = int((total - advance) * 100)
    if cents < count: raise ValueError('Cada cuota debe ser de al menos $0.01.')
    base, remainder = divmod(cents, count)
    for index in range(count):
        if frequency == 'Mensual':
            year, month = divmod(first.year * 12 + first.month - 1 + index, 12)
            if year > 9999: raise ValueError('El calendario excede el año permitido.')
            due = date(year, month + 1, min(first.day, monthrange(year, month + 1)[1]))
        else:
            try: due = first + timedelta(days=index * (7 if frequency == 'Semanal' else 15))
            except OverflowError: raise ValueError('El calendario excede el año permitido.')
        rows.append(dict(due_date=due.isoformat(), amount=Decimal(base + (index < remainder)) / 100,
                         label=f'Cuota {index + 1}'))
    return rows


class PaymentPlanStore:
    def _without_cfdi(self, s, order_id):
        order = s.get(Order, order_id)
        if not order or order.fiscal_mode != WITHOUT_CFDI:
            raise ValueError('Selecciona «Sin comprobante fiscal» en la cotización o en Editar operación / estado.')
        if s.scalar(select(Invoice.id).where(Invoice.order_id == order_id, Invoice.kind.in_(['I', 'E']))):
            raise ValueError('La operación tiene facturas vinculadas; no admite calendario ni recibos sin comprobante fiscal.')
        if order.currency != 'MXN': raise ValueError('Los calendarios y recibos admiten operaciones en MXN.')
        if order.state.startswith('D.'):
            raise ValueError('La operación está cancelada; conserva su historial y revisa su estado antes de cobrar.')
        return order

    def payment_plan_eligible(self, order_id):
        with self.sessions() as s:
            try: self._without_cfdi(s, order_id)
            except ValueError: return False
            return True

    def _guard_fiscal_link(self, s, order_id):
        if s.get(Order, order_id).fiscal_mode == WITHOUT_CFDI:
            raise ValueError('La operación está marcada «Sin comprobante fiscal». Cambia primero su modalidad en Seguimiento; se conservarán sus abonos y recibos históricos.')

    def _cancel_plan(self, s, order_id, reason):
        for plan in s.scalars(select(PaymentPlan).where(PaymentPlan.order_id == order_id, PaymentPlan.active == True)):
            plan.active = False; plan.reason = reason
            s.add(Event(order_id=order_id, action='Calendario cancelado', notes=f'Plan {plan.id}: {reason}'))

    def save_payment_plan(self, order_id, rows, frequency='Personalizado', notes='', reason=''):
        if frequency not in FREQUENCIES: raise ValueError('Periodicidad inválida.')
        if not 1 <= len(rows) <= 361: raise ValueError('El calendario admite de 1 a 361 vencimientos.')
        clean = [dict(due_date=day(r['due_date']), amount=money(number(r['amount'], 'Cuota', Decimal('.01'))),
                      label=required(r.get('label', 'Cuota'), 'Concepto de cuota')[:100]) for r in rows]
        if [r['due_date'] for r in clean] != sorted(r['due_date'] for r in clean):
            raise ValueError('Ordena las fechas de vencimiento de menor a mayor.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            order = self._without_cfdi(s, order_id)
            if sum((r['amount'] for r in clean), ZERO) != order.total:
                raise ValueError('La suma del calendario debe coincidir con el total de la operación, incluidos anticipos y abonos previos.')
            old = list(s.scalars(select(PaymentPlan).where(PaymentPlan.order_id == order_id)))
            if old: reason = required(reason, 'Motivo del nuevo calendario')
            self._cancel_plan(s, order_id, 'Sustituido: ' + reason)
            plan = PaymentPlan(order_id=order_id, revision=max((p.revision for p in old), default=0) + 1,
                               total=order.total, frequency=frequency, notes=str(notes).strip())
            s.add(plan); s.flush()
            for sequence, row in enumerate(clean, 1):
                s.add(Installment(plan_id=plan.id, sequence=sequence, **row))
            if self._received(s,order.id)<order.total and order.state!=QUOTE_RECEIVABLE:
                previous=order.state;order.state=QUOTE_RECEIVABLE;order.state_date=stamp()
                s.add(Event(order_id=order.id,action=QUOTE_RECEIVABLE,notes=f'Acuerdo de cuotas confirmado. Estado anterior: {previous}'))
            s.add(Event(order_id=order_id, action='Calendario de pagos creado',
                        notes=f'Plan {plan.id}, revisión {plan.revision}: {len(clean)} vencimientos. {reason}'))
            return plan.id

    def cancel_payment_plan(self, plan_id, reason):
        reason = required(reason, 'Motivo de cancelación')
        with self.transaction() as s:
            plan = s.get(PaymentPlan, plan_id)
            if not plan or not plan.active: raise ValueError('Calendario inexistente o cancelado.')
            self._cancel_plan(s, plan.order_id, reason)

    def payment_calendar(self, order_id=None):
        """Asignación FIFO derivada de abonos reales; anular reabre cuotas sin borrar historial."""
        result = []
        with self.sessions() as s:
            query = select(PaymentPlan).order_by(PaymentPlan.id.desc())
            if order_id is not None: query = query.where(PaymentPlan.order_id == order_id)
            for plan in s.scalars(query):
                order = s.get(Order, plan.order_id); client = s.get(Client, order.client_id)
                received = self._received(s, order.id)
                available = received
                installments = list(s.scalars(select(Installment).where(Installment.plan_id == plan.id).order_by(Installment.sequence)))
                for item in installments:
                    applied = min(item.amount, max(ZERO, available)); available -= applied
                    balance = item.amount - applied
                    state = ('Cancelado' if not plan.active else 'Pagada' if not balance else
                             'Vencida' if item.due_date < today() else 'Pago parcial' if applied else 'Pendiente')
                    result.append(dict(id=item.id, plan_id=plan.id, revision=plan.revision, order_id=order.id,
                        code=order.code, client=client.name, concept=order.concept, sequence=item.sequence,
                        label=item.label, due_date=item.due_date, amount=item.amount, received=applied, balance=balance,
                        state=state, active=plan.active, frequency=plan.frequency, plan_notes=plan.notes,
                        cancellation=plan.reason, order_total=order.total, plan_total=plan.total))
        return result

    def _snapshot_receipt(self, s, pay):
        if pay.invoice_id or pay.rep_key or pay.complement_id: return
        order = s.get(Order, pay.order_id) if pay.order_id else None
        if not order or order.fiscal_mode != WITHOUT_CFDI: return
        self._without_cfdi(s, order.id)
        required(pay.bank, 'Medio de pago')
        client = s.get(Client, order.client_id)
        total_received = self._received(s, order.id)
        def fields(obj): return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
        data = dict(client=fields(client), issuer=dict(s.get(Setting, 'issuer').value), code=order.code,
                    concept=order.concept, currency=order.currency, date=pay.date, amount=str(pay.amount),
                    bank=pay.bank, movement=pay.movement, notes=pay.notes, total=str(order.total),
                    balance_before=str(order.total - total_received + pay.amount), balance_after=str(order.total - total_received),
                    received=str(total_received), payment_id=pay.id)
        receipt = AdministrativeReceipt(payment_id=pay.id, folio=str(uuid4()), snapshot=data)
        s.add(receipt); s.flush(); receipt.folio = f'RA-{today()[:4]}-{receipt.id:06d}'
        s.add(Event(order_id=order.id, action='Recibo administrativo registrado', notes=f'{receipt.folio} · Pago {pay.id}'))

    def administrative_receipt(self, payment_id):
        with self.sessions() as s:
            receipt = s.scalar(select(AdministrativeReceipt).where(AdministrativeReceipt.payment_id == payment_id))
            if not receipt: raise ValueError('Este pago no tiene recibo administrativo: solo se generan para abonos registrados con «Sin comprobante fiscal».')
            pay = s.get(Payment, payment_id)
            # Reimpresión de evidencia histórica; nunca crea un movimiento ni cambia sus importes.
            return dict(id=receipt.id, folio=receipt.folio, snapshot=dict(receipt.snapshot), created=receipt.created,
                        active=pay.active, payment_id=pay.id)

    def administrative_receipt_pdf(self, payment_id, assets):
        from .pdf import payment_receipt_pdf
        receipt = self.administrative_receipt(payment_id)
        folder = self.directory / 'recibos'; folder.mkdir(exist_ok=True, mode=0o700)
        target = folder / (receipt['folio'] + ('' if receipt['active'] else '-ANULADO') + '.pdf')
        temporary = folder / ('.' + str(uuid4()) + '.pdf')
        try:
            payment_receipt_pdf(receipt, temporary, assets)
            temporary.chmod(0o600); temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def payment_plan_diagnostics(self):
        findings = []; seen = set()
        for row in self.payment_calendar():
            if not row['active']: continue
            if row['state'] == 'Vencida':
                findings.append(('REVISAR', row['code'], f'Cuota {row["sequence"]} vencida: {row["due_date"]}, pendiente ${row["balance"]:.2f}.'))
            if row['plan_id'] in seen: continue
            seen.add(row['plan_id'])
            if row['order_total'] != row['plan_total']:
                findings.append(('ERROR', row['code'], 'El total cambió después de programar las cuotas. Sustituye el calendario con motivo.'))
            if not self.payment_plan_eligible(row['order_id']):
                findings.append(('REVISAR', row['code'], 'Calendario bloqueado por modalidad, moneda, factura o cancelación de la operación.'))
        return findings
