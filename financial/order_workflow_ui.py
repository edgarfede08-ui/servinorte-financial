"""Edición de seguimiento con documentos preparados y conciliación visible."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QTabWidget,QCheckBox,QComboBox,QFileDialog,QWidget)
from .ui import FormDialog,SearchCombo,EditableHistoryCombo,table,fill,selected,button,guarded
from .compact_widgets import AdaptiveDialog
from .models import Invoice,Order
from .validation import STATES,cash,display_date,number,today
from .payment_plans import FISCAL_MODES
from .library import inspect_files

class RegisteredFolioDialog(AdaptiveDialog):
    def __init__(self,parent,store,order_id):
        super().__init__(parent);self.choice=None;self.setWindowTitle('Buscar folio ya registrado');self.resize(1000,590)
        root=QVBoxLayout(self);hint=QLabel('Busca por UUID, folio, cliente o archivo. Solo se ofrecen CFDI compatibles y evidencias de esta orden. Un complemento encuentra sus facturas por UUID.');hint.setWordWrap(True);root.addWidget(hint)
        self.search=QLineEdit();self.search.setPlaceholderText('Escribe un folio, UUID o nombre');root.addWidget(self.search)
        self.rows=table(['Tipo','Folio / archivo','Fecha','Relación','UUID','Archivos']);root.addWidget(self.rows,1)
        self.data=store.order_fiscal_choices(order_id);self.search.textChanged.connect(self.refresh)
        self.error=QLabel();self.error.setWordWrap(True);root.addWidget(self.error)
        bar=QHBoxLayout();bar.addStretch();bar.addWidget(button('Cancelar',self.reject));bar.addWidget(button('Usar folio',self.choose,True));root.addLayout(bar)
        self.rows.doubleClicked.connect(lambda _:self.choose());self.refresh()
    def refresh(self):
        from .service import normalize
        needle=normalize(self.search.text());rows=[r for r in self.data if needle in normalize(' '.join(str(r.get(k,'')) for k in ('folio','uuid','receiver_name','relation','formats')))]
        fill(self.rows,rows,['type','folio','date','relation','uuid','formats']);self.rows.setColumnWidth(0,150);self.rows.setColumnWidth(1,200);self.rows.setColumnWidth(3,225);self.rows.setColumnWidth(4,300)
    def choose(self):
        try:self.choice=selected(self.rows);self.accept()
        except ValueError as exc:self.error.setText(str(exc))

def order_fields(order):
    return [(k,label,kind,order[k]) for k,label,kind in [('concept','Concepto','multiline'),('total','Total administrativo','number'),
        ('fiscal_mode','Comprobante de la operación',FISCAL_MODES),('state','Estado',STATES),('requires_po','Requiere orden de compra','bool'),
        ('requisition','Requisición','text'),('document_type','Tipo documento','text'),('document_code','Código documento / OC','text'),
        ('controlled','Compra controlada','bool'),('po_status','Estatus OC',['','AUTORIZADA','CUMPLIDA','CANCELADA','EN PROCESO']),
        ('delivery_date','Entrega programada general','date'),('due_date','Pago estimado general (respaldo)','date'),('pending','Qué está pendiente','multiline'),('comments','Comentarios','multiline')]]

class OrderWorkflowDialog(FormDialog):
    def __init__(self,parent,store,order,fields=None):
        self.store=store;self.order=order;self.invoice_ids=set(store.suggested_order_folios(order['id']));self.attachment_ids=set();self.bundles=[];self.matches={};self.preview=None
        super().__init__(parent,'Seguimiento '+order['code'],fields if fields is not None else order_fields(order),
            '1. Elige el estado. 2. Revisa documentos y cobros. 3. Guarda todo junto. Los estados del portal se confirman manualmente.')
        self.resize(1060,710)
        root=self.layout();scroll=root.takeAt(1).widget();self.tabs=QTabWidget();self.tabs.addTab(scroll,'Operación y estado');root.insertWidget(1,self.tabs,1)
        page=QWidget();body=QVBoxLayout(page);self.tabs.addTab(page,'Documentos y conciliación')
        self.scope=QLabel();self.scope.setWordWrap(True);body.addWidget(self.scope)
        self.document_kind=QComboBox();self.document_kind.addItem('Declara el tipo de los archivos nuevos…','')
        for kind in ('Factura','Complemento de pago','Recibo'):self.document_kind.addItem(kind,kind)
        body.addWidget(self.document_kind)
        bar=QHBoxLayout();bar.addWidget(button('Buscar folio registrado',self.choose_registered,True));bar.addWidget(button('Adjuntar XML / PDF / ZIP',self.choose_files));bar.addWidget(button('Quitar selección nueva',self.remove_document));bar.addStretch();body.addLayout(bar)
        self.documents=table(['Tipo','Folio / archivo','UUID','Relación','Archivos']);body.addWidget(self.documents,1)
        self.reconcile=QCheckBox('Conciliar los cobros de estos complementos al guardar');body.addWidget(self.reconcile)
        self.payment_rows=table(['FechaPago XML','Importe','Factura relacionada','Resultado','Cobro que se utilizará']);body.addWidget(self.payment_rows,1)
        self.confirm_dates=QCheckBox('Confirmo usar FechaPago del XML si difiere de la fecha del cobro manual');self.confirm_dates.setToolTip('Conserva importe, banco, movimiento y comprobantes. Registra en bitácora las fechas anterior y nueva.');body.addWidget(self.confirm_dates)
        self.confirm_evidence=QCheckBox('Confirmo esta etapa con PDF/ZIP; queda pendiente el XML fiscal');body.addWidget(self.confirm_evidence)
        hint=QLabel('Guardar aplica juntos el estado, documentos y cobros. Cancelar descarta la preparación. La fecha elegida determina el periodo fiscal y estado de cuenta. Un PDF solo respalda la etapa administrativa: no genera impuestos ni acredita dinero recibido.');hint.setWordWrap(True);body.addWidget(hint)
        immediate=QWidget();pue_layout=QVBoxLayout(immediate);self.tabs.addTab(immediate,'Pago inmediato / PUE')
        hint=QLabel('Para una factura PUE puedes declarar aquí que ya recibiste el dinero, incluido efectivo sin comprobante bancario. Se registra un cobro real y se actualizan saldo y análisis fiscal al guardar.');hint.setWordWrap(True);pue_layout.addWidget(hint)
        self.pue_invoice=QComboBox();pue_layout.addWidget(self.pue_invoice)
        self.pue_summary=QLabel();self.pue_summary.setWordWrap(True);pue_layout.addWidget(self.pue_summary)
        self.pue_confirm=QCheckBox('Confirmo que recibí el pago de esta factura PUE');pue_layout.addWidget(self.pue_confirm)
        form=QFormLayout();self.pue_reuse=QComboBox();form.addRow('Cobro que se utilizará',self.pue_reuse)
        self.pue_date=QLineEdit();self.pue_date.setPlaceholderText('DD-MM-YYYY');form.addRow('Fecha real del cobro',self.pue_date)
        self.pue_bank=EditableHistoryCombo();self.pue_bank.addItems(['Efectivo','Transferencia','Tarjeta de débito','Tarjeta de crédito','Cheque','Otro']);form.addRow('Medio de pago / banco',self.pue_bank)
        self.pue_movement=QLineEdit();form.addRow('Referencia (opcional)',self.pue_movement)
        self.pue_notes=QLineEdit();form.addRow('Notas (opcional)',self.pue_notes);pue_layout.addLayout(form)
        self.pue_mark_paid=QCheckBox('Cambiar la orden a Pago recibido si queda liquidada');self.pue_mark_paid.setChecked(True);pue_layout.addWidget(self.pue_mark_paid)
        hint=QLabel('La fecha puede ser anterior a la factura si primero recibiste el pago. Confirma la fecha real: determina el mes del ingreso. Un PUE ya liquidado no vuelve a generar cobros. Para PPD utiliza Documentos y conciliación.');hint.setWordWrap(True);pue_layout.addWidget(hint);pue_layout.addStretch()
        self._pue_uuid=None
        self.pue_invoice.currentIndexChanged.connect(self.pue_invoice_changed);self.pue_reuse.currentIndexChanged.connect(self.pue_reuse_changed);self.pue_confirm.toggled.connect(self.update_pue_controls)
        for k in ('requisition','document_type','document_code','po_status'):self.widgets[k].setEnabled(order['requires_po'])
        self.widgets['requires_po'].toggled.connect(lambda value:[self.widgets[k].setEnabled(value) for k in ('requisition','document_type','document_code','po_status')])
        self.widgets['state'].currentIndexChanged.connect(self.state_changed)
        self.reconcile.toggled.connect(lambda _:self.update_date_confirmation())
        self.refresh_preview();self.state_changed()
        if any(i['kind']=='P' for i in self.preview['documents']):self.tabs.setCurrentIndex(1)
        elif self.preview['immediate']:self.tabs.setCurrentIndex(2)
    def state_changed(self):
        try:state=self.widgets['state'].currentData()
        except ValueError:return
        relevant=state in (STATES[4],STATES[6]);self.confirm_evidence.setVisible(relevant)
        if not relevant:self.confirm_evidence.setChecked(False)
        if state==STATES[6]:self.reconcile.setChecked(True)
        if relevant:self.tabs.setCurrentIndex(1)
        if state==STATES[5] and self.preview and self.preview['immediate']:self.tabs.setCurrentIndex(2)
        self.update_scope()
        self.update_date_confirmation()
        self.refresh_pue()
    def refresh_pue(self):
        current=self.pue_invoice.currentData();self.pue_invoice.blockSignals(True);self.pue_invoice.clear()
        for p in self.preview['immediate']:
            self.pue_invoice.addItem(f'{p["folio"] or p["uuid"]} · PUE · Saldo {cash(p["remaining"])}',p['uuid'])
        idx=self.pue_invoice.findData(current)
        if idx>=0:self.pue_invoice.setCurrentIndex(idx)
        self.pue_invoice.blockSignals(False);self.pue_invoice_changed()
    def pue_invoice_changed(self,*args):
        plan=next((p for p in self.preview['immediate'] if p['uuid']==self.pue_invoice.currentData()),None) if self.preview else None
        self.pue_confirm.setEnabled(bool(plan));self.pue_invoice.setEnabled(bool(plan))
        if not plan:
            self.pue_confirm.setChecked(False);self.pue_summary.setText('Adjunta o selecciona una factura PUE para habilitar la confirmación. Los cobros PPD se concilian en la otra pestaña.');self.update_pue_controls();return
        changed=plan['uuid']!=self._pue_uuid;self._pue_uuid=plan['uuid']
        self.pue_summary.setText(f'Total: {cash(plan["total"])} · Cobros vinculados: {cash(plan["received"])} · Saldo a confirmar: {cash(plan["remaining"])}'+('\nYa está liquidada; no se generará otro cobro.' if not plan['remaining'] else ''))
        old=self.pue_reuse.currentData();self.pue_reuse.blockSignals(True);self.pue_reuse.clear()
        self.pue_reuse.addItem('Registrar el saldo recibido (si no existe cobro)',None)
        for p in plan['candidates']:self.pue_reuse.addItem(f'Reutilizar #{p["id"]} · {display_date(p["date"])} · {cash(p["amount"])}',p['id'])
        desired=plan['candidates'][0]['id'] if changed and len(plan['candidates'])==1 else old
        idx=self.pue_reuse.findData(desired)
        if idx>=0:self.pue_reuse.setCurrentIndex(idx)
        self.pue_reuse.blockSignals(False)
        if changed:
            self.pue_confirm.setChecked(False);self.pue_date.setText(display_date(min(plan['date'],today())));self.pue_bank.setEditText('Efectivo');self.pue_movement.clear();self.pue_notes.clear()
        self.pue_reuse_changed()
    def pue_reuse_changed(self,*args):
        plan=next((p for p in self.preview['immediate'] if p['uuid']==self.pue_invoice.currentData()),None) if self.preview else None
        existing=next((p for p in plan['candidates'] if p['id']==self.pue_reuse.currentData()),None) if plan else None
        if existing:
            self.pue_date.setText(display_date(existing['date']));self.pue_bank.setEditText(existing['bank'] or 'Efectivo');self.pue_movement.setText(existing['movement'])
        self.update_pue_controls()
    def update_pue_controls(self,*args):
        plan=next((p for p in self.preview['immediate'] if p['uuid']==self.pue_invoice.currentData()),None) if self.preview else None
        enabled=bool(plan and plan['remaining'] and self.pue_confirm.isChecked());reused=bool(self.pue_reuse.currentData())
        self.pue_reuse.setEnabled(enabled);self.pue_mark_paid.setEnabled(bool(plan and self.pue_confirm.isChecked()))
        for field in (self.pue_date,self.pue_bank,self.pue_movement):field.setEnabled(enabled and not reused)
        self.pue_notes.setEnabled(enabled and not reused)
    def update_scope(self):
        if not self.preview:return
        try:state=self.widgets['state'].currentData()
        except ValueError:state='Selecciona un estado de la lista'
        self.scope.setText(f'{self.order["code"]} · Estado a guardar: {state}\n{len(self.preview["documents"])} CFDI y {len(self.preview["payments"])} movimiento(s) relacionado(s). Reutiliza el cobro manual si ya lo registraste. Solo se concilia esta orden.')
    @guarded
    def choose_registered(self):
        picker=RegisteredFolioDialog(self,self.store,self.order['id'])
        if picker.exec():self.add_registered(picker.choice)
    def add_registered(self,choice):
        old_invoices=set(self.invoice_ids);old_attachments=set(self.attachment_ids)
        try:
            if choice.get('invoice_id'):self.invoice_ids.add(choice['invoice_id'])
            else:self.attachment_ids.add(choice['attachment_id'])
            self.refresh_preview()
        except Exception:
            self.invoice_ids=old_invoices;self.attachment_ids=old_attachments;raise
    @guarded
    def choose_files(self):
        files,_=QFileDialog.getOpenFileNames(self,'Adjuntar factura o complemento',self.store.library_settings()['folder'],'Documentos fiscales (*.xml *.pdf *.zip *.XML *.PDF *.ZIP)')
        if files:self.stage_files(files)
    def stage_files(self,paths):
        result=inspect_files(paths)
        if result['errors']:raise ValueError('\n'.join(result['errors']))
        if not result['groups']:raise ValueError('No se encontraron documentos PDF/XML/ZIP.')
        previous=list(self.bundles)
        try:
            for bundle in result['groups']:
                if bundle not in self.bundles:self.bundles.append(bundle)
            self.refresh_preview()
        except Exception:
            self.bundles=previous;raise
    @guarded
    def remove_document(self):
        row=selected(self.documents)
        if row.get('bundle_index') is not None:self.bundles.pop(row['bundle_index'])
        elif row.get('attachment_id'):self.attachment_ids.discard(row['attachment_id'])
        elif row.get('invoice_id'):
            inv=self.store.get(Invoice,row['invoice_id'])
            if inv['order_id']==self.order['id']:raise ValueError('La factura ya está vinculada. Esta ventana conserva los vínculos previos.')
            if inv['kind']=='P':raise ValueError('Complemento detectado por UUID. Desactiva Conciliar si todavía no deseas aplicar sus pagos; el XML registrado se conserva.')
            self.invoice_ids.discard(row['invoice_id'])
        self.refresh_preview()
    def refresh_preview(self):
        self.preview=self.store.workflow_documents(self.order['id'],self.invoice_ids,self.bundles)
        # Los UUID del REP encuentran sus facturas ya registradas sin elegirlas una por una.
        all_choices=self.store.order_fiscal_choices(self.order['id'])
        registered={r['invoice_id']:r for r in all_choices if r['invoice_id']}
        rows=[]
        for inv in self.preview['documents']:
            rows.append(dict(id='invoice:'+inv['uuid'],invoice_id=inv['id'],type='Complemento' if inv['kind']=='P' else 'Factura' if inv['kind']=='I' else 'Nota de crédito',
                folio=inv['folio'] or inv['uuid'],uuid=inv['uuid'],relation='Ya vinculado' if inv['order_id']==self.order['id'] else 'Se relacionará por UUID' if inv['kind']=='P' else 'Se vinculará al guardar',formats=registered.get(inv['id'],{}).get('formats','XML')+' registrado' if inv['id'] else 'XML preparado'))
        for index,b in enumerate(self.bundles):rows.append(dict(id='bundle:'+str(index),bundle_index=index,type='Archivos preparados',folio=b['folio'],uuid=b['uuid'],relation='Pendiente de guardar',formats=b['formats']))
        choices={r['attachment_id']:r for r in all_choices if r['attachment_id']}
        for ident in self.attachment_ids:
            a=choices.get(ident)
            if a:rows.append(dict(a,id='attachment:'+str(ident),relation='Evidencia seleccionada'))
        fill(self.documents,rows,['type','folio','uuid','relation','formats']);self.documents.setColumnWidth(0,145);self.documents.setColumnWidth(1,210);self.documents.setColumnWidth(2,300);self.documents.setColumnWidth(3,190)
        old={key:w.currentData() for key,w in self.matches.items()};self.matches={}
        payments=[dict(p,id=p['key'],invoice=p['invoice_uuid'],action=p['action']) for p in self.preview['payments']]
        fill(self.payment_rows,payments,['date','amount','invoice','action','choice'],sortable=False)
        for row,p in enumerate(payments):
            combo=QComboBox();combo.setMinimumWidth(280)
            if p['existing']:
                combo.addItem('Cobro #'+str(p['existing']['id'])+' · '+display_date(p['existing']['date']),p['existing']['id']);combo.setEnabled(False)
            else:
                combo.addItem('Registrar desde XML (si no existe cobro)',None)
                for candidate in p['candidates']:
                    combo.addItem(f'Reutilizar #{candidate["id"]} · {display_date(candidate["date"])} · {cash(candidate["amount"])}',candidate['id'])
                desired=old.get(p['key'],p['suggested']);idx=combo.findData(desired)
                if idx>=0:combo.setCurrentIndex(idx)
            self.matches[p['key']]=combo;self.payment_rows.setCellWidget(row,4,combo);combo.currentIndexChanged.connect(self.update_date_confirmation)
        for column,width in enumerate((125,105,300,175,330)):self.payment_rows.setColumnWidth(column,width)
        self.update_scope()
        self.update_date_confirmation()
        self.refresh_pue()
    def update_date_confirmation(self,*args):
        changes=[]
        if self.reconcile.isChecked() and self.preview:
            for p in self.preview['payments']:
                if p['existing']:continue
                ident=self.matches[p['key']].currentData()
                candidate=next((c for c in p['candidates'] if c['id']==ident),None)
                if candidate and candidate['date']!=p['date']:changes.append(f'#{ident}: {display_date(candidate["date"])} → {display_date(p["date"])}')
        self.confirm_dates.setEnabled(bool(changes))
        if not changes:self.confirm_dates.setChecked(False)
        self.confirm_dates.setText('Confirmo corregir la fecha con FechaPago del XML: '+(changes[0]+(f' (+{len(changes)-1} más; ver detalle)' if len(changes)>1 else '') if changes else 'sin cambios de fecha'))
        self.confirm_dates.setToolTip('\n'.join(changes)+'\nConserva banco, movimiento y comprobantes. El cambio queda en bitácora.')
    def save(self):
        try:
            if self.bundles and not self.document_kind.currentData():raise ValueError('Declara si los archivos nuevos son factura, complemento o recibo. Para corregidos usa Refacturación en el mapa.')
            values=self.values()
            if number(values['total'],'Total')==self.order['total']:
                values.pop('total',None) # Al vincular XML, el importe fiscal determina el total.
            matches={key:w.currentData() for key,w in self.matches.items() if w.isEnabled() and w.currentData() is not None}
            pue=None
            if self.pue_confirm.isChecked():pue=dict(confirmed=True,uuid=self.pue_invoice.currentData(),date=self.pue_date.text().strip(),bank=self.pue_bank.currentData(),movement=self.pue_movement.text().strip(),notes=self.pue_notes.text().strip(),payment_id=self.pue_reuse.currentData(),mark_paid=self.pue_mark_paid.isChecked())
            self.store.save_order_workflow(self.order['id'],values,self.invoice_ids,self.bundles,matches,self.reconcile.isChecked(),self.confirm_dates.isChecked(),self.attachment_ids,self.confirm_evidence.isChecked(),pue_confirmation=pue,document_kind=self.document_kind.currentData() or None)
            self.result_data=values;self.accept()
        except Exception as exc:
            self.error.setText(str(exc));self.tabs.setCurrentIndex(2 if self.pue_confirm.isChecked() or self.widgets['state'].currentText()==STATES[5] and self.preview['immediate'] else 1)

