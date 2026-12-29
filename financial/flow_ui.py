"""Comparación visible de mercancía y declaración explícita de comprobantes."""
from pathlib import Path
from PySide6.QtCore import Qt,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QComboBox,QLineEdit,QTextEdit,QFileDialog,QMessageBox,QCheckBox,QScrollArea,QWidget)
from .compact_widgets import AdaptiveDialog
from .models import Invoice
from .validation import display_date,today
from .flow_logic import DOCUMENT_TYPES


class ClassifiedDocumentDialog(AdaptiveDialog):
    def __init__(self,parent,store,order_id,delivery_id=None,original_id=None):
        super().__init__(parent);self.store=store;self.order_id=order_id;self.delivery_id=delivery_id;self.paths=[];self.bundles=[];self.ack=None
        from .ui import button
        self.setWindowTitle('Declarar y adjuntar comprobante');self.resize(820,670);outer=QVBoxLayout(self)
        scroll=QScrollArea();scroll.setWidgetResizable(True);body=QWidget();layout=QVBoxLayout(body);scroll.setWidget(body);outer.addWidget(scroll,1)
        hint=QLabel('1. Declara qué es el documento. 2. Adjunta archivos o selecciona un folio ya registrado. 3. Confirma su referencia. La refacturación conserva el original y queda pendiente de aplicar en Correcciones.');hint.setWordWrap(True);layout.addWidget(hint)
        form=QFormLayout();self.kind=QComboBox();self.kind.addItem('Selecciona el tipo…','');
        for kind in DOCUMENT_TYPES:self.kind.addItem(kind,kind)
        form.addRow('Tipo de comprobante *',self.kind)
        self.registered=QComboBox();self.registered.addItem('Adjuntar archivos nuevos / confirmar manualmente',None)
        self.invoices=[]
        with store.sessions() as session:
            for inv in store.all(Invoice):
                obj=session.get(Invoice,inv['id'])
                if order_id in store._invoice_orders(session,obj):self.invoices.append(inv)
        for inv in self.invoices:self.registered.addItem(('Complemento · ' if inv['kind']=='P' else 'Factura · ')+inv['uuid'],inv['id'])
        form.addRow('Folio registrado (opcional)',self.registered)
        self.delivery=QComboBox();self.delivery.addItem('Relacionar mercancía después',None)
        for batch in store.order_fulfillment(order_id)['deliveries']:
            if batch['active']:self.delivery.addItem('Recepción #'+str(batch['id'])+' · '+batch['concepts'],batch['id'])
        if delivery_id:self.delivery.setCurrentIndex(self.delivery.findData(delivery_id))
        form.addRow('Recepción relacionada',self.delivery)
        self.original=QComboBox();form.addRow('Documento que se corrige *',self.original)
        self.folio=QLineEdit();form.addRow('Folio / referencia (sin XML) *',self.folio)
        self.date=QLineEdit(display_date(today()));form.addRow('Fecha real',self.date)
        self.action=QComboBox();self.action.addItems(['Entrega de mercancía','Factura emitida / adjuntada','Complemento emitido / adjuntado','Corrección de factura','Corrección de complemento']);form.addRow('Acción confirmada manualmente',self.action)
        layout.addLayout(form)
        self.notes=QTextEdit();self.notes.setPlaceholderText('Motivo de corrección, detalle de lo confirmado o referencia del recibo…');self.notes.setMaximumHeight(120);layout.addWidget(self.notes)
        self.files_label=QLabel('Sin archivos nuevos');self.files_label.setWordWrap(True);layout.addWidget(self.files_label)
        row=QHBoxLayout();row.addWidget(button('Adjuntar PDF / XML / ZIP',self.pick));row.addWidget(button('Seleccionar folio en carpeta',self.pick_folio));self.ack_button=button('Añadir acuse de corrección (PDF)',self.pick_ack);row.addWidget(self.ack_button);layout.addLayout(row)
        self.ack_label=QLabel('Acuse opcional, recomendado para correcciones');layout.addWidget(self.ack_label)
        self.error=QLabel();self.error.setWordWrap(True);self.error.setStyleSheet('color:#a32630');layout.addWidget(self.error)
        row=QHBoxLayout();row.addStretch();row.addWidget(button('Cancelar',self.reject));row.addWidget(button('Guardar comprobante',self.save,True));outer.addLayout(row)
        self.kind.currentIndexChanged.connect(self.update_kind);self.update_kind()
        if original_id:
            original=next(i for i in self.invoices if i['id']==original_id);self.kind.setCurrentIndex(self.kind.findData('Complemento corregido' if original['kind']=='P' else 'Factura corregida'));self.original.setCurrentIndex(self.original.findData(original_id))
    def update_kind(self,*_):
        corrected='corregid' in self.kind.currentData().lower();self.original.setEnabled(corrected);self.original.clear();self.original.addItem('Selecciona el original…',None)
        expected='P' if 'Complemento' in self.kind.currentData() else 'I'
        for inv in self.invoices:
            if inv['kind']==expected:self.original.addItem(inv['uuid'],inv['id'])
        self.action.setEnabled(self.kind.currentData()=='Confirmación manual')
        self.ack_button.setEnabled(corrected)
    def pick(self):
        paths,_=QFileDialog.getOpenFileNames(self,'Comprobante','','Documentos (*.pdf *.xml *.zip *.PDF *.XML *.ZIP)')
        if paths:self.paths=paths;self.files_label.setText('\n'.join(Path(p).name for p in paths))
    def pick_ack(self):
        path,_=QFileDialog.getOpenFileName(self,'Acuse de corrección opcional','','PDF (*.pdf)')
        if path:self.ack=path;self.ack_label.setText(Path(path).name)
    def pick_folio(self):
        from .filedialogs import LibraryDialog
        dialog=LibraryDialog(self,self.store)
        if dialog.exec():self.bundles.append(dialog.bundle);self.files_label.setText('Folio: '+dialog.bundle['folio']+' · '+dialog.bundle['formats'])
    def save(self):
        try:
            kind=self.kind.currentData();notes=self.notes.toPlainText().strip()
            if kind=='Confirmación manual':
                if not notes:raise ValueError('Describe lo que estás confirmando manualmente.')
                notes=self.action.currentText()+'. '+notes
            ids=self.store.register_classified_documents(self.order_id,kind,self.paths,self.registered.currentData(),self.delivery.currentData(),self.original.currentData(),self.folio.text(),notes,self.date.text(),self.ack,bundles=self.bundles)
            from .models import OperationDocument
            declared={d['invoice_id'] for d in self.store.all(OperationDocument) if d['id'] in ids and d['invoice_id']}
            self.confirmation_ids=[i['id'] for i in self.store.order_fulfillment(self.order_id)['invoices'] if i['id'] in declared and i['active'] and not i['delivery_ids']]
            self.accept()
        except Exception as exc:self.error.setText(str(exc))
    def confirm_deliveries(self,parent):
        for ident in getattr(self,'confirmation_ids',[]):DeliveryComparisonDialog(parent,self.store,self.order_id,invoice_id=ident).exec()


