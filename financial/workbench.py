"""Ayuda y búsqueda del escritorio. Navegar no modifica movimientos ni estados."""
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QShortcut,QKeySequence
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QListWidget,
    QListWidgetItem,QScrollArea,QWidget,QFrame,QPushButton,QApplication)
from .models import Client,Product,Supplier,Quote,Invoice,AdministrativeReceipt
from .service import normalize
from .validation import display_dates_text
from .compact_widgets import AdaptiveDialog
from .status_colors import LEGEND

SECTIONS=['Inicio','Cotizador','Seguimiento','Facturas y XML','Clientes','Productos','Proveedores',
          'Gastos e inversiones','Cobros y pagos','Estadísticas y RESICO','Diagnóstico','Configuración']
GUIDES=[
 [('Prepara tu catálogo','Registra clientes y productos una sola vez; después búscalos al cotizar.',4),
  ('Cotiza y da seguimiento','Genera el PDF, registra el envío y conserva cada revisión de la operación.',1),
  ('Registra dinero y documentos','Adjunta tus archivos, confirma abonos y revisa impuestos y pendientes.',8)],
 [('Elige cliente y productos','Busca por nombre, RFC o teléfono. Reutiliza partidas desde Buscar partida anterior sin catálogo; cada una conserva precio, moneda, unidad y clave SAT.',4),
  ('Revisa las condiciones','Confirma fechas, moneda, modalidad de comprobante, impuestos y términos de pago.',None),
  ('Guarda y continúa','Guardar genera el PDF. Registra el envío en Seguimiento. Crear revisión conserva el original; Usar cotización adopta el nuevo total.',2)],
 [('Identifica la operación','Busca cliente, orden, requisición o fecha y selecciona la fila antes de actuar.',None),
  ('Completa las etapas','Editar operación / estado incluye Documentos y conciliación: busca folios registrados o adjunta XML/PDF/ZIP sin salir de Seguimiento.',None),
  ('Cobra y concilia','En Pago inmediato / PUE confirma efectivo u otro medio con su fecha real, sin exigir comprobante bancario. Para PPD reutiliza cobros en Documentos y conciliación. Para cuotas administrativas, elige Sin comprobante fiscal.',8)],
 [('Importa tus documentos','Selecciona un folio de la carpeta o importa el XML. PDF, XML y ZIP del mismo folio se relacionan.',None),
  ('Vincula la operación','Enlaza la factura con su orden. Para conciliar usa Aplicar complemento o Documentos y conciliación dentro de Seguimiento; adjuntar por sí solo no registra dinero.',2),
  ('Conserva las correcciones','Registra el documento corregido y revisa su sustitución; el original permanece en el historial.',None)],
 [('Busca antes de crear','Comprueba si el cliente ya existe por nombre, RFC o teléfono.',None),
  ('Completa su ficha','Registra contacto y datos fiscales disponibles. Los campos fiscales usan clave y nombre para facilitar la selección.',None),
  ('Consulta su historial','Selecciona al cliente y abre Historial para revisar cotizaciones, saldos y eventos.',None)],
 [('Mantén un catálogo reutilizable','Busca la clave o el nombre antes de añadir un producto o servicio.',None),
  ('Revisa precios y servicios','Confirma precio, costo e impuestos. Busca unidades desplegables y reutiliza claves SAT del historial; puedes escribir clave - descripción para una nueva.',None),
  ('Utiliza el visor de refacciones','Abre el visor o importa refacciones revisadas; confirma precios y datos antes de cotizar.',None)],
 [('Busca al proveedor','Evita duplicados por nombre o RFC.',None),
  ('Guarda su contacto','Completa teléfono, correo y dirección para reutilizarlos en tus gastos.',None),
  ('Registra la compra','Selecciona al proveedor desde Gastos e inversiones y adjunta su comprobante cuando lo tengas.',7)],
 [('Describe la salida','Indica fecha efectiva, categoría, concepto, proveedor e importe.',None),
  ('Relaciona documentos','Elige Sin CFDI o Adjuntar CFDI. Si corresponde, vincula la operación y el XML recibido.',None),
  ('Revisa el resultado','Consulta el estado de cuenta y verifica los pendientes de conciliación.',9)],
 [('Consulta el calendario visual','El botón lateral Calendario de actividad reúne pagos estimados, cargas de facturas, complementos y cobros. Filtra por tipo o cliente, selecciona un día y abre sus órdenes o archivos.',None),
  ('Captura el abono','Indica monto, fecha y medio de pago; puedes completar la evidencia bancaria después.',None),
  ('Emite y conserva evidencia','Sin comprobante fiscal genera recibo administrativo PDF. Reimprimir no duplica cobros. Anular requiere motivo y conserva historial.',None)],
 [('Selecciona el periodo','Escribe una fecha del mes en DD-MM-YYYY. Análisis mensual → Cálculo y declaración muestra cifras, diferencias y explicación; pasa el cursor por una fila para leer su evidencia.',None),
  ('Documenta tus declaraciones','Usa Adjuntar declaración mensual/anual o Adjuntar carpeta de acuses. Se identifican periodos por el contenido y se conservan las complementarias. El acuse no confirma pago bancario.',None),
  ('Revisa antes de cerrar','Consulta Análisis anual e Inconsistencias. Las estimaciones y los documentos oficiales se conservan por separado.',None)],
 [('Protege la información','Crea un respaldo antes de reparar o normalizar datos.',11),
  ('Ejecuta el escaneo','Verificar datos revisa relaciones SQL, archivos y pendientes de conciliación.',None),
  ('Atiende la acción indicada','Corrige desde la sección correspondiente; conserva XML y documentos originales.',None)],
 [('Revisa al emisor','Confirma los datos del negocio que aparecerán en documentos nuevos.',None),
  ('Crea un respaldo completo','El ZIP incluye base SQL, adjuntos, cotizaciones y recibos. Guárdalo fuera de data.',None),
  ('Consulta tus archivos','Abre la carpeta de datos o el manual. El acceso remoto y los permisos de servidor siguen pendientes.',None)]
]


