"""Visor local Archify: mapa de ramas, cronología y acceso a la fuente del nodo."""
from pathlib import Path
from tempfile import mkdtemp
import shutil
from PySide6.QtCore import Qt,QUrl,QThread,Signal,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QLineEdit,
    QCheckBox,QApplication,QSplitter,QListWidget,QListWidgetItem,QTextEdit,QPushButton,QFileDialog,QMessageBox)
from .compact_widgets import AdaptiveDialog
from .tracking_map import tracking_snapshot,map_model,render_map,TITLES
from .validation import display_date,cash
from .service import normalize


class MapRenderWorker(QThread):
    result=Signal(object,str)
    def __init__(self,snapshot,order_id,search,include_cancelled,mode,folder,base,full_history,parent):
        super().__init__(parent);self.args=(snapshot,order_id,search,include_cancelled);self.mode=mode;self.folder=folder;self.base=base;self.full_history=full_history
    def run(self):
        try:
            model=map_model(*self.args);path=render_map(model,self.folder,self.mode,self.base,self.full_history)
            self.result.emit(dict(model=model,path=path),'')
        except Exception as exc:self.result.emit(None,str(exc))


class TrackingMapDialog(AdaptiveDialog):
    def __init__(self,host,order_id=None):
        super().__init__(host);self.host=host;self.worker=None;self.model=None;self.html=None;self.nodes={};self.selected_node=None;self.map_scale=1.0
        self.setWindowTitle('Mapa de cotizaciones · Archify');self.resize(1280,800)
        self.work_folder=Path(mkdtemp(prefix='servinorte-mapa-'));self.work_folder.chmod(0o700);self.render_count=0
        layout=QVBoxLayout(self);layout.setContentsMargins(8,7,8,7);layout.setSpacing(5)
        bar=QHBoxLayout();self.order=QComboBox();self.order.setMinimumContentsLength(20);self.order.setMaximumWidth(370)
        self.order.addItem('Todas las operaciones',None)
        for row in reversed(host.store.orders()):self.order.addItem(row['code']+' · '+row['client'],row['id'])
        if order_id is not None:self.order.setCurrentIndex(self.order.findData(order_id))
        bar.addWidget(self.order,1);self.mode=QComboBox();self.mode.addItem('Mapa de ramas','tree');self.mode.addItem('Línea temporal por día','timeline');bar.addWidget(self.mode)
        self.refresh_button=QPushButton('Actualizar mapa');self.refresh_button.clicked.connect(self.refresh);bar.addWidget(self.refresh_button);layout.addLayout(bar)
        bar=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText('Filtrar operaciones por cliente, orden, concepto o UUID…');self.search.setClearButtonEnabled(True);bar.addWidget(self.search,1)
        self.cancelled=QCheckBox('Incluir canceladas');self.cancelled.setChecked(True);bar.addWidget(self.cancelled);self.full_history=QCheckBox('Bitácora auxiliar');bar.addWidget(self.full_history);layout.addLayout(bar)
        controls=QHBoxLayout()
        for label,callback in [('−',lambda:self.zoom_map(.8)),('+',lambda:self.zoom_map(1.25)),('Encajar',lambda:self.zoom_map(fit=True)),('Centrar origen',self.center_origin)]:
            control=QPushButton(label);control.clicked.connect(callback);controls.addWidget(control)
        self.detail_toggle=QPushButton('Mostrar detalle / buscador');self.detail_toggle.setCheckable(True);controls.addWidget(self.detail_toggle);controls.addStretch();layout.addLayout(controls)
        self.hint=QLabel('Ramas ordenadas por fecha; las conexiones indican vínculos registrados. Usa Mostrar detalle / buscador para consultar notas y abrir el registro. '
            'Usa +/− para plegar ramas y los controles del visor para acercar. La bitácora original conserva cada movimiento.');self.hint.setWordWrap(True);self.hint.setStyleSheet('font-size:8pt;color:#617889;');layout.addWidget(self.hint)
        split=QSplitter(Qt.Orientation.Horizontal);self.splitter=split;self.web=self.make_view();split.addWidget(self.web)
        side=QWidget();self.detail_side=side;side.setMinimumWidth(220);side.setMaximumWidth(390);box=QVBoxLayout(side);box.setContentsMargins(3,0,0,0)
        self.find=QLineEdit();self.find.setPlaceholderText('Buscar un nodo del mapa…');self.find.setClearButtonEnabled(True);box.addWidget(self.find)
        self.list=QListWidget();self.list.setObjectName('searchResults');box.addWidget(self.list,2)
        self.detail=QTextEdit();self.detail.setReadOnly(True);self.detail.setMinimumHeight(100);box.addWidget(self.detail,1)
        self.open_button=QPushButton('Abrir registro de origen');self.open_button.clicked.connect(self.open_source);self.open_button.setEnabled(False);box.addWidget(self.open_button)
        split.addWidget(side);split.setStretchFactor(0,4);split.setStretchFactor(1,1);split.setSizes([890,285]);side.hide();self.detail_toggle.toggled.connect(side.setVisible);layout.addWidget(split,1)
        self.status=QLabel('Preparando mapa…');self.status.setWordWrap(True);self.status.setStyleSheet('font-size:8pt;');layout.addWidget(self.status)
        bar=QHBoxLayout();self.export_button=QPushButton('Guardar HTML interactivo');self.export_button.clicked.connect(self.export_html);self.export_button.setEnabled(False);bar.addWidget(self.export_button)
        self.browser_button=QPushButton('Abrir en navegador');self.browser_button.clicked.connect(self.open_browser);self.browser_button.setEnabled(False);bar.addWidget(self.browser_button)
        bar.addStretch();close=QPushButton('Cerrar');close.clicked.connect(self.reject);bar.addWidget(close);layout.addLayout(bar)
        self.order.currentIndexChanged.connect(self.refresh);self.mode.currentIndexChanged.connect(self.refresh);self.cancelled.toggled.connect(self.refresh);self.full_history.toggled.connect(self.refresh)
        self.debounce=QTimer(self);self.debounce.setSingleShot(True);self.debounce.setInterval(350);self.debounce.timeout.connect(self.refresh);self.search.textChanged.connect(lambda _:self.debounce.start())
        self.find.textChanged.connect(self.filter_nodes);self.list.currentItemChanged.connect(self.show_node)
        QTimer.singleShot(0,self.refresh)
    def make_view(self):
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import QWebEnginePage,QWebEngineProfile,QWebEngineUrlRequestInterceptor,QWebEngineSettings
        class LocalRequests(QWebEngineUrlRequestInterceptor):
            def interceptRequest(self,info):
                if info.requestUrl().scheme() not in ('file','data','qrc','blob','about'):info.block(True)
        class MapPage(QWebEnginePage):
            def acceptNavigationRequest(page,url,navigation_type,is_main):
                if url.scheme()=='about':return True
                return url.scheme()=='file' and url.toLocalFile()==str(self.html or '')
        self.profile=QWebEngineProfile(QApplication.instance());self.destroyed.connect(self.profile.deleteLater);self.interceptor=LocalRequests(self.profile);self.profile.setUrlRequestInterceptor(self.interceptor)
        self.profile.downloadRequested.connect(self.download)
        view=QWebEngineView(self);self.web_page=MapPage(self.profile,view);view.setPage(self.web_page)
        for option in (QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,
                       QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls,
                       QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows):view.settings().setAttribute(option,False)
        view.loadFinished.connect(self.loaded)
        return view
    def busy(self):return self.worker is not None and self.worker.isRunning()
    def refresh(self,*_):
        if self.busy():self.pending_refresh=True;return
        self.pending_refresh=False
        try:
            snapshot=tracking_snapshot(self.host.store);self.render_count+=1;folder=self.work_folder/str(self.render_count)
            self.worker=MapRenderWorker(snapshot,self.order.currentData(),self.search.text(),self.cancelled.isChecked(),self.mode.currentData(),folder,self.host.base,self.full_history.isChecked(),self)
            self.worker.result.connect(self.rendered);self.worker.finished.connect(self.finished_render);self.worker.start()
            self.status.setText('Construyendo mapa con los datos actuales…');self.refresh_button.setEnabled(False)
        except Exception as exc:self.status.setText(str(exc))
    def finished_render(self):
        self.refresh_button.setEnabled(True)
        if self.pending_refresh:QTimer.singleShot(0,self.refresh)
    def rendered(self,result,error):
        if error:
            self.status.setText(error+(' Se conserva la vista anterior.' if self.html else ''));return
        self.model=result['model'];self.nodes={n['id']:n for n in self.model['nodes']};self.html=result['path'];self.export_button.setEnabled(True);self.browser_button.setEnabled(True)
        self.web.load(QUrl.fromLocalFile(str(self.html)));self.filter_nodes()
        self.status.setText(f'{self.model["order_count"]} operaciones · {len([n for n in self.nodes.values() if self.full_history.isChecked() or n["kind"]!="history"])} nodos visibles · {self.model["grouped_count"]} agrupaciones 0-1 · {self.model["source_event_count"]} entradas originales de bitácora conservadas. '
            +('Eje por día; 00:00 es posición del día, no hora real.' if self.mode.currentData()=='timeline' else 'Las distancias entre nodos no representan duración.'))
    def loaded(self,ok):
        if not ok:self.status.setText('No se pudo mostrar el mapa. Puedes usar Guardar HTML interactivo.');return
        self.map_scale=.9;self.apply_scale();QTimer.singleShot(200,self.center_origin)
    def apply_scale(self):
        self.web_page.runJavaScript("""(()=>{const svg=document.querySelector('.diagram-container > svg');if(!svg)return;
          const box=svg.viewBox.baseVal, container=svg.parentElement;
          container.style.overflow='visible';container.style.maxWidth='none';
          svg.style.width=(box.width*SCALE)+'px';svg.style.height=(box.height*SCALE)+'px';svg.style.maxWidth='none';
        })();""".replace('SCALE',str(self.map_scale)))
    def zoom_map(self,factor=1,fit=False):
        if fit:
            self.web_page.runJavaScript("JSON.stringify((()=>{const s=document.querySelector('.diagram-container > svg');return s?{w:s.viewBox.baseVal.width,v:innerWidth}:null})())",self.fit_result)
        else:self.map_scale=max(.2,min(2.5,self.map_scale*factor));self.apply_scale()
    def fit_result(self,value):
        import json
        try:
            size=json.loads(value);self.map_scale=max(.2,min(2.5,(size['v']-55)/size['w']));self.apply_scale();self.center_origin()
        except (ValueError,TypeError,KeyError):pass
    def center_origin(self):
        self.web_page.runJavaScript("(()=>{const n=document.querySelector('[data-node-id=servinorte]')||document.querySelector('svg');if(n)n.scrollIntoView({block:'center',inline:'start'});})()")
    def filter_nodes(self,*_):
        previous=self.selected_node;self.list.clear();tokens=normalize(self.find.text()).split()
        for node in sorted(self.nodes.values(),key=lambda n:(n['date'] or '9999',n['order_id'],n['id'])):
            if not all(t in normalize(node['title']+' '+node['detail']+' '+TITLES[node['kind']]) for t in tokens):continue
            item=QListWidgetItem((display_date(node['date']) or 'Sin fecha')+' · '+node['title']);item.setData(Qt.ItemDataRole.UserRole,node['id']);item.setToolTip(node['detail']);self.list.addItem(item)
            if node['id']==previous:self.list.setCurrentItem(item)
        if self.list.currentRow()<0 and self.list.count():self.list.setCurrentRow(0)
    def choose_node(self,ident):
        if ident not in self.nodes:return
        self.detail_toggle.setChecked(True);self.find.clear()
        for index in range(self.list.count()):
            if self.list.item(index).data(Qt.ItemDataRole.UserRole)==ident:self.list.setCurrentRow(index);self.list.scrollToItem(self.list.item(index));break
    def show_node(self,item,*_):
        self.selected_node=item.data(Qt.ItemDataRole.UserRole) if item else None;node=self.nodes.get(self.selected_node)
        if not node:self.detail.clear();self.open_button.setEnabled(False);return
        self.detail.setPlainText(node['title']+'\n'+(display_date(node['date']) or 'Fecha no registrada')+'\n\n'+node['detail'])
        self.open_button.setEnabled(True)
    def open_source(self):
        if self.busy():return
        node=self.nodes.get(self.selected_node)
        if not node:return
        kind=node['record_type'];ident=node['record_id'];oid=node['order_id']
        if kind=='quote':self.host.open_search_result(dict(page=1,ident=ident,query=''));self.accept()
        elif kind=='invoice':self.host.open_search_result(dict(page=3,ident=ident,query=''));self.accept()
        elif kind=='payment':self.host.open_search_result(dict(page=8,ident=ident,query=''));self.accept()
        elif kind in ('delivery','due'):
            if self.busy():return
            self.hide();self.host.open_fulfillment(oid,0 if kind=='delivery' else 1);self.accept()
        else:self.host.open_search_result(dict(page=2,ident=oid,query=''));self.accept()
    def download(self,request):
        target,_=QFileDialog.getSaveFileName(self,'Guardar imagen / SVG del mapa',request.downloadFileName(),'Todos los archivos (*)')
        if not target:request.cancel();return
        path=Path(target);request.setDownloadDirectory(str(path.parent));request.setDownloadFileName(path.name);request.accept()
    def export_html(self):
        if not self.html:return
        target,_=QFileDialog.getSaveFileName(self,'Guardar mapa interactivo','Mapa-SERVINORTE.html','HTML (*.html)')
        if not target:return
        path=Path(target)
        if path.suffix.lower()!='.html':path=Path(str(path)+'.html')
        shutil.copyfile(self.html,path);path.chmod(0o600);self.status.setText('Mapa guardado: '+str(path)+'. Contiene información de tus clientes y operaciones.')
    def open_browser(self):
        if self.html:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.html)))
    def done(self,result):
        if self.busy():
            self.pending_refresh=False;self.status.setText('Espera a que termine la generación del mapa antes de cerrar.');return
        self.debounce.stop();super().done(result)
    def closeEvent(self,event):
        if self.busy():event.ignore();return
        self.debounce.stop();super().closeEvent(event)
