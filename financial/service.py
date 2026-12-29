from pathlib import Path
from decimal import Decimal
from contextlib import contextmanager
from datetime import date
import hashlib
import shutil
import sqlite3
import zipfile
import unicodedata
from uuid import uuid4
from sqlalchemy import create_engine, event, select, func
from sqlalchemy.orm import sessionmaker
from .models import Base, Client, Product, Order, Quote, Invoice, Payment, Expense, Event, Attachment, Setting, Supplier, ExpenseAttachment, InvoiceDocument, Correction, stamp
from .validation import number, money, day, today, rfc, postal, required, quote_totals, STATES, display_dates_text, period, QUOTE_RECEIVABLE, PARTIAL_DELIVERY
from .cfdi import parse_cfdi
from .library import materialize_bundle
from .declarations import DeclarationStore, period_label
from .models import TaxPayment, TaxPeriod
from .receipts import ReceiptStore
from .payment_plans import PaymentPlanStore, FISCAL_MODES, WITHOUT_CFDI
from .order_workflow import OrderWorkflowStore, EVIDENCE_KINDS
from .sat_catalog import SatCatalogStore
from .catalogs import normalize_sat_fields
from .fulfillment import FulfillmentStore
from .flow_logic import FlowStore
from .models import Delivery,DeliveryLine,DeliveryInvoice,InvoicePurchaseOrder,InvoiceDue,QuoteDraft

DEFAULT_ISSUER = dict(name='SERVICIOS EQUIPOS Y REFACCIONES DEL NORTE',
    legal_name='EMISOR DE DEMOSTRACION', rfc='XAXX010101000', regime='626',
    postal_code='25000', address='Domicilio de demostración',
    phone='0000000000', email='business@example.com', contact='Contacto de demostración')
DEFAULT_TAX = dict(verified_on='2026-10-13', effective_from='2022-01',
    brackets=[['25000','0.01'],['50000','0.011'],['83333.33','0.015'],['208333.33','0.02'],['3500000','0.025']],
    annual_limit='3500000', withheld_rate='0.0125',
    source='https://wwwmatnp.sat.gob.mx/articulo/58780/articulo-113-e')

def record(obj):
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns if c.name != 'internal_code'}

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFD', str(text)).casefold() if not unicodedata.combining(c))

