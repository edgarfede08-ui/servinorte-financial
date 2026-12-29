from datetime import datetime
from decimal import Decimal
from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, String, Text, JSON, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class QuoteFlow(Base):
    __tablename__='quote_flows'
    quote_id: Mapped[int] = mapped_column(ForeignKey('quotes.id'),primary_key=True)
    mode: Mapped[str] = mapped_column(String(20),default='edit')
    nickname: Mapped[str] = mapped_column(String(250),default='')

class DeliveryInvoiceLine(Base):
    __tablename__='delivery_invoice_lines'
    __table_args__=(UniqueConstraint('delivery_line_id','invoice_id','xml_index'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_line_id: Mapped[int] = mapped_column(ForeignKey('delivery_lines.id'),index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'),index=True)
    xml_index: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18,4))
    xml_quantity: Mapped[Decimal] = mapped_column(Numeric(18,4))
    notes: Mapped[str] = mapped_column(Text,default='')

class OperationDocument(Base):
    __tablename__='operation_documents'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'),index=True)
    kind: Mapped[str] = mapped_column(String(50))
    folio: Mapped[str] = mapped_column(String(150),default='')
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey('invoices.id'),nullable=True)
    delivery_id: Mapped[int | None] = mapped_column(ForeignKey('deliveries.id'),nullable=True)
    attachment_id: Mapped[int | None] = mapped_column(ForeignKey('attachments.id'),nullable=True)
    original_id: Mapped[int | None] = mapped_column(ForeignKey('invoices.id'),nullable=True)
    date: Mapped[str] = mapped_column(String(10),default='')
    notes: Mapped[str] = mapped_column(Text,default='')
    created: Mapped[str] = mapped_column(String(40),default=lambda:stamp())

def stamp():
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo('America/Mexico_City')).isoformat(timespec='seconds')

class Client(Base):
    __tablename__ = 'clients'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(250))
    kind: Mapped[str] = mapped_column(String(20), default='Física')
    rfc: Mapped[str] = mapped_column(String(13), default='', index=True)
    postal_code: Mapped[str] = mapped_column(String(5), default='')
    regime: Mapped[str] = mapped_column(String(3), default='')
    use_cfdi: Mapped[str] = mapped_column(String(4), default='G03')
    phone: Mapped[str] = mapped_column(String(80), default='')
    email: Mapped[str] = mapped_column(String(250), default='')
    contact: Mapped[str] = mapped_column(Text, default='')
    address: Mapped[str] = mapped_column(Text, default='')
    notes: Mapped[str] = mapped_column(Text, default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class Supplier(Base):
    __tablename__ = 'suppliers'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(250))
    rfc: Mapped[str] = mapped_column(String(13), default='', index=True)
    phone: Mapped[str] = mapped_column(String(100), default='')
    email: Mapped[str] = mapped_column(String(250), default='')
    address: Mapped[str] = mapped_column(Text, default='')
    notes: Mapped[str] = mapped_column(Text, default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class Product(Base):
    __tablename__ = 'products'
    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(250))
    description: Mapped[str] = mapped_column(Text, default='')
    category: Mapped[str] = mapped_column(String(100), default='Refacciones')
    vat_retention_service: Mapped[bool] = mapped_column(Boolean, default=False)
    unit: Mapped[str] = mapped_column(String(30), default='Pieza')
    sat_code: Mapped[str] = mapped_column(String(8), default='')
    sat_description: Mapped[str] = mapped_column(Text, default='')
    sat_unit: Mapped[str] = mapped_column(String(5), default='H87')
    price: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0)
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(8, 6), default=Decimal('.16'))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class Order(Base):
    __tablename__ = 'orders'
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey('clients.id'))
    code: Mapped[str] = mapped_column(String(100), unique=True)
    concept: Mapped[str] = mapped_column(Text, default='')
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    budget_total: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    currency: Mapped[str] = mapped_column(String(3), default='MXN')
    state: Mapped[str] = mapped_column(String(80), default='0. Cotización generada')
    state_date: Mapped[str] = mapped_column(String(40), default=stamp)
    created: Mapped[str] = mapped_column(String(40), default=stamp)
    requires_po: Mapped[bool] = mapped_column(Boolean, default=False)
    requisition: Mapped[str] = mapped_column(String(100), default='')
    document_type: Mapped[str] = mapped_column(String(100), default='OrdenCompra')
    document_code: Mapped[str] = mapped_column(String(100), default='')
    controlled: Mapped[bool] = mapped_column(Boolean, default=False)
    internal_code: Mapped[str] = mapped_column(String(250), default='')
    po_status: Mapped[str] = mapped_column(String(100), default='')
    delivery_date: Mapped[str] = mapped_column(String(10), default='')
    due_date: Mapped[str] = mapped_column(String(10), default='')
    pending: Mapped[str] = mapped_column(Text, default='')
    comments: Mapped[str] = mapped_column(Text, default='')
    fiscal_mode: Mapped[str] = mapped_column(String(40), default='Por definir')