def search_entries(store,text):
    needle=normalize(text).strip();tokens=needle.split()
    entries=[dict(kind='Sección',title=name,detail='Abrir sección',page=i,ident=None,query='') for i,name in enumerate(SECTIONS)]
    if len(needle)>=2:
        specs=[(Client,'Cliente',4,'name',('name','rfc','phone','email')),
               (Quote,'Cotización',1,'folio',('folio','date','client_snapshot')),
               (Invoice,'CFDI',3,'uuid',('uuid','folio','issuer_name','receiver_name','date')),
               (Product,'Producto',5,'sku',('sku','name','description','sat_code','sat_description','sat_unit','unit')),
               (Supplier,'Proveedor',6,'name',('name','rfc','phone','email'))]
        for model,kind,page,key,fields in specs:
            for row in store.all(model):
                detail=' · '.join(str(row.get(k,'')) for k in fields if not isinstance(row.get(k),dict))
                if model is Quote:detail+=' · '+row['client_snapshot'].get('name','')
                haystack=normalize(display_dates_text(detail)+' '+detail)
                if all(token in haystack for token in tokens):
                    entries.append(dict(kind=kind,title=str(row.get('name') or row[key]),detail=display_dates_text(detail),page=page,ident=row['id'],query=str(row[key])))
        for row in store.orders():
            haystack=normalize(display_dates_text(' '.join(str(v) for v in row.values())))
            if all(token in haystack for token in tokens):
                entries.append(dict(kind='Operación',title=row['code'],detail=row['client']+' · '+row['concept'],page=2,ident=row['id'],query=row['code']))
        for row in store.all(AdministrativeReceipt):
            snap=row['snapshot'];detail=row['folio']+' · '+snap['client']['name']+' · '+snap['code']
            if all(token in normalize(detail) for token in tokens):
                entries.append(dict(kind='Recibo',title=row['folio'],detail=detail,page=8,ident=row['payment_id'],query=''))
        from .quote_history import quote_item_history
        for row in quote_item_history(store,text):
            detail=' · '.join(str(row[k] or 'Por confirmar') for k in ('sku','sat_code','sat_description','unit_label','price','currency','client'))
            entries.append(dict(kind='Partida sin catálogo',title=row['name']+' · '+row['folio'],detail=detail,page=1,ident=row['quote_id'],query=row['folio'],history_id=row['id']))
    return [entry for entry in entries if entry['kind']!='Sección' or not tokens or all(t in normalize(entry['title']) for t in tokens)][:80]