class DeliveryComparisonDialog(AdaptiveDialog):
    def __init__(self,parent,store,order_id,delivery_id=None,invoice_id=None,support_id=None,quote_id=None):
        super().__init__(parent);self.store=store;self.order_id=order_id;self.delivery_id=delivery_id;self.invoice_id=invoice_id
        self.support_id=support_id;self.quote_id=quote_id
        from .ui import table,button
        self.setWindowTitle('Mercancía · cotizado vs documentado vs entregado');self.resize(1190,700);layout=QVBoxLayout(self)
        self.hint=QLabel();self.hint.setWordWrap(True);layout.addWidget(self.hint)
        self.rows=table(['Producto cotizado','Referencia','Cotizado','XML','Recibido','Pendiente','Estado','Producto XML','Producto recibido','Unidad cotizada','Unidad XML','Folio(s)']);layout.addWidget(self.rows,1)
        row=QHBoxLayout();row.addWidget(button('Confirmar / capturar cantidades',self.capture));row.addWidget(button('Relacionar factura existente',self.link));row.addWidget(button('Relacionar partida XML',self.link_line));row.addWidget(button('Adjuntar recibo / comprobante',self.document));layout.addLayout(row)
        row=QHBoxLayout();self.pdf_button=button('Generar PDF de mercancía entregada',self.pdf);row.addWidget(self.pdf_button);row.addStretch();row.addWidget(button('Cerrar',self.accept));layout.addLayout(row);self.refresh()
    def refresh(self):
        from .ui import fill
        self.data=self.store.delivery_comparison(self.order_id,self.delivery_id,self.invoice_id,quote_id=self.quote_id)
        balance=self.data.get('scope')=='balance'
        explanation=('Pendiente descuenta de la cantidad cotizada (o del límite autorizado) todas las recepciones vigentes. Las partidas completas permanecen visibles con pendiente 0. El XML solo muestra cantidades con correspondencia confirmada.' if balance else 'Recibido corresponde a esta recepción; Pendiente descuenta todas las recepciones vigentes. El XML propone cantidades y requiere confirmación.')
        self.rows.horizontalHeaderItem(4).setText('Recibido acumulado' if balance else 'Esta recepción' if self.delivery_id else 'Recibido')
        self.hint.setText('Base: '+', '.join(self.data['latest'])+'\n'+explanation)
        fill(self.rows,self.data['rows'],['quoted_name','reference','quoted','documented','delivered','remaining','status','document_name','name','unit','xml_unit','folios'])
        for col,width in enumerate((230,110,75,70,175,85,240,290,250,125,125,300)):self.rows.setColumnWidth(col,width)
        self.pdf_button.setEnabled(bool(self.delivery_id))
    def run(self,fn):
        try:fn();self.refresh()
        except Exception as exc:QMessageBox.warning(self,'Revisar mercancía',str(exc))
    def capture(self):
        from .fulfillment_ui import DeliveryDialog
        if self.delivery_id:
            QMessageBox.information(self,'Recepción registrada','Esta recepción ya cuenta como entregada. Captura solo una nueva recepción para las cantidades restantes; para corregir la anterior utiliza Entregas y facturas.');return
        data=self.store.order_fulfillment(self.order_id)
        if self.quote_id:data['progress']=[p for p in data['progress'] if p['quote_id']==self.quote_id]
        dialog=DeliveryDialog(self,self.store,data)
        if self.invoice_id:dialog.invoice.setCurrentIndex(dialog.invoice.findData(self.invoice_id))
        if dialog.exec():
            self.delivery_id=dialog.delivery_id
            if self.support_id:self.store.link_operation_document_delivery(self.support_id,self.delivery_id)
            self.refresh()
    def link(self):
        from .ui import FormDialog
        def act():
            if not self.delivery_id:raise ValueError('Confirma primero las cantidades entregadas y su fecha real.')
            choices=[(i['uuid']+' · '+i['concepts'],i['id']) for i in self.store.order_fulfillment(self.order_id)['invoices'] if i['active']]
            if not choices:raise ValueError('Adjunta primero una factura de esta operación.')
            def save(v):
                if not v['confirm']:raise ValueError('Confirma la comparación de productos y cantidades.')
                self.store.link_delivery_invoice(self.delivery_id,v['invoice_id'],v['notes'])
            dialog=FormDialog(self,'Relacionar recepción y factura',[('invoice_id','Factura',choices,choices[0][1]),('confirm','Confirmo la correspondencia de productos y cantidades','bool',False),('notes','Correspondencia / motivo *','multiline','')],validator=save);dialog.exec()
        self.run(act)
    def document(self):
        dialog=ClassifiedDocumentDialog(self,self.store,self.order_id,self.delivery_id)
        if dialog.exec():dialog.confirm_deliveries(self)
        self.refresh()
    def link_line(self):
        from .ui import FormDialog
        def act():
            if not self.delivery_id:raise ValueError('Confirma primero las cantidades y fecha de la recepción.')
            batch=self.data['batch'];invoices=[i for i in self.store.order_fulfillment(self.order_id)['invoices'] if i['active']]
            choices=[(i['uuid']+' · '+str(index+1)+' · '+item['Descripcion'],(i['id'],index)) for i in invoices for index,item in enumerate(i['data'].get('items',[]))]
            if not choices:raise ValueError('Adjunta primero el XML de la factura.')
            lines=[(line['snapshot']['name']+' · '+str(line['quantity']),line['id']) for line in batch['items']]
            def save(v):
                if not v['confirm']:raise ValueError('Confirma la correspondencia y, si aplica, la conversión de unidad.')
                self.store.link_delivery_invoice_line(v['line'],v['xml'][0],v['xml'][1],v['qty'],v['xml_qty'],v['notes'])
            FormDialog(self,'Relacionar partida de factura',[('line','Partida recibida',lines,lines[0][1]),('xml','Concepto XML',choices,choices[0][1]),
                ('qty','Cantidad de la recepción','number',1),('xml_qty','Cantidad equivalente en XML','number',1),('confirm','Confirmo productos, cantidades y unidades','bool',False),('notes','Correspondencia / conversión *','multiline','')],
                'Permite confirmar referencias diferentes o conversiones de unidad. No cambia las cantidades recibidas ni los importes de la factura.',validator=save).exec()
        self.run(act)
    def pdf(self):
        def act():
            from .delivery_pdf import delivery_pdf
            folio='ENT-'+str(self.delivery_id).zfill(6);target=self.store.pdfs/'entregas'/(folio+'.pdf')
            delivery_pdf(self.data,target,Path(__file__).resolve().parents[1]/'assets')
            # Una lista de entrega no es un recibo de dinero ni una factura.
            self.store.declare_operation_document(self.order_id,'Recibo',folio=folio,delivery_id=self.delivery_id,path=target,date=self.data['batch']['date'],notes='Relación administrativa de mercancía entregada. No acredita pago ni es CFDI.')
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        self.run(act)