class Quote(Base):
    __tablename__ = 'quotes'
    id: Mapped[int] = mapped_column(primary_key=True)
    folio: Mapped[str] = mapped_column(String(100), unique=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('quotes.id'), nullable=True)
    accepted: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[str] = mapped_column(String(40), default=stamp)
    date: Mapped[str] = mapped_column(String(10))
    valid_until: Mapped[str] = mapped_column(String(10))
    terms: Mapped[str] = mapped_column(Text, default='PPD - crédito 30 días')
    notes: Mapped[str] = mapped_column(Text, default='Productos sujetos a disponibilidad.')
    currency: Mapped[str] = mapped_column(String(3), default='MXN')
    client_snapshot: Mapped[dict] = mapped_column(JSON)
    issuer_snapshot: Mapped[dict] = mapped_column(JSON)
    items: Mapped[list] = mapped_column(JSON)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    vat: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    withheld_isr: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    withheld_vat: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))

class Invoice(Base):
    __tablename__ = 'invoices'
    id: Mapped[int] = mapped_column(primary_key=True)
    uuid: Mapped[str] = mapped_column(String(36), unique=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey('orders.id'), nullable=True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey('clients.id'), nullable=True)
    direction: Mapped[str] = mapped_column(String(15))
    kind: Mapped[str] = mapped_column(String(1))
    date: Mapped[str] = mapped_column(String(40))
    folio: Mapped[str] = mapped_column(String(100), default='')
    issuer_rfc: Mapped[str] = mapped_column(String(13))
    receiver_rfc: Mapped[str] = mapped_column(String(13))
    issuer_name: Mapped[str] = mapped_column(String(250))
    receiver_name: Mapped[str] = mapped_column(String(250))
    currency: Mapped[str] = mapped_column(String(3))
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=1)
    method: Mapped[str] = mapped_column(String(3), default='')
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    discount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    vat: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    withheld_isr: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    withheld_vat: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    creditable: Mapped[bool] = mapped_column(Boolean, default=False)
    data: Mapped[dict] = mapped_column(JSON)
    attachment: Mapped[str] = mapped_column(String(300))

class Payment(Base):
    __tablename__ = 'payments'
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey('invoices.id'), nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey('orders.id'), nullable=True)
    date: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    source: Mapped[str] = mapped_column(String(20), default='Manual')
    rep_key: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    complement_id: Mapped[int | None] = mapped_column(ForeignKey('invoices.id'), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default='')
    bank: Mapped[str] = mapped_column(String(200), default='')
    movement: Mapped[str] = mapped_column(String(160), default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class Expense(Base):
    __tablename__ = 'expenses'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey('orders.id'), nullable=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey('invoices.id'), nullable=True)
    date: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(30), default='Gasto')
    category: Mapped[str] = mapped_column(String(100), default='Operación')
    concept: Mapped[str] = mapped_column(Text)
    supplier: Mapped[str] = mapped_column(String(250), default='')
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey('suppliers.id'), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    notes: Mapped[str] = mapped_column(Text, default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class ExpenseAttachment(Base):
    __tablename__ = 'expense_attachments'
    id: Mapped[int] = mapped_column(primary_key=True)
    expense_id: Mapped[int] = mapped_column(ForeignKey('expenses.id'))
    name: Mapped[str] = mapped_column(String(250))
    kind: Mapped[str] = mapped_column(String(50))
    path: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class Event(Base):
    __tablename__ = 'events'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey('orders.id'), nullable=True)
    created: Mapped[str] = mapped_column(String(40), default=stamp)
    action: Mapped[str] = mapped_column(String(100))
    notes: Mapped[str] = mapped_column(Text, default='')

