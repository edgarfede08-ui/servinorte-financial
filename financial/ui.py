from pathlib import Path
from decimal import Decimal
from datetime import date, timedelta
import csv
import json
import logging
from functools import wraps
from PySide6.QtCore import Qt, QUrl, QThread, Signal, QTimer
from PySide6.QtGui import QIcon, QPixmap, QDesktopServices, QColor
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QFormLayout, QLabel, QPushButton, QLineEdit, QComboBox, QCheckBox, QTextEdit, QDialog,
    QDialogButtonBox, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QFileDialog,
    QMessageBox, QListWidget, QStackedWidget, QScrollArea, QSplitter, QGroupBox, QProgressBar, QCompleter, QTabWidget, QFrame)
from .models import Client, Product, Order, Quote, Invoice, Payment, Expense, Attachment, Event, Supplier, ExpenseAttachment, PaymentDocument,QuoteDraft
from .service import normalize
from .validation import today, cash, STATES, quote_totals, number, day, display_date, display_dates_text, period, receivable_order,PARTIAL_DELIVERY,required
from .fiscal import monthly
from .pdf import quote_pdf
from .catalogs import REGIMES, USES, EXPENSE_CATEGORIES, options, label, UNITS, EditableOptions, sat_reference, unit_code_for_name
from .timeline import TimelineView
from .tax_ui import TaxUIMixin
from .declarations import RMF_SOURCE
from .status_colors import style_item, LEGEND
from .compact_widgets import Disclosure
from .payment_plans import FISCAL_MODES, WITHOUT_CFDI
from .compact_widgets import EmptyTableHint, AdaptiveDialog
from .workbench import WorkbenchMixin, next_step

STYLE = '''
QMainWindow, QDialog { background: #f1f5f8; }
QWidget { font-family: 'DejaVu Sans'; font-size: 9pt; color: #213c50; }
QLabel#title { font-size: 18pt; font-weight: 700; color: #18364c; }
QLabel#subtitle { color: #617889; padding-bottom: 4px; }
QLabel#brand { color: white; font-size: 16pt; font-weight: bold; padding: 10px; }
QWidget#sidebar { background: #18364c; }
QListWidget { border: none; background: #18364c; color: #d5e6ee; font-size: 9pt; }
QListWidget::item { padding: 5px 8px; border-left: 4px solid transparent; }
QListWidget::item:selected { color: white; background: #24536c; border-left: 4px solid #33c5be; }
QPushButton { background: #ffffff; border: 1px solid #cbd9e3; border-radius: 5px; padding: 5px 9px; }
QPushButton:hover { background: #e7f3f7; }
QPushButton:disabled { color: #95a5af; }
QPushButton#primary { background: #167b8c; color: white; border: none; font-weight: bold; }
QLineEdit, QComboBox, QTextEdit { background: white; border: 1px solid #cbd9e3; border-radius: 4px; padding: 5px; selection-background-color: #167b8c; }
QComboBox QAbstractItemView { background: white; color: #213c50; }
QTableWidget { background: white; alternate-background-color: #f3f7fa; gridline-color: #e1e8ed; border: 1px solid #d9e4eb; }
QTableWidget::item { padding: 3px; }
QTableWidget::item:selected { background: #d2eaf0; color: #18364c; }
QHeaderView::section { background: #e8f0f5; color: #244c63; font-weight: bold; padding: 5px; border: none; border-bottom: 1px solid #cfdee8; }
QGroupBox { background: white; border: 1px solid #dce5ec; border-radius: 6px; margin-top: 12px; padding: 14px; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; }
QScrollArea { border: none; }
QCheckBox { padding: 5px; }
QTabWidget::pane { background:white; border:1px solid #dce5ee; border-radius:7px; }
QTabBar::tab { background:#e8eef5; padding:7px 9px; border:none; margin-right:3px; }
QTabBar::tab:selected { background:white; color:#087f8c; border-bottom:2px solid #14b8a6; font-weight:bold; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus { border:1px solid #139b9b; }
QPushButton#pageHelp { color:#087c88; background:#e4f5f3; border:none; }
QPushButton#sideAction { background:#24485d; border:1px solid #416279; color:white; text-align:left; }
QFrame#guideCard, QFrame#metricCard { background:white; border:1px solid #dce6ed; border-radius:10px; }
QLabel#stepBadge { background:#ddf5f0; color:#067a76; border-radius:14px; font-weight:bold; qproperty-alignment:AlignCenter; }
QListWidget#searchResults { background:white; color:#213c50; border:1px solid #dce6ed; }
QListWidget#searchResults::item { padding:10px; border-bottom:1px solid #edf2f6; }
QListWidget#searchResults::item:selected { background:#dff3f1; color:#164b57; border-left:3px solid #14b8a6; }
QScrollBar:vertical { width:9px; background:#edf2f7; }
QScrollBar::handle:vertical { background:#aebfcd; border-radius:4px; min-height:24px; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0px; }
'''

def guarded(method):
    @wraps(method)
    def wrapper(self,*args,**kwargs):
        try:
            return method(self,*args,**kwargs)
        except Exception as exc:
            logging.exception('Operación: %s',method.__name__)
            QMessageBox.warning(self,'Revisar datos',str(exc))
    return wrapper

def button(text, callback, primary=False):
    b=QPushButton(text)
    if primary:b.setObjectName('primary')
    b.clicked.connect(lambda checked=False:callback())
    return b

def table(headers):
    t=QTableWidget(0,len(headers)); t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True);t.verticalHeader().hide()
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    t.horizontalHeader().setStretchLastSection(True)
    t.verticalHeader().setDefaultSectionSize(28)
    t._empty_hint=EmptyTableHint(t)
    return t

class DataTableItem(QTableWidgetItem):
    def __lt__(self,other):
        left=self.data(Qt.ItemDataRole.UserRole+1);right=other.data(Qt.ItemDataRole.UserRole+1)
        if type(left) is type(right) or isinstance(left,(int,Decimal)) and isinstance(right,(int,Decimal)):
            if left is not None:return left<right
        return self.text()<other.text()

def fill(t, rows, keys, sortable=True):
    item=t.item(t.currentRow(),0) if t.currentRow()>=0 else None
    old=item.data(Qt.ItemDataRole.UserRole) if item else {}
    old_id=old.get('id') if isinstance(old,dict) else None
    updates=t.updatesEnabled();blocked=t.blockSignals(True);t.setUpdatesEnabled(False)
    try:
        t.setSortingEnabled(False);t.setRowCount(len(rows))
        for r,row in enumerate(rows):
            for c,key in enumerate(keys):
                val=row.get(key,'')
                text=('Sí' if val else 'No') if isinstance(val,bool) else (f'{val:,.2f}' if isinstance(val,Decimal) else display_dates_text(val if val is not None else ''))
                if key=='regime':text=label(str(val),REGIMES)
                if key=='use_cfdi':text=label(str(val),USES)
                if key=='sat_code' and val and row.get('sat_description'):text=str(val)+' - '+row['sat_description']
                item=DataTableItem(text)
                item.setData(Qt.ItemDataRole.UserRole+1,val if val is not None else '')
                item.setData(Qt.ItemDataRole.UserRole,row)
                if isinstance(val,Decimal):item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                item.setToolTip(text);style_item(item,key,val,row);t.setItem(r,c,item)
        t.setSortingEnabled(sortable)
        for c in range(len(keys)):
            width=min(300,max(75,t.fontMetrics().horizontalAdvance(t.horizontalHeaderItem(c).text())+22))
            if keys[c] in ('date','created','state_date','delivery_date','due_date','valid_until'):
                width=235 if any(len(str(r.get(keys[c],'')))>10 for r in rows) else 125
            t.setColumnWidth(c,width)
        t.clearSelection();t.setCurrentCell(-1,-1)
        if rows and t.selectionMode()!=QAbstractItemView.SelectionMode.NoSelection:
            if old_id is None:t.selectRow(0)
            else:
                for row in range(t.rowCount()):
                    if t.item(row,0).data(Qt.ItemDataRole.UserRole).get('id')==old_id:t.selectRow(row);break
    finally:
        t.setUpdatesEnabled(updates);t.blockSignals(blocked)
    if not blocked:t.itemSelectionChanged.emit()

def selected(t):
    row=t.currentRow()
    if row<0 or not t.item(row,0):raise ValueError('Selecciona un registro en la tabla.')
    return t.item(row,0).data(Qt.ItemDataRole.UserRole)

