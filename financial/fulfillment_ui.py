"""Seguimiento independiente de entregas, CFDI, vencimientos y complementos."""
from decimal import Decimal as D
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QTextEdit,QComboBox,
    QCheckBox,QTabWidget,QWidget,QSplitter,QFileDialog,QTableWidgetItem,QAbstractItemView,QMessageBox)
from .compact_widgets import AdaptiveDialog
from .models import Invoice,InvoiceProgress,Payment
from .validation import today,display_date,day,cash,number


class DeliveryDialog(AdaptiveDialog):
    def __init__(self,parent,store,data):
        super().__init__(parent);self.store=store;self.data=data;self.delivery_id=None;self.proof=None
        pending=store.pending_quote_revisions(data['order']['id'])
        self.revision_error=('Primero revisa y adopta la última versión: '+', '.join(pending)+'. Usa Ver para comparar contra sus productos; no se capturarán nuevas entregas con una base anterior.') if pending else ''
        from .ui import table,fill,button
        self.setWindowTitle('Registrar cantidades entregadas');self.resize(1020,660);layout=QVBoxLayout(self)
        explanation='Captura solo lo que se entregó en esta fecha. Puedes entregar parte de una cantidad o una selección de productos; el resto seguirá pendiente.'
        if data.get('quote_invoice_warnings'):explanation+=' El límite de entrega puede incluir cantidades de los CFDI activos; revisa la diferencia indicada en el resumen.'
        hint=QLabel(explanation);hint.setWordWrap(True);layout.addWidget(hint)
        form=QFormLayout();self.date=QLineEdit(display_date(today()));self.date.setPlaceholderText('DD-MM-YYYY o DD/MM/YYYY');form.addRow('Fecha real',self.date);layout.addLayout(form)
        self.purchase_order=QComboBox();self.purchase_order.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.purchase_order.setMinimumContentsLength(22)
        pos=[p for p in data.get('purchase_orders',[]) if p['active']]
        if len(pos)>1:self.purchase_order.addItem('Selecciona la OC o cotización interna…','choose')
        self.purchase_order.addItem('Cotización interna (sin OC)',None)
        for po in pos:self.purchase_order.addItem(po['number'],po['id'])
        if len(pos)==1:self.purchase_order.setCurrentIndex(1)
        form.addRow('OC del cliente',self.purchase_order)
        self.rows=table(['Producto','Unidad','Cotizado','Máx. entrega','Entregado antes','Pendiente','Entregado ahora']);self.entries={}
        available=[r for r in data['progress'] if r['remaining']>0];fill(self.rows,available,['name','unit','ordered','delivery_limit','delivered','remaining','new'],sortable=False)
        for index,row in enumerate(available):
            field=QLineEdit('0');field.setPlaceholderText('0.0000');self.rows.setCellWidget(index,6,field);self.entries[index]=(row,field)
        self.rows.setColumnWidth(0,260);self.rows.setColumnWidth(3,100);layout.addWidget(self.rows,1)
        self.invoice=QComboBox();self.invoice.addItem('Relacionar factura después',None)
        for inv in data['invoices']:
            if inv['active']:self.invoice.addItem(inv['uuid']+' · '+cash(inv['total'],inv['currency']),inv['id'])
        layout.addWidget(QLabel('Factura que corresponde a esta entrega (opcional)'));layout.addWidget(self.invoice)
        self.invoice_detail=QLabel();self.invoice_detail.setWordWrap(True);layout.addWidget(self.invoice_detail)
        self.confirm=QCheckBox('Revisé la correspondencia de productos, unidades y descripciones con este XML');layout.addWidget(self.confirm)
        for row,field in self.entries.values():field.textChanged.connect(lambda *_:self.confirm.setChecked(False))
        self.invoice.currentIndexChanged.connect(self.show_invoice);self.show_invoice()
        self.notes=QLineEdit();self.notes.setPlaceholderText('Recepción, persona que recibió, diferencias o comentarios…');layout.addWidget(self.notes)
        self.proof_label=QLabel('Sin acuse adjunto');bar=QHBoxLayout();bar.addWidget(button('Adjuntar acuse de entrega',self.pick_proof));bar.addWidget(self.proof_label,1);layout.addLayout(bar)
        self.error=QLabel(self.revision_error);self.error.setWordWrap(True);self.error.setStyleSheet('color:#a32630');layout.addWidget(self.error)
        bar=QHBoxLayout();bar.addStretch();bar.addWidget(button('Cancelar',self.reject));self.save_button=button('Registrar entrega',self.save,True);self.save_button.setEnabled(not self.revision_error);bar.addWidget(self.save_button);layout.addLayout(bar)
    def show_invoice(self,*_):
        inv=next((i for i in self.data['invoices'] if i['id']==self.invoice.currentData()),None)
        self.invoice_detail.setText('Conceptos XML: '+inv['concepts'] if inv else 'La entrega se puede registrar antes de facturar. El vínculo se hará después por selección explícita.')
        self.confirm.setVisible(bool(inv));self.confirm.setChecked(False)
        # Propuesta del XML, siempre editable y pendiente de confirmación.
        from .flow_logic import item_key
        from collections import defaultdict
        quantities=defaultdict(lambda:D(0))
        if inv:
            for item in inv['data'].get('items',[]):quantities[item_key(item,True)]+=D(item['Cantidad'])
        counts=defaultdict(int)
        for row,field in self.entries.values():counts[item_key(row['snapshot'])]+=1
        missing=[]
        for row,field in self.entries.values():
            key=item_key(row['snapshot']);already=D(0)
            if inv:
                already=sum((line['quantity'] for batch in self.data['deliveries'] if batch['active'] and inv['id'] in batch['invoice_ids'] for line in batch['items'] if item_key(line['snapshot'])==key),D(0))
            field.setText(str(max(D(0),quantities[key]-already)) if counts[key]==1 else '0')
        known={item_key(row['snapshot']) for row,field in self.entries.values()}
        if inv:
            missing=[i['Descripcion'] for i in inv['data'].get('items',[]) if item_key(i,True) not in known]
            self.invoice_detail.setText(self.invoice_detail.text()+'\nCantidades precargadas: confirma que corresponden a la última cotización y a esta recepción.'+('\nSin partida disponible: '+', '.join(missing)+'. Edita la cotización o revisa si ya se entregaron.' if missing else ''))
    def pick_proof(self):
        path,_=QFileDialog.getOpenFileName(self,'Acuse de entrega','','Documentos (*.pdf *.png *.jpg *.jpeg *.xml)')
        if path:self.proof=path;self.proof_label.setText(Path(path).name)
    def save(self):
        try:
            if self.revision_error:raise ValueError(self.revision_error)
            rows=[]
            for row,field in self.entries.values():
                qty=number(field.text(),'Cantidad entregada')
                if qty:rows.append(dict(quote_id=row['quote_id'],item_index=row['item_index'],quantity=str(qty)))
            inv=self.invoice.currentData()
            po=self.purchase_order.currentData()
            if po=='choose':raise ValueError('Selecciona la OC del cliente o Cotización interna.')
            if inv and not self.confirm.isChecked():raise ValueError('Confirme la correspondencia con la factura; no se relaciona solo por semejanza de nombre o importe.')
            self.delivery_id=self.store.create_delivery(self.data['order']['id'],rows,self.date.text(),self.notes.text(),[inv] if inv else [],self.proof,purchase_order_id=po,purchase_order_explicit=True);self.accept()
        except Exception as exc:self.error.setText(str(exc))