def next_step(order):
    state=order['state']
    if state.startswith('D.'):return 'Operación cancelada'
    if state.startswith('0.'):return 'Registrar envío de cotización'
    if order.get('requires_po') and not order.get('document_code'):return 'Registrar orden de compra'
    if state.startswith(('1.','2.','A.')):return 'Revisar pedido y entrega'
    if order.get('fiscal_mode')=='Sin comprobante fiscal':
        return 'Registrar abono / revisar cuotas' if order['balance'] else 'Consultar recibos e historial'
    if not order.get('invoice_uuids'):return 'Adjuntar factura / revisar modalidad'
    if order['balance']:return 'Registrar cobro pendiente'
    return 'Revisar complemento e historial'


class SearchDialog(AdaptiveDialog):
    def __init__(self,parent):
        super().__init__(parent);self.host=parent;self.chosen=None;self.setWindowTitle('Buscar en SERVINORTE');self.resize(780,520)
        layout=QVBoxLayout(self);self.search=QLineEdit();self.search.setClearButtonEnabled(True);self.search.setPlaceholderText('Cliente, RFC, teléfono, orden, cotización, UUID, producto o recibo…');layout.addWidget(self.search)
        self.results=QListWidget();self.results.setObjectName('searchResults');layout.addWidget(self.results,1)
        self.hint=QLabel('Escribe al menos 2 caracteres para buscar registros. Enter abre; Escape cancela.');self.hint.setWordWrap(True);layout.addWidget(self.hint)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(160);self.timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _:self.timer.start());self.search.returnPressed.connect(self.choose)
        self.results.itemActivated.connect(lambda _:self.choose());self.refresh()
        QTimer.singleShot(0,self.search.setFocus)
    def done(self,result):
        self.timer.stop();super().done(result)
    def refresh(self):
        self.results.clear()
        for entry in search_entries(self.host.store,self.search.text()):
            item=QListWidgetItem(entry['kind']+' · '+entry['title']+'\n'+entry['detail']);item.setData(Qt.ItemDataRole.UserRole,entry);item.setToolTip(entry['detail']);self.results.addItem(item)
        if self.results.count():self.results.setCurrentRow(0)
        self.hint.setText(f'{self.results.count()} coincidencias (máximo 80). Enter abre; Escape cancela.' if self.results.count() else 'Sin coincidencias. Prueba un folio, RFC, teléfono o nombre más corto.')
    def choose(self):
        if self.timer.isActive():self.timer.stop();self.refresh()
        item=self.results.currentItem()
        if item:self.chosen=item.data(Qt.ItemDataRole.UserRole);self.accept()