class FlowAuditDialog(AdaptiveDialog):
    def __init__(self,parent,store):
        super().__init__(parent);self.store=store;self.host=parent;self.setWindowTitle('Atender entregas parciales y relaciones pendientes');self.resize(1100,650)
        from .ui import table,fill,button
        layout=QVBoxLayout(self);hint=QLabel('Revisión de todas las cotizaciones. Los vínculos ambiguos requieren tu confirmación; los documentos originales se conservan.');hint.setWordWrap(True);layout.addWidget(hint)
        self.rows=table(['Orden / grupo','Pendiente','Detalle']);layout.addWidget(self.rows,1)
        self.only_partial=QCheckBox('Solo mercancía parcialmente entregada');layout.insertWidget(1,self.only_partial);self.only_partial.toggled.connect(self.refresh);self.refresh()
        row=QHBoxLayout();row.addWidget(button('Ver comparación',self.open));row.addWidget(button('Usar última revisión tras validar',self.adopt));row.addStretch();row.addWidget(button('Cerrar',self.accept));layout.addLayout(row)
    def refresh(self):
        from .ui import fill
        self.data=self.store.flow_audit();rows=[dict(r,id=index) for index,r in enumerate(self.data) if not self.only_partial.isChecked() or r['kind']=='Entrega parcial']
        fill(self.rows,rows,['order','kind','detail'])
        for col,width in enumerate((175,225,690)):self.rows.setColumnWidth(col,width)
    def open(self):
        from .ui import selected
        try:
            row=selected(self.rows);DeliveryComparisonDialog(self,self.store,row['order_id'],row.get('delivery_id'),row.get('invoice_id')).exec();self.refresh()
        except Exception as exc:QMessageBox.warning(self,'Revisar',str(exc))
    def adopt(self):
        from .ui import selected
        try:
            row=selected(self.rows)
            if not row.get('quote_id'):raise ValueError('Selecciona un pendiente de última revisión.')
            self.store.adopt_latest_quote(row['quote_id']);QMessageBox.information(self,'Revisión adoptada','Se validaron cantidades y se conservaron las recepciones. Actualiza el mapa para ver el resultado.');self.accept()
        except Exception as exc:QMessageBox.warning(self,'Revisar',str(exc))