class InvoiceScheduleDialog(AdaptiveDialog):
    def __init__(self,parent,store,inv,dues):
        super().__init__(parent);self.store=store;self.inv=inv;self.saved=False
        from .ui import table,button
        self.setWindowTitle('Vencimientos de factura '+inv['uuid']);self.resize(900,570);layout=QVBoxLayout(self)
        hint=QLabel(f'Total neto XML: {cash(inv["total"],inv["currency"])} · Cobrado: {cash(inv["received"],inv["currency"])} · Saldo: {cash(inv["balance"],inv["currency"])}\n1. Añade cada fecha e importe. 2. Selecciona la fila y relaciona sus productos recibidos. 3. Guarda. Puedes dividir una factura en varias fechas; las otras facturas tienen su propio calendario.');hint.setWordWrap(True);layout.addWidget(hint)
        self.data=store.order_fulfillment(inv['order_id'])
        self.rows=table(['Fecha DD-MM-YYYY o DD/MM/YYYY','Productos recibidos','Neto programado','Notas / fuente','Importe informado']);self.rows.setSortingEnabled(False)
        self.rows.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked|QAbstractItemView.EditTrigger.EditKeyPressed|QAbstractItemView.EditTrigger.AnyKeyPressed)
        layout.addWidget(self.rows,1)
        current=[d for d in dues if d['invoice_id']==inv['id'] and d['balance']>0]
        for row in current:self.add_row(row['due_date'],row['balance'],row['reported_amount'],row['notes'],row.get('product_items',[]))
        if not current:self.add_row('',inv['balance'])
        bar=QHBoxLayout();bar.addWidget(button('Añadir fecha',self.add_row));bar.addWidget(button('Quitar fecha seleccionada',lambda:self.rows.removeRow(self.rows.currentRow()) if self.rows.currentRow()>=0 else None));bar.addStretch();layout.addLayout(bar)
        bar=QHBoxLayout();bar.addWidget(button('Relacionar productos recibidos con la fecha',self.choose_products));bar.addStretch();layout.addLayout(bar)
        self.reason=QLineEdit();self.reason.setPlaceholderText('Motivo de reprogramación (obligatorio si ya existía un calendario)');layout.addWidget(self.reason)
        note=QLabel('El importe informado conserva una referencia, por ejemplo antes de retenciones. No aumenta el total neto del XML. Usa punto decimal, sin separadores de miles.');note.setWordWrap(True);layout.addWidget(note)
        self.error=QLabel();self.error.setWordWrap(True);self.error.setStyleSheet('color:#a32630');layout.addWidget(self.error)
        bar=QHBoxLayout();bar.addStretch();bar.addWidget(button('Cancelar',self.reject));bar.addWidget(button('Guardar vencimientos',self.save,True));layout.addLayout(bar)
    def add_row(self,date=None,amount='0',reported=None,notes='',products=None):
        index=self.rows.rowCount();self.rows.insertRow(index)
        for col,value in ((0,display_date(date or '')),(2,str(amount)),(4,'' if reported is None else str(reported)),(3,notes)):
            self.rows.setItem(index,col,QTableWidgetItem(value))
        self.set_products(index,products or [])
        for col,width in enumerate((150,280,145,180,150)):self.rows.setColumnWidth(col,width)
        self.rows.selectRow(index)
    def set_products(self,index,products):
        from .product_collections_ui import product_label
        labels={line['id']:line['snapshot']['name'] for b in self.data['deliveries'] for line in b['items']}
        text='; '.join(f'{p["quantity"]} · {labels.get(p["delivery_line_id"],"Producto por revisar")}' for p in products) or product_label([])
        item=QTableWidgetItem(text);item.setData(Qt.ItemDataRole.UserRole,products);item.setToolTip(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable);self.rows.setItem(index,1,item)
    def choose_products(self):
        from .product_collections_ui import DueProductsDialog
        index=self.rows.currentRow()
        if index<0:self.error.setText('Selecciona una fecha de pago en la tabla.');return
        dialog=DueProductsDialog(self,self.data,self.rows.item(index,1).data(Qt.ItemDataRole.UserRole))
        if dialog.exec():self.set_products(index,dialog.products)
    def save(self):
        try:
            rows=[]
            for index in range(self.rows.rowCount()):
                values=[self.rows.item(index,c).text().strip() if self.rows.item(index,c) else '' for c in (0,2,4,3)]
                rows.append(dict(due_date=values[0],amount=values[1],reported_amount=values[2],notes=values[3],products=self.rows.item(index,1).data(Qt.ItemDataRole.UserRole)))
            self.store.save_invoice_schedule(self.inv['id'],rows,self.reason.text(),expected_revision=self.inv['schedule_revision']);self.saved=True;self.accept()
        except Exception as exc:self.error.setText(str(exc))