class WorkbenchMixin:
    def install_workbench(self):
        self.workbench_shortcuts=[]
        for keys,callback in [('F1',self.show_guide),('Ctrl+K',self.quick_search),('F5',self.refresh_all),('Ctrl+N',self.new_quote)]:
            shortcut=QShortcut(QKeySequence(keys),self);shortcut.activated.connect(callback);self.workbench_shortcuts.append(shortcut)

    def show_guide(self,index=None):
        if index is None and hasattr(self,'workspace_stack') and self.workspace_stack.currentWidget() is self.timeline_board:
            self.show_timeline_help();return
        from .ui import button
        index=self.nav.currentRow() if index is None else index
        dialog=AdaptiveDialog(self);dialog.setWindowTitle('Cómo usar · '+SECTIONS[index]);dialog.resize(760,580)
        layout=QVBoxLayout(dialog);title=QLabel(SECTIONS[index]+' · paso a paso');title.setObjectName('title');layout.addWidget(title)
        scroll=QScrollArea();scroll.setWidgetResizable(True);body=QWidget();steps=QVBoxLayout(body)
        for number,(heading,text,page) in enumerate(GUIDES[index],1):
            card=QFrame();card.setObjectName('guideCard');row=QHBoxLayout(card)
            badge=QLabel(str(number));badge.setObjectName('stepBadge');badge.setFixedSize(28,28);row.addWidget(badge,0,Qt.AlignmentFlag.AlignTop)
            content=QVBoxLayout();head=QLabel(heading);head.setStyleSheet('font-weight:bold;');description=QLabel(text);description.setWordWrap(True);content.addWidget(head);content.addWidget(description)
            if page is not None:
                def jump(target=page):dialog.accept();self.nav.setCurrentRow(target)
                content.addWidget(button('Ir a '+SECTIONS[page],jump),0,Qt.AlignmentFlag.AlignLeft)
            row.addLayout(content,1);steps.addWidget(card)
        legend=QLabel(LEGEND);legend.setWordWrap(True);steps.addWidget(legend)
        tip=QLabel('Atajos: Ctrl+K buscar · Ctrl+N cotizar · F5 actualizar · F1 ayuda.\nLos pasos orientan el trabajo; cada cambio y movimiento se confirma desde su formulario.');tip.setWordWrap(True);steps.addWidget(tip);steps.addStretch()
        scroll.setWidget(body);layout.addWidget(scroll,1);layout.addWidget(button('Entendido',dialog.accept));dialog.exec();dialog.deleteLater()

    def quick_search(self):
        dialog=SearchDialog(self)
        accepted=dialog.exec();chosen=dialog.chosen;dialog.deleteLater()
        if accepted and chosen:self.open_search_result(chosen)

    def open_search_result(self,entry):
        if hasattr(self,'workspace_stack'):self.workspace_stack.setCurrentWidget(self.stack)
        page=entry['page'];self.nav.setCurrentRow(page)
        if entry['ident'] is None:return
        mappings={1:(self.quotes,self.quote_search),2:(self.orders,self.order_search),3:(self.invoices,self.invoice_search),
                  4:(self.clients,self.client_search),5:(self.products,self.product_search),6:(self.suppliers,self.supplier_search),8:(self.payments,self.receipt_search)}
        target,search=mappings[page]
        if page==2:self.state_filter.setCurrentText('Todos')
        if page==8:self.payment_tabs.setCurrentIndex(0)
        search.setText(entry['query'])
        # Si el texto no cambia, la vista puede requerir una lectura actualizada.
        {1:self.refresh_quotes,2:self.refresh_orders,3:self.refresh_invoices,4:self.refresh_catalogs,5:self.refresh_catalogs,6:self.refresh_suppliers,8:self.refresh_payments}[page]()
        for row in range(target.rowCount()):
            data=target.item(row,0).data(Qt.ItemDataRole.UserRole)
            if data.get('id')==entry['ident']:
                target.selectRow(row);target.scrollToItem(target.item(row,0))
                if entry.get('history_id'):self.item_history(selected_id=entry['history_id'])
                return
        target.clearSelection();target.setCurrentCell(-1,-1)
        self.statusBar().showMessage('El registro ya no aparece en esta vista. Revisa el filtro o actualiza los datos.',8000)

    def dashboard_open(self):
        from .ui import selected
        if self.dashboard.currentRow()<0:
            self.statusBar().showMessage('Selecciona una operación de la tabla para continuar.',6000);return
        row=selected(self.dashboard);self.open_search_result(dict(page=2,ident=row['id'],query=row['code']))

    def dashboard_abono(self):
        from .ui import selected
        if self.dashboard.currentRow()<0:
            self.statusBar().showMessage('Selecciona una operación antes de registrar su abono.',6000);return
        self.payment_form(order=selected(self.dashboard))
