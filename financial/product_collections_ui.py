"""Selector de mercancía efectivamente recibida para una fecha de cobro."""
from decimal import Decimal as D
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QTableWidgetItem
from .compact_widgets import AdaptiveDialog
from .validation import number,display_date


def product_label(products):
    return '; '.join(f'{p["quantity"]} · recepción / partida #{p["delivery_line_id"]}' for p in products) or 'Sin productos relacionados'


class DueProductsDialog(AdaptiveDialog):
    def __init__(self,parent,data,products):
        super().__init__(parent)
        from .ui import table,fill,button
        self.products=None;self.entries=[];self.setWindowTitle('Productos recibidos de esta fecha de pago');self.resize(1000,570)
        layout=QVBoxLayout(self)
        hint=QLabel('Indica la cantidad de cada recepción que corresponde a este vencimiento (0 = no incluir). Solo aparecen entregas registradas. Un producto financiado puede figurar en varias fechas; esto no vuelve a entregar ni a facturar mercancía.');hint.setWordWrap(True);layout.addWidget(hint)
        self.rows=table(['Producto recibido','Unidad','Recepción','Fecha recibida','Cantidad recibida','Cantidad relacionada'])
        rows=[];chosen={p['delivery_line_id']:p for p in products}
        for batch in data['deliveries']:
            if not batch['active']:continue
            for line in batch['items']:
                rows.append(dict(line,id=line['id'],name=line['snapshot']['name'],unit=line['snapshot'].get('unit',''),
                    delivery_id=batch['id'],date=display_date(batch['date'])))
        fill(self.rows,rows,['name','unit','delivery_id','date','quantity','choice'],sortable=False)
        for index,row in enumerate(rows):
            edit=QLineEdit(str(chosen.get(row['id'],{}).get('quantity','0')));self.rows.setCellWidget(index,5,edit);self.entries.append((row,edit))
        for col,width in enumerate((290,105,85,125,125,155)):self.rows.setColumnWidth(col,width)
        layout.addWidget(self.rows,1)
        self.error=QLabel();self.error.setWordWrap(True);self.error.setStyleSheet('color:#a32630');layout.addWidget(self.error)
        note=QLabel('Al guardar los vencimientos confirmas que estos productos corresponden a la factura elegida. La recepción quedará vinculada a ese XML; verifica sus conceptos.');note.setWordWrap(True);layout.addWidget(note)
        bar=QHBoxLayout();bar.addWidget(button('Quitar todas las referencias',self.clear));bar.addStretch();bar.addWidget(button('Cancelar',self.reject));bar.addWidget(button('Usar productos seleccionados',self.save,True));layout.addLayout(bar)
    def clear(self):
        for _,edit in self.entries:edit.setText('0')
    def save(self):
        try:
            products=[]
            for row,edit in self.entries:
                qty=number(edit.text(),'Cantidad relacionada')
                if qty>D(row['quantity']):raise ValueError('La cantidad relacionada excede lo recibido: '+row['name'])
                if qty!=qty.quantize(D('.0001')):raise ValueError('Use como máximo cuatro decimales.')
                if qty:products.append(dict(delivery_line_id=row['id'],quantity=str(qty)))
            self.products=products;self.accept()
        except Exception as exc:self.error.setText(str(exc))