class FulfillmentDialog(AdaptiveDialog):
    def __init__(self,host,store,order_id,tab=0,invoice_id=None,due_id=None):
        super().__init__(host);self.host=host;self.store=store;self.order_id=order_id;self.invoice_id=invoice_id;self.due_id=due_id;self.resize(1220,730)
        from .ui import table,button
        layout=QVBoxLayout(self);self.summary=QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        row=QHBoxLayout();row.addWidget(button('OC del cliente / relaciones',self.customer_pos));row.addWidget(button('Revisar / cerrar seguimiento',self.tracking_control));self.tracking_label=QLabel();row.addWidget(self.tracking_label,1);layout.addLayout(row)
        hint=QLabel('Flujo: 1. Registra lo recibido por producto. 2. En Facturas y vencimientos, programa cada factura y relaciona sus productos. 3. Selecciona la fecha para cobrar o asignarle un cobro existente. 4. Concilia el complemento por UUID.');hint.setWordWrap(True);layout.addWidget(hint)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        page=QWidget();box=QVBoxLayout(page);bar=QHBoxLayout()
        for title,callback in [('Registrar entrega',self.new_delivery),('Relacionar factura',self.link_invoice),('Abrir acuse',self.open_proof),('Corregir vínculo',self.unlink_invoice),('Anular entrega',self.void_delivery)]:bar.addWidget(button(title,callback))
        bar.addStretch();box.addLayout(bar);split=QSplitter(Qt.Orientation.Vertical)
        self.progress=table(['Producto / servicio','Unidad','Cotizado','Máx. entrega','Entregado','Por entregar','Referencia','Cotización']);split.addWidget(self.progress)
        self.deliveries=table(['Entrega ID','Fecha real','Estado','Productos y cantidades','Facturas relacionadas','Notas','Motivo anulación']);split.addWidget(self.deliveries);split.setSizes([180,220]);box.addWidget(split,1);self.tabs.addTab(page,'Entregas y cantidades')
        page=QWidget();box=QVBoxLayout(page);bar=QHBoxLayout()
        for title,callback in [('Programar pagos',self.schedule),('Registrar cobro',self.receive),('Vincular cobro existente',self.link_payment),('Carga al portal',self.portal_invoice)]:bar.addWidget(button(title,callback))
        bar.addStretch();box.addLayout(bar);bar=QHBoxLayout()
        for title,callback in [('Adjuntar / buscar folios',self.documents_workflow),('Cancelar vencimientos',self.cancel_schedule),('Ver conceptos XML',self.invoice_details)]:bar.addWidget(button(title,callback))
        bar.addStretch();box.addLayout(bar)
        split=QSplitter(Qt.Orientation.Vertical);self.invoices=table(['UUID','Cobro','Neto XML','Recibido','Por cobrar','Fechas de pago estimado','Programado pendiente','Sin fecha propia','Entregas','Carga al portal','Complementos','Conceptos XML','Vigente'])
        self.dues=table(['Fecha estimada','Productos recibidos','Pendiente','Aplicado','Estado','UUID','Neto programado','Cobros asignados','Importe informado','Diferencia de referencia','Notas'])
        split.addWidget(self.invoices);split.addWidget(self.dues);split.setSizes([210,160]);box.addWidget(split,1);self.tabs.addTab(page,'Facturas y vencimientos')
        bar=QHBoxLayout()
        for title,callback in [('Cobrar fecha seleccionada',self.receive_due),('Asignar cobro a esta fecha',self.assign_due),('Corregir asignación',self.clear_due),('Ver productos y cobros',self.due_details)]:bar.addWidget(button(title,callback))
        box.addLayout(bar)
        self.dues.itemSelectionChanged.connect(self.select_due_invoice)
        page=QWidget();box=QVBoxLayout(page);hint=QLabel('Cada complemento encuentra sus facturas por UUID. Conciliar aplica solo los documentos de esta orden; las otras órdenes de un REP compartido se conservan. Las facturas no cobradas no requieren complemento todavía.');hint.setWordWrap(True);box.addWidget(hint)
        bar=QHBoxLayout();bar.addWidget(button('Conciliar complemento de esta orden',self.apply_rep));bar.addWidget(button('Carga del complemento al portal',self.portal_rep));bar.addWidget(button('Abrir conciliación detallada',self.documents_workflow));bar.addStretch();box.addLayout(bar)
        self.reps=table(['UUID del complemento','Fecha emisión','FechaPago','Aplicación','Monto de esta orden','Facturas de esta orden','Carga al portal','Vigente']);box.addWidget(self.reps,1);self.tabs.addTab(page,'Complementos por factura')
        bar=QHBoxLayout();bar.addWidget(button('Actualizar',self.refresh));bar.addStretch();bar.addWidget(button('Cerrar',self.accept));layout.addLayout(bar)
        self.refresh();self.tabs.setCurrentIndex(tab)
    def refresh(self):
        from .ui import fill
        self.data=self.store.order_fulfillment(self.order_id);d=self.data;o=d['order'];self.setWindowTitle('Entregas y facturas · '+o['code'])
        self.tracking_label.setText('Seguimiento: '+d['tracking']['status']+' · Entregas asumidas: '+str(len(d['assumed_deliveries'])))
        summary=(
            f'{o["code"]} · {d["operational_delivery_status"]} · {d["collection_status"]}\n'
            f'Cotizado de referencia: {cash(o["budget_total"],o["currency"])} · Facturado neto: {cash(d["invoiced_total"],o["currency"])} · Saldo CFDI sin conciliar: {cash(d["invoice_balance"],o["currency"])}\n'
            f'Programado por factura: {cash(d["scheduled"],o["currency"])} · Saldo sin fecha propia: {cash(d["unplanned"],o["currency"])} · Abonos sin CFDI vinculado: {cash(d["unallocated"],o["currency"])}')
        if d.get('quote_invoice_warnings'):
            summary+='\nDiferencia cotización / CFDI: '+'; '.join(d['quote_invoice_warnings'])+'. El máximo de entrega incluye las cantidades del CFDI activo; captura solo lo recibido realmente. Si la revisión debe reflejar el XML, crea una revisión coincidente y úsala como vigente.'
        self.summary.setText(summary)
        fill(self.progress,d['progress'],['name','unit','ordered','delivery_limit','delivered','remaining','sku','folio'],sortable=False);self.progress.setColumnWidth(0,250)
        fill(self.deliveries,d['deliveries'],['id','date','state','concepts','invoice_uuids','notes','void_reason']);self.deliveries.setColumnWidth(3,360);self.deliveries.setColumnWidth(4,340)
        fill(self.invoices,d['invoices'],['uuid','payment_status','total','received','balance','due_dates','scheduled','unplanned','deliveries','portal_date','rep_status','concepts','active']);self.invoices.setColumnWidth(0,300);self.invoices.setColumnWidth(5,230);self.invoices.setColumnWidth(11,420)
        fill(self.dues,sorted(d['dues'],key=lambda row:(row['due_date'],row['invoice_id'],row['sequence'])),['due_date','product_summary','balance','received','state','uuid','amount','receipt_summary','reported_amount','discrepancy','notes']);self.dues.setColumnWidth(1,290);self.dues.setColumnWidth(5,300)
        if self.invoice_id:
            for row in range(self.invoices.rowCount()):
                if self.invoices.item(row,0).data(Qt.ItemDataRole.UserRole)['id']==self.invoice_id:self.invoices.selectRow(row);break
            self.invoice_id=None
        if self.due_id:
            for row in range(self.dues.rowCount()):
                if self.dues.item(row,0).data(Qt.ItemDataRole.UserRole)['id']==self.due_id:self.dues.selectRow(row);self.dues.scrollToItem(self.dues.item(row,0));break
            self.due_id=None
        invoice_uuids={i['uuid'] for i in d['invoices']};paid=self.store.all(Payment);portals={p['invoice_id']:p for p in self.store.all(InvoiceProgress)};reps=[]
        for inv in self.store.all(Invoice):
            if inv['kind']!='P':continue
            docs=[p for p in inv['data'].get('payments',[]) if p['invoice_uuid'] in invoice_uuids]
            if not docs:continue
            keys={inv['uuid']+':'+p['index'] for p in docs};applied={p['rep_key'] for p in paid if p['active'] and p['complement_id']==inv['id']}
            reps.append(dict(inv,keys=keys,payment_dates=', '.join(sorted({p['date'] for p in docs})),
                application='Aplicado a esta orden' if keys<=applied else 'Por conciliar',related=', '.join(sorted({p['invoice_uuid'] for p in docs})),
                scoped_amount=sum((D(p['amount']) for p in docs),D(0)),portal_date=portals.get(inv['id'],{}).get('portal_date','')))
        fill(self.reps,reps,['uuid','date','payment_dates','application','scoped_amount','related','portal_date','active']);self.reps.setColumnWidth(0,300);self.reps.setColumnWidth(5,340)
    def _run(self,operation):
        try:operation();self.refresh()
        except Exception as exc:QMessageBox.warning(self,'Revisar seguimiento',str(exc))
    def new_delivery(self):
        dialog=DeliveryDialog(self,self.store,self.data)
        if dialog.exec():self.refresh()
    def customer_pos(self):
        from .order_hierarchy_ui import CustomerPOManager
        dialog=CustomerPOManager(self,self.store,self.order_id);dialog.exec();self.refresh()
    def tracking_control(self):
        from .ui import FormDialog
        reopened=self.data['tracking']['reopened'];action=self.store.resume_tracking_auto if reopened else self.store.reopen_tracking
        dialog=FormDialog(self,'Terminar revisión' if reopened else 'Reabrir seguimiento',[('reason','Motivo *','multiline','')],
            'El cierre automático requiere todas las ramas registradas completas. Los documentos e importes se conservan.',validator=lambda v:action(self.order_id,v['reason']))
        dialog.exec();self.refresh()
    def open_proof(self):
        from .ui import selected
        from .models import Attachment
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        def act():
            batch=selected(self.deliveries)
            if not batch['proof_id']:raise ValueError('Esta entrega no tiene acuse adjunto.')
            doc=self.store.get(Attachment,batch['proof_id']);QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.tax_document_path(doc))))
        self._run(act)
    def link_invoice(self):
        from .ui import selected,FormDialog
        def act():
            batch=selected(self.deliveries);options=[(i['uuid']+' · '+cash(i['total'],i['currency']),i['id']) for i in self.data['invoices'] if i['active']]
            if not options:raise ValueError('Adjunte primero la factura desde Facturas y vencimientos → Adjuntar / buscar folios.')
            def save(v):
                if not v['confirm']:raise ValueError('Confirme la correspondencia entre entrega y XML.')
                self.store.link_delivery_invoice(batch['id'],v['invoice_id'],v['notes'])
            dialog=FormDialog(self,'Relacionar factura con entrega',[('invoice_id','Factura',options,options[0][1]),('confirm','Revisé productos, cantidades y unidades del XML','bool',False),('notes','Fuente / correspondencia *','multiline','')],batch['concepts']+'\nEl vínculo es explícito y no cambia las cantidades, precios ni claves del XML.',validator=save)
            if dialog.exec():self.refresh()
        self._run(act)
    def unlink_invoice(self):
        from .ui import selected,FormDialog
        def act():
            batch=selected(self.deliveries);options=[(i['uuid'],i['id']) for i in self.data['invoices'] if i['id'] in batch['invoice_ids']]
            if not options:raise ValueError('La entrega no tiene facturas relacionadas.')
            dialog=FormDialog(self,'Corregir vínculo',[('invoice_id','Factura a desvincular',options,options[0][1]),('reason','Motivo *','multiline','')],validator=lambda v:self.store.unlink_delivery_invoice(batch['id'],v['invoice_id'],v['reason']))
            if dialog.exec():self.refresh()
        self._run(act)
    def void_delivery(self):
        from .ui import selected,FormDialog
        def act():
            batch=selected(self.deliveries);dialog=FormDialog(self,'Anular captura de entrega',[('reason','Motivo *','multiline','')],'Las cantidades vuelven a pendientes. El registro, sus facturas y los cobros se conservan.',validator=lambda v:self.store.void_delivery(batch['id'],v['reason']))
            if dialog.exec():self.refresh()
        self._run(act)
    def schedule(self):
        from .ui import selected
        self._run(lambda:InvoiceScheduleDialog(self,self.store,selected(self.invoices),self.data['dues']).exec())
    def cancel_schedule(self):
        from .ui import selected,FormDialog
        def act():
            inv=selected(self.invoices);dialog=FormDialog(self,'Cancelar vencimientos',[('reason','Motivo *','multiline','')],validator=lambda v:self.store.cancel_invoice_schedule(inv['id'],v['reason']))
            dialog.exec()
        self._run(act)
    def receive(self):
        from .ui import selected
        self._run(lambda:self.host.payment_form(current=selected(self.invoices)))
    def select_due_invoice(self):
        from .ui import selected
        try:ident=selected(self.dues)['invoice_id']
        except ValueError:return
        for row in range(self.invoices.rowCount()):
            if self.invoices.item(row,0).data(Qt.ItemDataRole.UserRole)['id']==ident:self.invoices.selectRow(row);break
    def receive_due(self):
        from .ui import selected
        def act():
            due=selected(self.dues)
            if not due['invoice_active'] or not due['balance']:raise ValueError('Selecciona una fecha con saldo de una factura vigente.')
            inv=next(i for i in self.data['invoices'] if i['id']==due['invoice_id'])
            self.host.payment_form(current=inv,due=due)
        self._run(act)
    def assign_due(self):
        from .ui import selected,FormDialog
        def act():
            due=selected(self.dues)
            payments=[p for p in self.store.all(Payment) if p['active'] and p['invoice_id']==due['invoice_id']]
            if not payments:raise ValueError('No hay cobros de esta factura. Registra el cobro o concilia su complemento primero.')
            options=[(f'#{p["id"]} · {display_date(p["date"])} · {cash(p["amount"])} · {p["bank"]}',p['id']) for p in payments]
            dialog=FormDialog(self,'Aplicar cobro existente a esta fecha',[('payment_id','Cobro de esta factura',options,options[0][1]),('amount','Parte del cobro para esta fecha','number',due['balance']),('reason','Correspondencia / motivo *','multiline','')],display_date(due['due_date'])+' · '+due['uuid']+'\n'+(due['product_summary'] or 'Productos por relacionar')+'\nDistribuye dinero ya registrado; conserva la fecha real y no crea otro ingreso.',validator=lambda v:self.store.assign_payment_due(v['payment_id'],due['id'],v['amount'],v['reason']))
            dialog.exec()
        self._run(act)
    def clear_due(self):
        from .ui import selected,FormDialog
        def act():
            from .models import PaymentDueAllocation
            due=selected(self.dues);payments=[a for a in self.store.all(PaymentDueAllocation) if a['due_id']==due['id'] and a['active']]
            if not payments:raise ValueError('No hay asignaciones explícitas. Los abonos automáticos se distribuyen por fecha; para cambiar su destino usa Asignar cobro a esta fecha.')
            options=[(f'Cobro #{p["payment_id"]} · {cash(p["amount"])}',p['payment_id']) for p in payments]
            dialog=FormDialog(self,'Retirar asignación explícita',[('payment_id','Asignación',options,options[0][1]),('reason','Motivo *','multiline','')],'El dinero seguirá registrado y volverá a la distribución automática por fechas.',validator=lambda v:self.store.clear_payment_due(v['payment_id'],due['id'],v['reason']));dialog.exec()
        self._run(act)
    def due_details(self):
        from .ui import selected
        from .validation import display_dates_text
        def act():
            due=selected(self.dues)
            text=display_date(due['due_date'])+' · '+due['uuid']+'\n\n'+(due['product_summary'] or 'Productos aún sin relacionar')+'\n\n'+(due['receipt_summary'] or 'Sin destino explícito de cobros; aplicación automática por fecha')+'\n\n'+due['notes']
            from .ui import FormDialog
            dialog=FormDialog(self,'Productos y cobros del vencimiento',[],display_dates_text(text));dialog.exec()
        self._run(act)
    def link_payment(self):
        from .ui import selected,FormDialog
        def act():
            inv=selected(self.invoices);payments=[p for p in self.store.all(Payment) if p['active'] and p['order_id']==self.order_id and not p['invoice_id']]
            if not payments:raise ValueError('No hay abonos sin factura en esta orden.')
            options=[(f'#{p["id"]} · {display_date(p["date"])} · {cash(p["amount"])} · {p["bank"]}',p['id']) for p in payments]
            dialog=FormDialog(self,'Vincular cobro existente',[('payment_id','Cobro',options,options[0][1])],inv['uuid']+'\nConserva importe, fecha, banco y comprobantes.',validator=lambda v:self.store.link_payment(v['payment_id'],inv['id']))
            dialog.exec()
        self._run(act)
    def _portal(self,row):
        from .ui import FormDialog
        dialog=FormDialog(self,'Fecha de carga al portal',[('date','Fecha real de carga (vacía = por confirmar)','date',row.get('portal_date') or today()),('notes','Fuente / motivo *','multiline','')],row['uuid'],validator=lambda v:self.store.set_invoice_portal(row['id'],v['date'],v['notes']));dialog.exec()
    def portal_invoice(self):
        from .ui import selected
        self._run(lambda:self._portal(selected(self.invoices)))
    def portal_rep(self):
        from .ui import selected
        self._run(lambda:self._portal(selected(self.reps)))
    def apply_rep(self):
        from .ui import selected,FormDialog
        def act():
            row=selected(self.reps)
            def save(v):
                if not v['confirm']:raise ValueError('Confirme el complemento y sus fechas de pago antes de conciliar.')
                self.store.apply_rep(row['id'],document_keys=row['keys'])
            dialog=FormDialog(self,'Conciliar complemento',[('confirm','Confirmo los pagos descritos en este XML para esta orden','bool',False)],row['uuid']+'\nFechaPago: '+row['payment_dates']+'\nSolo esta orden: '+cash(row['scoped_amount'],row['currency'])+'\nSi existen cobros ambiguos o fechas distintas, use Abrir conciliación detallada.',validator=save);dialog.exec()
        self._run(act)
    def documents_workflow(self):
        from .order_workflow_ui import OrderWorkflowDialog
        from .models import Order
        dialog=OrderWorkflowDialog(self,self.store,self.store.get(Order,self.order_id));dialog.tabs.setCurrentIndex(1)
        if dialog.exec():self.refresh()
    def invoice_details(self):
        from .ui import selected
        self._run(lambda:self.host.show_text('Conceptos del XML',selected(self.invoices)['uuid']+'\n\n'+selected(self.invoices)['concepts']))
