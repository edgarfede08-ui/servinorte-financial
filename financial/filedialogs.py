from pathlib import Path
from PySide6.QtCore import Qt,QThread,Signal,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QCheckBox,QFileDialog,QTextEdit,QDialogButtonBox
from .ui import button,table,fill,selected,guarded
from .library import scan_folder,inspect_files
from .validation import cash,display_dates_text
from .models import Invoice

class LibraryScan(QThread):
    result=Signal(object)
    def __init__(self,folder,recursive,paths=None,parent=None):
        super().__init__(parent);self.folder=folder;self.recursive=recursive;self.paths=paths
    def run(self):
        try:
            value=inspect_files(self.paths,self.isInterruptionRequested) if self.paths is not None else scan_folder(self.folder,self.recursive,self.isInterruptionRequested)
        except Exception as exc:value=dict(groups=[],errors=[str(exc)],canceled=False)
        self.result.emit(value)

class LibraryDialog(QDialog):
    def __init__(self,parent,store,kinds=None,direction=None,require_xml=False,auto_scan=True):
        super().__init__(parent);self.store=store;self.kinds=kinds;self.direction=direction;self.require_xml=require_xml
        self.bundle=None;self.worker=None;self.closing=False;self.result_groups=[];self.scan_errors=[]
        self.setWindowTitle('Seleccionar folio de la carpeta');self.resize(1120,740)
        config=store.library_settings();root=QVBoxLayout(self)
        hint=QLabel('Elige un folio. Se relacionan sus PDF, XML y ZIP, incluso el XML contenido dentro del ZIP. Los originales de la carpeta se conservan.');hint.setWordWrap(True);root.addWidget(hint)
        folder_row=QHBoxLayout();self.folder=QLineEdit(config['folder']);folder_row.addWidget(self.folder,1)
        folder_row.addWidget(button('Elegir carpeta',self.choose_folder));folder_row.addWidget(button('Elegir archivos sueltos',self.choose_paths));root.addLayout(folder_row)
        controls=QHBoxLayout();self.recursive=QCheckBox('Incluir subcarpetas');self.recursive.setChecked(config['recursive'])
        controls.addWidget(self.recursive);controls.addWidget(button('Actualizar folios',self.scan,True));controls.addWidget(button('Ver incidencias',self.show_errors));controls.addStretch()
        self.search=QLineEdit();self.search.setPlaceholderText('Buscar folio, UUID, cliente o nombre de archivo');controls.addWidget(self.search,1);root.addLayout(controls)
        self.search.textChanged.connect(self.refresh)
        self.rows=table(['Folio / nombre','Archivos','Tipo','Fecha','Cliente / proveedor','Estado','UUID fiscal','Sustituye en XML'])
        root.addWidget(self.rows,1);self.rows.itemSelectionChanged.connect(self.detail)
        self.details=QTextEdit();self.details.setReadOnly(True);self.details.setMaximumHeight(125);root.addWidget(self.details)
        self.status=QLabel();self.status.setWordWrap(True);root.addWidget(self.status)
        controls=QHBoxLayout();controls.addStretch();controls.addWidget(button('Cancelar',self.reject))
        self.select_button=button('Seleccionar folio',self.select,True);controls.addWidget(self.select_button);root.addLayout(controls)
        self.rows.doubleClicked.connect(lambda _:self.select())
        if auto_scan:QTimer.singleShot(0,self.scan)
    @guarded
    def choose_folder(self):
        folder=QFileDialog.getExistingDirectory(self,'Carpeta de facturas y complementos',self.folder.text())
        if folder:self.folder.setText(folder);self.scan()
    @guarded
    def choose_paths(self):
        paths,_=QFileDialog.getOpenFileNames(self,'PDF/XML/ZIP de factura o complemento',self.folder.text(),'Documentos fiscales (*.pdf *.xml *.zip *.PDF *.XML *.ZIP)')
        if paths:self.start_scan(paths)
    @guarded
    def scan(self):self.start_scan()
    def start_scan(self,paths=None):
        if self.worker and self.worker.isRunning():raise ValueError('Espera a que termine el escaneo actual.')
        if paths:self.folder.setText(str(Path(paths[0]).parent))
        self.store.set_library_settings(self.folder.text(),self.recursive.isChecked())
        self.status.setText('Leyendo folios y documentos…');self.select_button.setEnabled(False)
        self.worker=LibraryScan(self.folder.text(),self.recursive.isChecked(),paths,self)
        self.worker.result.connect(self.set_results);self.worker.finished.connect(self.after_finished);self.worker.start()
    def set_results(self,result):
        if self.closing:return
        issuer=self.store.settings('issuer')['rfc'];registered={i['uuid'] for i in self.store.all(Invoice)}
        self.result_groups=[]
        for g in result['groups']:
            parsed=g.get('parsed')
            if parsed:
                if self.kinds and g['kind'] not in self.kinds:continue
                direction='Emitida' if parsed['issuer_rfc']==issuer else ('Recibida' if parsed['receiver_rfc']==issuer else 'Otro RFC')
                if self.direction and direction!=self.direction:continue
                g=dict(g,client=parsed['receiver_name'] if direction=='Emitida' else parsed['issuer_name'])
                g['kind_label']=dict(I='Factura',E='Nota de crédito',P='Complemento').get(g['kind'],g['kind'])+' / '+direction
            else:g=dict(g,kind_label='PDF / evidencia')
            if g['uuid'] in registered and not g['problem']:g['status']='Ya registrado; relacionar archivos faltantes'
            self.result_groups.append(g)
        self.refresh();self.rows.sortItems(3,Qt.SortOrder.DescendingOrder)
        if self.rows.rowCount():self.rows.selectRow(0)
        self.select_button.setEnabled(True)
        self.status.setText(f'{len(self.result_groups)} folios encontrados. '+(f'{len(result["errors"])} archivo(s) requieren revisión.' if result['errors'] else ''))
        if result['errors']:self.details.setPlainText('\n'.join(result['errors']))
        self.scan_errors=result['errors']
    def show_errors(self):self.details.setPlainText('\n'.join(self.scan_errors) or 'Sin incidencias de lectura.')
    def refresh(self,*args):
        from .service import normalize
        needle=normalize(self.search.text())
        rows=[g for g in self.result_groups if needle in normalize(g['folio']+' '+g['uuid']+' '+g['client']+' '+' '.join(x['name'] for x in g['files']))]
        fill(self.rows,rows,['folio','formats','kind_label','date','client','status','uuid','corrects'])
        self.rows.setColumnWidth(0,270);self.rows.setColumnWidth(1,150);self.rows.setColumnWidth(2,170);self.rows.setColumnWidth(4,240);self.rows.setColumnWidth(5,260);self.rows.setColumnWidth(6,300)
    def detail(self):
        try:g=selected(self.rows)
        except ValueError:return
        text='\n'.join(x['name']+'  ['+x['kind']+']'+(' · dentro de '+Path(x['path']).name if x.get('member') else '') for x in g['files'])
        if g['corrects']:text+='\nRelación 04 del XML: '+g['corrects']
        self.details.setPlainText(text)
    @guarded
    def select(self):
        if self.worker and self.worker.isRunning():return
        bundle=selected(self.rows)
        if bundle['problem']:raise ValueError(bundle['problem'])
        if self.require_xml and not bundle['parsed']:raise ValueError('Este folio necesita su XML fiscal para registrar la corrección.')
        self.bundle=bundle;self.accept()
    def reject(self):
        if self.worker and self.worker.isRunning():
            self.closing=True;self.worker.requestInterruption();self.status.setText('Terminando escaneo…');return
        super().reject()
    def after_finished(self):
        if self.closing:super().reject()
    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():self.reject();event.ignore()
        else:event.accept()