class SearchCombo(QComboBox):
    """Busca por texto, conservando la clave; nunca guarda una selección anterior al escribir."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setEditable(True);self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMinimumContentsLength(18);self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    def currentData(self,role=Qt.ItemDataRole.UserRole):
        if self.currentIndex()<0:return None
        if self.currentText()!=self.itemText(self.currentIndex()):
            index=self.findText(self.currentText(),Qt.MatchFlag.MatchExactly)
            if index<0:raise ValueError('Selecciona una opción completa de la lista desplegable.')
            self.setCurrentIndex(index)
        return super().currentData(role)

class EditableHistoryCombo(SearchCombo):
    def currentData(self,role=Qt.ItemDataRole.UserRole):
        if role==Qt.ItemDataRole.UserRole:return self.currentText().strip()
        return super().currentData(role)

# Especificación: (clave, etiqueta, tipo/opciones, valor inicial).
class FormDialog(AdaptiveDialog):
    def __init__(self,parent,title,fields,help_text='',validator=None):
        super().__init__(parent);self.setWindowTitle(title);self.resize(620,650)
        self.widgets={};self.result_data=None;self.validator=validator;self.date_keys=set()
        outer=QVBoxLayout(self)
        if help_text:
            hint=QLabel(help_text);hint.setWordWrap(True);outer.addWidget(hint)
        scroll=QScrollArea();scroll.setWidgetResizable(True);body=QWidget();self.form=QFormLayout(body);self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for key,label,kind,value in fields:
            if kind=='bool':
                w=QCheckBox();w.setChecked(bool(value))
            elif kind=='multiline':
                w=QTextEdit();w.setPlainText(str(value or ''));w.setMaximumHeight(90)
            elif isinstance(kind,list):
                w=EditableHistoryCombo() if isinstance(kind,EditableOptions) else SearchCombo()
                for option in kind:
                    if isinstance(option,tuple):w.addItem(str(option[0]),option[1])
                    else:w.addItem(str(option),option)
                idx=w.findData(value)
                if idx>=0:w.setCurrentIndex(idx)
                elif isinstance(kind,EditableOptions):w.setEditText(str(value or ''))
                elif value not in (None,''):
                    w.addItem(str(value),value);w.setCurrentIndex(w.count()-1)
            else:
                w=QLineEdit(display_date(value) if kind=='date' else str(value if value is not None else ''))
                if kind=='date':
                    self.date_keys.add(key);w.setPlaceholderText('DD-MM-YYYY o DD/MM/YYYY')
                if kind=='number':w.setPlaceholderText('0.00 (punto decimal)')
            self.widgets[key]=w;self.form.addRow(label,w)
        scroll.setWidget(body);outer.addWidget(scroll)
        self.error=QLabel();self.error.setWordWrap(True);self.error.setStyleSheet('color:#b04141');outer.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Guardar');buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Cancelar')
        buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);outer.addWidget(buttons)
        self.bind_unit_choices()
    def bind_unit_choices(self):
        if not all(k in self.widgets for k in ('unit','sat_unit')):return
        unit=self.widgets['unit'];sat=self.widgets['sat_unit']
        if not isinstance(unit,QComboBox) or not isinstance(sat,QComboBox):return
        def unit_chosen(*args):
            code=unit_code_for_name(unit.currentText())
            if code:sat.setEditText(label(code,UNITS))
        def sat_chosen(*args):
            try:code,name=sat_reference(sat.currentText(),unit=True)
            except ValueError:return
            name=dict(UNITS).get(code,name)
            if name:unit.setEditText(name)
        unit.activated.connect(unit_chosen);sat.activated.connect(sat_chosen)
        unit.lineEdit().editingFinished.connect(unit_chosen);sat.lineEdit().editingFinished.connect(sat_chosen)
    def values(self):
        data={}
        for k,w in self.widgets.items():
            if isinstance(w,QCheckBox):data[k]=w.isChecked()
            elif isinstance(w,QTextEdit):data[k]=w.toPlainText().strip()
            elif isinstance(w,QComboBox):data[k]=w.currentData()
            else:
                data[k]=w.text().strip()
                if k in self.date_keys:
                    data[k]=day(data[k],optional=True);w.setText(display_date(data[k]))
        return data
    def save(self):
        try:
            self.result_data=self.values()
            if self.validator:self.validator(self.result_data)
            self.accept()
        except Exception as exc:self.error.setText(str(exc))

def client_fields(data=None):
    d=data or {}
    return [(k,label,kind,d.get(k,default)) for k,label,kind,default in [
        ('name','Nombre / razón social *','text',''),('kind','Tipo',['Física','Moral','Genérica'],'Física'),
        ('rfc','RFC','text',''),('postal_code','Código postal fiscal','text',''),('regime','Régimen fiscal (busca clave o nombre)',options(REGIMES,True),''),
        ('use_cfdi','Uso CFDI (busca clave o nombre)',options(USES),'G03'),('phone','Teléfono(s)','text',''),('email','Correo','text',''),
        ('contact','Contacto / referencias','multiline',''),('address','Dirección','multiline',''),
        ('notes','Notas','multiline',''),('active','Activo','bool',True)]]

def product_fields(data=None,store=None):
    d=data or {}
    fields=[(k,label,kind,d.get(k,default)) for k,label,kind,default in [
        ('sku','Clave / SKU *','text',''),('name','Producto / servicio *','text',''),
        ('description','Descripción','multiline',''),('category','Tipo / ramo','text','Refacciones'),
        ('unit','Unidad (busca por nombre)',EditableOptions([name for _,name in UNITS]),'Pieza'),
        ('sat_code','Clave producto SAT (historial o nueva)',EditableOptions(store.sat_code_options() if store else []),''),
        ('sat_unit','Clave unidad SAT (clave - nombre)',EditableOptions(options(UNITS)),'H87'),
        ('price','Precio antes de IVA','number','0'),('cost','Costo de referencia','number','0'),
        ('vat_rate','Tasa IVA (0.16 = 16%)','number','0.16'),('vat_retention_service','Servicio sujeto a retención de 2/3 del IVA','bool',False),('active','Activo','bool',True)]]
    result=[]
    for key,title,kind,value in fields:
        if key=='sat_code' and value and d.get('sat_description'):
            try:
                code,description=sat_reference(value);value=code+' - '+(description or d['sat_description'])
            except ValueError:pass
        if key=='sat_unit':
            try:
                code,name=sat_reference(value,unit=True);value=label(code,UNITS) if code in dict(UNITS) else value
            except ValueError:pass
        result.append((key,title,kind,value))
    return result

def supplier_fields(data=None):
    d=data or {}
    return [(k,title,kind,d.get(k,default)) for k,title,kind,default in [
        ('name','Nombre / razón social *','text',''),('rfc','RFC (opcional)','text',''),
        ('phone','Teléfono(s)','text',''),('email','Correo(s)','text',''),
        ('address','Dirección','multiline',''),('notes','Notas','multiline',''),('active','Activo','bool',True)]]

class QuoteDialog(AdaptiveDialog):
    def __init__(self,parent,store,previous=None,draft=None,activate_revision=False,flow_mode=None):
        flow_mode=flow_mode or (draft['payload'].get('flow_mode') if draft else None)
        if previous and flow_mode!='split' and not draft:
            from .flow_logic import quote_branches
            from .models import QuoteFlow
            all_quotes=[q for q in store.all(Quote) if q['order_id']==previous['order_id']];flows=store.all(QuoteFlow);groups=quote_branches(all_quotes,flows)
            source_rows=next(rows for rows in groups.values() if any(q['id']==previous['id'] for q in rows));previous=source_rows[-1]
            split_ids={f['quote_id'] for f in flows if f['mode']=='split'}
            if not previous['accepted'] and any(q['parent_id'] in {r['id'] for r in source_rows} and q['id'] in split_ids and q['accepted'] for q in all_quotes):
                raise ValueError('Esta cotización ya fue dividida y es informativa. Elige la hija que deseas editar o corregir.')
        super().__init__(parent);self.store=store;self.previous=previous;self.activate_revision=activate_revision;self.items=[];self.created_id=None;self.draft_id=draft['id'] if draft else None;self.draft_revision=draft['revision'] if draft else None
        self.flow_mode=flow_mode or ('edit' if previous else 'original')
        self.setWindowTitle('Recotizar · usar como vigente' if previous and activate_revision else 'Nueva revisión' if previous else 'Nueva cotización');self.resize(1160,880)
        if previous:self.setWindowTitle({'edit':'Editar cotización','correct':'Corregir cotización','split':'Dividir cotización'}[self.flow_mode])
        outer=QVBoxLayout(self);scroll=QScrollArea();scroll.setWidgetResizable(True)
        body=QWidget();root=QVBoxLayout(body);scroll.setWidget(body);outer.addWidget(scroll,1)
        if previous and activate_revision:
            hint=QLabel('Si aún no hay entregas o CFDI activos, esta revisión sustituirá a la cotización vigente para futuras entregas. Si ya hay movimientos, se conservará como alternativa y se indicará qué impide adoptarla. Las revisiones guardadas desde Cotizador permanecen como alternativas hasta elegir «Usar cotización».')
            hint.setWordWrap(True);hint.setStyleSheet('color:#52677a');root.addWidget(hint)
        top=QFormLayout();self.client=QComboBox();self.clients=[c for c in store.all(Client) if c['active']]
        self.client_search=QLineEdit();self.client_search.setPlaceholderText('Buscar cliente por nombre, RFC, teléfono o correo')
        top.addRow('Buscar cliente',self.client_search);top.addRow('Cliente *',self.client);root.addLayout(top)
        if previous:
            client_hint=QLabel('Puedes cambiar el cliente y los términos de pago. El cambio de cliente corrige los destinatarios de las cotizaciones de esta orden y queda en la bitácora. Si ya tiene CFDI, cobros u OC del cliente, primero se deben corregir esos vínculos.')
            client_hint.setWordWrap(True);root.addWidget(client_hint)
        self.client_search.textChanged.connect(self.filter_clients)
        self.client.currentIndexChanged.connect(self.client_changed)
        metadata=QHBoxLayout();self.date=QLineEdit(display_date(today()))
        self.valid=QLineEdit(display_date((date.fromisoformat(today())+timedelta(days=30)).isoformat()))
        self.currency=QComboBox();self.currency.addItems(['MXN','USD','EUR'])
        for title,w in [('Fecha DD-MM-YYYY',self.date),('Vigencia',self.valid),('Moneda',self.currency)]:metadata.addWidget(QLabel(title));metadata.addWidget(w)
        root.addLayout(metadata)
        self.fiscal_mode=QComboBox();self.fiscal_mode.addItems(FISCAL_MODES)
        root.addWidget(QLabel('Comprobante de la operación'));root.addWidget(self.fiscal_mode)
        root.addWidget(QLabel('Nickname / descripción opcional de esta cotización'))
        self.concept=QLineEdit();self.concept.setPlaceholderText('Ej. 12TijerasTrapo; se guarda en esta cotización');root.addWidget(self.concept)
        self.product_search=QLineEdit();self.product_search.setPlaceholderText('Buscar producto o servicio por nombre, clave o descripción');root.addWidget(self.product_search)
        self.products=QComboBox();root.addWidget(self.products)
        chooser=QHBoxLayout();chooser.addWidget(button('Agregar seleccionado a cotización',self.add_product))
        chooser.addWidget(button('Añadir producto al catálogo',self.new_catalog_product,True))
        chooser.addWidget(button('Partida sin guardar en catálogo',self.free_item));root.addLayout(chooser)
        self.product_search.textChanged.connect(self.filter_products)
        history_actions=QHBoxLayout();history_actions.addWidget(button('Buscar partida anterior sin catálogo',self.use_item_history));history_actions.addStretch();root.addLayout(history_actions)
        self.rows=table(['Producto','Cantidad','Precio unit.','Importe','Clave SAT','Unidad SAT','Unidad','Referencia','Descripción','IVA','Desc. %','Servicio 2/3'])
        self.rows.setMinimumHeight(190);self.rows.setSortingEnabled(False);root.addWidget(self.rows,1)
        bar=QHBoxLayout();bar.addWidget(button('Editar partida',self.edit_item));bar.addWidget(button('Quitar partida',self.remove_item));bar.addStretch();root.addLayout(bar)
        controls=QHBoxLayout();self.retisr=QCheckBox('Retener ISR 1.25%');self.requires=QCheckBox('Requiere orden de compra')
        controls.addWidget(self.retisr);controls.addWidget(self.requires);controls.addStretch();root.addLayout(controls)
        taxes=QHBoxLayout();self.service_retention=QCheckBox('Retener 2/3 del IVA en servicios marcados (≈10.6667% con IVA 16%)')
        self.retvat=QLineEdit('0');self.retvat.setMaximumWidth(85)
        taxes.addWidget(self.service_retention);taxes.addStretch();taxes.addWidget(QLabel('Tasa IVA retenido manual'));taxes.addWidget(self.retvat);root.addLayout(taxes)
        hint=QLabel('Marca cada servicio sujeto a retención. Confirma el supuesto fiscal y el tipo de cliente; la retención se aplica únicamente a esas partidas.')
        hint.setWordWrap(True);hint.setStyleSheet('color:#617889');root.addWidget(hint)
        self.total=QLabel();self.total.setWordWrap(True);root.addWidget(self.total)
        self.terms=QLineEdit(previous['terms'] if previous else 'PPD - crédito 30 días');root.addWidget(QLabel('Términos de pago'));root.addWidget(self.terms)
        self.notes=QTextEdit(previous['notes'] if previous else 'Productos sujetos a disponibilidad. Mantenimiento y reparación en campo; traslado a taller de ser necesario.')
        self.notes.setMaximumHeight(65);root.addWidget(QLabel('Notas para PDF'));root.addWidget(self.notes)
        self.error=QLabel();self.error.setStyleSheet('color:#b04141');self.error.setWordWrap(True);outer.addWidget(self.error)
        actions=QHBoxLayout();actions.addWidget(button('Guardar borrador y continuar después',self.save_draft));actions.addStretch();actions.addWidget(button('Cancelar',self.reject));actions.addWidget(button('Guardar y generar PDF',self.save,True));outer.addLayout(actions)
        self.retisr.toggled.connect(self.refresh_items);self.retvat.textChanged.connect(self.refresh_items)
        self.service_retention.toggled.connect(self.service_changed)
        self.filter_clients();self.filter_products()
        if previous:
            self.items=[dict(x) for x in previous['items']]
            self.client.setCurrentIndex(self.client.findData(previous['client_snapshot']['id']))
            self.client.setEnabled(True);self.client_search.setEnabled(True)
            self.currency.setCurrentText(previous['currency']);self.currency.setEnabled(False)
            self.retisr.setChecked(previous['withheld_isr']>0)
            use_service=previous['withheld_vat']>0 and any(x.get('vat_retention_service') for x in self.items)
            self.service_retention.setChecked(use_service)
            if not use_service:self.retvat.setText(str(previous['withheld_vat']/previous['subtotal'] if previous['subtotal'] else 0))
            o=store.get(Order,previous['order_id']);self.requires.setChecked(o['requires_po']);self.concept.setText(o['concept'])
            from .models import QuoteFlow
            meta=next((f for f in store.all(QuoteFlow) if f['quote_id']==previous['id']),None)
            if meta:self.concept.setText(meta['nickname'])
            self.fiscal_mode.setCurrentText(o['fiscal_mode']);self.fiscal_mode.setEnabled(False)
        if draft:self.load_draft(draft['payload'])
        self.refresh_items()
    def draft_payload(self):
        return dict(flow_mode=self.flow_mode,client_id=self.client.currentData(),items=self.items,date=self.date.text(),valid_until=self.valid.text(),currency=self.currency.currentText(),fiscal_mode=self.fiscal_mode.currentText(),
            concept=self.concept.text(),requires_po=self.requires.isChecked(),retain_isr=self.retisr.isChecked(),service_retention=self.service_retention.isChecked(),retvat=self.retvat.text(),terms=self.terms.text(),notes=self.notes.toPlainText())
    def save_draft(self):
        try:
            self.draft_id=self.store.save_quote_draft(self.draft_payload(),self.previous['id'] if self.previous else None,self.draft_id,self.draft_revision);self.reject()
        except Exception as exc:self.error.setText(str(exc))
    def load_draft(self,payload):
        from copy import deepcopy
        self.client.setCurrentIndex(self.client.findData(payload.get('client_id')))
        self.items=deepcopy(payload.get('items',[]))
        for key,widget in [('date',self.date),('valid_until',self.valid),('concept',self.concept),('retvat',self.retvat),('terms',self.terms)]:
            if key in payload:widget.setText(str(payload[key]))
        self.currency.setCurrentText(payload.get('currency','MXN'));self.fiscal_mode.setCurrentText(payload.get('fiscal_mode','Por definir'))
        self.requires.setChecked(bool(payload.get('requires_po')));self.retisr.setChecked(bool(payload.get('retain_isr')));self.service_retention.setChecked(bool(payload.get('service_retention')))
        if 'retvat' in payload:self.retvat.setText(str(payload['retvat']))
        if 'notes' in payload:self.notes.setPlainText(payload['notes'])
    def filter_clients(self,*args):
        current=self.client.currentData();needle=normalize(self.client_search.text());self.client.blockSignals(True);self.client.clear()
        for c in self.clients:
            if needle in normalize(' '.join(str(c.get(k,'')) for k in ('name','rfc','phone','email'))):
                self.client.addItem(f'{c["name"]} | {c["rfc"]} | {c["phone"]}',c['id'])
        idx=self.client.findData(current)
        if idx>=0:self.client.setCurrentIndex(idx)
        self.client.blockSignals(False);self.client_changed()
    def filter_products(self,*args):
        current=self.products.currentData();needle=normalize(self.product_search.text());self.products.clear()
        for product in self.store.all(Product):
            if product['active'] and needle in normalize(' '.join(str(product.get(k,'')) for k in ('name','sku','description','category'))):
                self.products.addItem(f'{product["sku"]} - {product["name"]}',product)
        if current:
            for i in range(self.products.count()):
                if self.products.itemData(i)['id']==current['id']:self.products.setCurrentIndex(i);break
    def client_changed(self,*args):
        if not hasattr(self,'retisr'):return
        ident=self.client.currentData();c=next((c for c in self.clients if c['id']==ident),{})
        self.retisr.setChecked(c.get('kind')=='Moral')
        if hasattr(self,'service_retention'):self.service_retention.setChecked(c.get('kind')=='Moral')
    def service_changed(self,checked):
        if checked:self.retvat.setText('0')
        self.retvat.setEnabled(not checked);self.refresh_items()
    @guarded
    def new_catalog_product(self):
        result={}
        def save(data):result['id']=self.store.save_product(data)
        d=FormDialog(self,'Añadir producto o servicio al catálogo',product_fields(store=self.store),'Escribe clave - descripción para añadir una clave SAT al historial. E48 corresponde a Unidad de servicio.',validator=save)
        if d.exec():
            self.product_search.clear();self.filter_products()
            for i in range(self.products.count()):
                if self.products.itemData(i)['id']==result['id']:self.products.setCurrentIndex(i);break
            self.add_product()
    @guarded
    def add_product(self):
        p=self.products.currentData()
        if not p:raise ValueError('Busca un producto o utiliza Añadir producto al catálogo.')
        self.item_dialog(dict(product_id=p['id'],name=p['name'],sku=p['sku'],description=p['description'],
            unit=p['unit'],sat_unit=p['sat_unit'],sat_code=p['sat_code'],sat_description=p['sat_description'],quantity='1',price=str(p['price']),vat_rate=str(p['vat_rate']),discount_pct='0',vat_retention_service=p['vat_retention_service']))
    def free_item(self):
        self.item_dialog(dict(name='',sku='',description='',unit='Pieza',quantity='1',price='0',vat_rate='.16',discount_pct='0',vat_retention_service=False))
    @guarded
    def use_item_history(self):
        from .quote_history_ui import ItemHistoryDialog
        dialog=ItemHistoryDialog(self,self.store,reuse=True,initial=self.product_search.text())
        if dialog.exec() and dialog.result_item:self.item_dialog(dialog.result_item)
    @guarded
    def edit_item(self):
        i=self.rows.currentRow()
        if i<0:raise ValueError('Selecciona una partida.')
        self.item_dialog(dict(self.items[i]),i)
    def item_dialog(self,row,index=None):
        fields=[(k,title,kind,row.get(k,'')) for k,title,kind in [('name','Producto o servicio *','text'),('sku','Clave','text'),
            ('description','Descripción','multiline'),('unit','Unidad',EditableOptions([name for _,name in UNITS])),('quantity','Cantidad','number'),
            ('price','Precio antes de IVA','number'),('vat_rate','Tasa IVA','number'),('discount_pct','Descuento %','number')]]
        sat_code=row.get('sat_code','')
        if sat_code and row.get('sat_description'):
            code,description=sat_reference(sat_code);sat_code=code+' - '+(description or row['sat_description'])
        unit=row.get('sat_unit') or unit_code_for_name(row.get('unit','')) or 'H87'
        fields.extend([('sat_code','Clave producto SAT (historial o nueva)',EditableOptions(self.store.sat_code_options()),sat_code),
            ('sat_unit','Clave unidad SAT',EditableOptions(options(UNITS)),label(unit,UNITS))])
        fields.append(('vat_retention_service','Servicio sujeto a retención de 2/3 del IVA','bool',row.get('vat_retention_service',False)))
        d=FormDialog(self,'Partida de cotización',fields,validator=lambda data:quote_totals([data]))
        if d.exec():
            item={**row,**d.result_data}
            item['sat_description']=''
            if index is None:self.items.append(item)
            else:self.items[index]=item
            self.refresh_items()
    def remove_item(self):
        i=self.rows.currentRow()
        if i>=0:self.items.pop(i);self.refresh_items()
    def refresh_items(self,*args):
        if not hasattr(self,'retvat'):return
        keys=['name','quantity','price','amount','sat_code','sat_unit','unit','sku','description','vat_rate','discount_pct','vat_retention_service']
        try:
            t=quote_totals(self.items,'.0125' if self.retisr.isChecked() else '0',self.retvat.text(),self.service_retention.isChecked())
            self.items=t['items'];fill(self.rows,self.items,keys,sortable=False)
            self.total.setText('Subtotal: '+cash(t['subtotal'])+'   IVA: '+cash(t['vat'])+'   ISR retenido: '+cash(t['withheld_isr'])+'   IVA retenido: '+cash(t['withheld_vat'])+'   Total: '+cash(t['total'],self.currency.currentText()))
        except ValueError as exc:
            fill(self.rows,self.items,keys,sortable=False);self.total.setText(str(exc))
        for col,width in enumerate([170,70,100,100,150,100,125,105,210,70,80,110]):self.rows.setColumnWidth(col,width)
    def save(self):
        try:
            data=dict(date=self.date.text(),valid_until=self.valid.text(),currency=self.currency.currentText(),terms=self.terms.text(),
                fiscal_mode=self.fiscal_mode.currentText(),
                notes=self.notes.toPlainText(),concept=self.concept.text(),requires_po=self.requires.isChecked(),
                isr_rate='.0125' if self.retisr.isChecked() else '0',vat_retention_rate=self.retvat.text(),service_retention=self.service_retention.isChecked())
            if self.draft_id:data.update(draft_id=self.draft_id,draft_revision=self.draft_revision)
            data.update(flow_mode=self.flow_mode,nickname=self.concept.text())
            self.date.setText(display_date(day(data['date'])));self.valid.setText(display_date(day(data['valid_until'])))
            self.created_id=self.store.create_quote(self.client.currentData(),self.items,data,self.previous['id'] if self.previous else None,
                activate_revision=self.activate_revision);self.accept()
        except Exception as exc:self.error.setText(str(exc))

class ImportThread(QThread):
    finished_result=Signal(object)
    def __init__(self,store,paths,parent=None):
        super().__init__(parent);self.store=store;self.paths=paths
    def run(self):
        result=[]
        for path in self.paths:
            try:
                ident,new=self.store.import_xml(path)
                result.append(f'{Path(path).name}: '+('importado' if new else 'ya registrado'))
            except Exception as exc:result.append(f'{Path(path).name}: ERROR - {exc}')
        self.finished_result.emit(result)

class MainWindow(WorkbenchMixin,TaxUIMixin,QMainWindow):
    def __init__(self,store,base):
        super().__init__();self.store=store;self.base=Path(base);self.worker=None
        self.setWindowTitle('SERVINORTE | Administración financiera V0.1');available=QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(min(980,max(720,available.width()-40)),min(540,max(440,available.height()-70)))
        self.resize(min(1280,max(self.minimumWidth(),available.width()-40)),min(820,max(self.minimumHeight(),available.height()-70)))
        self.setWindowIcon(QIcon(str(self.base/'assets/Icon.png')))
        container=QWidget();root=QHBoxLayout(container);root.setContentsMargins(0,0,0,0);root.setSpacing(0)
        side=QWidget();side.setObjectName('sidebar');side.setFixedWidth(205);self.sidebar=side;side_layout=QVBoxLayout(side)
        brand=QLabel('SERVINORTE');brand.setObjectName('brand');side_layout.addWidget(brand)
        search_button=button('Buscar en todo  ·  Ctrl+K',self.quick_search);search_button.setObjectName('sideAction');side_layout.addWidget(search_button)
        calendar_button=button('Calendario de actividad',self.open_activity_calendar);calendar_button.setObjectName('sideAction');side_layout.addWidget(calendar_button)
        self.nav=QListWidget();side_layout.addWidget(self.nav,1)
        guide_button=button('Guía de trabajo  ·  F1',self.show_guide);guide_button.setObjectName('sideAction');side_layout.addWidget(guide_button)
        small=QLabel('FINANCIAL V0.1\nAdministración local · RESICO');small.setWordWrap(True);small.setStyleSheet('color:#bed6e1;padding:8px;');side_layout.addWidget(small)
        self.stack=QStackedWidget();root.addWidget(side);root.addWidget(self.stack,1);self.setCentralWidget(container)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.dashboard_page();self.quotes_page();self.orders_page();self.invoices_page();self.catalog_page('Clientes',Client);self.catalog_page('Productos',Product);self.suppliers_page()
        self.expenses_page();self.payments_page();self.analytics_page();self.diagnostics_page();self.config_page()
        self.install_workbench()
        from .pending_tasks_ui import install_pending_tasks
        install_pending_tasks(self)
        from .google_calendar_ui import install_google_calendar
        install_google_calendar(self)
        self.nav.setCurrentRow(0);self.refresh_all();self.statusBar().showMessage('Datos locales: '+str(store.directory))
        from .timeline_board_ui import install_timeline_shell
        install_timeline_shell(self)
    def page(self,name,subtitle):
        self.nav.addItem(name);body=QWidget();layout=QVBoxLayout(body);layout.setContentsMargins(16,12,16,12);layout.setSpacing(7)
        header=QHBoxLayout();title=QLabel(name);title.setObjectName('title');header.addWidget(title);header.addStretch()
        help_button=button('Cómo usar · F1',self.show_guide);help_button.setObjectName('pageHelp');header.addWidget(help_button);layout.addLayout(header)
        sub=QLabel(subtitle);sub.setWordWrap(True);sub.setObjectName('subtitle');layout.addWidget(sub)
        self.stack.addWidget(body);return layout
    def toolbar(self,layout,actions,search=False):
        row=QHBoxLayout()
        for i,(name,fn) in enumerate(actions):row.addWidget(button(name,fn,i==0))
        row.addStretch()
        box=None
        if search:
            box=QLineEdit();box.setPlaceholderText('Buscar…');box.setClearButtonEnabled(True);box.setMinimumWidth(250);row.addWidget(box)
        layout.addLayout(row);return box
    def dashboard_page(self):
        l=self.page('Inicio','Tu mesa de trabajo: cotiza, atiende pendientes y registra cada cobro desde aquí.')
        actions=QHBoxLayout();actions.addWidget(button('Nueva cotización',self.new_quote,True));actions.addWidget(button('Adjuntar por folio / XML',self.invoice_folio));actions.addWidget(button('Actualizar · F5',self.refresh_all));actions.addStretch();l.addLayout(actions)
        route=QHBoxLayout()
        for text,index in [('01  Cotizar',1),('02  Seguimiento',2),('03  Documentos',3),('04  Cobros',8),('05  Impuestos',9)]:
            route.addWidget(button(text,lambda target=index:self.nav.setCurrentRow(target)))
        l.addLayout(route);self.kpi_labels={};cards=QHBoxLayout()
        for key,title,color in [('balance','POR COBRAR · MXN','#087f8c'),('received','COBROS REGISTRADOS · MXN','#1b6d51'),('cost','GASTOS E INVERSIÓN · MXN','#9b4558'),('overdue','OPERACIONES VENCIDAS','#ac6330')]:
            card=QFrame();card.setObjectName('metricCard');card.setFixedHeight(82);box=QVBoxLayout(card)
            label=QLabel(title);label.setStyleSheet('font-size:8pt;color:#647c90;');box.addWidget(label)
            value=QLabel('0');value.setStyleSheet('font-size:17pt;font-weight:bold;color:'+color);box.addWidget(value);self.kpi_labels[key]=value;cards.addWidget(card,1)
        l.addLayout(cards)
        info=QHBoxLayout()
        for key,label in [('quotes','cotizaciones'),('orders','operaciones activas')]:
            value=QLabel('0');value.setStyleSheet('font-weight:bold;');self.kpi_labels[key]=value;info.addWidget(value);info.addWidget(QLabel(label))
        info.addStretch();info.addWidget(QLabel('Selecciona una fila para continuar con su operación.'));l.addLayout(info)
        bar=QHBoxLayout();bar.addWidget(button('Ver seguimiento',self.dashboard_open,True));bar.addWidget(button('Registrar abono',self.dashboard_abono))
        self.dashboard_search=QLineEdit();self.dashboard_search.setClearButtonEnabled(True);self.dashboard_search.setPlaceholderText('Buscar entre pendientes…');bar.addWidget(self.dashboard_search,1);l.addLayout(bar)
        self.dashboard=table(['Orden','Cliente','Siguiente paso sugerido','Por cobrar','Moneda','Pago estimado','Concepto','Estado'])
        self.dashboard_search.textChanged.connect(self.refresh_dashboard);self.dashboard.doubleClicked.connect(lambda _:self.dashboard_open());l.addWidget(self.dashboard,1)

    def quotes_page(self):
        l=self.page('Cotizador','Editar y corregir continúan la misma línea. Solo Dividir crea una rama de cotización. Las versiones anteriores son informativas.')
        self.quote_search=self.toolbar(l,[('Nueva cotización',self.new_quote),('Editar cotización',self.revise_quote),('Abrir / regenerar PDF',self.open_quote)],True)
        self.quote_search.textChanged.connect(self.refresh_quotes)
        bar=QHBoxLayout();bar.addWidget(button('Corregir cotización',lambda:self.revise_quote('correct')));bar.addWidget(button('Dividir cotización',lambda:self.revise_quote('split')));bar.addWidget(button('Usar cotización',self.accept_quote));bar.addWidget(button('Exportar CSV',lambda:self.export(self.quotes)));bar.addWidget(button('Historial de partidas sin catálogo',self.item_history));bar.addStretch();l.addLayout(bar)
        split=QSplitter(Qt.Orientation.Vertical)
        self.quotes=table(['ID','Folio','Fecha','Cliente','Estado de cotización','Moneda','Subtotal','IVA','Total','Revisión de','Vigente','Nickname / descripción']);split.addWidget(self.quotes)
        detail=QWidget();box=QVBoxLayout(detail);box.setContentsMargins(0,0,0,0);self.quote_items_label=QLabel('Selecciona una cotización para consultar sus partidas.');box.addWidget(self.quote_items_label)
        self.quote_items=table(['Producto / servicio','Clave SAT','Unidad SAT','Unidad','Cantidad','Precio sin IVA','Importe sin IVA','Referencia','Descripción'])
        box.addWidget(self.quote_items);split.addWidget(detail);split.setSizes([280,200]);l.addWidget(split,1)
        self.quotes.itemSelectionChanged.connect(self.show_quote_items);self.quote_items.doubleClicked.connect(lambda _:self.quote_item_detail())
        self.quotes.doubleClicked.connect(lambda _:self.open_quote())
    def orders_page(self):
        l=self.page('Seguimiento','Orden de compra, entrega, portal, cobros y complemento. Cambios con fecha y bitácora permanente.')
        self.order_search=self.toolbar(l,[('Editar operación / estado',self.edit_order),('Línea del tiempo / documentos',self.order_detail),('Adjuntar documento',self.attach_order),('Registrar abono',self.order_payment)],True)
        extra=QHBoxLayout();self.state_filter=QComboBox();self.state_filter.addItems(['Todos']+STATES)
        extra.addWidget(QLabel('Estado'));extra.addWidget(self.state_filter);extra.addWidget(button('Adjuntar por folio',self.order_folio));extra.addWidget(button('Agrupar cotización',self.group_quote));extra.addWidget(button('Importar historial CSV',self.import_legacy));extra.addWidget(button('Exportar tabla',lambda:self.export(self.orders)));extra.addStretch();l.addLayout(extra)
        map_row=QHBoxLayout();map_row.addWidget(button('Mapa de todas las cotizaciones · Archify',self.open_tracking_map,True));map_row.addWidget(button('Mapa de la orden seleccionada',lambda:self.open_tracking_map(selected(self.orders)['id'])));map_row.addStretch();l.addLayout(map_row)
        plan_row=QHBoxLayout();plan_row.addWidget(button('Entregas parciales / facturas',self.open_fulfillment,True));plan_row.addWidget(button('Calendario de pagos (sin comprobante fiscal)',self.order_plan));plan_row.addStretch();l.addLayout(plan_row)
        self.order_search.textChanged.connect(self.refresh_orders);self.state_filter.currentTextChanged.connect(self.refresh_orders)
        self.orders=table(['ID','Orden','Cliente','Entrega','Cobro','Facturación','Complementos','Cotizaciones','Requisición','Tipo documento','Código documento','Concepto','Total facturado / administrativo','Recibido','Por recibir','Moneda','Último estado administrativo','Fecha estado','Entrega programada','Pago estimado general','Folio factura','Folio C. pago','Compra controlada','Estatus OC','Inversión / gastos','Margen bruto','Comentarios','Correcciones','Comprobante'])
        l.addWidget(self.orders,1);self.orders.doubleClicked.connect(lambda _:self.edit_order())
    def invoices_page(self):
        l=self.page('Facturas y XML','Importa CFDI timbrados I/E/P. Los pagos se confirman por separado; los complementos se concilian por UUID.')
        self.invoice_page=l.parentWidget()
        self.invoice_search=self.toolbar(l,[('Importar XML',self.import_xmls),('Vincular a operación',self.link_invoice),('Confirmar cobro / pago',self.invoice_payment),('Aplicar complemento',self.apply_rep)],True)
        self.invoice_search.textChanged.connect(self.refresh_invoices)
        files_row=QHBoxLayout();files_row.addWidget(button('Seleccionar folio (PDF/XML/ZIP)',self.invoice_folio,True));files_row.addWidget(button('Registrar factura / complemento corregido',self.new_correction));files_row.addWidget(button('Correcciones registradas',self.view_corrections));files_row.addWidget(button('Ver PDF/XML/ZIP',self.view_invoice_files));files_row.addStretch();l.addLayout(files_row)
        extra=QHBoxLayout();extra.addWidget(button('Ver datos del CFDI',self.invoice_detail));extra.addWidget(button('Revisar / excluir CFDI',self.flags_invoice));extra.addWidget(button('Exportar CSV',lambda:self.export(self.invoices)));extra.addStretch();l.addLayout(extra)
        self.invoices=table(['ID','Fecha','Tipo','Origen','Estado local','UUID','Emisor','Receptor','Moneda','Método','Base','IVA','ISR retenido','IVA retenido','Total','Operación','Activo','IVA gasto revisado','Corrige a','Estado corrección']);l.addWidget(self.invoices,1)
        self.invoices.doubleClicked.connect(lambda _:self.invoice_detail())
    def catalog_page(self,name,model):
        l=self.page(name,'Registro permanente. Edita los datos sin modificar los documentos históricos ya generados.')
        search=self.toolbar(l,[('Nuevo',lambda:self.edit_catalog(model)),('Editar',lambda:self.edit_catalog(model,True)),('Historial' if model==Client else 'Exportar CSV',lambda:self.client_history() if model==Client else self.export(self.products))],True)
        if model==Client:
            self.client_search=search;self.clients=table(['ID','Nombre / razón social','Tipo','RFC','CP','Régimen','Uso CFDI','Teléfono','Correo','Contacto','Activo']);t=self.clients
        else:
            self.product_search=search;self.products=table(['ID','Clave','Producto','Descripción','Tipo / ramo','Unidad','Precio','Costo','IVA','Activo','Clave SAT','Unidad SAT']);t=self.products
            bridge=QHBoxLayout();bridge.addWidget(button('Abrir visor de refacciones',self.open_parts_viewer));bridge.addWidget(button('Importar refacciones revisadas',self.import_reviewed_parts));bridge.addStretch();l.addLayout(bridge)
        search.textChanged.connect(self.refresh_catalogs);t.doubleClicked.connect(lambda _:self.edit_catalog(model,True));l.addWidget(t,1)
    @guarded
    def open_parts_viewer(self):
        import subprocess
        folder=self.base.parent/'SERVINORTE-Refacciones-V0.1';launcher=folder/'iniciar.sh'
        if not launcher.exists():raise ValueError('No se encontró el visor en '+str(folder))
        if not (folder/'.venv/bin/python').exists():raise ValueError('Ejecuta instalar.sh en el visor para preparar sus librerías.')
        subprocess.Popen([str(launcher)],cwd=str(folder),start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    @guarded
    def import_reviewed_parts(self):
        from .refacciones_bridge import reviewed_products,import_reviewed
        path,_=QFileDialog.getOpenFileName(self,'Catálogo revisado de refacciones',str(self.base.parent/'SERVINORTE-Refacciones-V0.1/output'),'JSON (*.json)')
        if not path:return
        rows=reviewed_products(path)
        if not rows:QMessageBox.information(self,'Refacciones','El archivo no contiene refacciones con estado Revisada.');return
        dialog=QDialog(self);dialog.setWindowTitle('Añadir refacciones al catálogo');dialog.resize(1040,650);layout=QVBoxLayout(dialog)
        text=QLabel(f'{len(rows)} refacciones revisadas. Se añadirán con precio y costo en cero y clave SAT pendiente. Las claves existentes conservan sus datos.');text.setWordWrap(True);layout.addWidget(text)
        preview=table(['Clave','Producto','Compatibilidad / fuentes']);fill(preview,rows,['sku','name','description']);preview.setColumnWidth(0,240);preview.setColumnWidth(1,360);layout.addWidget(preview)
        actions=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);layout.addWidget(actions)
        actions.button(QDialogButtonBox.StandardButton.Save).setText('Añadir al catálogo');actions.accepted.connect(dialog.accept);actions.rejected.connect(dialog.reject)
        if dialog.exec():
            added,skipped=import_reviewed(self.store,path);self.refresh_all();QMessageBox.information(self,'Catálogo actualizado',f'{added} refacciones añadidas. {skipped} claves ya existentes conservadas. Revisa precios, costos y claves SAT antes de cotizar.')
    def expenses_page(self):
        l=self.page('Gastos e inversiones','Registra salidas administrativas y asócialas a pedidos. El IVA fiscal proviene de CFDI recibidos y pagos revisados.')
        self.expense_search=self.toolbar(l,[('Nuevo movimiento',self.edit_expense),('Editar',lambda:self.edit_expense(True)),('Exportar CSV',lambda:self.export(self.expenses))],True)
        self.expense_search.textChanged.connect(self.refresh_expenses)
        self.expenses=table(['ID','Fecha','Tipo','Categoría','Concepto','Proveedor','Importe MXN','Operación','Factura recibida','Activo','Notas']);l.addWidget(self.expenses,1)
    def payments_page(self):
        l=self.page('Cobros y pagos','Abonos parciales, pagos confirmados y conciliación. Anular conserva el historial y actualiza saldos.')
        self.receipt_search=QLineEdit();self.receipt_search.setPlaceholderText('Buscar cliente, orden, concepto, fecha o referencia…');l.addWidget(self.receipt_search)
        self.receipt_search.textChanged.connect(self.refresh_payments)
        self.payment_tabs=QTabWidget();l.addWidget(self.payment_tabs,1)
        received_page=QWidget();received_layout=QVBoxLayout(received_page)
        self.toolbar(received_layout,[('Registrar cobro / pago',self.invoice_payment),('Comprobantes / detalle',self.payment_detail),('Vincular abono a CFDI',self.link_payment),('Anular seleccionado',self.void_payment),('Exportar CSV',lambda:self.export(self.payments))])
        receipt_actions=QHBoxLayout();self.receipt_pdf_button=button('Abrir / regenerar recibo administrativo PDF',self.open_payment_receipt)
        receipt_actions.addWidget(self.receipt_pdf_button);receipt_actions.addStretch();received_layout.addLayout(receipt_actions)
        self.payments=table(['ID','Fecha','Movimiento','Cliente / proveedor','Concepto','Importe MXN','Estado','Banco','Referencia bancaria','Comprobantes','Factura ID','Operación ID','Origen','Complemento ID','Activo','Notas']);received_layout.addWidget(self.payments,1)
        self.payments.itemSelectionChanged.connect(self.receipt_selection_changed)
        self.payment_tabs.addTab(received_page,'Cobros registrados')
        calendar_page=QWidget();calendar_layout=QVBoxLayout(calendar_page)
        calendar_actions=QHBoxLayout();calendar_actions.addWidget(button('Crear calendario',self.new_payment_plan,True));calendar_actions.addWidget(button('Sustituir calendario',self.replace_payment_plan));calendar_actions.addWidget(button('Registrar abono de la operación',self.calendar_payment));calendar_actions.addWidget(button('Cancelar calendario',self.cancel_calendar));calendar_layout.addLayout(calendar_actions)
        filters=QHBoxLayout();self.calendar_history=QCheckBox('Mostrar calendarios anteriores / cancelados');self.calendar_state=QComboBox();self.calendar_state.addItems(['Todos','Pendiente','Pago parcial','Vencida','Pagada','Cancelado'])
        filters.addWidget(self.calendar_history);filters.addWidget(QLabel('Estado de cuota'));filters.addWidget(self.calendar_state);filters.addStretch();calendar_layout.addLayout(filters)
        self.calendar_totals=QLabel();self.calendar_totals.setWordWrap(True);calendar_layout.addWidget(self.calendar_totals)
        self.calendar=table(['Vencimiento','Estado','Pendiente MXN','Cliente','Orden','Cuota','Programado MXN','Aplicado MXN','Concepto','Descripción','Revisión','Periodicidad','Motivo de cancelación'])
        self.calendar.sortItems(0,Qt.SortOrder.AscendingOrder)
        calendar_layout.addWidget(self.calendar,1);self.payment_tabs.addTab(calendar_page,'Calendario sin comprobante fiscal')
        self.calendar_history.toggled.connect(self.refresh_calendar);self.calendar_state.currentTextChanged.connect(self.refresh_calendar)
        self.receipt_search.textChanged.connect(self.refresh_calendar)
        from .activity_calendar_ui import ActivityCalendarWidget
        self.visual_calendar=ActivityCalendarWidget(self);self.payment_tabs.addTab(self.visual_calendar,'Calendario visual')
        self.payment_tabs.currentChanged.connect(lambda index:self.receipt_search.setVisible(index!=2))
    def analytics_page(self):
        l=self.page('Estadísticas y RESICO','Estimación mensual por cobros confirmados y proyección por fecha de pago. Consulta desglose y pendientes antes de declarar.')
        self.analytics_controls=QWidget();controls=QHBoxLayout(self.analytics_controls);controls.setContentsMargins(0,0,0,0);self.month=QLineEdit(display_date(today()[:7]+'-01'));self.month.setPlaceholderText('DD-MM-YYYY');self.month.setMinimumWidth(105);self.month.setMaximumWidth(115)
        self.extra_income=QLineEdit('0');self.extra_income.setMaximumWidth(135);self.extra_vat=QLineEdit('0');self.extra_vat.setMaximumWidth(135)
        for label,w in [('Fecha del periodo',self.month),('Simular base adicional',self.extra_income),('IVA adicional',self.extra_vat)]:controls.addWidget(QLabel(label));controls.addWidget(w)
        controls.addWidget(button('Calcular',self.calculate,True));controls.addWidget(button('Exportar desglose',lambda:self.export(self.evidence)));l.addWidget(self.analytics_controls)
        self.analytics_summary=QLabel();self.analytics_summary.setWordWrap(True);self.analytics_summary.setStyleSheet('background:white;padding:6px;font-size:9pt');self.monthly_summary_panel=Disclosure('Resumen mensual / proyección',self.analytics_summary,expanded=True,height=110);l.addWidget(self.monthly_summary_panel)
        self.analytics_tabs=QTabWidget();self.statement=table(['Fecha','Movimiento','Concepto','Valor MXN','Referencia','Origen']);self.statement.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection);self.statement_totals=QLabel()
        statement_page=QWidget();statement_layout=QVBoxLayout(statement_page);statement_layout.addWidget(self.statement,1);statement_layout.addWidget(self.statement_totals)
        self.analytics_tabs.addTab(statement_page,'Estado de cuenta');l.addWidget(self.analytics_tabs,1)
        self.evidence_views=QTabWidget()
        self.evidence=table(['Fecha efectiva','UUID','Origen','Cobro / pago','Base ISR','IVA','ISR retenido','IVA retenido','Fuente','Fecha factura','Método','Complemento UUID']);self.evidence_views.addTab(self.evidence,'Pagos incluidos')
        scope_page=QWidget();scope_layout=QVBoxLayout(scope_page)
        self.fiscal_scope_label=QLabel();self.fiscal_scope_label.setWordWrap(True);scope_layout.addWidget(self.fiscal_scope_label)
        self.fiscal_documents=table(['Fecha efectiva','Estado fiscal local','UUID','Origen','Tipo','Método','Importe del pago','Total CFDI','Fecha factura','Complemento / relacionado','Motivo / acción'])
        scope_layout.addWidget(self.fiscal_documents,1);scope_layout.addWidget(button('Exportar conciliación',lambda:self.export(self.fiscal_documents)))
        self.evidence_views.addTab(scope_page,'CFDI y conciliación')
        calendar_page=QWidget();calendar_layout=QVBoxLayout(calendar_page)
        calendar_hint=QLabel('Mes de calendario completo. El día 17 del mes siguiente es la fecha base legal; confirma días inhábiles, facilidad por RFC y vencimiento de la línea en SAT. El programa conserva los vencimientos que verificaste.')
        calendar_hint.setWordWrap(True);calendar_layout.addWidget(calendar_hint)
        self.fiscal_calendar=table(['Periodo','Desde','Hasta','Presentación: fecha base'])
        calendar_layout.addWidget(self.fiscal_calendar,1);self.evidence_views.addTab(calendar_page,'Periodos fiscales')
        self.evidence_views.currentChanged.connect(lambda _:self.analytics_tab_changed(self.analytics_tabs.currentIndex()))
        calculation_page=QWidget();calculation_layout=QVBoxLayout(calculation_page)
        self.monthly_comparison_hint=QLabel();self.monthly_comparison_hint.setWordWrap(True);calculation_layout.addWidget(self.monthly_comparison_hint)
        actions=QHBoxLayout();actions.addWidget(button('Adjuntar declaración mensual',lambda:self.attach_tax_from_section('Mensual'),True));actions.addWidget(button('Vincular cobro detectado',self.link_monthly_detected_payment));actions.addWidget(button('Exportar análisis',lambda:self.export(self.monthly_calculation)));actions.addStretch();calculation_layout.addLayout(actions)
        self.monthly_calculation=table(['Concepto','Cálculo local MXN','Declarado SAT MXN','Diferencia MXN','Resultado','Evidencia / explicación'])
        self.monthly_calculation.setStyleSheet('QTableWidget, QTableWidget::item { font-size:8pt; } QHeaderView::section { font-size:8pt; }')
        self.monthly_calculation.verticalHeader().setDefaultSectionSize(24);self.monthly_calculation.setWordWrap(False);calculation_layout.addWidget(self.monthly_calculation,1)
        self.evidence_views.addTab(calculation_page,'Cálculo y declaración');self.evidence_views.setCurrentIndex(3)
        self.analytics_tabs.addTab(self.evidence_views,'Análisis mensual')
        self.build_tax_sections()
        self.analytics_tabs.currentChanged.connect(self.analytics_tab_changed)
        self.analytics_tab_changed(self.analytics_tabs.currentIndex())
    def diagnostics_page(self):
        l=self.page('Diagnóstico','Integridad SQL, archivos archivados, datos fiscales incompletos y conciliaciones pendientes.')
        self.toolbar(l,[('Verificar datos',self.diagnose),('Normalizar RFC',self.normalize_data),('Crear respaldo ZIP',self.backup),('Exportar diagnóstico',lambda:self.export(self.diagnostics))])
        self.diagnostics=table(['Nivel','Registro','Detalle / acción']);l.addWidget(self.diagnostics,1)
        l.addWidget(QLabel('Las reparaciones fiscales se hacen en Clientes, Facturas o Cobros; los XML originales se conservan.'))
    def config_page(self):
        l=self.page('Configuración','Datos del emisor, respaldos y preparación para migración futura a un servidor SQL.')
        self.toolbar(l,[('Editar emisor',self.edit_issuer),('Crear respaldo',self.backup),('Abrir carpeta de datos',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.directory)))),('Manual',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.base/'README.md'))))])
        l.addWidget(button('Google Calendar · conectar / sincronizar',lambda:self.google_calendar.open()))
        self.config_text=QTextEdit();self.config_text.setReadOnly(True);l.addWidget(self.config_text,1)
    @guarded
    def refresh_all(self):
        self.refresh_quotes();self.refresh_orders();self.refresh_invoices();self.refresh_catalogs();self.refresh_suppliers();self.refresh_expenses();self.refresh_payments();self.refresh_dashboard();self.refresh_config();self.calculate()
        self.visual_calendar.refresh()
        self.refresh_pending_tasks()
        if hasattr(self,'timeline_board'):
            self.timeline_board.refresh_recent()
            if self.timeline_board.isVisible():self.timeline_board.timer.start()
    def filtered(self,rows,text):
        needle=normalize(text)
        return [r for r in rows if needle in normalize(' '.join(str(v) for v in r.values())+' '+display_dates_text(' '.join(str(v) for v in r.values())))]
    def refresh_quotes(self,*args):
        rows=self.store.all(Quote)
        from .models import QuoteFlow
        from .flow_logic import quote_branches
        flows=self.store.all(QuoteFlow);meta={f['quote_id']:f for f in flows};latest={g[-1]['id'] for g in quote_branches(rows,flows).values()}
        states={o['id']:o['state'] for o in self.store.orders()}
        for q in rows:
            q['client']=q['client_snapshot']['name'];state=states.get(q['order_id'],'0. Cotización generada')
            q['nickname']=meta.get(q['id'],{}).get('nickname','')
            if state.startswith('D.'):
                q['quote_status']=('Cotización vigente · operación cancelada' if q['accepted'] else 'Alternativa · operación cancelada')
            else:q['quote_status']='Informativa · versión anterior' if q['id'] not in latest else state if q['accepted'] else 'Última revisión · revisar compatibilidad'
        fill(self.quotes,self.filtered(rows,self.quote_search.text()),['id','folio','date','client','quote_status','currency','subtotal','vat','total','parent_id','accepted','nickname'])
        self.quotes.setColumnWidth(1,180);self.quotes.setColumnWidth(3,240);self.quotes.setColumnWidth(4,285)
    def show_quote_items(self):
        from .quote_history import quote_item_history
        row=self.quotes.item(self.quotes.currentRow(),0)
        quote=row.data(Qt.ItemDataRole.UserRole) if row else None
        rows=quote_item_history(self.store,unregistered_only=False,quote_id=quote['id']) if quote else []
        rows.sort(key=lambda r:r['item_index'])
        fill(self.quote_items,rows,['name','sat_code','sat_unit','unit','quantity','price','amount','sku','description'],sortable=False)
        self.quote_items_label.setText(f'{quote["folio"]} · {len(rows)} partidas · doble clic para ver todas las propiedades.' if quote else 'Selecciona una cotización para consultar sus partidas.')
        for c,width in enumerate((170,140,105,125,75,100,115,110,300)):self.quote_items.setColumnWidth(c,width)
    @guarded
    def quote_item_detail(self):
        from .quote_history import item_properties
        self.show_text('Propiedades de la partida',item_properties(selected(self.quote_items)))
    @guarded
    def item_history(self,initial='',selected_id=None):
        from .quote_history_ui import ItemHistoryDialog
        dialog=ItemHistoryDialog(self,self.store,initial=initial,selected_id=selected_id);dialog.exec()
    def open_activity_calendar(self):
        if hasattr(self,'workspace_stack'):self.workspace_stack.setCurrentWidget(self.stack)
        self.nav.setCurrentRow(8);self.payment_tabs.setCurrentWidget(self.visual_calendar);self.visual_calendar.refresh()
    def refresh_orders(self,*args):
        state=self.state_filter.currentText();rows=self.store.orders(self.order_search.text(),'Todos' if state==PARTIAL_DELIVERY else state)
        progress=self.store.fulfillment_overview([r['id'] for r in rows])
        if state==PARTIAL_DELIVERY:rows=[r for r in rows if progress[r['id']]['delivery_status']=='Mercancía parcialmente entregada']
        for row in rows:row.update({key:progress[row['id']][key] for key in ('delivery_status','collection_status','billing_status','rep_status')})
        fill(self.orders,rows,['id','code','client','delivery_status','collection_status','billing_status','rep_status','folios','requisition','document_type','document_code','concept','total','received','balance','currency','state','state_date','delivery_date','due_date','invoice_uuids','rep_uuids','controlled','po_status','investment','margin','comments','correction_status','fiscal_mode'])
        for col,width in ((1,155),(2,190),(3,245),(4,155),(5,155),(6,220)):self.orders.setColumnWidth(col,width)
    @guarded
    def open_fulfillment(self,order_id=None,tab=0,invoice_id=None,due_id=None):
        from .fulfillment_ui import FulfillmentDialog
        ident=order_id if order_id is not None else selected(self.orders)['id']
        dialog=FulfillmentDialog(self,self.store,ident,tab,invoice_id,due_id);dialog.exec();self.refresh_all()
    def refresh_pending_tasks(self):
        if hasattr(self,'pending_tasks'):self.pending_tasks.refresh()
    @guarded
    def resume_quote_draft(self,draft_id):
        draft=self.store.get(QuoteDraft,draft_id)
        if not draft['active']:raise ValueError('El borrador ya se completó o fue descartado.')
        previous=self.store.get(Quote,draft['source_quote_id']) if draft['source_quote_id'] else None
        dialog=QuoteDialog(self,self.store,previous,draft)
        if dialog.exec() and dialog.created_id:self.generated_quote(dialog.created_id)
        self.refresh_pending_tasks()
    def refresh_invoices(self,*args):
        rows=self.store.all(Invoice);history=self.store.corrections();corrections={x['replacement_id']:x for x in history};originals={x['original_id']:x for x in history}
        for row in rows:
            correction=corrections.get(row['id']);older=originals.get(row['id'])
            row['document_state']=('Sustituida' if older and older['status']=='Aplicada' else ('Original; corrección pendiente' if older else ('Corregida '+correction['status'].lower() if correction else ('Vigente' if row['active'] else 'Excluida'))))
            row['corrects']=correction['original_uuid'] if correction else '';row['correction_state']=correction['status'] if correction else ''
        fill(self.invoices,self.filtered(rows,self.invoice_search.text()),['id','date','kind','direction','document_state','uuid','issuer_name','receiver_name','currency','method','subtotal','vat','withheld_isr','withheld_vat','total','order_id','active','creditable','corrects','correction_state'])
        self.invoices.setColumnWidth(4,230);self.invoices.setColumnWidth(5,300)
    def refresh_catalogs(self,*args):
        fill(self.clients,self.filtered(self.store.all(Client),self.client_search.text()),['id','name','kind','rfc','postal_code','regime','use_cfdi','phone','email','contact','active'])
        fill(self.products,self.filtered(self.store.all(Product),self.product_search.text()),['id','sku','name','description','category','unit','price','cost','vat_rate','active','sat_code','sat_unit'])
    def refresh_expenses(self,*args):
        fill(self.expenses,self.filtered(self.store.all(Expense),self.expense_search.text()),['id','date','kind','category','concept','supplier','amount','order_id','invoice_id','active','notes'])
    def refresh_payments(self,*args):
        rows=self.store.all(Payment);invoices={i['id']:i for i in self.store.all(Invoice)};orders={o['id']:o for o in self.store.orders()}
        from collections import Counter
        document_counts=Counter(d['payment_id'] for d in self.store.all(PaymentDocument) if d['active'])
        for row in rows:
            invoice=invoices.get(row['invoice_id']);order=orders.get(row['order_id'])
            row['documents']=document_counts[row['id']]
            row['kind']='Egreso' if invoice and invoice['direction']=='Recibida' else 'Ingreso'
            row['counterparty']=(invoice['issuer_name'] if row['kind']=='Egreso' else invoice['receiver_name']) if invoice else order['client'] if order else 'Sin identificar'
            row['concept']=order['concept'] if order else '; '.join(i.get('Descripcion','') for i in invoice['data'].get('items',[])) if invoice else row['notes']
            row['payment_status']='Anulado' if not row['active'] else 'Histórico: fecha pendiente' if not row['date'] else 'Confirmado'
        fill(self.payments,self.filtered(rows,self.receipt_search.text()),['id','date','kind','counterparty','concept','amount','payment_status','bank','movement','documents','invoice_id','order_id','source','complement_id','active','notes'])
        self.payments.setColumnWidth(3,250);self.payments.setColumnWidth(4,330);self.payments.setColumnWidth(6,195);self.payments.setColumnWidth(7,180);self.payments.setColumnWidth(8,220)
        self.refresh_calendar();self.receipt_selection_changed()
    def refresh_dashboard(self,*args):
        rows=[o for o in self.store.orders() if not o['state'].startswith('D.')]
        mxn=[o for o in rows if o['currency']=='MXN']
        collectible=[o for o in mxn if receivable_order(o)]
        overdue=[o for o in collectible if o['due_date'] and o['due_date']<today() and o['balance']>0]
        expenses=sum((e['amount'] for e in self.store.all(Expense) if e['active']),Decimal(0))
        for k,v in dict(quotes=len(self.store.all(Quote)),orders=len(rows),balance=cash(sum((o['balance'] for o in collectible),Decimal(0)),''),received=cash(sum((o['received'] for o in mxn),Decimal(0)),''),cost=cash(expenses,''),overdue=len(overdue)).items():self.kpi_labels[k].setText(str(v))
        self.kpi_labels['balance'].setToolTip('Excluye cotización generada, enviada y cancelada. Incluye Cotización por cobrar y demás operaciones confirmadas; solo MXN.')
        pending=sorted([o for o in rows if o['balance']>0],key=lambda o:o['due_date'] or '9999')
        for item in pending:
            item['next_step']=next_step(item)
            item['display_balance']=item['balance'] if receivable_order(item) else 'Propuesta; no suma'
        fill(self.dashboard,self.filtered(pending,self.dashboard_search.text()),['code','client','next_step','display_balance','currency','due_date','concept','state'])
        for column,width in enumerate([155,185,245,140,75,125,230,240]):self.dashboard.setColumnWidth(column,width)
    def refresh_config(self):
        issuer=self.store.settings('issuer');policy=self.store.settings('tax')
        policy['effective_from']=display_date(policy['effective_from']+'-01')
        self.config_text.setPlainText('\n'.join(f'{k}: {v}' for k,v in issuer.items())+'\n\nDatos: '+str(self.store.directory)+'\n\nPolítica fiscal RESICO PF\n'+display_dates_text(json.dumps(policy,ensure_ascii=False,indent=2))+'\n\nAcceso remoto pendiente: API con autenticación, PostgreSQL, roles, TLS y migraciones; ver docs/ARQUITECTURA.md.\nLos datos de esta versión son locales y no están cifrados en reposo.')
    @guarded
    def edit_catalog(self,model,edit=False):
        row=selected(self.clients if model==Client else self.products) if edit else None
        fields=client_fields(row) if model==Client else product_fields(row,self.store)
        save=self.store.save_client if model==Client else self.store.save_product
        help_text='Busca unidades por nombre o clave. Reutiliza una clave SAT del historial o escribe clave - descripción para añadir una nueva.' if model==Product else ''
        dialog=FormDialog(self,('Editar ' if edit else 'Nuevo ')+('cliente' if model==Client else 'producto'),fields,help_text,validator=lambda d:save(d,row['id'] if row else None))
        if dialog.exec():self.refresh_all()
    @guarded
    def new_quote(self):
        if not any(c['active'] for c in self.store.all(Client)):
            self.edit_catalog(Client)
        if not self.store.all(Client):return
        d=QuoteDialog(self,self.store)
        if d.exec():self.generated_quote(d.created_id)
        self.refresh_pending_tasks()
    @guarded
    def revise_quote(self,mode='edit'):
        q=selected(self.quotes);d=QuoteDialog(self,self.store,self.store.get(Quote,q['id']),activate_revision=True,flow_mode=mode)
        if d.exec():self.generated_quote(d.created_id)
        self.refresh_pending_tasks()
    @guarded
    def generated_quote(self,ident):
        q=self.store.get(Quote,ident);target=self.store.pdfs/(q['folio']+'.pdf')
        quote_pdf(q,target,self.base/'assets');self.refresh_all()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        self.statusBar().showMessage('Cotización guardada: '+str(target))
    @guarded
    def open_quote(self):
        self.generated_quote(selected(self.quotes)['id'])
    @guarded
    def edit_order(self):
        o=selected(self.orders)
        from .order_workflow_ui import OrderWorkflowDialog
        d=OrderWorkflowDialog(self,self.store,o)
        if d.exec():self.refresh_all()
    @guarded
    def open_tracking_map(self,order_id=None):
        from .tracking_map_ui import TrackingMapDialog
        dialog=TrackingMapDialog(self,None if isinstance(order_id,bool) else order_id);dialog.exec();dialog.deleteLater();self.refresh_all()

    @guarded
    def order_detail(self):
        o=selected(self.orders);events=self.store.history(o['id']);attachments=self.store.order_documents(o['id'])
        text='\n'.join(f'{e["created"]}  {e["action"]}\n{e["notes"]}\n' for e in events)
        d=QDialog(self);d.setWindowTitle('Bitácora '+o['code']);d.resize(900,650);l=QVBoxLayout(d)
        tabs=QTabWidget();l.addWidget(tabs,1)
        l.addWidget(button('Explorar mapa interactivo de esta orden · Archify',lambda:(d.accept(),self.open_tracking_map(o['id']))))
        graph=TimelineView(self.store.order_graph(o['id']));tabs.addTab(graph,'Línea del tiempo y ramas')
        box=QTextEdit();box.setReadOnly(True);box.setPlainText(display_dates_text(text));tabs.addTab(box,'Bitácora completa')
        l.addWidget(QLabel('Arrastra para desplazarte. Ctrl + rueda para zoom. Los nodos muestran el detalle al pasar el cursor.'))
        docs=table(['Archivo','Tipo','Fecha']);fill(docs,attachments,['name','kind','created']);l.addWidget(docs)
        l.addWidget(button('Abrir documento',lambda:self.open_attachment(docs)));l.addWidget(button('Cerrar',d.accept));d.exec()
    @guarded
    def open_attachment(self,t):
        a=selected(t);path=self.store.attachments/a['path']
        if not path.exists():raise ValueError('No se encuentra el archivo archivado.')
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    @guarded
    def attach_order(self):
        o=selected(self.orders);path,_=QFileDialog.getOpenFileName(self,'Adjuntar orden / entrega / evidencia','','Documentos (*.pdf *.xml *.zip *.png *.jpg *.txt *.csv *.ods *.xlsx)')
        if not path:return
        from .flow_logic import DOCUMENT_TYPES
        d=FormDialog(self,'Tipo de documento',[('kind','Tipo',['']+DOCUMENT_TYPES+['Orden de compra','Entrega','Portal factura','Portal complemento','Otros'],'')],validator=lambda v:required(v['kind'],'Tipo de documento'))
        if d.exec():
            if d.result_data['kind'] in DOCUMENT_TYPES:
                from .flow_ui import ClassifiedDocumentDialog
                dialog=ClassifiedDocumentDialog(self,self.store,o['id']);dialog.paths=[path];dialog.files_label.setText(Path(path).name);dialog.kind.setCurrentIndex(dialog.kind.findData(d.result_data['kind']))
                if dialog.exec():dialog.confirm_deliveries(self)
            else:self.store.attach(o['id'],path,d.result_data['kind'])
            self.refresh_all()
    def order_choices(self,optional=True):
        return ([('Sin operación',None)] if optional else [])+[(f'{o["code"]} | {o["client"]} | {o["concept"][:55]}',o['id']) for o in self.store.orders() if not o['state'].startswith('D.')]
    @guarded
    def group_quote(self):
        o=selected(self.orders);quotes=[q for q in self.store.all(Quote) if q['order_id']!=o['id']]
        d=FormDialog(self,'Agrupar en '+o['code'],[('quote_id','Cotización',[(q['folio']+' | '+q['client_snapshot']['name'],q['id']) for q in quotes],None)],
            'Agrupa la operación de origen completa, incluidas sus revisiones. Solo mismo cliente y moneda, sin movimientos.',validator=lambda data:self.store.link_quote(data['quote_id'],o['id']))
        if d.exec():self.refresh_all()
    @guarded
    def link_invoice(self):
        inv=selected(self.invoices)
        d=FormDialog(self,'Vincular factura',[('order_id','Operación',self.order_choices(False),inv['order_id'])],validator=lambda data:self.store.link_invoice(inv['id'],data['order_id']))
        if d.exec():
            self.refresh_all()
            if inv['kind']=='I':
                from .flow_ui import DeliveryComparisonDialog
                DeliveryComparisonDialog(self,self.store,d.result_data['order_id'],invoice_id=inv['id']).exec();self.refresh_all()
    @guarded
    def import_xmls(self):
        if self.worker and self.worker.isRunning():raise ValueError('Ya hay una importación en curso.')
        paths,_=QFileDialog.getOpenFileNames(self,'Importar facturas o complementos XML','','XML (*.xml *.XML)')
        if not paths:return
        from .cfdi import parse_cfdi
        from .flow_logic import DOCUMENT_TYPES
        declaration=FormDialog(self,'Declarar tipo de XML',[('kind','Tipo',['','Factura','Factura corregida','Complemento de pago','Complemento corregido','Nota de crédito (egreso)'],'')],validator=lambda v:required(v['kind'],'Tipo de XML'))
        if not declaration.exec():return
        kind=declaration.result_data['kind']
        if 'corregid' in kind.lower():
            choices=self.order_choices(optional=False)
            if not choices:raise ValueError('Registra primero la cotización del comprobante original.')
            original=FormDialog(self,'Operación de la refacturación',[('order_id','Cotización / grupo',choices,choices[0][1])])
            if original.exec():
                from .flow_ui import ClassifiedDocumentDialog
                dialog=ClassifiedDocumentDialog(self,self.store,original.result_data['order_id']);dialog.kind.setCurrentIndex(dialog.kind.findData(kind));dialog.paths=paths;dialog.files_label.setText('\n'.join(Path(p).name for p in paths))
                if dialog.exec():dialog.confirm_deliveries(self);self.refresh_all()
            return
        expected='P' if kind=='Complemento de pago' else 'E' if kind=='Nota de crédito (egreso)' else 'I'
        if any(parse_cfdi(p)['kind']!=expected for p in paths):raise ValueError('El tipo declarado no coincide con algún XML. Importa facturas y complementos en lotes separados.')
        self.statusBar().showMessage(f'Importando {len(paths)} XML…')
        self.worker=ImportThread(self.store,paths,self);self.worker.finished_result.connect(self.import_done);self.worker.start()
    def import_done(self,result):
        self.refresh_all();self.show_text('Resultado de importación','\n'.join(result));self.statusBar().showMessage('Importación terminada')
    @guarded
    def invoice_detail(self):
        inv=selected(self.invoices)
        self.show_text('Metadatos '+inv['uuid'],json.dumps(inv,ensure_ascii=False,indent=2,default=str))
    def show_text(self,title,text):
        d=QDialog(self);d.resize(900,650);d.setWindowTitle(title);l=QVBoxLayout(d);w=QTextEdit();w.setReadOnly(True);w.setPlainText(display_dates_text(text));l.addWidget(w);l.addWidget(button('Cerrar',d.accept));d.exec()
    @guarded
    def flags_invoice(self):
        i=selected(self.invoices)
        d=FormDialog(self,'Revisión administrativa del CFDI',[('active','Incluir CFDI activo','bool',i['active']),('creditable','IVA del gasto revisado como acreditable','bool',i['creditable']),('reason','Motivo / evidencia *','multiline','')],
            'La exclusión es local. No cancela la factura en SAT. Verifica el acreditamiento con el soporte fiscal.',validator=lambda data:self.store.invoice_flags(i['id'],**data))
        if d.exec():self.refresh_all()
    @guarded
    def apply_rep(self):
        i=selected(self.invoices);count=self.store.apply_rep(i['id']);self.refresh_all();QMessageBox.information(self,'Conciliación',f'{count} documento(s) aplicado(s). Los abonos coincidentes se reutilizan.')
    @guarded
    def invoice_payment(self):
        current=selected(self.invoices) if self.stack.currentWidget() is self.invoice_page else None
        if current and current['kind']=='I' and current['method']=='PUE' and current['direction']=='Emitida' and current['order_id']:
            from .order_workflow_ui import OrderWorkflowDialog
            dialog=OrderWorkflowDialog(self,self.store,self.store.get(Order,current['order_id']));dialog.tabs.setCurrentIndex(2)
            dialog.pue_invoice.setCurrentIndex(dialog.pue_invoice.findData(current['uuid']))
            if dialog.exec():self.refresh_all()
            return
        self.payment_form(current=current)
    @guarded
    def order_payment(self):self.payment_form(order=selected(self.orders))

    def refresh_calendar(self,*args):
        rows=self.store.payment_calendar()
        if not self.calendar_history.isChecked():rows=[r for r in rows if r['active']]
        rows=self.filtered(rows,self.receipt_search.text())
        if self.calendar_state.currentText()!='Todos':rows=[r for r in rows if r['state']==self.calendar_state.currentText()]
        fill(self.calendar,rows,['due_date','state','balance','client','code','sequence','amount','received','concept','label','revision','frequency','cancellation'])
        for index,width in enumerate([110,100,120,180,155,65,140,130,250]):self.calendar.setColumnWidth(index,width)
        active=[r for r in rows if r['active']]
        self.calendar_totals.setText(f'{len(active)} cuotas vigentes en esta vista · Pendiente: {cash(sum((r["balance"] for r in active),Decimal(0)))} · Vencido: {cash(sum((r["balance"] for r in active if r["state"]=="Vencida"),Decimal(0)))}. Los vencimientos no registran ingresos; captura el abono cuando lo recibas.')

    @guarded
    def order_plan(self):
        self.edit_payment_plan(selected(self.orders))

    def edit_payment_plan(self,order):
        if not self.store.payment_plan_eligible(order['id']):
            raise ValueError('El calendario requiere una operación activa en MXN sin facturas vinculadas. Selecciona «Sin comprobante fiscal» en Editar operación / estado.')
        from .payment_plan_ui import PaymentPlanDialog
        dialog=PaymentPlanDialog(self,self.store,order)
        if dialog.exec():
            self.refresh_all();self.nav.setCurrentRow(8);self.payment_tabs.setCurrentIndex(1)

    @guarded
    def new_payment_plan(self):
        orders=[o for o in self.store.orders() if self.store.payment_plan_eligible(o['id']) and o['balance']>0]
        if not orders:raise ValueError('No hay operaciones elegibles con saldo. Selecciona «Sin comprobante fiscal» al cotizar o en Seguimiento → Editar operación / estado.')
        d=FormDialog(self,'Elegir operación para calendario',[('order_id','Operación',[(f'{o["code"]} · {o["client"]} · {o["concept"]}',o['id']) for o in orders],orders[0]['id'])])
        if d.exec():self.edit_payment_plan(next(o for o in orders if o['id']==d.result_data['order_id']))

    @guarded
    def replace_payment_plan(self):
        row=selected(self.calendar);self.edit_payment_plan(next(o for o in self.store.orders() if o['id']==row['order_id']))

    @guarded
    def calendar_payment(self):
        row=selected(self.calendar)
        if not row['active']:raise ValueError('Este calendario está cancelado; selecciona uno vigente.')
        self.payment_form(order=next(o for o in self.store.orders() if o['id']==row['order_id']))

    @guarded
    def cancel_calendar(self):
        row=selected(self.calendar)
        d=FormDialog(self,'Cancelar calendario',[('reason','Motivo *','multiline','')],
            'Conserva las cuotas y los abonos recibidos en el historial.',
            validator=lambda v:self.store.cancel_payment_plan(row['plan_id'],v['reason']))
        if d.exec():self.refresh_all()

    def receipt_selection_changed(self):
        try:self.store.administrative_receipt(selected(self.payments)['id']);enabled=True
        except ValueError:enabled=False
        self.receipt_pdf_button.setEnabled(enabled)

    @guarded
    def open_payment_receipt(self,payment_id=None):
        ident=payment_id if payment_id is not None else selected(self.payments)['id']
        target=self.store.administrative_receipt_pdf(ident,self.base/'assets')
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        self.statusBar().showMessage('Recibo administrativo: '+str(target))

    def payment_form(self,current=None,order=None,due=None):
        invoices=[i for i in self.store.all(Invoice) if i['kind']=='I' and i['active'] and i['currency']=='MXN' and (not order or i['order_id']==order['id'])]
        orders=[o for o in self.store.orders() if o['currency']=='MXN']
        if not invoices and not orders:raise ValueError('Registre primero una cotización / operación o una factura para identificar el pago.')
        choices=[('Abono de operación (sin CFDI vinculado)',None)]+[(f'{i["direction"]} | {i["uuid"]} | {cash(i["total"])}',i['id']) for i in invoices]
        order_choices=[('Usar la operación de la factura',None)]+[(f'{o["code"]} · {o["client"]} · {o["concept"]}',o['id']) for o in orders]
        invoice_id=current['id'] if current and current['kind']=='I' else invoices[0]['id'] if order and invoices else None
        proof={};saved={}
        def save_payment(values):saved['id']=self.store.add_payment(values,proof.get('path'))
        fields=[('invoice_id','Factura / abono',choices,invoice_id),('order_id','Operación (si no hay CFDI)',order_choices,order['id'] if order else None),
            ('due_id','Fecha / productos a los que se aplica',[('Distribuir por fecha de vencimiento',None)],None),
            ('date','Fecha efectiva del movimiento','date',today()),('amount','Importe recibido / pagado MXN','number',''),
            ('bank','Medio de pago / banco * para recibo','text',''),('movement','Número de movimiento / referencia','text',''),('notes','Concepto / notas','multiline','')]
        d=FormDialog(self,'Recepción de cobros / pagos',fields,'Con modalidad «Sin comprobante fiscal» en la operación se genera un recibo administrativo PDF y se aplican los abonos al calendario. El medio de pago es obligatorio para ese recibo. El calendario es administrativo; los abonos sin CFDI requieren conciliación fiscal por separado.',validator=save_payment)
        def refresh_due_choices(*_):
            ident=d.widgets['invoice_id'].currentData();combo=d.widgets['due_id'];previous=combo.currentData()
            combo.blockSignals(True);combo.clear();combo.addItem('Distribuir por fecha de vencimiento',None)
            inv=next((i for i in invoices if i['id']==ident),None)
            if inv and inv['order_id']:
                for row in self.store.order_fulfillment(inv['order_id'])['dues']:
                    if row['invoice_id']==ident and row['balance']>0 and row['invoice_active']:
                        combo.addItem(f'{display_date(row["due_date"])} · {cash(row["balance"])} · '+(row['product_summary'] or 'Productos por relacionar'),row['id'])
            index=combo.findData(previous)
            if index>=0:combo.setCurrentIndex(index)
            combo.setEnabled(combo.count()>1);combo.blockSignals(False)
        d.widgets['invoice_id'].currentIndexChanged.connect(refresh_due_choices);refresh_due_choices()
        if due:
            index=d.widgets['due_id'].findData(due['id'])
            if index<0:raise ValueError('Este vencimiento cambió; actualiza el seguimiento antes de cobrar.')
            d.widgets['due_id'].setCurrentIndex(index);d.widgets['amount'].setText(str(due['balance']))
        label=QLabel('Comprobante pendiente (puede adjuntarse después)');label.setWordWrap(True)
        def pick():
            path,_=QFileDialog.getOpenFileName(d,'Comprobante de pago','','Comprobantes (*.pdf *.xml *.png *.jpg *.jpeg)')
            if path:proof['path']=path;label.setText(path)
        d.form.addRow(button('Seleccionar comprobante',pick));d.form.addRow(label)
        if order:d.widgets['order_id'].setEnabled(False)
        if d.exec():
            self.refresh_all()
            from .models import AdministrativeReceipt
            if any(r['payment_id']==saved['id'] for r in self.store.all(AdministrativeReceipt)):
                # Un fallo al abrir/generar el PDF nunca vuelve a registrar el pago.
                self.open_payment_receipt(saved['id'])

    @guarded
    def payment_detail(self):
        pay=selected(self.payments);dialog=QDialog(self);dialog.resize(1000,650);dialog.setWindowTitle('Recepción / comprobantes de pago '+str(pay['id']))
        layout=QVBoxLayout(dialog);label=QLabel(f'Fecha: {display_date(pay["date"])} · Importe: {cash(pay["amount"])} · Banco: {pay["bank"] or "Pendiente"}\nMovimiento: {pay["movement"] or "Pendiente"} · {"Vigente" if pay["active"] else "Anulado"}');label.setTextFormat(Qt.TextFormat.PlainText);label.setWordWrap(True);layout.addWidget(label)
        documents=table(['ID','Archivo','Tipo','Vigente','Fecha adjunto']);layout.addWidget(documents,1)
        def refresh():fill(documents,self.store.payment_documents(pay['id']),['id','name','kind','active','created'])
        @guarded
        def attach(_self):
            paths,_=QFileDialog.getOpenFileNames(dialog,'Adjuntar comprobantes','','Comprobantes (*.pdf *.xml *.png *.jpg *.jpeg)')
            errors=[]
            for path in paths:
                try:self.store.attach_payment_document(pay['id'],path)
                except ValueError as exc:errors.append(str(exc))
            refresh()
            if errors:QMessageBox.warning(dialog,'Revisar comprobantes','\n'.join(errors))
        @guarded
        def open_doc(_self):QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.payment_document_path(selected(documents)))))
        @guarded
        def exclude(_self):
            doc=selected(documents);d=FormDialog(dialog,'Excluir comprobante incorrecto',[('reason','Motivo *','multiline','')],validator=lambda v:self.store.exclude_payment_document(doc['id'],v['reason']))
            if d.exec():refresh()
        @guarded
        def bank_details(_self):
            current=self.store.get(Payment,pay['id'])
            d=FormDialog(dialog,'Completar datos bancarios',[('bank','Banco / medio','text',current['bank']),('movement','Movimiento / referencia','text',current['movement']),('reason','Fuente / motivo *','multiline','')],validator=lambda v:self.store.set_payment_bank(pay['id'],v['bank'],v['movement'],v['reason']))
            if d.exec():
                current=self.store.get(Payment,pay['id']);label.setText(f'Fecha: {display_date(current["date"])} · Importe: {cash(current["amount"])} · Banco: {current["bank"]}\nMovimiento: {current["movement"]}')
        row=QHBoxLayout();row.addWidget(button('Completar datos bancarios',lambda:bank_details(self)));row.addWidget(button('Adjuntar comprobantes',lambda:attach(self)));row.addWidget(button('Abrir',lambda:open_doc(self)));row.addWidget(button('Excluir incorrecto',lambda:exclude(self)));row.addStretch();row.addWidget(button('Cerrar',dialog.accept));layout.addLayout(row)
        refresh();dialog.exec();self.refresh_all()
    @guarded
    def void_payment(self):
        p=selected(self.payments)
        d=FormDialog(self,'Anular pago '+str(p['id']),[('reason','Motivo *','multiline','')],validator=lambda data:self.store.void_payment(p['id'],data['reason']))
        if d.exec():self.refresh_all()
    @guarded
    def edit_expense(self,edit=False):
        e=selected(self.expenses) if edit else {}
        d=ExpenseDialog(self,self.store,e,self.order_choices())
        if d.exec():self.refresh_all()
    @guarded
    def client_history(self):
        c=selected(self.clients);orders=[o for o in self.store.orders() if o['client_id']==c['id']]
        text=[]
        for o in orders:
            text.append(f'{o["code"]} | {o["folios"]}\n{o["concept"]}\n{o["state"]} | Total {cash(o["total"])} | Recibido {cash(o["received"])} | Saldo {cash(o["balance"])}\n')
            text.extend(f'  {e["created"]}: {e["action"]} - {e["notes"]}' for e in self.store.history(o['id']))
        self.show_text('Historial: '+c['name'],'\n'.join(text) or 'Este cliente aún no tiene operaciones.')
    @guarded
    def calculate(self):
        selected_period=period(self.month.text().strip());self.month.setText(display_date(selected_period+'-01'))
        result=monthly(self.store,selected_period,self.extra_income.text(),self.extra_vat.text());t=result['totals']
        bounds=result['period']
        self.analytics_summary.setText(f'Periodo: {display_date(bounds["start"])} al {display_date(bounds["end"])} · Presentación base: {display_date(bounds["due_base"])} (verificar facilidades)\n'
            f'Base cobrada: {cash(t["income"])}  ·  IVA cobrado: {cash(t["vat"])}  ·  IVA retenido: {cash(t["withheld_vat"])}  ·  IVA acreditable revisado: {cash(t["credit_vat"])}\n'
            f'IVA por pagar estimado: {cash(t["vat_due"])}  ·  IVA a favor estimado: {cash(t["vat_favor"])}\n'
            f'Tasa ISR: {t["isr_rate"]*100:g}%  ·  ISR bruto: {cash(t["isr_gross"])}  ·  ISR retenido: {cash(t["withheld_isr"])}  ·  ISR por pagar: {cash(t["isr_due"])}\n'
            f'Exceso de retención ISR a revisar: {cash(t["isr_retention_excess"])}  ·  Base anual registrada: {cash(t["annual_income"])}\n'
            f'Proyección al cierre: base {cash(t["forecast_income"])}  |  IVA neto {cash(t["forecast_vat"])}  |  ISR por pagar {cash(t["forecast_isr"])}\n'
            f'Gastos administrativos: {cash(t["paid_expenses"])}  ·  De ellos, inversiones: {cash(t["investment"])}')
        account=self.store.account_statement(self.month.text())
        fill(self.statement,account['rows'],['date','kind','concept','value','reference','source'])
        for row in range(self.statement.rowCount()):
            data=self.statement.item(row,0).data(Qt.ItemDataRole.UserRole)
            color=QColor('#1456bd' if data['kind']=='Ingreso' else '#c33434')
            for column in range(self.statement.columnCount()):self.statement.item(row,column).setForeground(color)
        self.statement.setColumnWidth(2,420)
        self.statement_totals.setText('Ingresos: '+cash(account['income'])+'   Egresos: '+cash(account['outflow'])+'   Balance: '+cash(account['balance']))
        fill(self.evidence,result['evidence'],['date','uuid','direction','amount','base','vat','withheld_isr','withheld_vat','source','invoice_date','method','complement_uuid'])
        documents=result['documents']
        self.fiscal_scope_label.setText(f'{display_date(bounds["start"])} a {display_date(bounds["end"])} · {sum(d["included"] for d in documents)} movimientos incluidos. PUE sin confirmación, complementos pendientes y documentos excluidos se identifican por separado; no crean cobros.')
        fill(self.fiscal_documents,documents,['date','state','uuid','direction','kind','method','amount','document_total','invoice_date','complement_uuid','reason'])
        self.fiscal_documents.setColumnWidth(1,235);self.fiscal_documents.setColumnWidth(2,300);self.fiscal_documents.setColumnWidth(10,600)
        from .fiscal_periods import month_period
        calendar=[month_period(f'{selected_period[:4]}-{m:02d}') for m in range(1,13)]
        fill(self.fiscal_calendar,calendar,['label','start','end','due_base'],sortable=False)
        for column,width in enumerate((180,125,125,245)):self.fiscal_calendar.setColumnWidth(column,width)
        self.fiscal_warnings.setPlainText('Periodo mensual: '+display_date(bounds['start'])+' al '+display_date(bounds['end'])+'\nPresentación base: '+display_date(bounds['due_base'])+'\n'+bounds['note']+'\n\n'+'\n'.join('• '+w for w in result['warnings'])+'\n\nFuente: '+result['policy']['source']+'\nPolítica inicial: '+display_date(result['policy']['verified_on'])+'\nPeriodos / anual RESICO: RMF 2026, reglas 3.13.7 y 3.13.8. Revisado '+display_date(result['reviewed_on'])+'\n'+RMF_SOURCE+'\n'+'\n'.join(k+': '+v for k,v in result['sources'].items()))
        from .tax_reconciliation import monthly_reconciliation
        self.monthly_report=monthly_reconciliation(self.store,result)
        fill(self.monthly_calculation,self.monthly_report['rows'],['concept','calculated','declared','difference','status','note'],sortable=False)
        for r,row in enumerate(self.monthly_report['rows']):
            for c in range(self.monthly_calculation.columnCount()):self.monthly_calculation.item(r,c).setToolTip(display_dates_text(row['note']))
            if row['difference'] is not None:self.monthly_calculation.item(r,3).setForeground(QColor('#b04141' if row['difference'] else '#047857'))
        for column,width in enumerate((205,105,125,110,170,700)):self.monthly_calculation.setColumnWidth(column,width)
        self.monthly_comparison_hint.setText(f'{display_date(bounds["start"])} a {display_date(bounds["end"])} · PPD: el mes lo determina el cobro, no la emisión de factura o REP. Declarado SAT conserva el importe del acuse de este periodo. Diferencia = cálculo local − declarado; pasa el cursor para ver la evidencia.')
        self.refresh_tax_sections(selected_period,result)
    @guarded
    def diagnose(self):
        rows=[dict(level=x,record=y,detail=z) for x,y,z in self.store.diagnostics()];fill(self.diagnostics,rows,['level','record','detail'])
        self.diagnostics.setColumnWidth(0,130);self.diagnostics.setColumnWidth(1,310)
    @guarded
    def normalize_data(self):
        count=self.store.normalize_clients();self.refresh_all();self.diagnose();QMessageBox.information(self,'Normalización',f'{count} RFC normalizados. No se modificaron XML.')
    @guarded
    def backup(self):
        target,_=QFileDialog.getSaveFileName(self,'Respaldo completo',str(self.base/'output'/('respaldo-'+display_date(today())+'.zip')),'ZIP (*.zip)')
        if target:self.store.backup(target);QMessageBox.information(self,'Respaldo','Base, cotizaciones y adjuntos guardados en:\n'+target)
    @guarded
    def edit_issuer(self):
        issuer=self.store.settings('issuer')
        labels=dict(name='Nombre comercial',legal_name='Razón social',rfc='RFC',regime='Régimen fiscal',postal_code='Código postal',address='Dirección',phone='Teléfono',email='Correo',contact='Cotizó / contacto')
        d=FormDialog(self,'Datos del emisor',[(k,labels[k],options(REGIMES) if k=='regime' else 'text',v) for k,v in issuer.items()],validator=self.store.set_issuer)
        if d.exec():self.refresh_all()
    @guarded
    def export(self,t):
        target,_=QFileDialog.getSaveFileName(self,'Exportar tabla',str(self.base/'output'/'exportacion.csv'),'CSV (*.csv)')
        if not target:return
        with open(target,'w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f);writer.writerow([t.horizontalHeaderItem(c).text() for c in range(t.columnCount())])
            for r in range(t.rowCount()):
                values=[t.item(r,c).text() if t.item(r,c) else '' for c in range(t.columnCount())]
                writer.writerow(["'"+v if v.startswith(('=','+','-','@')) else v for v in values])
        self.statusBar().showMessage('CSV exportado: '+target)
    @guarded
    def import_legacy(self):
        from .legacy import import_tracking
        path,_=QFileDialog.getOpenFileName(self,'Historial CSV (ver docs/seguimiento_inicial.csv)','','CSV (*.csv)')
        if path:
            count=import_tracking(self.store,path);self.refresh_all();QMessageBox.information(self,'Historial',f'{count} operaciones importadas. Datos fiscales requieren XML y conciliación.')
    def closeEvent(self,event):
        if hasattr(self,'timeline_board') and not self.timeline_board.shutdown():
            self.statusBar().showMessage('Archify está terminando el mapa. Vuelve a cerrar en unos segundos.',8000);event.ignore();return
        if self.google_calendar.busy():
            self.google_calendar.worker.requestInterruption()
            self.statusBar().showMessage('Terminando la conexión con Google. Espera unos segundos y vuelve a cerrar.',10000)
            event.ignore();return
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self,'Importación','Espera a que termine la importación antes de cerrar.');event.ignore();return
        event.accept()

    @guarded
    def accept_quote(self):
        self.store.accept_quote(selected(self.quotes)['id']);self.refresh_all()

    @guarded
    def link_payment(self):
        p=selected(self.payments)
        choices=[(i['uuid'],i['id']) for i in self.store.all(Invoice) if i['direction']=='Emitida' and i['kind']=='I' and i['active']]
        d=FormDialog(self,'Vincular abono sin factura',[('invoice_id','CFDI',choices,None)],validator=lambda data:self.store.link_payment(p['id'],data['invoice_id']))
        if d.exec():self.refresh_all()

    def suppliers_page(self):
        l=self.page('Proveedores','Teléfonos, correos y dirección. Selecciona estos proveedores al registrar gastos o inversiones.')
        self.supplier_search=self.toolbar(l,[('Nuevo proveedor',self.edit_supplier),('Editar proveedor',lambda:self.edit_supplier(True)),('Exportar CSV',lambda:self.export(self.suppliers))],True)
        self.supplier_search.textChanged.connect(self.refresh_suppliers)
        self.suppliers=table(['ID','Nombre / razón social','RFC','Teléfono(s)','Correo(s)','Dirección','Activo','Notas']);l.addWidget(self.suppliers,1)
        self.suppliers.doubleClicked.connect(lambda _:self.edit_supplier(True))
    def refresh_suppliers(self,*args):
        fill(self.suppliers,self.filtered(self.store.all(Supplier),self.supplier_search.text()),['id','name','rfc','phone','email','address','active','notes'])
    @guarded
    def edit_supplier(self,edit=False):
        row=selected(self.suppliers) if edit else {}
        d=FormDialog(self,'Editar proveedor' if edit else 'Registrar proveedor',supplier_fields(row),validator=lambda data:self.store.save_supplier(data,row.get('id')))
        if d.exec():self.refresh_all()

    @guarded
    def invoice_folio(self):
        from .filedialogs import LibraryDialog
        picker=LibraryDialog(self,self.store)
        if picker.exec():
            result=self.store.import_bundle(picker.bundle);self.refresh_all()
            self.statusBar().showMessage('Folio relacionado: '+picker.bundle['folio']+f" · {result['files_added']} archivo(s) nuevos")
    @guarded
    def order_folio(self):
        from .filedialogs import LibraryDialog
        order=selected(self.orders);picker=LibraryDialog(self,self.store)
        if picker.exec():self.store.import_bundle(picker.bundle,order['id']);self.refresh_all()
    @guarded
    def new_correction(self):
        from .filedialogs import CorrectionDialog
        original=selected(self.invoices);dialog=CorrectionDialog(self,self.store,original)
        if dialog.exec():self.refresh_all()
    @guarded
    def view_invoice_files(self):
        invoice=selected(self.invoices);rows=self.store.invoice_documents(invoice['id'])
        d=QDialog(self);d.setWindowTitle('PDF/XML/ZIP · '+invoice['uuid']);d.resize(950,500);l=QVBoxLayout(d)
        docs=table(['Archivo','Tipo','Fecha','Origen']);fill(docs,rows,['name','kind','created','origin']);docs.setColumnWidth(0,350);l.addWidget(docs,1)
        l.addWidget(button('Abrir documento',lambda:self.open_attachment(docs)));l.addWidget(button('Cerrar',d.accept));d.exec()
    @guarded
    def view_corrections(self):
        d=QDialog(self);d.setWindowTitle('Facturas y complementos corregidos');d.resize(1180,650);l=QVBoxLayout(d)
        hint=QLabel('El original permanece archivado. Aplicar modifica únicamente los registros administrativos; confirma cargas en portal y cancelaciones SAT por separado.');hint.setWordWrap(True);l.addWidget(hint)
        rows=table(['ID','Tipo','Original','Corregido','Estado','Fecha registro','Fecha aplicación','Relación','Motivo']);l.addWidget(rows,1)
        def refresh():fill(rows,self.store.corrections(),['id','kind','original_uuid','replacement_uuid','status','created','applied','relation','reason'])
        def apply():
            try:
                correction=selected(rows)
                form=FormDialog(d,'Aplicar sustitución',[('transfer','Conservar cobros/pagos de la factura','bool',True)],
                    'La corrección de complemento reemplaza sus pagos aplicados. La corrección de factura conserva el dinero confirmado y deja los complementos anteriores para revisión.',
                    validator=lambda data:self.store.apply_correction(correction['id'],data['transfer']))
                if form.exec():refresh();self.refresh_all()
            except Exception as exc:QMessageBox.warning(d,'Revisar corrección',str(exc))
        refresh();l.addWidget(button('Aplicar corrección seleccionada',apply,True));l.addWidget(button('Cerrar',d.accept));d.exec()

class ExpenseDialog(FormDialog):
    def __init__(self,parent,store,expense,order_choices):
        self.store=store;self.expense=expense;self.paths=[];self.library_bundle=None
        invoices=[i for i in store.all(Invoice) if i['direction']=='Recibida' and i['kind']=='I' and i['active']]
        suppliers=[s for s in store.all(Supplier) if s['active']]
        existing_docs=[a for a in store.all(ExpenseAttachment) if a['expense_id']==expense.get('id')]
        fields=[('date','Fecha de salida','date',expense.get('date',today())),('kind','Tipo',['Gasto','Inversión'],expense.get('kind','Gasto')),
            ('category','Categoría',EXPENSE_CATEGORIES,expense.get('category','Adquisición de mercancía')),
            ('concept','Concepto *','multiline',expense.get('concept','')),
            ('supplier_id','Proveedor (busca nombre)',[('Sin proveedor',None)]+[(s['name']+' | '+s['phone'],s['id']) for s in suppliers],expense.get('supplier_id')),
            ('amount','Importe MXN','number',expense.get('amount','')),('order_id','Operación',order_choices,expense.get('order_id')),
            ('invoice_mode','CFDI recibido',[('Sin CFDI','none'),('Adjuntar CFDI','attach')],'attach' if expense.get('invoice_id') or existing_docs else 'none'),
            ('invoice_id','XML ya registrado',[('Seleccionar XML registrado (opcional)',None)]+[(i['uuid'],i['id']) for i in invoices],expense.get('invoice_id')),
            ('notes','Notas','multiline',expense.get('notes','')),('active','Activo','bool',expense.get('active',True))]
        super().__init__(parent,'Gasto / inversión',fields,
            'Adjunta PDF y/o XML. El XML se importa al guardar el gasto. Un PDF conserva la evidencia y no aporta impuestos automáticamente.',validator=self.persist)
        self.resize(720,830)
        self.new_supplier_button=button('Registrar proveedor desde aquí',self.new_supplier);self.form.addRow('Catálogo',self.new_supplier_button)
        self.files_area=QWidget();files_layout=QVBoxLayout(self.files_area);files_layout.setContentsMargins(0,0,0,0)
        files_layout.addWidget(button('Seleccionar folio de carpeta (PDF/XML/ZIP)',self.choose_folio,True))
        files_layout.addWidget(button('Adjuntar PDF / XML de factura',self.choose_files))
        files_layout.addWidget(button('Quitar archivos nuevos',self.clear_files))
        self.files_label=QLabel('Ningún archivo nuevo seleccionado');self.files_label.setWordWrap(True);files_layout.addWidget(self.files_label)
        self.form.addRow('Adjuntos de factura',self.files_area)
        self.docs=table(['Archivo archivado','Tipo','Fecha']);fill(self.docs,existing_docs,['name','kind','created']);self.docs.setMaximumHeight(145)
        self.form.addRow('Documentos guardados',self.docs);self.open_button=button('Abrir documento guardado',self.open_saved);self.form.addRow('',self.open_button)
        self.widgets['invoice_mode'].currentIndexChanged.connect(self.toggle_documents);self.toggle_documents()
    def toggle_documents(self,*args):
        enabled=self.widgets['invoice_mode'].currentData()=='attach'
        self.widgets['invoice_id'].setEnabled(enabled);self.files_area.setEnabled(enabled)
    @guarded
    def choose_files(self):
        paths,_=QFileDialog.getOpenFileNames(self,'Adjuntar factura PDF y/o XML','','Facturas (*.pdf *.xml *.PDF *.XML)')
        self.paths=list(dict.fromkeys(self.paths+paths));self.files_label.setText('\n'.join(Path(p).name for p in self.paths) or 'Ningún archivo nuevo seleccionado')
    @guarded
    def new_supplier(self):
        result={}
        def save(data):result['id']=self.store.save_supplier(data)
        d=FormDialog(self,'Registrar proveedor',supplier_fields(),validator=save)
        if d.exec():
            supplier=self.store.get(Supplier,result['id']);combo=self.widgets['supplier_id']
            combo.addItem(supplier['name']+' | '+supplier['phone'],supplier['id']);combo.setCurrentIndex(combo.count()-1)
    @guarded
    def open_saved(self):
        item=selected(self.docs);path=self.store.attachments/item['path']
        if not path.exists():raise ValueError('Documento archivado faltante.')
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    def persist(self,data):
        data=dict(data);mode=data.pop('invoice_mode')
        if mode=='none':
            data['invoice_id']=None
            if self.paths or self.library_bundle:raise ValueError('Elige Adjuntar CFDI para guardar los archivos seleccionados.')
        elif not self.paths and not self.library_bundle and not data.get('invoice_id') and not self.docs.rowCount():
            raise ValueError('Adjunta un PDF/XML o selecciona un XML registrado.')
        if self.library_bundle:self.store.save_expense_bundle(data,self.expense.get('id'),self.library_bundle,self.paths)
        else:self.store.save_expense(data,self.expense.get('id'),documents=self.paths)

    @guarded
    def choose_folio(self):
        from .filedialogs import LibraryDialog
        picker=LibraryDialog(self,self.store,kinds={'I'},direction='Recibida')
        if picker.exec():
            self.library_bundle=picker.bundle
            self.widgets['invoice_mode'].setCurrentIndex(1)
            matching=next((i for i in self.store.all(Invoice) if i['uuid']==picker.bundle['uuid']),None)
            index=self.widgets['invoice_id'].findData(matching['id'] if matching else None)
            self.widgets['invoice_id'].setCurrentIndex(index if index>=0 else 0)
            self.files_label.setText('Folio: '+picker.bundle['folio']+' · '+picker.bundle['formats'])
    def clear_files(self):
        self.paths=[];self.library_bundle=None;self.files_label.setText('Ningún archivo nuevo seleccionado')
