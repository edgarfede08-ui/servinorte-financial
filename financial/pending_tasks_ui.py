"""Barra inferior de pendientes y panel que navega al dato que necesita atención."""
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDockWidget,QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QLineEdit,QListWidget,QListWidgetItem,QLabel,QPushButton
from .pending_tasks import pending_tasks
from .validation import display_dates_text
from .service import normalize


class PendingTasksDock(QDockWidget):
    def __init__(self,host):
        super().__init__('Pendientes de trabajo',host);self.host=host;self.rows=[];self.setObjectName('pendingTasksDock')
        self.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable|QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        body=QWidget();layout=QVBoxLayout(body);layout.setContentsMargins(7,4,7,5);bar=QHBoxLayout()
        self.category=QComboBox();self.category.addItems(['Todos','Cotizaciones','Entregas','Facturas','Cobros','Complementos']);bar.addWidget(self.category)
        self.search=QLineEdit();self.search.setPlaceholderText('Buscar orden, cliente, borrador o folio…');self.search.setClearButtonEnabled(True);bar.addWidget(self.search,1)
        self.info=QLabel();bar.addWidget(self.info);layout.addLayout(bar)
        self.list=QListWidget();self.list.setObjectName('searchResults');self.list.setMinimumHeight(75);layout.addWidget(self.list,1)
        from .ui import button
        bar=QHBoxLayout();bar.addWidget(button('Abrir pendiente',self.open_current,True));bar.addWidget(button('Descartar borrador',self.discard));bar.addStretch();bar.addWidget(button('Actualizar',self.refresh));layout.addLayout(bar)
        self.setWidget(body);self.resize(950,230);self.category.currentTextChanged.connect(self.filter);self.search.textChanged.connect(self.filter)
        self.list.itemActivated.connect(lambda _:self.open_current())
    def refresh(self):
        self.rows=pending_tasks(self.host.store);self.host.pending_button.setText(f'Pendientes · {len(self.rows)}');self.filter()
    def filter(self,*_):
        current=self.list.currentItem();selected=current.data(Qt.ItemDataRole.UserRole)['id'] if current else None
        self.list.clear();tokens=normalize(self.search.text()).split();category=self.category.currentText()
        for task in self.rows:
            if category!='Todos' and task['category']!=category:continue
            if not all(t in normalize(task['title']+' '+task['detail']) for t in tokens):continue
            item=QListWidgetItem(task['category']+' · '+task['title']+'\n'+display_dates_text(task['detail']));item.setData(Qt.ItemDataRole.UserRole,task)
            item.setToolTip(display_dates_text(task['detail']));self.list.addItem(item)
            if task['id']==selected:self.list.setCurrentItem(item)
        if self.list.currentRow()<0 and self.list.count():self.list.setCurrentRow(0)
        self.info.setText(f'{self.list.count()} de {len(self.rows)}')
    def open_current(self):
        item=self.list.currentItem()
        if not item:return
        task=item.data(Qt.ItemDataRole.UserRole);self.hide()
        if task['action']=='draft':self.host.resume_quote_draft(task['draft_id'])
        elif task['action']=='flow_audit':
            from .flow_ui import FlowAuditDialog
            FlowAuditDialog(self.host,self.host.store).exec();self.host.refresh_all()
        elif task['action']=='delivery_compare':
            from .flow_ui import DeliveryComparisonDialog
            DeliveryComparisonDialog(self.host,self.host.store,task['order_id'],invoice_id=task['invoice_id']).exec();self.host.refresh_all()
        elif task['action']=='fulfillment':self.host.open_fulfillment(task['order_id'],task['tab'],task.get('invoice_id'))
        elif task['action']=='quote':self.host.open_search_result(dict(page=1,ident=task['quote_id'],query=''))
        else:self.host.open_search_result(dict(page=2,ident=task['order_id'],query=''))
    def discard(self):
        item=self.list.currentItem()
        if not item:return
        task=item.data(Qt.ItemDataRole.UserRole)
        from .ui import FormDialog
        if task['action']!='draft':
            self.host.statusBar().showMessage('Este pendiente se resuelve al completar su registro de origen.',7000);return
        dialog=FormDialog(self,'Descartar borrador',[('reason','Motivo *','multiline','')],validator=lambda v:self.host.store.discard_quote_draft(task['draft_id'],v['reason']))
        if dialog.exec():self.refresh()


def install_pending_tasks(host):
    host.pending_button=QPushButton('Pendientes');host.pending_button.setObjectName('primary');host.pending_button.setToolTip('Borradores, entregas, facturas, cobros y complementos pendientes. No descarta datos automáticamente.')
    host.pending_button.setStyleSheet('font-size:8pt;padding:1px 8px;');host.pending_button.setMaximumHeight(20)
    host.statusBar().addPermanentWidget(host.pending_button)
    host.pending_tasks=PendingTasksDock(host);host.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea,host.pending_tasks);host.pending_tasks.hide()
    def toggle():
        host.pending_tasks.refresh();host.pending_tasks.setVisible(not host.pending_tasks.isVisible())
        if host.pending_tasks.isVisible():host.resizeDocks([host.pending_tasks],[220],Qt.Orientation.Vertical)
    host.pending_button.clicked.connect(toggle)
    host.pending_timer=QTimer(host);host.pending_timer.setInterval(30000);host.pending_timer.timeout.connect(lambda:host.refresh_pending_tasks() if host.isVisible() else None);host.pending_timer.start()