class CorrectionDialog(QDialog):
    def __init__(self,parent,store,original):
        super().__init__(parent);self.store=store;self.original=original;self.bundle=None;self.correction_id=None
        self.setWindowTitle('Registrar '+('complemento corregido' if original['kind']=='P' else 'factura corregida'));self.resize(820,640)
        root=QVBoxLayout(self)
        text=QLabel('Original: '+original['uuid']+'\nTotal: '+cash(original['total'],original['currency']));text.setWordWrap(True);root.addWidget(text)
        root.addWidget(button('Seleccionar folio o archivos corregidos (PDF/XML/ZIP)',self.choose,True))
        self.preview=QTextEdit();self.preview.setReadOnly(True);root.addWidget(self.preview,1)
        root.addWidget(QLabel('Motivo / error corregido *'));self.reason=QTextEdit();self.reason.setMaximumHeight(95);root.addWidget(self.reason)
        self.apply_now=QCheckBox('Aplicar sustitución a los saldos del programa ahora');root.addWidget(self.apply_now)
        self.transfer=QCheckBox('Conservar cobros/pagos confirmados al sustituir la factura');self.transfer.setChecked(True);self.transfer.setVisible(original['kind']!='P');root.addWidget(self.transfer)
        hint=QLabel('El documento anterior y sus archivos se conservan. Registrar deja el corregido pendiente; aplicar evita duplicar sus saldos. No solicita cancelación ni timbrado en SAT.');hint.setWordWrap(True);root.addWidget(hint)
        self.error=QLabel();self.error.setWordWrap(True);self.error.setStyleSheet('color:#b04141');root.addWidget(self.error)
        actions=QHBoxLayout();actions.addStretch();actions.addWidget(button('Cancelar',self.reject));actions.addWidget(button('Guardar corrección',self.save,True));root.addLayout(actions)
    @guarded
    def choose(self):
        picker=LibraryDialog(self,self.store,kinds={self.original['kind']},direction=self.original['direction'],require_xml=True)
        if picker.exec():
            self.bundle=picker.bundle;parsed=self.bundle['parsed']
            related={uid for rel in parsed['data']['relations'] if rel['type']=='04' for uid in rel['uuids']}
            self.preview.setPlainText(display_dates_text('Corregido: '+parsed['uuid']+'\nFecha: '+parsed['date']+'\nTotal: '+cash(parsed['total'],parsed['currency'])+'\nArchivos: '+self.bundle['formats']+'\nRelación: '+('XML 04: '+', '.join(sorted(related)) if related else 'Registro administrativo; sin relación 04 en el XML')+'\n\n'+'\n'.join(x['name'] for x in self.bundle['files'])))
            if self.original['kind']=='P':
                def payments_text(data):
                    return '\n'.join(doc['date']+' · '+doc['invoice_uuid']+' · '+cash(doc['amount'],doc['currency']) for doc in data.get('payments',[])) or 'Sin pagos relacionados'
                self.preview.append(display_dates_text('\nPagos del original:\n'+payments_text(self.original['data'])+'\n\nPagos del corregido:\n'+payments_text(parsed['data'])))
    def save(self):
        try:
            if not self.bundle:raise ValueError('Selecciona el folio corregido con su XML.')
            self.correction_id=self.store.register_correction_bundle(self.original['id'],self.bundle,self.reason.toPlainText(),self.apply_now.isChecked(),self.transfer.isChecked());self.accept()
        except Exception as exc:self.error.setText(str(exc))
