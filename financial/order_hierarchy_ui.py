"""Captura de varias OC del cliente y relaciones con las entregas y facturas."""
from PySide6.QtWidgets import QVBoxLayout,QHBoxLayout,QLabel,QSplitter,QMessageBox,QFileDialog
from PySide6.QtCore import Qt,QUrl
from PySide6.QtGui import QDesktopServices
from .compact_widgets import AdaptiveDialog
from .models import Quote


class CustomerPOManager(AdaptiveDialog):
    def __init__(self,parent,store,order_id):
        super().__init__(parent);self.store=store;self.order_id=order_id;self.setWindowTitle('Órdenes de compra del cliente');self.resize(1100,690)
        from .ui import table,button
        layout=QVBoxLayout(self);hint=QLabel('Una cotización interna puede recibir varias OC del cliente. Cada entrega y factura conserva su relación. Las OC históricas siguen disponibles sin inventar fechas de emisión.');hint.setWordWrap(True);layout.addWidget(hint)
        row=QHBoxLayout()
        for label,action in [('Nueva OC',self.new),('Editar',self.edit),('Adjuntar documento',self.attach),('Abrir documento',self.open_document),('Anular OC',self.void)]:row.addWidget(button(label,lambda fn=action:self.run(fn)))
        row.addStretch();layout.addLayout(row);split=QSplitter(Qt.Orientation.Vertical)
        self.pos=table(['OC del cliente','Requisición','Fecha emisión','Cotización','Estado','Archivos','Notas']);split.addWidget(self.pos)
        self.deliveries=table(['Entrega','Fecha real','Productos','OC del cliente']);split.addWidget(self.deliveries)
        self.invoices=table(['Factura UUID','Productos XML','Importe','OC del cliente','Entrega','Seguimiento']);split.addWidget(self.invoices)
        split.setSizes([200,130,160]);layout.addWidget(split,1);row=QHBoxLayout();row.addWidget(button('OC de la entrega seleccionada',lambda:self.run(self.link_delivery)));row.addWidget(button('OC de la factura seleccionada',lambda:self.run(self.link_invoice)));row.addStretch();row.addWidget(button('Cerrar',self.accept));layout.addLayout(row);self.refresh()
    def run(self,fn):
        try:fn();self.refresh()
        except Exception as exc:QMessageBox.warning(self,'Revisar OC',str(exc))
    def refresh(self):
        from .ui import fill
        self.data=self.store.order_fulfillment(self.order_id);pos=self.data['purchase_orders'];names={p['id']:p['number'] for p in pos}
        quotes={q['id']:q['folio'] for q in self.store.all(Quote)}
        fill(self.pos,[dict(p,state='Vigente' if p['active'] else 'Anulada',quote=quotes.get(p['quote_id'],'Operación interna'),files=', '.join(d['name'] for d in p['documents'])) for p in pos],['number','requisition','issued_date','quote','state','files','notes']);self.pos.setColumnWidth(0,200)
        fill(self.deliveries,[dict(b,po=', '.join(names.get(i,'OC por revisar') for i in b['purchase_order_ids']) or 'Cotización interna') for b in self.data['deliveries']],['id','date','concepts','po']);self.deliveries.setColumnWidth(2,360)
        fill(self.invoices,[dict(i,po=', '.join(names.get(p,'OC por revisar') for p in i['purchase_order_ids']) or 'Por relacionar' if i['po_ambiguous'] else ', '.join(names.get(p,'OC por revisar') for p in i['purchase_order_ids']) or 'Cotización interna',delivery='Asumida por factura' if i['delivery_inferred'] else i['deliveries']) for i in self.data['invoices']],['uuid','concepts','total','po','delivery','tracking_status']);self.invoices.setColumnWidth(0,300);self.invoices.setColumnWidth(1,360)
    def fields(self,row=None):
        row=row or {};choices=[('Operación interna completa',None)]+[(q['folio'],q['id']) for q in self.store.all(Quote) if q['order_id']==self.order_id and q['accepted']]
        return [('number','Número de OC *','text',row.get('number','')),('requisition','Requisición','text',row.get('requisition','')),
            ('quote_id','Cotización de origen',choices,row.get('quote_id')),('issued_date','Fecha real emisión (opcional)','date',row.get('issued_date','')),('notes','Notas','multiline',row.get('notes',''))]
    def new(self):
        from .ui import FormDialog
        dialog=FormDialog(self,'Nueva OC del cliente',self.fields(),validator=lambda v:self.store.save_customer_po(self.order_id,v));dialog.exec()
    def edit(self):
        from .ui import FormDialog,selected
        row=selected(self.pos);dialog=FormDialog(self,'Editar OC del cliente',self.fields(row),validator=lambda v:self.store.save_customer_po(self.order_id,v,row['id']));dialog.exec()
    def attach(self):
        from .ui import selected
        row=selected(self.pos);path,_=QFileDialog.getOpenFileName(self,'Documento de OC','','Documentos (*.pdf *.xml *.zip *.png *.jpg *.jpeg)')
        if path:self.store.attach_customer_po(self.order_id,row['id'],path)
    def open_document(self):
        from .ui import selected,FormDialog
        docs=selected(self.pos)['documents']
        if not docs:raise ValueError('Esta OC aún no tiene documentos adjuntos.')
        dialog=FormDialog(self,'Documento de OC',[('id','Archivo',[(d['name'],d['id']) for d in docs],docs[0]['id'])])
        if dialog.exec():
            doc=next(d for d in docs if d['id']==dialog.result_data['id']);QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.tax_document_path(doc))))
    def void(self):
        from .ui import FormDialog,selected
        row=selected(self.pos);dialog=FormDialog(self,'Anular OC',[('reason','Motivo *','multiline','')],validator=lambda v:self.store.void_customer_po(self.order_id,row['id'],v['reason']));dialog.exec()
    def options(self):return [('Sin OC / según entrega',None)]+[(p['number'],p['id']) for p in self.data['purchase_orders'] if p['active']]
    def link_delivery(self):
        from .ui import FormDialog,selected
        row=selected(self.deliveries);choices=self.options();current=row['purchase_order_ids'][0] if len(row['purchase_order_ids'])==1 else None
        dialog=FormDialog(self,'OC de esta entrega',[('po_id','OC del cliente',choices,current),('reason','Correspondencia *','multiline','Correspondencia confirmada por el usuario.')],validator=lambda v:self.store.link_delivery_po(row['id'],v['po_id'],v['reason']));dialog.exec()
    def link_invoice(self):
        from .ui import FormDialog,selected
        row=selected(self.invoices);choices=self.options();current=row['purchase_order_ids'][0] if len(row['purchase_order_ids'])==1 else None
        dialog=FormDialog(self,'OC de esta factura',[('po_id','OC del cliente',choices,current),('reason','Correspondencia *','multiline','Correspondencia confirmada por el usuario.')],
            'Si ya tiene entregas relacionadas, deben corresponder a esta OC. Sin OC conserva la relación de sus entregas.',validator=lambda v:self.store.link_invoice_po(row['id'],v['po_id'],v['reason']));dialog.exec()