class Attachment(Base):
    __tablename__ = 'attachments'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'))
    kind: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(250))
    path: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class Setting(Base):
    __tablename__ = 'settings'
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)

class InvoiceDocument(Base):
    __tablename__ = 'invoice_documents'
    __table_args__ = (UniqueConstraint('invoice_id','sha256','kind',name='uq_invoice_document'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'))
    name: Mapped[str] = mapped_column(String(250))
    kind: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(Text, default='')
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class Correction(Base):
    __tablename__ = 'corrections'
    id: Mapped[int] = mapped_column(primary_key=True)
    original_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'))
    replacement_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'), unique=True)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default='Registrada')
    created: Mapped[str] = mapped_column(String(40), default=stamp)
    applied: Mapped[str] = mapped_column(String(40), default='')
    data: Mapped[dict] = mapped_column(JSON, default=dict)

class TaxPeriod(Base):
    __tablename__ = 'tax_periods'
    __table_args__ = (UniqueConstraint('frequency','year','month'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    frequency: Mapped[str] = mapped_column(String(15))
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer, default=0)
    annual_basis: Mapped[str] = mapped_column(String(100), default='Por confirmar')
    notes: Mapped[str] = mapped_column(Text, default='')
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class TaxDeclaration(Base):
    __tablename__ = 'tax_declarations'
    __table_args__ = (UniqueConstraint('period_id','revision'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('tax_periods.id'), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('tax_declarations.id'), nullable=True)
    revision: Mapped[int] = mapped_column(Integer)
    obligation: Mapped[str] = mapped_column(String(20), default='ISR e IVA')
    kind: Mapped[str] = mapped_column(String(60), default='Normal')
    state: Mapped[str] = mapped_column(String(20), default='Borrador')
    historical: Mapped[bool] = mapped_column(Boolean, default=False)
    reported_statuses: Mapped[dict] = mapped_column(JSON, default=dict)
    digital_seal: Mapped[str] = mapped_column(Text, default='')
    source_data: Mapped[dict] = mapped_column(JSON, default=dict)
    filed_date: Mapped[str] = mapped_column(String(10), default='')
    due_date: Mapped[str] = mapped_column(String(10), default='')
    due_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    capture_expires: Mapped[str] = mapped_column(String(10), default='')
    operation: Mapped[str] = mapped_column(String(120), default='')
    capture_line: Mapped[str] = mapped_column(String(120), default='')
    amount_mode: Mapped[str] = mapped_column(String(30), default='Acumulado del periodo')
    isr_due: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    iva_due: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    isr_favor: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    iva_favor: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    surcharges: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    adjustment: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    other_charges: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    reason: Mapped[str] = mapped_column(Text, default='')
    notes: Mapped[str] = mapped_column(Text, default='')
    annual_data: Mapped[dict] = mapped_column(JSON, default=dict)
    estimate_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    issuer_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class TaxPayment(Base):
    __tablename__ = 'tax_payments'
    id: Mapped[int] = mapped_column(primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('tax_periods.id'), index=True)
    declaration_id: Mapped[int | None] = mapped_column(ForeignKey('tax_declarations.id'), nullable=True)
    date: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Decimal] = mapped_column(Numeric(18,2))
    isr_amount: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    iva_amount: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    charges_amount: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    bank: Mapped[str] = mapped_column(String(200), default='')
    movement: Mapped[str] = mapped_column(String(160), default='')
    notes: Mapped[str] = mapped_column(Text, default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class TaxDocument(Base):
    __tablename__ = 'tax_documents'
    id: Mapped[int] = mapped_column(primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('tax_periods.id'), index=True)
    declaration_id: Mapped[int | None] = mapped_column(ForeignKey('tax_declarations.id'), nullable=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey('tax_payments.id'), nullable=True)
    kind: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(250))
    path: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class TaxEvent(Base):
    __tablename__ = 'tax_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('tax_periods.id'), index=True)
    declaration_id: Mapped[int | None] = mapped_column(ForeignKey('tax_declarations.id'), nullable=True)
    payment_id: Mapped[int | None] = mapped_column(ForeignKey('tax_payments.id'), nullable=True)
    action: Mapped[str] = mapped_column(String(100))
    notes: Mapped[str] = mapped_column(Text, default='')
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class TaxImport(Base):
    __tablename__ = 'tax_imports'
    id: Mapped[int] = mapped_column(primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(250))
    path: Mapped[str] = mapped_column(String(300))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class PaymentDocument(Base):
    __tablename__ = 'payment_documents'
    __table_args__ = (UniqueConstraint('payment_id','sha256'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey('payments.id'), index=True)
    name: Mapped[str] = mapped_column(String(250))
    path: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(40), default='Comprobante bancario')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class PaymentPlan(Base):
    __tablename__ = 'payment_plans'
    __table_args__ = (UniqueConstraint('order_id', 'revision'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    frequency: Mapped[str] = mapped_column(String(30))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default='')
    reason: Mapped[str] = mapped_column(Text, default='')
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class Installment(Base):
    __tablename__ = 'installments'
    __table_args__ = (UniqueConstraint('plan_id', 'sequence'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey('payment_plans.id'), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    label: Mapped[str] = mapped_column(String(100), default='Mensualidad')

class AdministrativeReceipt(Base):
    __tablename__ = 'administrative_receipts'
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey('payments.id'), unique=True)
    folio: Mapped[str] = mapped_column(String(80), unique=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class SatCodeHistory(Base):
    __tablename__ = 'sat_code_history'
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(8), unique=True)
    description: Mapped[str] = mapped_column(Text, default='')
    updated: Mapped[str] = mapped_column(String(40), default=stamp)

class Delivery(Base):
    __tablename__ = 'deliveries'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), index=True)
    date: Mapped[str] = mapped_column(String(10))
    notes: Mapped[str] = mapped_column(Text, default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    void_reason: Mapped[str] = mapped_column(Text, default='')
    proof_id: Mapped[int | None] = mapped_column(ForeignKey('attachments.id'), nullable=True)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class DeliveryLine(Base):
    __tablename__ = 'delivery_lines'
    __table_args__ = (UniqueConstraint('delivery_id','quote_id','item_index'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey('deliveries.id'), index=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey('quotes.id'), index=True)
    item_index: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20,4))
    snapshot: Mapped[dict] = mapped_column(JSON)

class DeliveryInvoice(Base):
    __tablename__ = 'delivery_invoices'
    __table_args__ = (UniqueConstraint('delivery_id','invoice_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey('deliveries.id'), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'), index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default='')
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class InvoiceDue(Base):
    __tablename__ = 'invoice_dues'
    __table_args__ = (UniqueConstraint('invoice_id','revision','sequence'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    sequence: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Decimal] = mapped_column(Numeric(18,2))
    reported_amount: Mapped[Decimal | None] = mapped_column(Numeric(18,2), nullable=True)
    paid_baseline: Mapped[Decimal] = mapped_column(Numeric(18,2), default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default='')
    cancellation: Mapped[str] = mapped_column(Text, default='')
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class InvoiceProgress(Base):
    __tablename__ = 'invoice_progress'
    invoice_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'), primary_key=True)
    portal_date: Mapped[str] = mapped_column(String(10), default='')
    notes: Mapped[str] = mapped_column(Text, default='')
    updated: Mapped[str] = mapped_column(String(40), default=stamp)

class InvoiceDueProduct(Base):
    """Productos recibidos a los que corresponde un vencimiento administrativo."""
    __tablename__ = 'invoice_due_products'
    __table_args__ = (UniqueConstraint('due_id','delivery_line_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    due_id: Mapped[int] = mapped_column(ForeignKey('invoice_dues.id'), index=True)
    delivery_line_id: Mapped[int] = mapped_column(ForeignKey('delivery_lines.id'), index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20,4))

class InvoiceDueContext(Base):
    __tablename__ = 'invoice_due_contexts'
    due_id: Mapped[int] = mapped_column(ForeignKey('invoice_dues.id'), primary_key=True)
    baseline_payment_ids: Mapped[list] = mapped_column(JSON, default=list)

class PaymentDueAllocation(Base):
    """Distribución de dinero existente; nunca es un segundo cobro."""
    __tablename__ = 'payment_due_allocations'
    __table_args__ = (UniqueConstraint('payment_id','due_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey('payments.id'), index=True)
    due_id: Mapped[int] = mapped_column(ForeignKey('invoice_dues.id'), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18,2))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default='')
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class QuoteDraft(Base):
    __tablename__ = 'quote_drafts'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(250), default='Cotización sin completar')
    payload: Mapped[dict] = mapped_column(JSON)
    source_quote_id: Mapped[int | None] = mapped_column(ForeignKey('quotes.id'), nullable=True)
    published_quote_id: Mapped[int | None] = mapped_column(ForeignKey('quotes.id'), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created: Mapped[str] = mapped_column(String(40), default=stamp)
    updated: Mapped[str] = mapped_column(String(40), default=stamp)

class TimelineReference(Base):
    __tablename__ = 'timeline_references'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), index=True)
    source_type: Mapped[str] = mapped_column(String(20))
    source_id: Mapped[int] = mapped_column(Integer)
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(Integer)
    notes: Mapped[str] = mapped_column(Text)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class CustomerPurchaseOrder(Base):
    __tablename__ = 'customer_purchase_orders'
    __table_args__ = (UniqueConstraint('order_id','number'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), index=True)
    quote_id: Mapped[int | None] = mapped_column(ForeignKey('quotes.id'), nullable=True)
    number: Mapped[str] = mapped_column(String(150))
    requisition: Mapped[str] = mapped_column(String(150), default='')
    issued_date: Mapped[str] = mapped_column(String(10), default='')
    notes: Mapped[str] = mapped_column(Text, default='')
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[str] = mapped_column(String(40), default=stamp)

class CustomerPODocument(Base):
    __tablename__ = 'customer_po_documents'
    __table_args__ = (UniqueConstraint('purchase_order_id','attachment_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey('customer_purchase_orders.id'), index=True)
    attachment_id: Mapped[int] = mapped_column(ForeignKey('attachments.id'))

class DeliveryPurchaseOrder(Base):
    __tablename__ = 'delivery_purchase_orders'
    delivery_id: Mapped[int] = mapped_column(ForeignKey('deliveries.id'), primary_key=True)
    purchase_order_id: Mapped[int | None] = mapped_column(ForeignKey('customer_purchase_orders.id'), nullable=True, index=True)

class InvoicePurchaseOrder(Base):
    __tablename__ = 'invoice_purchase_orders'
    invoice_id: Mapped[int] = mapped_column(ForeignKey('invoices.id'), primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey('customer_purchase_orders.id'), index=True)

class OrderTrackingControl(Base):
    __tablename__ = 'order_tracking_controls'
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), primary_key=True)
    reopened: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(Text, default='')
    updated: Mapped[str] = mapped_column(String(40), default=stamp)
