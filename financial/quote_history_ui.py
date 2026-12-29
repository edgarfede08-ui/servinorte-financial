"""Búsqueda y reutilización explícita de partidas fuera del catálogo."""
from copy import deepcopy
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QTextEdit,QSplitter
from .compact_widgets import AdaptiveDialog
from .quote_history import quote_item_history,item_properties


class ItemHistoryDialog(AdaptiveDialog):
    def __init__(self,parent,store,reuse=False,initial='',selected_id=None):
        super().__init__(parent);self.store=store;self.result_item=None;self.selected_id=selected_id
        self.setWindowTitle('Historial de partidas sin catálogo');self.resize(1120,700)
        from .ui import table,button
        layout=QVBoxLayout(self);hint=QLabel('Busca productos o servicios capturados sin guardarlos en el catálogo. Cada fila conserva la cotización, cliente, precio, unidad y datos SAT originales, incluidas revisiones y cancelaciones.');hint.setWordWrap(True);layout.addWidget(hint)
        self.search=QLineEdit();self.search.setClearButtonEnabled(True);self.search.setPlaceholderText('Nombre, referencia, clave SAT, unidad, cliente, fecha o cotización…');layout.addWidget(self.search)
        self.count=QLabel();layout.addWidget(self.count);split=QSplitter(Qt.Orientation.Vertical)
        self.rows=table(['Producto / servicio','Clave SAT','Unidad SAT','Unidad','Precio sin IVA','Moneda','Fecha','Cotización','Cliente','Referencia','Descripción','Revisión vigente','Cancelada'])
        split.addWidget(self.rows);self.details=QTextEdit();self.details.setReadOnly(True);self.details.setMinimumHeight(100);split.addWidget(self.details);split.setSizes([340,200]);layout.addWidget(split,1)
        actions=QHBoxLayout()
        if reuse:actions.addWidget(button('Usar esta partida en la cotización',self.use_item,True))
        actions.addStretch();actions.addWidget(button('Cerrar',self.reject));layout.addLayout(actions)
        self.rows.itemSelectionChanged.connect(self.show_details);self.search.textChanged.connect(self.refresh)
        self.search.setText(initial);self.refresh()
    def refresh(self,*_):
        from .ui import fill
        rows=quote_item_history(self.store,self.search.text())
        fill(self.rows,rows,['name','sat_code','unit_label','unit','price','currency','date','folio','client','sku','description','accepted','cancelled'])
        for col,width in enumerate((220,235,190,125,120,80,120,190,200,130,300)):self.rows.setColumnWidth(col,width)
        self.count.setText(f'{len(rows)} partidas históricas · los precios conservan su moneda y no se suman entre cotizaciones.')
        if self.selected_id:
            for r in range(self.rows.rowCount()):
                if self.rows.item(r,0).data(Qt.ItemDataRole.UserRole)['id']==self.selected_id:self.rows.selectRow(r);self.rows.scrollToItem(self.rows.item(r,0));break
            self.selected_id=None
        self.show_details()
    def current(self):
        cell=self.rows.item(self.rows.currentRow(),0)
        return cell.data(Qt.ItemDataRole.UserRole) if cell else None
    def show_details(self):
        row=self.current();self.details.setPlainText(item_properties(row) if row else 'Sin coincidencias. Solo aparecen partidas de cotizaciones guardadas que no tienen producto de catálogo vinculado.')
    def use_item(self):
        row=self.current()
        if row:
            item=deepcopy(row['item']);item['source_quote_folio']=row['folio']
            self.result_item=item;self.accept()