class Store(FlowStore,FulfillmentStore,SatCatalogStore,OrderWorkflowStore,PaymentPlanStore,ReceiptStore,DeclarationStore):
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.attachments = self.directory / 'attachments'; self.attachments.mkdir(exist_ok=True, mode=0o700)
        self.pdfs = self.directory / 'cotizaciones'; self.pdfs.mkdir(exist_ok=True)
        self.dbpath = self.directory / 'financial.sqlite3'
        self.engine = create_engine('sqlite:///' + str(self.dbpath), connect_args={'timeout': 30})
        @event.listens_for(self.engine, 'connect')
        def pragmas(conn, _):
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('PRAGMA busy_timeout=30000')
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            columns={row[1] for row in conn.exec_driver_sql('PRAGMA table_info(orders)')}
            if 'budget_total' not in columns:
                conn.exec_driver_sql('ALTER TABLE orders ADD COLUMN budget_total NUMERIC(18, 2) NOT NULL DEFAULT 0')
                conn.exec_driver_sql('UPDATE orders SET budget_total=total')
            columns={row[1] for row in conn.exec_driver_sql('PRAGMA table_info(quotes)')}
            if 'accepted' not in columns:
                conn.exec_driver_sql('ALTER TABLE quotes ADD COLUMN accepted BOOLEAN NOT NULL DEFAULT 1')
                conn.exec_driver_sql('UPDATE quotes SET accepted=0 WHERE parent_id IS NOT NULL')
        with self.engine.begin() as conn:
            for table, column, ddl in [
                ('products', 'vat_retention_service', 'BOOLEAN NOT NULL DEFAULT 0'),
                ('products', 'sat_description', "TEXT NOT NULL DEFAULT ''"),
                ('expenses', 'supplier_id', 'INTEGER REFERENCES suppliers(id)')]:
                columns = {row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info({table})')}
                if column not in columns:
                    conn.exec_driver_sql(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')
        with self.engine.begin() as conn:
            columns={row[1] for row in conn.exec_driver_sql('PRAGMA table_info(tax_declarations)')}
            if 'obligation' not in columns:
                conn.exec_driver_sql("ALTER TABLE tax_declarations ADD COLUMN obligation VARCHAR(20) NOT NULL DEFAULT 'ISR e IVA'")
                conn.exec_driver_sql("UPDATE tax_declarations SET obligation='ISR' WHERE period_id IN (SELECT id FROM tax_periods WHERE frequency='Anual')")
        with self.engine.begin() as conn:
            for table,column,ddl in [('tax_declarations','historical','BOOLEAN NOT NULL DEFAULT 0'),
                ('tax_declarations','reported_statuses',"JSON NOT NULL DEFAULT '{}'"),
                ('tax_declarations','source_data',"JSON NOT NULL DEFAULT '{}'"),
                ('tax_declarations','digital_seal',"TEXT NOT NULL DEFAULT ''"),
                ('payments','bank',"VARCHAR(200) NOT NULL DEFAULT ''"),
                ('payments','movement',"VARCHAR(160) NOT NULL DEFAULT ''")]:
                columns={row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info({table})')}
                if column not in columns:conn.exec_driver_sql(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')
        with self.engine.begin() as conn:
            columns={row[1] for row in conn.exec_driver_sql('PRAGMA table_info(orders)')}
            if 'fiscal_mode' not in columns:
                conn.exec_driver_sql("ALTER TABLE orders ADD COLUMN fiscal_mode VARCHAR(40) NOT NULL DEFAULT 'Por definir'")
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)
        with self.transaction() as s:
            for key, value in [('issuer', DEFAULT_ISSUER), ('tax', DEFAULT_TAX), ('schema', {'version': 1})]:
                if s.get(Setting, key) is None:
                    s.add(Setting(key=key, value=value))
        self._migrate_suppliers()
        self._migrate_invoice_documents()
        if self.dbpath.exists():
            self.dbpath.chmod(0o600)

    @contextmanager
    def transaction(self):
        with self.sessions.begin() as s:
            yield s

    def settings(self, key):
        with self.sessions() as s:
            return dict(s.get(Setting, key).value)

    def set_issuer(self, values):
        values = {k: str(v).strip() for k, v in values.items()}
        values['rfc'] = rfc(values['rfc'], False)
        values['postal_code'] = postal(values['postal_code'])
        required(values['name'], 'Nombre comercial'); required(values['legal_name'], 'Razón social')
        if values['regime'] != '626' or len(values['rfc']) != 13:
            raise ValueError('La estimación implementada requiere emisor persona física RESICO (626).')
        with self.transaction() as s:
            s.get(Setting, 'issuer').value = values
            s.add(Event(action='Emisor actualizado', notes=str(values)))

    def all(self, model):
        with self.sessions() as s:
            primary=next(iter(model.__table__.primary_key.columns))
            return [record(x) for x in s.scalars(select(model).order_by(primary.desc()))]

    def get(self, model, ident):
        with self.sessions() as s:
            obj = s.get(model, ident)
            if obj is None:
                raise ValueError('Registro inexistente.')
            return record(obj)

    def save_client(self, data, ident=None):
        data = dict(data)
        data['name'] = required(data['name'], 'Nombre / razón social')
        data['rfc'] = rfc(data.get('rfc', ''))
        data['postal_code'] = postal(data.get('postal_code', ''))
        data['use_cfdi'] = data.get('use_cfdi','').strip().upper() or 'G03'
        if data.get('kind') not in ('Física', 'Moral', 'Genérica'):
            raise ValueError('Tipo de cliente inválido.')
        if data.get('regime') and (len(data['regime']) != 3 or not data['regime'].isdigit()):
            raise ValueError('El régimen fiscal debe ser una clave de tres dígitos.')
        if data.get('kind') == 'Genérica' and not data['rfc']:
            data['rfc'] = 'XAXX010101000'
        with self.transaction() as s:
            if data['rfc'] and data['rfc'] not in ('XAXX010101000','XEXX010101000'):
                others = s.scalar(select(Client).where(Client.rfc == data['rfc'], Client.id != (ident or 0)))
                if others:
                    raise ValueError('Este RFC ya existe en el catálogo; edita el cliente registrado.')
            obj = s.get(Client, ident) if ident else Client()
            if obj is None:
                raise ValueError('Cliente inexistente.')
            for k, v in data.items():
                setattr(obj, k, v)
            s.add(obj); s.flush()
            s.add(Event(action='Cliente guardado', notes=f'Cliente {obj.id}: {obj.name}'))
            return obj.id

    def save_product(self, data, ident=None):
        data = normalize_sat_fields(data)
        for key, label in [('sku','Clave'),('name','Producto')]:
            data[key] = required(data[key], label)
        for key in ('price','cost'):
            data[key] = number(data[key], key)
        data['vat_rate'] = number(data['vat_rate'], 'Tasa IVA', maximum=Decimal(1))
        with self.transaction() as s:
            other = s.scalar(select(Product).where(Product.sku == data['sku'], Product.id != (ident or 0)))
            if other:
                raise ValueError('La clave del producto ya existe.')
            obj = s.get(Product, ident) if ident else Product()
            if obj is None:
                raise ValueError('Producto inexistente.')
            if ident:
                try:self._remember_sat_code(s,obj.sat_code,obj.sat_description)
                except ValueError:pass  # Conserva el producto antiguo inválido hasta que se corrija explícitamente.
            if data.get('sat_code'):self._remember_sat_code(s,data['sat_code'],data.get('sat_description',''))
            for k, v in data.items():
                setattr(obj, k, v)
            s.add(obj); s.flush()
            s.add(Event(action='Producto guardado', notes=f'Producto {obj.id}: {obj.sku}'))
            return obj.id

    def _change_quote_order_client(self,s,order,client,preserve_history=False):
        if order.client_id==client.id:return
        from .models import CustomerPurchaseOrder
        if s.scalar(select(Invoice.id).where(Invoice.order_id==order.id)) or s.scalar(select(Payment.id).where(Payment.order_id==order.id)) or s.scalar(select(CustomerPurchaseOrder.id).where(CustomerPurchaseOrder.order_id==order.id)) or order.document_code:
            raise ValueError('Esta orden tiene CFDI, cobros u órdenes de compra del cliente. Corrige primero esos documentos antes de cambiar el cliente.')
        import json
        previous=[]
        for quote in s.scalars(select(Quote).where(Quote.order_id==order.id)):
            previous.append(dict(folio=quote.folio,client_snapshot=quote.client_snapshot))
            if not preserve_history:quote.client_snapshot=record(client)
        old=order.client_id;order.client_id=client.id
        s.add(Event(order_id=order.id,action='Cliente de cotizaciones corregido',notes=json.dumps(dict(previous_client_id=old,new_client_id=client.id,previous=previous),ensure_ascii=False)))

    def update_quote_header(self,quote_id,client_id,terms=None):
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            quote=s.get(Quote,quote_id);client=s.get(Client,client_id)
            if not quote or not client or not client.active:raise ValueError('Selecciona una cotización y un cliente activo.')
            self._change_quote_order_client(s,s.get(Order,quote.order_id),client)
            if terms is not None:
                before=quote.terms;quote.terms=str(terms)
                s.add(Event(order_id=quote.order_id,action='Términos de cotización corregidos',notes=f'{quote.folio}: {before} → {quote.terms}'))

    def create_quote(self, client_id, items, data, parent_id=None, activate_revision=False):
        activation_requested=bool(activate_revision)
        if data.get('fiscal_mode', 'Por definir') not in FISCAL_MODES:
            raise ValueError('Modalidad de comprobante inválida.')
        totals = quote_totals(items, data.get('isr_rate', 0), data.get('vat_retention_rate', 0), data.get('service_retention', False))
        quote_date = day(data.get('date', today())); valid = day(data['valid_until'])
        if valid < quote_date:
            raise ValueError('La vigencia debe ser posterior a la fecha de cotización.')
        currency = data.get('currency','MXN')
        if currency not in ('MXN','USD','EUR'):
            raise ValueError('Moneda no admitida.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            draft=None
            if data.get('draft_id'):
                draft=s.get(QuoteDraft,data['draft_id'])
                if not draft or not draft.active or draft.revision!=data.get('draft_revision'):raise ValueError('El borrador cambió o ya fue publicado. Ábralo de nuevo.')
                if draft.source_quote_id!=parent_id:raise ValueError('El borrador no corresponde a la revisión seleccionada.')
            client = s.get(Client, client_id) if client_id else None
            if not client or not client.active:
                raise ValueError('Selecciona un cliente activo.')
            for item in totals['items']:
                if item.get('sat_code'):self._remember_sat_code(s,item['sat_code'],item.get('sat_description',''))
            parent = s.get(Quote, parent_id) if parent_id else None
            if parent_id and parent is None:
                raise ValueError('Cotización original inexistente.')
            if parent:
                order = s.get(Order, parent.order_id)
                original_client_id=order.client_id
                self._change_quote_order_client(s,order,client,preserve_history=bool(data.get('flow_mode')))
                if activate_revision:
                    # Solo el flujo explícito de recotización cambia la base
                    # operativa. Si ya existen movimientos, guarda el trabajo
                    # como alternativa para no perder lo capturado.
                    has_invoice=bool(s.scalar(select(Invoice.id).where(Invoice.order_id==order.id,Invoice.kind=='I',Invoice.active==True)))
                    from .models import Delivery,DeliveryLine
                    has_delivery=bool(s.scalar(select(DeliveryLine.id).join(Delivery,Delivery.id==DeliveryLine.delivery_id).where(
                        Delivery.order_id==order.id,Delivery.active==True)))
                    if has_invoice or has_delivery:activate_revision=False
            else:
                order = Order(client_id=client_id, code=str(uuid4()), concept=data.get('concept',''),
                    total=totals['total'], budget_total=totals['total'], currency=currency, requires_po=data.get('requires_po', False),
                    fiscal_mode=data.get('fiscal_mode', 'Por definir'))
                s.add(order); s.flush(); order.code = f'ORD-{quote_date[:4]}-{order.id:05d}'
            if order.currency != currency:
                raise ValueError('Las revisiones deben conservar la moneda de la operación.')
            quote = Quote(folio=str(uuid4()), order_id=order.id, parent_id=parent_id,
                accepted=parent is None or activate_revision, date=quote_date,
                valid_until=valid, terms=data.get('terms',''), notes=data.get('notes',''), currency=currency,
                client_snapshot=record(client), issuer_snapshot=dict(s.get(Setting,'issuer').value), **totals)
            s.add(quote); s.flush()
            quote.folio = (f'{parent.folio}-R{quote.id}' if parent else f'C-{quote_date[:4]}-{quote.id:05d}')
            mode=data.get('flow_mode')
            if mode:
                from .models import QuoteFlow
                if mode not in ('original','edit','correct','split'):raise ValueError('Acción de cotización inválida.')
                s.add(QuoteFlow(quote_id=quote.id,mode=mode,nickname=str(data.get('nickname',data.get('concept',''))).strip()[:250]));s.flush()
                if parent:
                    try:self._adopt_linear_quote(s,quote);activate_revision=True
                    except ValueError as exc:
                        activate_revision=False;quote.accepted=False
                        if order.client_id!=original_client_id:
                            order.client_id=original_client_id
                            s.add(Event(order_id=order.id,action='Cambio de cliente pendiente',notes=quote.folio+': no se adoptó la nueva base; se conserva el cliente operativo anterior.'))
                        s.add(Event(order_id=order.id,action='Revisión pendiente de conciliar',notes=quote.folio+': '+str(exc)))
            if parent and activate_revision and not mode:
                # La revisión recién creada pasa a ser la base de recepción y
                # facturación; los documentos anteriores siguen en el historial.
                def root_id(item):
                    while item.parent_id:
                        item=s.get(Quote,item.parent_id)
                    return item.id
                root=root_id(parent)
                for sibling in s.scalars(select(Quote).where(Quote.order_id==order.id)):
                    if sibling.id!=quote.id and root_id(sibling)==root:
                        sibling.accepted=False
            if not parent or activate_revision:
                order.budget_total=sum((item.total for item in s.scalars(
                    select(Quote).where(Quote.order_id==order.id,Quote.accepted==True))),Decimal(0))
                order.total=order.budget_total
            if draft:
                draft.active=False;draft.published_quote_id=quote.id;draft.updated=stamp()
                s.add(Event(order_id=order.id,action='Borrador completado',notes=f'Borrador #{draft.id} → {quote.folio}'))
            s.add(Event(order_id=order.id, action='Revisión de cotización' if parent else STATES[0],
                        notes=f'{quote.folio}. {data.get("concept", "")}'))
            if parent and activate_revision:
                s.add(Event(order_id=order.id,action='Cotización vigente seleccionada',notes=quote.folio))
            elif parent and activation_requested and not activate_revision:
                s.add(Event(order_id=order.id,action='Revisión guardada como alternativa',notes=quote.folio+'. Para adoptarla, primero resuelve entregas o CFDI activos.'))
            return quote.id

    def update_order(self, ident, data, session=None):
        data = dict(data)
        if 'fiscal_mode' in data and data['fiscal_mode'] not in FISCAL_MODES:
            raise ValueError('Modalidad de comprobante inválida.')
        for key in ('delivery_date','due_date'):
            if key in data:
                data[key] = day(data[key], optional=True)
        if 'total' in data:
            data['total'] = money(number(data['total']))
        if 'state' in data and data['state'] not in STATES:
            raise ValueError('Estado inválido.')
        if data.get('state') == 'C. Pendiente' and not data.get('pending','').strip():
            raise ValueError('Describe qué está pendiente.')
        with self.transaction_or_existing(session) as s:
            obj = s.get(Order, ident)
            if obj is None:
                raise ValueError('Operación inexistente.')
            old = record(obj)
            requested_state=data.get('state',obj.state)
            if obj.state.startswith('D.') and not requested_state.startswith('D.'):
                current_quote=s.scalar(select(Quote.id).where(Quote.order_id==ident,Quote.accepted==True))
                current_invoice=s.scalar(select(Invoice.id).where(Invoice.order_id==ident,Invoice.direction=='Emitida',Invoice.kind=='I',Invoice.active==True))
                if not current_quote and not current_invoice:
                    raise ValueError('No se puede reactivar: primero selecciona «Usar cotización» para una revisión vigente o vincula el CFDI vigente. Una alternativa guardada no basta.')
            if obj.state==QUOTE_RECEIVABLE and data.get('fiscal_mode',obj.fiscal_mode)!=WITHOUT_CFDI and 'state' not in data:
                data['state']='C. Pendiente'
                data.setdefault('pending','Vincular factura y conciliar abonos de la cotización por cobrar.')
            if data.get('state',obj.state)==QUOTE_RECEIVABLE:
                if data.get('fiscal_mode',obj.fiscal_mode)!=WITHOUT_CFDI:
                    raise ValueError('Cotización por cobrar requiere la modalidad Sin comprobante fiscal.')
                if obj.currency!='MXN' or s.scalar(select(Invoice.id).where(Invoice.order_id==ident,Invoice.kind.in_(['I','E']))):
                    raise ValueError('Cotización por cobrar admite operaciones en MXN sin facturas vinculadas.')
            if data.get('fiscal_mode') == WITHOUT_CFDI:
                if s.scalar(select(Invoice.id).where(Invoice.order_id==ident, Invoice.kind.in_(['I','E']))):
                    raise ValueError('Esta operación tiene facturas vinculadas; no puede marcarse Sin comprobante fiscal.')
            if obj.fiscal_mode == WITHOUT_CFDI and data.get('fiscal_mode', obj.fiscal_mode) != WITHOUT_CFDI:
                self._cancel_plan(s, ident, 'Cambio de modalidad de comprobante')
            if data.get('state', obj.state).startswith('D.'):
                self._cancel_plan(s, ident, 'Operación cancelada')
            new_state = data.get('state', obj.state)
            if new_state in (PARTIAL_DELIVERY,STATES[3]):
                progress=self._fulfillment_snapshot(s,[ident])[ident]
                if new_state==PARTIAL_DELIVERY and (not progress['has_deliveries'] or progress['delivery_complete']):
                    raise ValueError('Registre las cantidades y fechas desde Entregas y facturas. El estado parcial requiere mercancía entregada y cantidades todavía pendientes.')
                if new_state==STATES[3] and not progress['delivery_complete']:
                    raise ValueError('Para marcar la mercancía como entregada, registra las cantidades completas desde Entregas y facturas.')
            if new_state in (STATES[4],STATES[6]) and data.get('fiscal_mode',obj.fiscal_mode)==WITHOUT_CFDI:
                raise ValueError('Selecciona Con comprobante fiscal para registrar una etapa de factura o complemento timbrado.')
            requires = data.get('requires_po', obj.requires_po)
            from .models import CustomerPurchaseOrder
            if new_state == STATES[2] and requires and not data.get('document_code', obj.document_code) and not s.scalar(select(CustomerPurchaseOrder.id).where(CustomerPurchaseOrder.order_id==ident,CustomerPurchaseOrder.active==True)):
                raise ValueError('Captura el código de orden de compra.')
            documented = bool(s.scalar(select(Attachment.id).where(Attachment.order_id==ident,Attachment.kind==EVIDENCE_KINDS.get(new_state,''))))
            if new_state == STATES[4] and not documented and not s.scalar(select(Invoice.id).where(Invoice.order_id==ident, Invoice.kind=='I', Invoice.active==True)):
                raise ValueError('Primero adjunta un XML de factura de ingreso a esta operación.')
            if new_state == STATES[5] and self._received(s, ident) < obj.total:
                raise ValueError('Aún hay saldo por recibir. Registra el abono y usa Pendiente para pagos parciales.')
            if new_state == STATES[6] and documented:
                if self._received(s,ident)<=0:
                    raise ValueError('Registra el cobro real antes de confirmar el complemento con evidencia sin XML.')
            if new_state == STATES[6] and not documented:
                invoices = list(s.scalars(select(Invoice).where(Invoice.order_id==ident, Invoice.kind=='I', Invoice.active==True)))
                ppd = [i for i in invoices if i.method == 'PPD']
                if not ppd:
                    raise ValueError('Esta etapa requiere facturas PPD con complemento relacionado.')
                any_paid=False
                for inv in ppd:
                    payments = list(s.scalars(select(Payment).where(Payment.invoice_id==inv.id, Payment.active==True)))
                    if not payments:continue
                    any_paid=True
                    if any(not self._payment_has_rep(s,p,inv) for p in payments):
                        raise ValueError('Hay cobros PPD sin complemento activo aplicado. En Documentos y conciliación selecciona el complemento y revisa fecha e importe del cobro.')
                if not any_paid:raise ValueError('Registre y concilie al menos un cobro PPD con su complemento; las facturas no cobradas conservan su propio seguimiento.')
            if 'total' in data and data['total'] != obj.total:
                if s.scalar(select(Invoice.id).where(Invoice.order_id==ident, Invoice.active==True, Invoice.kind=='I')):
                    raise ValueError('El total está determinado por facturas activas; revisa los CFDI vinculados.')
                obj.budget_total = data['total']
            for k, v in data.items():
                setattr(obj, k, v)
            obj.state_date = stamp()
            changes = '; '.join(f'{k}: {old.get(k)} → {v}' for k,v in data.items() if old.get(k) != v)
            s.add(Event(order_id=ident, action=new_state, notes=changes or 'Actualización sin cambios de campos'))

    def link_quote(self, quote_id, order_id):
        with self.transaction() as s:
            q = s.get(Quote, quote_id); target = s.get(Order, order_id)
            if not q or not target:
                raise ValueError('Cotización u operación inexistente.')
            original = s.get(Order,q.order_id)
            if original.id == target.id:
                return
            if original.client_id != target.client_id or original.currency != target.currency:
                raise ValueError('Solo se pueden agrupar cotizaciones del mismo cliente y moneda.')
            if original.fiscal_mode != target.fiscal_mode:
                raise ValueError('Las operaciones deben tener la misma modalidad de comprobante.')
            if s.scalar(select(Delivery.id).where(Delivery.order_id==original.id)):
                raise ValueError('La operación de origen tiene entregas registradas. Conserve su seguimiento y no la reagrupe.')
            from .models import CustomerPurchaseOrder
            if s.scalar(select(CustomerPurchaseOrder.id).where(CustomerPurchaseOrder.order_id==original.id)):
                raise ValueError('La operación de origen tiene órdenes de compra del cliente. Conserva su seguimiento y utiliza una referencia visual.')
            self._cancel_plan(s, original.id, 'Operación agrupada; programa el calendario de la operación destino')
            if s.scalar(select(Invoice.id).where(Invoice.order_id==original.id)) or s.scalar(select(Payment.id).where(Payment.order_id==original.id)) or s.scalar(select(Expense.id).where(Expense.order_id==original.id)):
                raise ValueError('La operación de origen tiene movimientos; no se puede reagrupar.')
            quotes = list(s.scalars(select(Quote).where(Quote.order_id==original.id)))
            for quote in quotes:
                quote.order_id = target.id
            target.budget_total += original.budget_total
            self._sync_total(s,target.id)
            original.total = 0; original.budget_total = 0; original.state = 'D. Cotización cancelada'
            s.add(Event(order_id=original.id, action='Operación agrupada', notes=f'Agrupada en {target.code}'))
            s.add(Event(order_id=target.id, action='Cotizaciones agrupadas', notes=', '.join(x.folio for x in quotes)))

    def _received(self, s, order_id):
        return sum((p.amount for p in s.scalars(select(Payment).where(Payment.order_id==order_id, Payment.active==True))
                    if p.invoice_id is None or s.get(Invoice,p.invoice_id).active), start=Decimal(0))

    def orders(self, search='', state='Todos'):
        # Una lectura por tabla evita repetir consultas por cada operación.
        from collections import defaultdict
        with self.sessions() as s:
            s.connection().exec_driver_sql('BEGIN')
            orders=list(s.scalars(select(Order).order_by(Order.id.desc())))
            clients={c.id:c for c in s.scalars(select(Client))}
            quotes=defaultdict(list);invoices_by_order=defaultdict(list);payments=defaultdict(list)
            expenses=defaultdict(list);costs=defaultdict(lambda:Decimal(0))
            for q in s.scalars(select(Quote).order_by(Quote.id)):quotes[q.order_id].append(q)
            invoices={i.id:i for i in s.scalars(select(Invoice).order_by(Invoice.id))}
            by_uuid={i.uuid:i for i in invoices.values()}
            for i in invoices.values():invoices_by_order[i.order_id].append(i)
            for p in s.scalars(select(Payment).where(Payment.active==True)):payments[p.order_id].append(p)
            for e in s.scalars(select(Expense)):
                if e.order_id:expenses[e.invoice_id].append(e.order_id)
                if e.active:costs[e.order_id]+=e.amount
            def related_orders(inv):
                ids=set(expenses[inv.id])
                if inv.order_id:ids.add(inv.order_id)
                if inv.kind=='P':
                    for doc in inv.data.get('payments',[]):
                        linked=by_uuid.get(doc['invoice_uuid'])
                        if linked and linked.kind!='P':
                            ids.update(expenses[linked.id])
                            if linked.order_id:ids.add(linked.order_id)
                return ids
            corrections=defaultdict(list)
            for correction in s.scalars(select(Correction).order_by(Correction.id.desc())):
                original=invoices[correction.original_id];new=invoices[correction.replacement_id]
                ids=set(correction.data.get('order_ids',[]))|related_orders(original)|related_orders(new)
                label=('Complemento' if original.kind=='P' else 'Factura')+' '+correction.status+': '+new.uuid
                for ident in ids:corrections[ident].append(label)
            result=[];needle=normalize(search)
            for o in orders:
                if state!='Todos' and o.state!=state:continue
                c=clients[o.client_id];received=sum((p.amount for p in payments[o.id]
                    if p.invoice_id is None or invoices[p.invoice_id].active),Decimal(0))
                item=dict(record(o),client=c.name,rfc=c.rfc,phone=c.phone,
                    folios=', '.join(q.folio for q in quotes[o.id]),quote_dates=', '.join(q.date for q in quotes[o.id]),
                    received=received,balance=max(Decimal(0),o.total-received),investment=costs[o.id],margin=o.total-costs[o.id],
                    invoice_uuids=', '.join(i.uuid for i in invoices_by_order[o.id] if i.kind=='I' and i.active),
                    correction_status='; '.join(corrections[o.id]),
                    rep_uuids=', '.join(sorted({invoices[p.complement_id].uuid for p in payments[o.id]
                        if p.complement_id and invoices[p.complement_id].active})))
                haystack=' '.join(str(x) for x in item.values())
                if needle and needle not in normalize(haystack+' '+display_dates_text(haystack)):continue
                result.append(item)
            return result

    def history(self, order_id):
        rows=[x for x in reversed(self.all(Event)) if x['order_id']==order_id]
        labels=dict(concept='Concepto',total='Total',state='Estado',requires_po='Requiere orden de compra',requisition='Requisición',document_type='Tipo de documento',document_code='Orden de compra',controlled='Compra controlada',po_status='Estatus de OC',delivery_date='Entrega programada',due_date='Pago estimado',pending='Pendiente',comments='Comentarios')
        for row in rows:
            for key,title in labels.items():row['notes']=row['notes'].replace(key+':',title+':')
        return rows

    def save_attachment(self, path):
        src = Path(path)
        if not src.is_file() or src.stat().st_size > 30*1024*1024:
            raise ValueError('El archivo debe existir y pesar menos de 30 MB.')
        if src.suffix.lower() not in ('.pdf','.xml','.png','.jpg','.jpeg','.txt','.csv','.tsv','.ods','.xlsx','.zip'):
            raise ValueError('Formato de adjunto no admitido.')
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        relative = digest + src.suffix.lower()
        target = self.attachments / relative
        if not target.exists():
            shutil.copyfile(src,target); target.chmod(0o600)
        return relative, digest

    def attach(self, order_id, path, kind):
        self.get(Order,order_id)
        relative, digest = self.save_attachment(path)
        with self.transaction() as s:
            s.add(Attachment(order_id=order_id, kind=kind, name=Path(path).name, path=relative, sha256=digest))
            s.add(Event(order_id=order_id, action='Documento adjunto', notes=f'{kind}: {Path(path).name}'))

    def import_xml(self, path, order_id=None, session=None):
        parsed = parse_cfdi(path)
        issuer = self.settings('issuer')
        if parsed['issuer_rfc'] == issuer['rfc']:
            direction = 'Emitida'
        elif parsed['receiver_rfc'] == issuer['rfc']:
            direction = 'Recibida'
        else:
            raise ValueError('El RFC del emisor configurado no coincide con emisor ni receptor del XML.')
        with self.transaction_or_existing(session) as s:
            existing = s.scalar(select(Invoice).where(Invoice.uuid==parsed['uuid']))
            if existing:
                keys=('kind','date','folio','issuer_rfc','receiver_rfc','currency','method')
                numeric=('subtotal','discount','vat','withheld_isr','withheld_vat','total')
                if any(getattr(existing,k)!=parsed[k] for k in keys) or any(getattr(existing,k)!=money(parsed[k]) for k in numeric) or existing.data!=parsed['data']:
                    raise ValueError('UUID duplicado con datos distintos: una corrección timbrada requiere un UUID nuevo.')
                if order_id:self.link_invoice(existing.id,order_id,session=s)
                return existing.id, False
            client = None
            if direction == 'Emitida':
                client = s.scalar(select(Client).where(Client.rfc==parsed['receiver_rfc']))
                if not client:
                    receiver = parsed['data']['receiver']
                    client = Client(name=parsed['receiver_name'] or parsed['receiver_rfc'], rfc=parsed['receiver_rfc'],
                        kind='Genérica' if parsed['receiver_rfc'] in ('XAXX010101000','XEXX010101000') else ('Moral' if len(parsed['receiver_rfc'])==12 else 'Física'),
                        postal_code=receiver.get('DomicilioFiscalReceptor',''), regime=receiver.get('RegimenFiscalReceptor',''),
                        use_cfdi=receiver.get('UsoCFDI','G03'))
                    s.add(client); s.flush()
            if order_id:
                order = s.get(Order,order_id)
                if not order or direction != 'Emitida' or parsed['kind'] == 'P':
                    raise ValueError('Vincula únicamente facturas emitidas I/E; los pagos se enlazan por UUID.')
                self._guard_fiscal_link(s, order_id)
                client_order = s.get(Client,order.client_id)
                if client_order.rfc != parsed['receiver_rfc'] or order.currency != parsed['currency']:
                    raise ValueError('RFC o moneda no coinciden con la operación seleccionada.')
            for key in ('subtotal','discount','vat','withheld_isr','withheld_vat','total','exchange_rate'):
                parsed[key] = Decimal(parsed[key])
            relative, _ = self.save_attachment(path)
            obj = Invoice(**parsed, direction=direction, client_id=client.id if client else None,
                          order_id=order_id, attachment=relative)
            s.add(obj); s.flush()
            self._archive_invoice_file(s,obj.id,path,kind='XML')
            related04={uid for relation in obj.data.get('relations',[]) if relation['type']=='04' for uid in relation['uuids']}
            previous=s.scalar(select(Invoice).where(Invoice.uuid==next(iter(related04)))) if len(related04)==1 else None
            if previous and all(getattr(previous,k)==getattr(obj,k) for k in ('kind','direction','issuer_rfc','receiver_rfc','currency')):
                self._register_correction(s,previous.id,obj.id,'Relación 04 detectada al importar el XML',auto=True)
            if obj.kind=='P':
                for related in self._invoice_orders(s,obj):
                    s.add(Event(order_id=related,action='Complemento importado',notes=obj.uuid))
            if order_id:
                self._sync_total(s, order_id)
            s.add(Event(order_id=order_id, action='CFDI importado', notes=f'{obj.uuid} ({direction}, {obj.kind})'))
            return obj.id, True

    def _sync_total(self, s, order_id):
        s.flush()
        invoices = list(s.scalars(select(Invoice).where(Invoice.order_id==order_id, Invoice.active==True)))
        incomes = [i for i in invoices if i.kind=='I']
        if not incomes:
            s.get(Order,order_id).total = s.get(Order,order_id).budget_total
        else:
            s.get(Order,order_id).total = max(Decimal(0),sum((i.total if i.kind=='I' else -i.total for i in invoices if i.kind in ('I','E')),Decimal(0)))

    def link_invoice(self, invoice_id, order_id, session=None):
        with self.transaction_or_existing(session) as s:
            inv = s.get(Invoice,invoice_id); order = s.get(Order,order_id)
            if not inv or not order or inv.direction!='Emitida' or inv.kind not in ('I','E') or not inv.active:
                raise ValueError('Selecciona factura I/E emitida activa y operación válida.')
            self._guard_fiscal_link(s, order_id)
            if s.get(Client,order.client_id).rfc != inv.receiver_rfc or order.currency!=inv.currency:
                raise ValueError('RFC o moneda no coinciden.')
            if inv.order_id and inv.order_id!=order_id:
                raise ValueError('La factura ya pertenece a otra operación.')
            already_linked=inv.order_id==order_id
            inv.order_id = order_id
            for p in s.scalars(select(Payment).where(Payment.invoice_id==inv.id)):
                p.order_id = order_id
            self._sync_total(s,order_id)
            if not already_linked:s.add(Event(order_id=order_id, action='Factura vinculada', notes=inv.uuid))

    def invoice_flags(self, invoice_id, active, creditable, reason):
        reason = required(reason, 'Motivo')
        with self.transaction() as s:
            i = s.get(Invoice,invoice_id)
            if i is None:
                raise ValueError('Factura inexistente.')
            if active and s.scalar(select(Correction.id).where(Correction.original_id==i.id,Correction.status=='Aplicada')):
                raise ValueError('Este CFDI ya fue sustituido. Usa el comprobante corregido vigente; no reactives el original.')
            if active and s.scalar(select(Correction.id).where(Correction.replacement_id==i.id,Correction.status=='Registrada')):
                raise ValueError('Este corregido está pendiente. Usa Aplicar corrección para sustituir los saldos sin duplicarlos.')
            i.active=active; i.creditable=creditable
            if i.order_id:
                self._sync_total(s,i.order_id)
            s.add(Event(order_id=i.order_id, action='Revisión administrativa CFDI', notes=f'{i.uuid}: activo={active}; IVA revisado={creditable}. {reason}'))

    def add_payment(self, data, proof=None, session=None):
        amount = money(number(data['amount'], 'Pago', Decimal('.01'))); paid_date = day(data['date'])
        if paid_date > today():
            raise ValueError('Un pago recibido no puede tener fecha futura; usa fecha estimada en seguimiento.')
        bank=str(data.get('bank','')).strip();movement=str(data.get('movement','')).strip()
        with self.transaction_or_existing(session) as s:
            if session is None:s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            if movement and any(p.movement.casefold()==movement.casefold() and ''.join(p.bank.casefold().split())==''.join(bank.casefold().split()) for p in s.scalars(select(Payment).where(Payment.active==True))):
                raise ValueError('Banco / movimiento ya registrado; revise el pago existente.')
            inv = s.get(Invoice,data.get('invoice_id')) if data.get('invoice_id') else None
            if data.get('invoice_id') and not inv:
                raise ValueError('Factura inexistente.')
            order_id = data.get('order_id')
            if inv:
                if inv.kind!='I' or not inv.active or inv.currency!='MXN':
                    raise ValueError('Registra cobros/pagos sobre facturas I activas en MXN.')
                if order_id and inv.order_id != order_id:
                    raise ValueError('La factura no pertenece a la operación elegida.')
                order_id = inv.order_id
                received = s.scalar(select(func.coalesce(func.sum(Payment.amount),0)).where(Payment.invoice_id==inv.id, Payment.active==True))
                if amount + received > inv.total:
                    raise ValueError('El pago excede el saldo de la factura.')
            elif not order_id:
                raise ValueError('Selecciona factura u operación.')
            elif not s.get(Order,order_id):
                raise ValueError('Operación inexistente.')
            elif amount + self._received(s,order_id) > s.get(Order,order_id).total:
                raise ValueError('El abono excede el saldo de la operación.')
            if not inv and order_id:
                order=s.get(Order,order_id)
                if order.currency != 'MXN':
                    raise ValueError('Los abonos administrativos admiten operaciones en MXN.')
                if order.fiscal_mode == WITHOUT_CFDI:
                    self._without_cfdi(s, order_id)
            p = Payment(invoice_id=inv.id if inv else None, order_id=order_id, date=paid_date,
                        amount=amount, notes=data.get('notes',''),bank=bank,movement=movement)
            s.add(p); s.flush()
            if data.get('due_id'):
                self.assign_payment_due(p.id,data['due_id'],amount,'Destino confirmado al registrar el cobro',session=s)
            self._snapshot_receipt(s, p)
            if proof:self._payment_document(s,p.id,proof)
            s.add(Event(order_id=order_id, action='Pago registrado', notes=f'Pago {p.id}: {amount} del {paid_date}. {p.notes}'))
            return p.id

    def void_payment(self, payment_id, reason):
        reason=required(reason,'Motivo')
        with self.transaction() as s:
            p=s.get(Payment,payment_id)
            if not p:
                raise ValueError('Pago inexistente.')
            p.active=False
            s.add(Event(order_id=p.order_id,action='Pago anulado',notes=f'Pago {p.id}: {reason}'))

    def apply_rep(self, rep_id, session=None, document_keys=None, payment_matches=None, confirm_date_changes=False):
        with self.transaction_or_existing(session) as s:
            payment_matches=payment_matches or {}
            rep = s.get(Invoice,rep_id)
            if not rep or rep.kind!='P' or not rep.active:
                raise ValueError('Selecciona un complemento de pago activo.')
            applied = 0
            for doc in rep.data['payments']:
                key = rep.uuid + ':' + doc['index']
                if document_keys is not None and key not in document_keys:continue
                existing = s.scalar(select(Payment).where(Payment.rep_key==key))
                if existing:
                    if not existing.active:
                        raise ValueError('Este complemento tiene un pago anulado; revisa el historial antes de reaplicarlo.')
                    continue
                inv = s.scalar(select(Invoice).where(Invoice.uuid==doc['invoice_uuid']))
                if inv and not inv.active:
                    raise ValueError('La factura '+inv.uuid+' está excluida o sustituida. Aplica su corrección pendiente o revisa el UUID del complemento.')
                if not inv or inv.kind!='I' or inv.direction!=rep.direction:
                    raise ValueError(f'Importa primero la factura activa relacionada {doc["invoice_uuid"]}.')
                if inv.issuer_rfc != rep.issuer_rfc or inv.receiver_rfc != rep.receiver_rfc:
                    raise ValueError('Los RFC del complemento no coinciden con la factura.')
                if inv.currency!='MXN' or doc['currency']!='MXN' or doc['payment_currency']!='MXN':
                    raise ValueError('Pagos en moneda extranjera requieren conciliación cambiaria; pendiente en esta versión.')
                if doc['date'] > today():
                    raise ValueError('El complemento contiene un pago futuro.')
                amount=money(doc['amount'])
                chosen=payment_matches.get(key)
                candidates=list(s.scalars(select(Payment).where(Payment.invoice_id==inv.id, Payment.active==True,
                                  Payment.date==doc['date'], Payment.amount==amount, Payment.rep_key==None)))
                if chosen:
                    p=s.get(Payment,chosen)
                    if not p or not p.active or p.rep_key or p.amount!=amount or p.invoice_id not in (None,inv.id) or p.order_id!=inv.order_id:
                        raise ValueError('El cobro seleccionado no coincide con la factura, orden o importe del complemento; actualiza la conciliación.')
                    if p.date!=doc['date']:
                        if not confirm_date_changes:raise ValueError('Confirma usar FechaPago del XML para corregir la fecha del cobro seleccionado.')
                        from .models import AdministrativeReceipt
                        if s.scalar(select(AdministrativeReceipt.id).where(AdministrativeReceipt.payment_id==p.id)):
                            raise ValueError('El cobro tiene un recibo administrativo inmutable; revisa su anulación antes de cambiar la fecha.')
                        previous=p.date;p.date=doc['date']
                        s.add(Event(order_id=inv.order_id,action='Fecha de cobro conciliada',notes=f'Pago {p.id}: {previous} → {p.date}. FechaPago del complemento {rep.uuid}. Banco y referencia conservados.'))
                    if p.invoice_id is None:self.link_payment(p.id,inv.id,session=s)
                elif len(candidates)>1:
                    raise ValueError('Hay varios abonos iguales. Selecciona el cobro en Seguimiento → Documentos y conciliación; revisa si hay duplicados.')
                elif candidates:
                    p=candidates[0]
                else:
                    received=s.scalar(select(func.coalesce(func.sum(Payment.amount),0)).where(Payment.invoice_id==inv.id, Payment.active==True))
                    if received+amount>inv.total:
                        raise ValueError('El complemento duplicaría o excedería los cobros registrados; concilia fecha e importe del abono manual.')
                    p=Payment(invoice_id=inv.id,order_id=inv.order_id,date=doc['date'],amount=amount)
                    s.add(p)
                p.rep_key=key; p.complement_id=rep.id; p.source='REP'
                p.notes=(p.notes or '')+f' Complemento {rep.uuid}, parcialidad {doc["partiality"]}.'
                s.flush()
                if inv.order_id and self._received(s,inv.order_id)>s.get(Order,inv.order_id).total:
                    raise ValueError('El complemento excedería el saldo de la orden. Selecciona el cobro manual existente para reutilizarlo, sin duplicar dinero.')
                applied+=1
                s.add(Event(order_id=inv.order_id,action='Complemento aplicado',notes=p.notes))
            return applied

    def save_expense(self, data, ident=None, documents=None, session=None):
        data=dict(data); data['date']=day(data['date']); data['concept']=required(data['concept'],'Concepto')
        data['amount']=money(number(data['amount'],'Importe',Decimal('.01')))
        if data['kind'] not in ('Gasto','Inversión'):
            raise ValueError('Tipo de movimiento inválido.')
        paths=[Path(p) for p in documents or []]
        if len(paths)>10 or any(p.suffix.lower() not in ('.pdf','.xml','.zip') for p in paths):
            raise ValueError('Adjunta hasta diez PDF/XML/ZIP de factura.')
        with self.transaction_or_existing(session) as s:
            if data.get('order_id') and not s.get(Order,data['order_id']):
                raise ValueError('Operación inexistente.')
            supplier=s.get(Supplier,data.get('supplier_id')) if data.get('supplier_id') else None
            if data.get('supplier_id') and (not supplier or not supplier.active):
                raise ValueError('Selecciona un proveedor activo.')
            if supplier:data['supplier']=supplier.name
            xml_ids=[]
            for path in paths:
                if path.suffix.lower()=='.xml':
                    parsed=parse_cfdi(path)
                    if parsed['receiver_rfc']!=s.get(Setting,'issuer').value['rfc'] or parsed['kind']!='I':
                        raise ValueError('El XML del gasto debe ser CFDI de ingreso recibido por tu RFC.')
                    invoice_id,_=self.import_xml(path,session=s)
                    xml_ids.append(invoice_id)
            if len(set(xml_ids))>1:
                raise ValueError('Adjunta un solo CFDI por gasto; sus PDF pueden acompañarlo.')
            if xml_ids:
                if data.get('invoice_id') and data['invoice_id']!=xml_ids[0]:
                    raise ValueError('El XML no coincide con el CFDI seleccionado.')
                data['invoice_id']=xml_ids[0]
            if data.get('invoice_id'):
                inv=s.get(Invoice,data['invoice_id'])
                if not inv or inv.direction!='Recibida' or inv.kind!='I' or not inv.active:
                    raise ValueError('Vincula solo facturas de gasto recibidas I activas.')
                if supplier and supplier.rfc and supplier.rfc!=inv.issuer_rfc:
                    raise ValueError('El RFC del proveedor no coincide con el emisor del CFDI.')
            obj=s.get(Expense,ident) if ident else Expense()
            if obj is None:raise ValueError('Gasto inexistente.')
            for k,v in data.items():setattr(obj,k,v)
            s.add(obj);s.flush()
            for path in paths:
                relative,digest=self.save_attachment(path)
                exists=s.scalar(select(ExpenseAttachment.id).where(ExpenseAttachment.expense_id==obj.id,ExpenseAttachment.sha256==digest))
                if not exists:
                    s.add(ExpenseAttachment(expense_id=obj.id,name=path.name,path=relative,sha256=digest,
                        kind=path.suffix[1:].upper()+' de factura'))
            s.add(Event(order_id=obj.order_id,action='Gasto / inversión guardado',notes=f'{obj.id}: {obj.concept} = {obj.amount}'))
            return obj.id

    def backup(self, target):
        target=Path(target).resolve()
        if target.is_relative_to(self.directory):
            raise ValueError('Guarda el respaldo fuera de data para evitar incluir respaldos anteriores.')
        temporary=target.with_suffix('.sqlite.tmp')
        with sqlite3.connect(self.dbpath) as src, sqlite3.connect(temporary) as dest:
            src.backup(dest)
        try:
            with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
                z.write(temporary,'data/financial.sqlite3')
                for folder in (self.attachments,self.pdfs,self.directory/'recibos'):
                    for path in folder.rglob('*'):
                        if path.is_file():
                            z.write(path,'data/'+str(path.relative_to(self.directory)))
            target.chmod(0o600)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def diagnostics(self):
        findings=[]
        with sqlite3.connect(self.dbpath) as db:
            result=db.execute('PRAGMA integrity_check').fetchone()[0]
            findings.append(('OK' if result=='ok' else 'ERROR','Base SQL',result))
            for row in db.execute('PRAGMA foreign_key_check'):
                findings.append(('ERROR','Relación SQL',str(row)))
        orders=self.orders();quotes=self.all(Quote);invoices=self.all(Invoice)
        canceled_ids={o['id'] for o in orders if o['state'].startswith('D.')}
        findings.append(('RESUMEN','Cotizaciones generadas',str(len(quotes))))
        findings.append(('RESUMEN','Cotizaciones canceladas',str(sum(q['order_id'] in canceled_ids for q in quotes))))
        findings.append(('RESUMEN','Órdenes de compra registradas',str(sum(o['requires_po'] or bool(o['document_code']) for o in orders))))
        for o in orders:
            current=[i for i in invoices if i['order_id']==o['id'] and i['active'] and i['kind']=='I']
            evidence=[a for a in self.all(Attachment) if a['order_id']==o['id'] and a['kind'] in EVIDENCE_KINDS.values()]
            for a in evidence:
                missing=not current if a['kind']==EVIDENCE_KINDS[STATES[4]] else not any(p['active'] and p['order_id']==o['id'] and p['complement_id'] and self.get(Invoice,p['complement_id'])['active'] for p in self.all(Payment))
                if missing:findings.append(('REVISAR',o['code'],a['kind']+': etapa confirmada con evidencia administrativa. Adjunta y concilia el XML; no se extrajeron impuestos del PDF/ZIP.'))
            if o['requires_po'] or o['document_code']:
                if not current:
                    findings.append(('REVISAR',o['code'],'Orden de compra sin CFDI/XML de factura vinculado. Importa y vincula su XML.'))
                if o['requires_po'] and not o['document_code'] and o['state'].startswith(('2.','3.','4.','5.','6.')):
                    findings.append(('REVISAR',o['code'],'Estado avanzado sin código de orden de compra.'))
            for field in ('delivery_date','due_date'):
                try:day(o[field],True)
                except ValueError:findings.append(('ERROR',o['code'],f'Fecha inválida en {field}; edita Seguimiento.'))
            if o['received']>o['total']:
                findings.append(('REVISAR',o['code'],'Cobros mayores que el total actual; revisa pagos, exclusiones y notas de crédito.'))
            if o['total']<0:findings.append(('ERROR',o['code'],'Importe negativo.'))
        for q in quotes:
            canceled=q['order_id'] in canceled_ids
            findings.append(('CANCELADA' if canceled else 'COTIZACIÓN',q['folio'],
                'Cancelada; historial conservado.' if canceled else ('Vigente en la operación.' if q['accepted'] else 'Revisión / alternativa conservada.')))
            if abs(q['total']-(q['subtotal']+q['vat']-q['withheld_isr']-q['withheld_vat']))>Decimal('.01'):
                findings.append(('ERROR',q['folio'],'Total de cotización inconsistente con sus impuestos.'))
            try:
                if day(q['valid_until'])<day(q['date']):raise ValueError('La vigencia precede a la fecha de generación.')
            except ValueError as exc:findings.append(('ERROR',q['folio'],str(exc)))
        for product in self.all(Product):
            try:normalize_sat_fields(product)
            except ValueError as exc:findings.append(('REVISAR',f'Producto {product["sku"]}',str(exc)+' Edita Productos; no se cambia el catálogo histórico automáticamente.'))
        for e in self.all(Expense):
            if not e['active']:continue
            docs=[a for a in self.all(ExpenseAttachment) if a['expense_id']==e['id']]
            if not e['invoice_id'] and docs:
                findings.append(('REVISAR',f'Gasto {e["id"]}','Factura PDF adjunta sin XML fiscal; los impuestos no se extraen del PDF.'))
            if e['invoice_id']:
                inv=next((i for i in invoices if i['id']==e['invoice_id']),None)
                if not inv or not inv['active'] or inv['direction']!='Recibida':
                    findings.append(('ERROR',f'Gasto {e["id"]}','CFDI asociado inexistente, excluido o de origen incorrecto.'))
            if not e['supplier_id']:
                findings.append(('REVISAR',f'Gasto {e["id"]}','Sin proveedor registrado.'))
        for supplier in self.all(Supplier):
            if supplier['active'] and not supplier['phone'] and not supplier['email']:
                findings.append(('REVISAR',f'Proveedor {supplier["id"]}','Sin teléfono ni correo.'))
        for c in self.all(Client):
            for field,validate in [('rfc',rfc),('postal_code',postal)]:
                try:validate(c[field])
                except ValueError as exc:findings.append(('ERROR',f'Cliente {c["id"]}',str(exc)))
            if not c['rfc'] or not c['postal_code']:
                findings.append(('REVISAR',f'Cliente {c["id"]}: {c["name"]}','Completa RFC y código postal en Clientes.'))
            if not c['phone'] and not c['email']:
                findings.append(('REVISAR',f'Cliente {c["id"]}','Sin teléfono ni correo.'))
        for i in self.all(Invoice):
            path=self.attachments/i['attachment']
            if not path.exists():
                findings.append(('ERROR',i['uuid'],'XML archivado faltante. Recupera desde respaldo.'))
            elif hashlib.sha256(path.read_bytes()).hexdigest()!=Path(i['attachment']).stem:
                findings.append(('ERROR',i['uuid'],'XML archivado alterado: hash distinto.'))
            else:
                try:
                    parsed=parse_cfdi(path)
                    if parsed['uuid']!=i['uuid'] or money(parsed['total'])!=i['total']:
                        findings.append(('ERROR',i['uuid'],'XML y registro no coinciden.'))
                except Exception as exc:
                    findings.append(('ERROR',i['uuid'],str(exc)))
            for warning in i['data'].get('warnings',[]):
                findings.append(('REVISAR',i['uuid'],warning))
            if i['currency'] not in ('MXN','XXX'):
                findings.append(('REVISAR',i['uuid'],'Moneda extranjera excluida de estimación fiscal.'))
            if i['kind']=='E' and i['active']:
                findings.append(('REVISAR',i['uuid'],'Nota de crédito requiere revisión fiscal; no resta automáticamente ingresos cobrados.'))
            if i['kind']=='P' and i['active']:
                keys={p['rep_key'] for p in self.all(Payment) if p['active']}
                for d in i['data']['payments']:
                    if i['uuid']+':'+d['index'] not in keys:
                        findings.append(('REVISAR',i['uuid'],'Complemento pendiente de aplicar / conciliar.'))
                        related=next((v for v in invoices if v['uuid']==d['invoice_uuid']),None)
                        if related:
                            for p in self.all(Payment):
                                if p['active'] and not p['rep_key'] and p['amount']==money(d['amount']) and (p['invoice_id']==related['id'] or p['invoice_id'] is None and related['order_id'] and p['order_id']==related['order_id']):
                                    findings.append(('REVISAR',f'Pago {p["id"]}',f'Posible cobro del complemento {i["uuid"]}: fecha manual {p["date"]}, FechaPago XML {d["date"]}. Reutiliza el abono en Seguimiento → Documentos y conciliación.'))
        for p in self.all(Payment):
            if not p['active']:
                continue
            if not p['date']:
                findings.append(('REVISAR',f'Pago {p["id"]}','Cobro histórico sin fecha efectiva; anular y recapturar con fecha confirmada.'))
            if not p['invoice_id']:
                findings.append(('REVISAR',f'Pago {p["id"]}','Abono sin CFDI: cuenta en seguimiento, se excluye del cálculo fiscal.'))
            if p['complement_id'] and not self.get(Invoice,p['complement_id'])['active']:
                findings.append(('REVISAR',f'Pago {p["id"]}','Complemento excluido administrativamente; revisar y sustituir.'))
        for a in self.all(Attachment) + self.all(ExpenseAttachment) + self.all(InvoiceDocument):
            path=self.attachments/a['path']
            if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=a['sha256']:
                findings.append(('ERROR',a['name'],'Adjunto faltante o alterado.'))
        corrections=self.corrections()
        for correction in corrections:
            if correction['status']=='Registrada':
                findings.append(('REVISAR',f'Corrección {correction["id"]}','Documento corregido registrado; sustitución local pendiente de aplicar.'))
        for inv in invoices:
            if any(r['type']=='04' for r in inv['data'].get('relations',[])) and not any(c['replacement_id']==inv['id'] for c in corrections):
                findings.append(('REVISAR',inv['uuid'],'El XML declara sustitución 04 sin una corrección local vinculada. Importa el original o concilia la relación antes de contar ambas versiones.'))
            if not inv['active'] or inv['kind']!='P':continue
            for doc in inv['data'].get('payments',[]):
                related=next((i for i in invoices if i['uuid']==doc['invoice_uuid']),None)
                if related and not related['active']:
                    findings.append(('REVISAR',inv['uuid'],'Complemento activo refiere a factura excluida/sustituida; revisar su corrección.'))
        with self.sessions() as session:
            setting=session.get(Setting,'document_library')
            if setting and setting.value.get('folder') and not Path(setting.value['folder']).is_dir():
                findings.append(('REVISAR','Biblioteca de folios','La carpeta configurada ya no está disponible; selecciona su nueva ubicación.'))
        findings.append(('PENDIENTE','Acceso remoto','API autenticada, PostgreSQL, roles, TLS y migraciones versionadas: ver docs/ARQUITECTURA.md.'))
        findings.extend(self.tax_diagnostics())
        findings.extend(self.receipt_diagnostics())
        findings.extend(self.payment_plan_diagnostics())
        findings.extend(self.fulfillment_diagnostics())
        return findings

    def normalize_clients(self):
        changes=0
        with self.transaction() as s:
            for c in s.scalars(select(Client)):
                clean=c.rfc.strip().upper()
                if clean!=c.rfc:
                    # Solo normalización validada; no se inventan RFC, CP ni datos fiscales.
                    rfc(clean)
                    c.rfc=clean;changes+=1
            s.add(Event(action='Normalización de clientes',notes=f'{changes} RFC normalizados'))
        return changes

    def _quote_lines_by_identity(self, items, invoice=False):
        totals={}
        for item in items:
            sku=str(item.get('NoIdentificacion' if invoice else 'sku','') or '').strip().casefold()
            code=str(item.get('ClaveProdServ' if invoice else 'sat_code','') or '').strip()
            unit=str(item.get('ClaveUnidad' if invoice else 'sat_unit','') or '').strip().casefold()
            name=normalize(item.get('Descripcion' if invoice else 'name',''))
            key=('sku',sku,code,unit) if sku else ('sat',code,unit,name)
            quantity=number(item.get('Cantidad' if invoice else 'quantity','0'),'Cantidad facturada' if invoice else 'Cantidad cotizada')
            totals[key]=totals.get(key,Decimal(0))+quantity
        return totals

    def accept_quote(self, quote_id):
        with self.transaction() as s:
            selected=s.get(Quote,quote_id)
            if not selected:raise ValueError('Cotización inexistente.')
            from .models import QuoteFlow
            if s.get(QuoteFlow,selected.id):
                self._adopt_linear_quote(s,selected);return
            order=s.get(Order,selected.order_id)
            active_invoices=list(s.scalars(select(Invoice).where(Invoice.order_id==order.id,Invoice.direction=='Emitida',Invoice.active==True,Invoice.kind.in_(['I','E']))))
            def root_id(q):
                while q.parent_id:q=s.get(Quote,q.parent_id)
                return q.id
            root=root_id(selected)
            quotes=list(s.scalars(select(Quote).where(Quote.order_id==order.id)))
            delivered_quotes=set(s.scalars(select(DeliveryLine.quote_id).join(Delivery,Delivery.id==DeliveryLine.delivery_id).where(Delivery.order_id==order.id,Delivery.active==True)))
            if any(q.id in delivered_quotes and root_id(q)==root and q.id!=quote_id for q in quotes):
                raise ValueError('La revisión original tiene entregas activas. Conserve sus partidas; anule primero las capturas incorrectas antes de sustituir la revisión.')
            active_income=[i for i in active_invoices if i.kind=='I']
            if active_income and not selected.accepted:
                selected_roots={root_id(q) for q in quotes if q.accepted and root_id(q)!=root}
                active_after=[q for q in quotes if root_id(q) in selected_roots]
                active_after.append(selected)
                quote_lines={}
                for q in active_after:
                    for key,quantity in self._quote_lines_by_identity(q.items).items():quote_lines[key]=quote_lines.get(key,Decimal(0))+quantity
                invoice_lines={}
                for inv in active_income:
                    for key,quantity in self._quote_lines_by_identity(inv.data.get('items',[]),invoice=True).items():invoice_lines[key]=invoice_lines.get(key,Decimal(0))+quantity
                invoice_total=max(Decimal(0),sum((i.total if i.kind=='I' else -i.total for i in active_invoices),Decimal(0)))
                quote_total=sum((q.total for q in active_after),Decimal(0))
                exceeds_quote=any(quantity>quote_lines.get(key,Decimal(0)) for key,quantity in invoice_lines.items())
                if exceeds_quote or money(quote_total)<money(invoice_total):
                    raise ValueError('Esta cotización no cubre las cantidades o el importe neto de los CFDI activos. Ajusta una revisión para que respalde los XML antes de usarla; así la entrega y facturación conservarán la misma base.')
            for q in quotes:
                if root_id(q)==root:q.accepted=q.id==quote_id
            order.budget_total=sum((q.total for q in quotes if q.accepted),Decimal(0))
            if active_income:self._sync_total(s,order.id)
            else:order.total=order.budget_total
            s.add(Event(order_id=order.id,action='Cotización vigente seleccionada',notes=selected.folio))

    def link_payment(self,payment_id,invoice_id,session=None):
        with self.transaction_or_existing(session) as s:
            p=s.get(Payment,payment_id);i=s.get(Invoice,invoice_id)
            if not p or not p.active or p.invoice_id or p.rep_key:
                raise ValueError('Selecciona un abono activo sin factura.')
            if not i or not i.active or i.kind!='I' or i.direction!='Emitida' or i.currency!='MXN':
                raise ValueError('Selecciona un CFDI de ingreso emitido activo en MXN.')
            if not p.date:raise ValueError('El cobro histórico no tiene fecha. Anúlalo y vuelve a capturarlo con fecha efectiva.')
            if p.order_id and p.order_id!=i.order_id:
                raise ValueError('El abono y la factura deben pertenecer a la misma operación.')
            received=s.scalar(select(func.coalesce(func.sum(Payment.amount),0)).where(Payment.invoice_id==i.id,Payment.active==True))
            if received+p.amount>i.total:raise ValueError('El abono excede el saldo del CFDI.')
            p.invoice_id=i.id;p.order_id=i.order_id
            s.add(Event(order_id=p.order_id,action='Abono vinculado a CFDI',notes=f'Pago {p.id}: {i.uuid}'))

    @contextmanager
    def transaction_or_existing(self,session=None):
        if session is not None:yield session
        else:
            with self.transaction() as current:yield current

    def _migrate_suppliers(self):
        with self.transaction() as s:
            for e in s.scalars(select(Expense).where(Expense.supplier_id==None)):
                if not e.supplier.strip():continue
                supplier=s.scalar(select(Supplier).where(Supplier.name==e.supplier.strip()))
                if not supplier:
                    supplier=Supplier(name=e.supplier.strip());s.add(supplier);s.flush()
                e.supplier_id=supplier.id

    def save_supplier(self,data,ident=None):
        data=dict(data);data['name']=required(data['name'],'Nombre de proveedor');data['rfc']=rfc(data.get('rfc',''))
        with self.transaction() as s:
            if data['rfc'] and s.scalar(select(Supplier.id).where(Supplier.rfc==data['rfc'],Supplier.id!=(ident or 0))):
                raise ValueError('Este RFC ya pertenece a un proveedor registrado.')
            obj=s.get(Supplier,ident) if ident else Supplier()
            if obj is None:raise ValueError('Proveedor inexistente.')
            for k,v in data.items():setattr(obj,k,v)
            s.add(obj);s.flush();s.add(Event(action='Proveedor guardado',notes=f'{obj.id}: {obj.name}'))
            return obj.id

    def account_statement(self,month):
        month=period(month);invoices={i['id']:i for i in self.all(Invoice)}
        orders={o['id']:o for o in self.orders()};expenses=[e for e in self.all(Expense) if e['active']]
        rows=[]
        def invoice_concept(i):
            names=[x.get('Descripcion','') for x in i['data'].get('items',[])]
            return '; '.join(x for x in names if x) or ('Factura '+i['uuid'])
        for p in self.all(Payment):
            if not p['active'] or not p['date'].startswith(month):continue
            i=invoices.get(p['invoice_id'])
            if i and (not i['active'] or i['kind']!='I' or i['currency']!='MXN'):continue
            if i and i['direction']=='Recibida':
                # El movimiento administrativo es la salida ya registrada. No repetir el pago del XML.
                if any(e['invoice_id']==i['id'] for e in expenses):continue
                rows.append(dict(date=p['date'],kind='Egreso',concept=invoice_concept(i),
                    value=-p['amount'],reference=i['uuid'],source='Pago de CFDI recibido'))
            else:
                o=orders.get(p['order_id']);concept=o['concept'] if o else (invoice_concept(i) if i else p['notes'] or 'Abono sin CFDI')
                if o and o['currency']!='MXN':continue
                rows.append(dict(date=p['date'],kind='Ingreso',concept=concept,value=p['amount'],
                    reference=i['uuid'] if i else (o['code'] if o else str(p['id'])),source=p['source']))
        for e in expenses:
            if e['date'].startswith(month):
                rows.append(dict(date=e['date'],kind='Egreso',concept=e['concept'],value=-e['amount'],
                    reference=e['supplier'] or str(e['id']),source=e['kind']+' / '+e['category']))
        tax_periods={p['id']:p for p in self.all(TaxPeriod)}
        for pay in self.all(TaxPayment):
            if pay['active'] and pay['date'].startswith(month):
                p=tax_periods[pay['period_id']]
                rows.append(dict(date=pay['date'],kind='Egreso',concept='Pago de impuestos '+p['frequency'].lower()+' '+period_label(p),
                    value=-pay['amount'],reference=pay['movement'] or str(pay['id']),source='Declaraciones / pago bancario'))
        rows.sort(key=lambda r:(r['date'],r['kind'],r['reference']))
        income=sum((r['value'] for r in rows if r['kind']=='Ingreso'),Decimal(0))
        outflow=-sum((r['value'] for r in rows if r['kind']=='Egreso'),Decimal(0))
        return dict(rows=rows,income=income,outflow=outflow,balance=income-outflow)

    def order_graph(self,order_id):
        order=self.get(Order,order_id);quotes=sorted([q for q in self.all(Quote) if q['order_id']==order_id],key=lambda q:q['id'])
        events=self.history(order_id)
        return dict(order=order,quotes=quotes,events=events,corrections=self.corrections_for_order(order_id),fulfillment=self.order_fulfillment(order_id))

    def library_settings(self):
        with self.sessions() as s:
            value=s.get(Setting,'document_library')
            if value:return dict(value.value)
        default=Path.home()/'Descargas'/'facturas-demo'
        return dict(folder=str(default if default.is_dir() else Path.home()/'Descargas'),recursive=True)

    def set_library_settings(self,folder,recursive=True):
        path=Path(folder).expanduser().resolve()
        if not path.is_dir():raise ValueError('La carpeta de documentos no existe.')
        with self.transaction() as s:
            obj=s.get(Setting,'document_library') or Setting(key='document_library')
            obj.value=dict(folder=str(path),recursive=bool(recursive));s.add(obj)

    def _migrate_invoice_documents(self):
        with self.transaction() as s:
            for inv in s.scalars(select(Invoice)):
                if s.scalar(select(InvoiceDocument.id).where(InvoiceDocument.invoice_id==inv.id,InvoiceDocument.kind=='XML')):continue
                path=self.attachments/inv.attachment
                digest=Path(inv.attachment).stem
                if len(digest)!=64:
                    digest=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ''
                s.add(InvoiceDocument(invoice_id=inv.id,name=inv.uuid+'.xml',kind='XML',path=inv.attachment,
                    sha256=digest,origin='XML previamente importado'))

    def _archive_invoice_file(self,s,invoice_id,path,kind=None,name=None,origin=None):
        path=Path(path);relative,digest=self.save_attachment(path);kind=kind or path.suffix[1:].upper()
        existing=s.scalar(select(InvoiceDocument).where(InvoiceDocument.invoice_id==invoice_id,InvoiceDocument.sha256==digest,InvoiceDocument.kind==kind))
        if existing:
            if origin:
                existing.origin=origin
                if name:existing.name=name
            return existing.id,False
        doc=InvoiceDocument(invoice_id=invoice_id,kind=kind,name=name or path.name,path=relative,sha256=digest,origin=origin or str(path))
        s.add(doc);s.flush();return doc.id,True

    def _invoice_orders(self,s,inv):
        result={inv.order_id} if inv.order_id else set()
        if inv.kind=='P':
            for doc in inv.data.get('payments',[]):
                linked=s.scalar(select(Invoice).where(Invoice.uuid==doc['invoice_uuid']))
                if linked and linked.kind!='P':result.update(self._invoice_orders(s,linked))
        result.update(e.order_id for e in s.scalars(select(Expense).where(Expense.invoice_id==inv.id)) if e.order_id)
        return result

    def _import_materialized(self,s,bundle,files,order_id=None):
        xml=next((x for x in files if x['source']['kind']=='XML'),None)
        if not xml:
            known=s.scalar(select(Invoice).where(Invoice.uuid==bundle.get('uuid'))) if bundle.get('uuid') else None
            if known:
                if order_id and known.kind in ('I','E'):
                    order=s.get(Order,order_id)
                    if not order or known.direction!='Emitida' or s.get(Client,order.client_id).rfc!=known.receiver_rfc or order.currency!=known.currency:
                        raise ValueError('La operación no coincide con el CFDI ya registrado.')
                    if known.order_id and known.order_id!=order_id:raise ValueError('El CFDI ya pertenece a otra operación.')
                    self._guard_fiscal_link(s, order_id)
                    known.order_id=order_id;self._sync_total(s,order_id)
                count=0
                for item in files:
                    source=item['source']
                    _,added=self._archive_invoice_file(s,known.id,item['path'],kind=source['kind'],name=source['name'],origin=source['path']);count+=added
                if count:
                    for ident in self._invoice_orders(s,known) or {None}:s.add(Event(order_id=ident,action='Archivos relacionados a folio registrado',notes=known.uuid))
                return dict(invoice_id=known.id,files_added=count,new=False)
            if not order_id:raise ValueError('Este folio solo contiene evidencia PDF/ZIP. Adjunta a una operación o incorpora su XML fiscal.')
            if not s.get(Order,order_id):raise ValueError('Operación inexistente.')
            count=0
            for item in files:
                relative,digest=self.save_attachment(item['path'])
                if not s.scalar(select(Attachment.id).where(Attachment.order_id==order_id,Attachment.sha256==digest)):
                    s.add(Attachment(order_id=order_id,name=item['source']['name'],kind='Folio '+bundle['folio']+' / '+item['source']['kind'],path=relative,sha256=digest));count+=1
            if count:s.add(Event(order_id=order_id,action='Folio adjunto sin XML fiscal',notes=bundle['folio']))
            return dict(invoice_id=None,files_added=count,new=False)
        invoice_id,new=self.import_xml(xml['path'],session=s);inv=s.get(Invoice,invoice_id)
        if order_id and inv.kind in ('I','E'):
            order=s.get(Order,order_id)
            if not order or inv.direction!='Emitida' or s.get(Client,order.client_id).rfc!=inv.receiver_rfc or order.currency!=inv.currency:
                raise ValueError('El CFDI no coincide con el RFC y moneda de la operación seleccionada.')
            if inv.order_id and inv.order_id!=order_id:raise ValueError('Este CFDI ya pertenece a otra operación.')
            self._guard_fiscal_link(s, order_id)
            if not inv.order_id:
                inv.order_id=order_id
                for payment in s.scalars(select(Payment).where(Payment.invoice_id==inv.id)):payment.order_id=order_id
                self._sync_total(s,order_id)
        count=1 if new else 0
        for item in files:
            source=item['source'];origin=source['path']+(' :: '+source['member'] if source.get('member') else '')
            _,added=self._archive_invoice_file(s,inv.id,item['path'],kind=source['kind'],name=source['name'],origin=origin);count+=added
        if count or new:
            related=self._invoice_orders(s,inv) or ({order_id} if order_id else {None})
            for ident in related:
                s.add(Event(order_id=ident,action='Documentos relacionados por folio',notes=f'{inv.uuid}: {bundle["formats"]}'))
        return dict(invoice_id=invoice_id,files_added=count,new=new)

    def import_bundle(self,bundle,order_id=None,apply_payment=False):
        with materialize_bundle(bundle) as files,self.transaction() as s:
            result=self._import_materialized(s,bundle,files,order_id)
            if apply_payment:
                inv=s.get(Invoice,result['invoice_id']) if result['invoice_id'] else None
                if not inv or inv.kind!='P':raise ValueError('Solo se concilian pagos de comprobantes P.')
                result['payments_applied']=self.apply_rep(inv.id,session=s)
            return result

    def save_expense_bundle(self,data,ident,bundle,documents=None):
        with materialize_bundle(bundle) as files,self.transaction() as s:
            xml=next((x for x in files if x['source']['kind']=='XML'),None)
            if xml:
                parsed=bundle['parsed']
                if parsed['receiver_rfc']!=s.get(Setting,'issuer').value['rfc'] or parsed['kind']!='I':
                    raise ValueError('Selecciona un folio de factura recibida de ingreso para este gasto.')
                result=self._import_materialized(s,bundle,files)
                if data.get('invoice_id') and data['invoice_id']!=result['invoice_id']:raise ValueError('Los dos XML seleccionados no coinciden.')
                data=dict(data,invoice_id=result['invoice_id'])
            if not xml and data.get('invoice_id'):
                for item in files:self._archive_invoice_file(s,data['invoice_id'],item['path'],kind=item['source']['kind'],name=item['source']['name'],origin=item['source']['path'])
            eid=self.save_expense(data,ident,documents=list(documents or [])+[x['path'] for x in files],session=s)
            for item in files:
                doc=s.scalar(select(ExpenseAttachment).where(ExpenseAttachment.expense_id==eid,ExpenseAttachment.sha256==item['sha256']))
                if doc:doc.name=item['source']['name']
            return eid

    def invoice_documents(self,invoice_id):
        return [row for row in self.all(InvoiceDocument) if row['invoice_id']==invoice_id]

    def order_documents(self,order_id):
        with self.sessions() as s:
            ids={i.id for i in s.scalars(select(Invoice)) if order_id in self._invoice_orders(s,i)}
        rows=[dict(x,invoice_id=None) for x in self.all(Attachment) if x['order_id']==order_id]
        rows.extend(dict(x,kind='CFDI / '+x['kind']) for x in self.all(InvoiceDocument) if x['invoice_id'] in ids)
        return rows

    def _register_correction(self,s,original_id,replacement_id,reason,auto=False,allow_existing_payments=False):
        reason=required(reason,'Motivo de corrección')
        original=s.get(Invoice,original_id);replacement=s.get(Invoice,replacement_id)
        if not original or not replacement or original.id==replacement.id:
            raise ValueError('Selecciona dos comprobantes distintos: original y corregido.')
        for key in ('kind','direction','issuer_rfc','receiver_rfc','currency'):
            if getattr(original,key)!=getattr(replacement,key):
                raise ValueError('La corrección debe conservar tipo, RFC de emisor/receptor y moneda. Revisa la operación si cambia el cliente o proveedor.')
        existing=s.scalar(select(Correction).where(Correction.replacement_id==replacement_id))
        if existing:
            if existing.original_id!=original_id:raise ValueError('Este documento corregido ya sustituye a otro comprobante.')
            if existing.status=='Registrada' and existing.data.get('auto_detected') and not auto:
                existing.reason=reason;existing.data=dict(existing.data,auto_detected=False)
                for ident in existing.data.get('order_ids',[]) or [None]:s.add(Event(order_id=ident,action='Motivo de corrección confirmado',notes=reason))
            return existing.id
        cursor=original.id
        while True:
            previous=s.scalar(select(Correction).where(Correction.replacement_id==cursor))
            if not previous:break
            cursor=previous.original_id
            if cursor==replacement_id:raise ValueError('La relación produciría un ciclo entre correcciones.')
        related={uid for relation in replacement.data.get('relations',[]) if relation['type']=='04' for uid in relation['uuids']}
        if related and related!={original.uuid}:
            raise ValueError('La relación 04 del XML no corresponde únicamente al original seleccionado. La sustitución de varios CFDI requiere conciliación específica.')
        if not allow_existing_payments and (s.scalar(select(Payment.id).where(Payment.invoice_id==replacement_id,Payment.active==True)) or s.scalar(select(Payment.id).where(Payment.complement_id==replacement_id,Payment.active==True))):
            raise ValueError('El corregido ya tiene pagos aplicados. Usa Aplicar sustitución ahora para conservarlos en una operación atómica, o concilia esos movimientos antes de registrarlo pendiente.')
        if replacement.order_id and replacement.order_id!=original.order_id:
            raise ValueError('El corregido está vinculado a otra operación.')
        orders=self._invoice_orders(s,original)|self._invoice_orders(s,replacement)
        replacement.order_id=original.order_id;replacement.active=False
        correction=Correction(original_id=original_id,replacement_id=replacement_id,reason=reason,
            data=dict(order_ids=sorted(orders),relation='XML 04' if related else 'Administrativa',previous_original_active=original.active,auto_detected=auto))
        s.add(correction);s.flush()
        title='Complemento corregido registrado' if original.kind=='P' else 'Factura corregida registrada'
        for ident in orders or {None}:
            s.add(Event(order_id=ident,action=title,notes=f'{original.uuid} → {replacement.uuid}. Motivo: {reason}. Pendiente de aplicar sustitución local.'))
            if ident:
                order=s.get(Order,ident);order.state='B. Refacturación';order.state_date=stamp()
        return correction.id

    def register_correction(self,original_id,replacement_id,reason):
        with self.transaction() as s:return self._register_correction(s,original_id,replacement_id,reason)

    def register_correction_bundle(self,original_id,bundle,reason,apply=False,transfer_payments=False):
        with materialize_bundle(bundle) as files,self.transaction() as s:
            original=s.get(Invoice,original_id)
            if not original:raise ValueError('Comprobante original inexistente.')
            if not bundle.get('parsed'):raise ValueError('Una corrección timbrada necesita su XML; el PDF o ZIP sin XML no basta.')
            result=self._import_materialized(s,bundle,files)
            cid=self._register_correction(s,original_id,result['invoice_id'],reason,allow_existing_payments=apply)
            if apply:self.apply_correction(cid,transfer_payments,session=s)
            return cid

    def apply_correction(self,correction_id,transfer_payments=False,session=None):
        import json
        with self.transaction_or_existing(session) as s:
            correction=s.get(Correction,correction_id)
            if not correction:raise ValueError('Corrección inexistente.')
            if correction.status=='Aplicada':return 0
            original=s.get(Invoice,correction.original_id);replacement=s.get(Invoice,correction.replacement_id)
            sibling=s.scalar(select(Correction.id).where(Correction.original_id==original.id,Correction.status=='Aplicada',Correction.id!=correction.id))
            if sibling:raise ValueError('El original ya fue sustituido. Registra la siguiente corrección sobre el último comprobante vigente.')
            affected=self._invoice_orders(s,original)|self._invoice_orders(s,replacement)|set(correction.data.get('order_ids',[]))
            data=dict(correction.data);changed=0
            if original.kind=='P':
                old_payments=list(s.scalars(select(Payment).where(Payment.complement_id==original.id,Payment.active==True)))
                data['previous_payments']=json.loads(json.dumps([record(p) for p in old_payments],default=str))
                for payment in old_payments:
                    payment.active=False
                    payment.notes+=' Sustituido administrativamente por complemento '+replacement.uuid+'.'
                original.active=False;replacement.active=True;s.flush()
                changed=self.apply_rep(replacement.id,session=s)
            else:
                old_payments=list(s.scalars(select(Payment).where(Payment.invoice_id==original.id,Payment.active==True)))
                if old_payments and not transfer_payments:
                    raise ValueError('La factura original tiene cobros/pagos confirmados. Activa Conservar cobros o concilia/anula los movimientos incorrectos antes de aplicar.')
                total=sum((p.amount for p in old_payments),Decimal(0))
                current=s.scalar(select(func.coalesce(func.sum(Payment.amount),0)).where(Payment.invoice_id==replacement.id,Payment.active==True))
                if total+current>replacement.total:
                    raise ValueError('Los pagos confirmados exceden el total corregido; revisa reembolsos o movimientos antes de aplicar la sustitución.')
                data['previous_payments']=json.loads(json.dumps([record(p) for p in old_payments],default=str))
                for payment in old_payments:
                    payment.invoice_id=replacement.id;payment.order_id=replacement.order_id
                    if payment.complement_id:
                        previous_rep=s.get(Invoice,payment.complement_id)
                        payment.notes+=' Complemento anterior '+previous_rep.uuid+' pendiente de corregir.'
                        payment.complement_id=None;payment.rep_key=None;payment.source='Conciliación'
                    payment.notes+=' Factura sustituida '+original.uuid+' → '+replacement.uuid+'.'
                    changed+=1
                for expense in s.scalars(select(Expense).where(Expense.invoice_id==original.id)):expense.invoice_id=replacement.id
                # Una factura corregida conserva la relación comercial de la
                # factura anterior: entrega y OC del cliente. Los vínculos
                # históricos originales se desactivan, no se borran.
                old_po=s.get(InvoicePurchaseOrder,original.id)
                new_po=s.get(InvoicePurchaseOrder,replacement.id)
                if old_po:
                    if new_po and new_po.purchase_order_id!=old_po.purchase_order_id:
                        raise ValueError('La factura corregida está vinculada a otra OC del cliente; corrige ese vínculo antes de aplicar la sustitución.')
                    if not new_po:
                        s.add(InvoicePurchaseOrder(invoice_id=replacement.id,purchase_order_id=old_po.purchase_order_id))
                for old_link in s.scalars(select(DeliveryInvoice).where(
                    DeliveryInvoice.invoice_id==original.id,DeliveryInvoice.active==True)):
                    new_link=s.scalar(select(DeliveryInvoice).where(
                        DeliveryInvoice.delivery_id==old_link.delivery_id,
                        DeliveryInvoice.invoice_id==replacement.id))
                    if not new_link:
                        new_link=DeliveryInvoice(delivery_id=old_link.delivery_id,invoice_id=replacement.id)
                        s.add(new_link)
                    new_link.active=True
                    new_link.notes='Vínculo transferido de factura sustituida '+original.uuid+'.'
                    old_link.active=False
                    old_link.notes+='\nVínculo transferido a factura corregida '+replacement.uuid+'.'
                    self._match_delivery_invoice_lines(s,old_link.delivery_id,replacement)
                for due in s.scalars(select(InvoiceDue).where(
                    InvoiceDue.invoice_id==original.id,InvoiceDue.active==True)):
                    due.active=False
                    due.cancellation='Factura sustituida por '+replacement.uuid
                original.active=False;replacement.active=True
                replacement.creditable=False if replacement.direction=='Recibida' else replacement.creditable
            affected|=self._invoice_orders(s,replacement)
            for ident in affected:
                self._sync_total(s,ident)
                s.add(Event(order_id=ident,action='Complemento corregido aplicado' if original.kind=='P' else 'Factura corregida aplicada',
                    notes=f'{original.uuid} → {replacement.uuid}. Motivo: {correction.reason}. Sustitución administrativa; confirmar carga en portal/SAT por separado.'))
            if not affected:s.add(Event(action='Corrección aplicada',notes=f'{original.uuid} → {replacement.uuid}. {correction.reason}'))
            data['order_ids']=sorted(affected);correction.data=data;correction.status='Aplicada';correction.applied=stamp()
            return changed

    def corrections(self):
        with self.sessions() as s:
            result=[]
            for correction in s.scalars(select(Correction).order_by(Correction.id.desc())):
                original=s.get(Invoice,correction.original_id);new=s.get(Invoice,correction.replacement_id)
                result.append(dict(record(correction),kind=original.kind,original_uuid=original.uuid,replacement_uuid=new.uuid,
                    original_total=original.total,replacement_total=new.total,relation=correction.data.get('relation','Administrativa')))
            return result

    def corrections_for_order(self,order_id):
        rows=self.corrections();result=[]
        with self.sessions() as s:
            for row in rows:
                ids=set(row['data'].get('order_ids',[]))
                for ident in (row['original_id'],row['replacement_id']):ids|=self._invoice_orders(s,s.get(Invoice,ident))
                if order_id in ids:result.append(row)
        return result
