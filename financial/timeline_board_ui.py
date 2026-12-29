"""Lienzo de seguimiento nativo: tarjetas, documentos y acciones contextuales."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,hashlib,math
from PySide6.QtCore import Qt,QPointF,QRectF,QThread,Signal,QTimer,QPropertyAnimation,QEasingCurve
from PySide6.QtGui import (QColor,QPen,QBrush,QPainter,QPainterPath,QFont,QPolygonF,QDesktopServices)
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,
    QCheckBox,QComboBox,QSplitter,QListWidget,QListWidgetItem,QGraphicsView,QGraphicsScene,QGraphicsObject,
    QGraphicsTextItem,QMenu,QTextEdit,QFrame,QStackedWidget,QToolButton,QGraphicsOpacityEffect,
    QGraphicsDropShadowEffect,QDialog,QApplication,QSizePolicy,QTabWidget)
from .timeline_board import board_model,archify_board_layout,add_board_note,add_board_reference,SOURCE_MODELS,recent_board_entries
from .models import Quote,Order,Invoice,Payment,Attachment,Delivery,InvoiceDue
from .validation import display_date,display_dates_text,cash,STATES,required
from .compact_widgets import AdaptiveDialog

COLORS=dict(order='#2f5c70',quote='#416cdc',revision='#8a5bce',invoice='#278c83',rep='#925bc9',payment='#c18c28',
    delivery='#388eae',delivery_status='#388eae',expected='#c58b2c',state='#64778c',history='#82909e',note='#bd8e2e',reference='#7c88a6',correction='#bd6475',billing='#278c83',
    purchase_order='#526fbb',delivery_assumed='#b98932',delivery_pending='#9c8b65',payment_documented='#b98932',lifecycle='#32876b',portal='#617ac1')
BOARD_STYLE='''
QWidget#timelineShell { background:#f7f8fc; }
QFrame#timelineHeader, QFrame#timelineRail { background:white; border:1px solid #e6e9f1; border-radius:18px; }
QPushButton#bubble, QToolButton#bubble { background:white; border:1px solid #e2e6ef; border-radius:16px; padding:8px 12px; }
QPushButton#bubble:hover, QToolButton#bubble:hover { background:#eaf0ff; border-color:#aebff0; }
QPushButton#boardPrimary { background:#496be5; color:white; border:none; border-radius:12px; padding:9px 14px; font-weight:bold; }
QListWidget#recentQuotes { background:white; color:#33435b; border:1px solid #e4e8f0; border-radius:14px; font-size:9pt; }
QListWidget#recentQuotes::item { border:none; padding:12px 9px; border-radius:10px; margin:3px; }
QListWidget#recentQuotes::item:selected { background:#eaf0ff; color:#3258cb; }
QFrame#quoteDrawer, QFrame#boardInspector { background:white; border:1px solid #e4e8f0; border-radius:18px; }
QMenu { background:#fff; border:1px solid #dfe5ef; border-radius:12px; padding:6px; }
QMenu::item { padding:9px 22px; border-radius:7px; }
QMenu::item:selected { background:#edf2ff; color:#345acd; }
QFrame#boardToast { background:#26364f; border:1px solid #52637f; border-radius:15px; }
QFrame#boardToast QLabel { color:white; }
'''


class LayoutWorker(QThread):
    result=Signal(object,str)
    def __init__(self,model,folder,base,parent):super().__init__(parent);self.model=model;self.folder=folder;self.base=base
    def run(self):
        try:
            result=archify_board_layout(self.model,self.folder,self.base)
            if not self.isInterruptionRequested():self.result.emit((self.model,result),'')
        except Exception as exc:
            if not self.isInterruptionRequested():self.result.emit(None,str(exc))


class Card(QGraphicsObject):
    def __init__(self,node,board):
        super().__init__();self.node=node;self.board=board;self.setFlag(self.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True);self.hovered=False;self.setToolTip(display_dates_text(node['detail']))
        self.chips=[]
        for index,kind in enumerate(node.get('formats',[])[:4]):self.chips.append((QRectF(16+index*64,151,58,25),kind))
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton|Qt.MouseButton.RightButton)
    def boundingRect(self):return QRectF(-3,-3,250,86) if self.node.get('bubble') else QRectF(-3,-3,316,196)
    def paint(self,painter,option,widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color=QColor(COLORS.get(self.node['kind'],'#778499'))
        if self.node.get('bubble'):
            painter.setPen(QPen(color if self.isSelected() or self.hovered else QColor('#d0d9f2'),1.5));painter.setBrush(QColor('#eef3ff'))
            painter.drawRoundedRect(QRectF(0,0,244,80),20,20)
            painter.setPen(color);painter.setFont(QFont('DejaVu Sans',9,QFont.Weight.Bold))
            painter.drawText(QRectF(13,10,220,25),Qt.AlignmentFlag.AlignVCenter,painter.fontMetrics().elidedText('✓ '+self.node['title'],Qt.TextElideMode.ElideRight,220))
            painter.setFont(QFont('DejaVu Sans',8));painter.setPen(QColor('#657694'))
            painter.drawText(QRectF(13,38,220,33),Qt.TextFlag.TextWordWrap,self.node['caption']);return
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(40,55,95,12));painter.drawRoundedRect(QRectF(2,4,308,186),18,18)
        painter.setPen(QPen(color if self.isSelected() or self.hovered else QColor('#e0e6f0'),2 if self.isSelected() else 1))
        painter.setBrush(QColor('#fffdf4') if self.node['kind']=='note' else QColor('white'));painter.drawRoundedRect(QRectF(0,0,310,186),18,18)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(color);painter.drawRoundedRect(QRectF(16,16,7,21),3,3)
        painter.setPen(color);painter.setFont(QFont('DejaVu Sans',8,QFont.Weight.Bold))
        from .tracking_map import TITLES
        label=self.node.get('stage_label') or TITLES.get(self.node['kind'],'Nota' if self.node['kind']=='note' else 'Registro')
        painter.drawText(QRectF(31,15,220,22),Qt.AlignmentFlag.AlignVCenter,label.upper())
        painter.setPen(QColor('#8290a5'));painter.setFont(QFont('DejaVu Sans',8));painter.drawText(QRectF(194,17,100,20),Qt.AlignmentFlag.AlignRight,display_date(self.node['date'])[:10])
        painter.setPen(QColor('#253953'));painter.setFont(QFont('DejaVu Sans',10,QFont.Weight.Bold))
        title=self.node['title'];title=painter.fontMetrics().elidedText(title,Qt.TextElideMode.ElideRight,278)
        painter.drawText(QRectF(16,44,280,24),Qt.AlignmentFlag.AlignVCenter,title)
        painter.setFont(QFont('DejaVu Sans',8));painter.setPen(QColor('#65758c'))
        caption=display_dates_text(self.node.get('caption','') or self.node['detail']).replace('\n',' ')
        caption=caption[:125]+('…' if len(caption)>125 else '')
        painter.drawText(QRectF(16,75,278,39),Qt.TextFlag.TextWordWrap,caption)
        painter.setPen(color);painter.setFont(QFont('DejaVu Sans',9,QFont.Weight.Bold))
        painter.drawText(QRectF(16,121,145,23),Qt.AlignmentFlag.AlignVCenter,self.node.get('amount',''))
        painter.setFont(QFont('DejaVu Sans',8));painter.setPen(QColor('#6c7d93'))
        state=painter.fontMetrics().elidedText(self.node.get('status',''),Qt.TextElideMode.ElideRight,137)
        painter.drawText(QRectF(160,122,134,21),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,state)
        for rect,kind in self.chips:
            painter.setPen(QPen(QColor('#dde4f0'),1));painter.setBrush(QColor('#f4f7fc'));painter.drawRoundedRect(rect,8,8)
            painter.setPen(QColor('#4864a2'));painter.setFont(QFont('DejaVu Sans',8,QFont.Weight.Bold));painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,'Ver' if kind=='VER' else '▤ PDF' if kind=='LISTA' else '▤ '+kind)
        if not self.chips:
            painter.setFont(QFont('DejaVu Sans',8));painter.setPen(QColor('#97a3b5'));painter.drawText(QRectF(16,154,278,20),'Clic para detalle · clic derecho para acciones')
    def hoverEnterEvent(self,event):self.hovered=True;self.update();super().hoverEnterEvent(event)
    def hoverLeaveEvent(self,event):self.hovered=False;self.update();super().hoverLeaveEvent(event)
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            for rect,kind in self.chips:
                if rect.contains(event.pos()):self.board.open_document(self.node,kind);event.accept();return
            self.board.show_card(self.node)
        super().mousePressEvent(event)
    def mouseDoubleClickEvent(self,event):self.board.show_detail_popup(self.node);event.accept()
    def contextMenuEvent(self,event):self.board.context_menu(self.node,event.screenPos());event.accept()


class BoardView(QGraphicsView):
    def __init__(self,board):
        super().__init__(board);self.board=board;self.setScene(QGraphicsScene(self));self.cards={}
        self.setRenderHint(QPainter.RenderHint.Antialiasing);self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(self.ViewportAnchor.AnchorUnderMouse);self.setBackgroundBrush(QColor('#f7f9fd'));self.setFrameShape(QFrame.Shape.NoFrame)
    def drawBackground(self,painter,rect):
        super().drawBackground(painter,rect)
        if self.transform().m11()<.3:return
        painter.setPen(QPen(QColor('#dce3f1'),1))
        left=math.floor(rect.left()/24)*24;top=math.floor(rect.top()/24)*24
        points=[QPointF(x,y) for x in range(int(left),int(rect.right())+24,24) for y in range(int(top),int(rect.bottom())+24,24)]
        if len(points)<50000:painter.drawPoints(points)
    def wheelEvent(self,event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.13 if event.angleDelta().y()>0 else 1/1.13);event.accept()
        else:super().wheelEvent(event)
    def zoom(self,factor):
        scale=self.transform().m11()*factor
        if .12<=scale<=2.2:self.scale(factor,factor)
    def reset_view(self):
        self.resetTransform();self.scale(.83,.83)
        card=self.cards.get(self.board.selected_id) or next((c for c in self.cards.values() if c.node['kind']=='quote'),None) or next(iter(self.cards.values()),None)
        if card:self.centerOn(card)
    def fit_all(self):
        if self.cards:self.fitInView(self.scene().itemsBoundingRect().adjusted(-40,-40,40,40),Qt.AspectRatioMode.KeepAspectRatio)
    def focus_invoices(self):
        cards=[c for c in self.cards.values() if c.node['kind'] in ('purchase_order','delivery','delivery_assumed','billing','invoice')]
        if not cards:return
        rect=cards[0].sceneBoundingRect()
        for card in cards[1:]:rect=rect.united(card.sceneBoundingRect())
        self.fitInView(rect.adjusted(-35,-35,35,35),Qt.AspectRatioMode.KeepAspectRatio)
        if self.transform().m11()>1:self.scale(1/self.transform().m11(),1/self.transform().m11())
        self.centerOn(rect.center())
    def render_model(self,model,layout):
        selected=self.board.selected_id;self.scene().clear();self.cards={}
        for node in model['nodes']:
            pos=layout['positions'].get(node['id'])
            if not pos:continue
            card=Card(node,self.board);card.setPos(pos['x'],pos['y']);self.scene().addItem(card);self.cards[node['id']]=card
            if node['id']==selected:card.setSelected(True)
        for edge in model['edges']:
            source=self.cards.get(edge['source']);target=self.cards.get(edge['target'])
            if not source or not target or source is target:continue
            if edge['kind']=='annotation':
                above=target.y()<source.y()
                a=source.pos()+QPointF(155,0 if above else 190);b=target.pos()+QPointF(122,80 if above else 0)
                path=QPainterPath(a);path.lineTo(b)
                item=self.scene().addPath(path,QPen(QColor('#8ba0cf'),1.5,Qt.PenStyle.DotLine));item.setZValue(-2);continue
            a=source.pos()+QPointF(310 if source.x()<target.x() else 0,93)
            b=target.pos()+QPointF(0 if source.x()<target.x() else 310,93)
            path=QPainterPath(a);offset=max(65,abs(a.x()-b.x())*.46);sign=1 if b.x()>a.x() else -1
            path.cubicTo(a+QPointF(sign*offset,0),b-QPointF(sign*offset,0),b)
            color=QColor('#b3bfd7') if edge['kind']=='flow' else QColor('#7597bd')
            pen=QPen(color,1.7,Qt.PenStyle.DashLine if edge['kind']=='reference' else Qt.PenStyle.SolidLine)
            item=self.scene().addPath(path,pen);item.setZValue(-2)
            arrow=QPolygonF([b,b-QPointF(sign*9,5),b-QPointF(sign*9,-5)])
            item=self.scene().addPolygon(arrow,QPen(color),QBrush(color));item.setZValue(-1)
        self.scene().setSceneRect(self.scene().itemsBoundingRect().adjusted(-180,-180,180,180))
        if not self.board.keep_view:self.reset_view()


class TimelineBoard(QWidget):
    def __init__(self,host):
        super().__init__(host);self.host=host;self.store=host.store;self.order_id=None;self.focus_quote_id=None;self.focus_entry_key=None;self.selected_id=None;self.model=None
        self.worker=None;self.pending=False;self.keep_view=False;self.signature=None;self.temp=TemporaryDirectory(prefix='servinorte-lienzo-');self.iteration=0
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(8)
        bar=QHBoxLayout();self.heading=QLabel('Tu mapa de trabajo');self.heading.setStyleSheet('font-size:15pt;font-weight:700;color:#2b3c59;');bar.addWidget(self.heading,1)
        self.heading.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.history=QCheckBox('Bitácora completa');self.history.toggled.connect(lambda:self.refresh_board(force=True));bar.addWidget(self.history)
        for text,callback in [('−',lambda:self.view.zoom(1/1.2)),('+',lambda:self.view.zoom(1.2)),('Encajar',lambda:self.view.fit_all()),('Ver facturas',lambda:self.view.focus_invoices()),('Restablecer',lambda:self.view.reset_view()),('Actualizar',lambda:self.refresh_board(force=True))]:
            button=QPushButton(text);button.clicked.connect(lambda checked=False,cb=callback:cb());bar.addWidget(button)
        layout.addLayout(bar)
        self.split=QSplitter(Qt.Orientation.Horizontal);layout.addWidget(self.split,1)
        self.drawer=QFrame();self.drawer.setObjectName('quoteDrawer');drawer_layout=QVBoxLayout(self.drawer)
        title=QLabel('COTIZACIONES Y ÓRDENES');title.setStyleSheet('font-size:8pt;font-weight:bold;color:#8390a5;');drawer_layout.addWidget(title)
        self.search=QLineEdit();self.search.setPlaceholderText('Cliente, factura o C-AAAA-NNNNN…');self.search.setClearButtonEnabled(True);drawer_layout.addWidget(self.search)
        self.search_field=QComboBox();self.search_field.addItem('Buscar en: Todo','all')
        for label,key in [('Cliente','client'),('Factura / UUID','invoice'),('Cotización C-…','quote'),('Orden','order')]:self.search_field.addItem('Buscar en: '+label,key)
        drawer_layout.addWidget(self.search_field)
        self.sort_order=QComboBox()
        for label,key in [('Ordenar: Más recientes','recent'),('Ordenar: Más antiguos','oldest'),('Ordenar: Cliente A–Z','client'),('Ordenar: Folio C–Z','quote')]:self.sort_order.addItem(label,key)
        drawer_layout.addWidget(self.sort_order)
        self.recent=QListWidget();self.recent.setObjectName('recentQuotes');drawer_layout.addWidget(self.recent,1)
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        add=QPushButton('＋  Añadir cotización');add.setObjectName('boardPrimary');add.clicked.connect(self.new_quote);drawer_layout.addWidget(add)
        self.drawer.setMinimumWidth(220);self.drawer.setMaximumWidth(400);self.split.addWidget(self.drawer)
        self.view=BoardView(self);self.split.addWidget(self.view)
        self.inspector=QFrame();self.inspector.setObjectName('boardInspector');right=QVBoxLayout(self.inspector)
        row=QHBoxLayout();label=QLabel('DETALLE');label.setStyleSheet('font-weight:bold;color:#7a8ba5;');row.addWidget(label,1)
        close=QPushButton('×');close.setFixedWidth(28);close.clicked.connect(self.inspector.hide);row.addWidget(close);right.addLayout(row)
        self.detail=QTextEdit();self.detail.setReadOnly(True);right.addWidget(self.detail,1)
        self.ticket_expand=QPushButton('Ampliar ticket / tabla de productos');self.ticket_expand.clicked.connect(lambda:self.show_detail_popup(self.current_node()) if self.current_node() else None);right.addWidget(self.ticket_expand);self.ticket_expand.hide()
        self.files_bar=QHBoxLayout();right.addLayout(self.files_bar)
        more=QPushButton('Acciones de este cuadro ⋯');more.clicked.connect(self.selected_menu);right.addWidget(more)
        self.inspector.setMinimumWidth(220);self.inspector.setMaximumWidth(400);self.split.addWidget(self.inspector);self.inspector.hide()
        self.split.setStretchFactor(1,1);self.split.setSizes([250,850,280])
        footer=QHBoxLayout();self.status=QLabel('Selecciona una cotización.');self.status.setWordWrap(True);footer.addWidget(self.status,1)
        audit_button=QPushButton('Entregas parciales / pendientes');audit_button.clicked.connect(self.flow_audit);footer.addWidget(audit_button)
        hint=QLabel('Arrastra el lienzo · Ctrl + rueda: zoom · clic derecho: acciones');hint.setStyleSheet('font-size:8pt;color:#8190a5;');footer.addWidget(hint);layout.addLayout(footer)
        self.search.textChanged.connect(self.filter_recent);self.search_field.currentIndexChanged.connect(self.filter_recent);self.sort_order.currentIndexChanged.connect(self.filter_recent);self.recent.currentItemChanged.connect(self.quote_selected)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(100);self.timer.timeout.connect(self.refresh_board)
        self.refresh_recent()
    def busy(self):return self.worker is not None and self.worker.isRunning()
    def refresh_recent(self):
        self.quote_rows=recent_board_entries(self.store);self.filter_recent()
    def filter_recent(self):
        from .service import normalize
        previous=self.focus_entry_key;tokens=normalize(self.search.text()).split();field=self.search_field.currentData();sort=self.sort_order.currentData();self.recent.blockSignals(True);self.recent.clear()
        rows=[]
        for q in self.quote_rows:
            client=q['client_snapshot']['name'];invoice=q.get('invoice_search','');quote=q.get('folio','');order=q.get('order_code','')
            searchable={'all':' '.join((order,q['display_name'],quote,client,invoice,display_date(q['date']))),
                'client':client,'invoice':invoice,'quote':quote,'order':order}[field]
            if not all(t in normalize(searchable) for t in tokens):continue
            rows.append(q)
        if sort=='oldest':rows.sort(key=lambda q:q.get('activity_date',''))
        elif sort=='client':rows.sort(key=lambda q:normalize(q['client_snapshot']['name']))
        elif sort=='quote':rows.sort(key=lambda q:normalize(q.get('folio','')))
        else:rows.sort(key=lambda q:q.get('activity_date',''),reverse=True)
        for q in rows:
            text=' · '.join((q['order_code'],q['display_name'],q['folio'],q['client_snapshot']['name'],q.get('invoice_search',''),display_date(q['date'])))
            item=QListWidgetItem(q['folio']+'\n'+q['display_name']+'\n'+q['client_snapshot']['name'][:38]+'\n'+cash(q['total'],q['currency'])+'\nGrupo interno: '+q['order_code'])
            item.setData(Qt.ItemDataRole.UserRole,q);item.setToolTip(text);self.recent.addItem(item)
            if q['entry_key']==previous:self.recent.setCurrentItem(item)
        if self.recent.currentRow()<0 and self.recent.count():self.recent.setCurrentRow(0)
        self.recent.blockSignals(False)
        if self.recent.currentItem():self.quote_selected(self.recent.currentItem())
        elif not self.quote_rows:self.empty_board()
    def empty_board(self):
        self.order_id=None;self.model=None;self.signature=None;self.view.scene().clear();self.view.cards={}
        label=self.view.scene().addText('Comienza con una cotización\n\nPulsa ＋ Añadir cotización. Después podrás ver aquí\nPDF, entregas, facturas, pagos y complementos.',QFont('DejaVu Sans',12));label.setDefaultTextColor(QColor('#7485a0'))
        self.view.scene().setSceneRect(label.boundingRect().adjusted(-80,-80,80,80));self.view.centerOn(label)
        self.status.setText('El lienzo se alimenta de tus registros reales.');self.heading.setText('Tu mapa de trabajo')
    def quote_selected(self,item,*_):
        if not item:return
        quote=item.data(Qt.ItemDataRole.UserRole);new=quote['order_id']!=self.order_id;self.order_id=quote['order_id']
        changed_quote=quote['entry_key']!=self.focus_entry_key;self.focus_quote_id=quote['quote_id'];self.focus_entry_key=quote['entry_key']
        self.heading.setText(quote['folio']+'  ·  '+quote['display_name']);self.heading.setToolTip(quote['order_code']+' · '+quote['client_snapshot']['name'])
        if new:self.selected_id=None;self.signature=None;self.inspector.hide();self.keep_view=False
        if changed_quote:
            self.selected_id='quote_'+str(quote['quote_id']) if quote['quote_id'] is not None else 'order_'+str(quote['order_id']);card=self.view.cards.get(self.selected_id)
            if card and not new:self.view.scene().clearSelection();card.setSelected(True);self.view.centerOn(card)
        if self.isVisible():self.timer.start()
    def showEvent(self,event):
        super().showEvent(event)
        if self.order_id:self.timer.start()
        else:self.empty_board()
    def refresh_board(self,force=False):
        if not self.order_id:self.empty_board();return
        if self.busy():self.pending=True;return
        try:
            model=board_model(self.store,self.order_id,self.history.isChecked())
            signature=hashlib.sha256(json.dumps(model,default=str,sort_keys=True).encode()).hexdigest()
            if signature==self.signature and not force:return
            self.signature=signature;self.iteration+=1;self.pending=False
            self.worker=LayoutWorker(model,Path(self.temp.name)/str(self.iteration),self.host.base,self)
            self.worker.result.connect(self.rendered);self.worker.finished.connect(self.worker_done);self.worker.start()
            self.status.setText('Archify está organizando las ramas…')
        except Exception as exc:self.show_error(exc)
    def worker_done(self):
        worker=self.sender()
        if worker is self.worker:self.worker=None
        if worker:worker.deleteLater()
        if self.pending:self.timer.start()
    def rendered(self,result,error):
        if error:self.signature=None;self.show_error(error);return
        model,layout=result
        if model['nodes'] and model['nodes'][0]['order_id']!=self.order_id:self.pending=True;return
        self.model=model;self.view.render_model(model,layout);self.keep_view=True
        self.status.setText(f'Archify · {len(model["nodes"])} cuadros · '+model.get('tracking_display',model.get('tracking',{}).get('status','')))
    def flow_audit(self):
        from .flow_ui import FlowAuditDialog
        FlowAuditDialog(self.host,self.store).exec();self.host.refresh_all();self.refresh_board(force=True)
    def show_error(self,exc):
        self.status.setText('Revisar: '+str(exc));self.host.toast(str(exc),error=True)
    def new_quote(self):
        before=max((q['quote_id'] for q in self.quote_rows if q['quote_id'] is not None),default=0)
        self.host.new_quote();self.refresh_recent();self.host.show_timeline()
        latest=max((q['quote_id'] for q in self.quote_rows if q['quote_id'] is not None),default=0)
        if latest>before:self.select_quote(latest)
    def select_quote(self,ident):
        self.search.clear()
        for index in range(self.recent.count()):
            if self.recent.item(index).data(Qt.ItemDataRole.UserRole)['id']==ident:self.recent.setCurrentRow(index);break
    def current_node(self):return next((n for n in (self.model or {}).get('nodes',[]) if n['id']==self.selected_id),None)
    def show_card(self,node):
        self.selected_id=node['id'];self.inspector.show()
        ticket=self.invoice_ticket(node);self.ticket_expand.setVisible(ticket is not None)
        if ticket is not None:
            from .invoice_ticket import ticket_html
            self.detail.setHtml(ticket_html(ticket,compact=True))
        else:self.detail.setPlainText(display_dates_text(node['title']+'\n'+node['date']+'\n\n'+node['detail']))
        while self.files_bar.count():
            item=self.files_bar.takeAt(0)
            if item.widget():item.widget().deleteLater()
        for kind in node.get('formats',[]):
            button=QPushButton('Ver' if kind=='VER' else 'Generar PDF' if kind=='LISTA' else '▤ '+kind);button.clicked.connect(lambda checked=False,k=kind:self.open_document(node,k));self.files_bar.addWidget(button)
    def invoice_ticket(self,node):
        if node['record_type']!='invoice' or node['kind'] not in ('invoice','reference'):return None
        if self.store.get(Invoice,node['record_id'])['kind'] not in ('I','E'):return None
        from .invoice_ticket import ticket_model
        return ticket_model(self.store,node['record_id'])
    def show_detail_popup(self,node):
        ticket=self.invoice_ticket(node)
        if ticket is not None:
            from .invoice_ticket import ticket_html
            dialog=AdaptiveDialog(self);dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose);dialog.setWindowTitle('Ticket XML · '+node['title']);dialog.resize(1140,730);layout=QVBoxLayout(dialog)
            tabs=QTabWidget();text=QTextEdit();text.setReadOnly(True);text.setHtml(ticket_html(ticket));tabs.addTab(text,'Ticket / productos XML')
            tracking=QTextEdit();tracking.setReadOnly(True);tracking.setPlainText(display_dates_text(node['detail']));tabs.addTab(tracking,'Seguimiento');layout.addWidget(tabs,1)
            files=QHBoxLayout()
            for fmt in node.get('formats',[]):
                button=QPushButton('Abrir '+fmt);button.clicked.connect(lambda checked=False,f=fmt:self.open_document(node,f));files.addWidget(button)
            files.addStretch();close=QPushButton('Cerrar');close.clicked.connect(dialog.close);files.addWidget(close);layout.addLayout(files)
            self.ticket_popup=dialog;dialog.show();return
        dialog=AdaptiveDialog(self);dialog.setWindowTitle(node['title']);dialog.resize(650,500);layout=QVBoxLayout(dialog)
        text=QTextEdit();text.setReadOnly(True);text.setPlainText(display_dates_text(node['detail']));layout.addWidget(text)
        close=QPushButton('Cerrar');close.clicked.connect(dialog.accept);layout.addWidget(close);dialog.exec()
    def selected_menu(self):
        node=self.current_node()
        if node:self.context_menu(node,self.inspector.mapToGlobal(self.inspector.rect().center()))
    def context_menu(self,node,position):
        menu=QMenu(self);kind=node['record_type'];oid=node['order_id']
        def add(label,action):menu.addAction(label,lambda:self.act(action))
        add('Ver detalle',lambda:self.show_detail_popup(node))
        for fmt in node.get('formats',[]):add('Abrir '+fmt,lambda f=fmt:self.open_document(node,f))
        order=self.store.get(Order,oid);cancelled=order['state'].startswith('D.')
        menu.addSeparator();add('Cambiar estatus / seguimiento',lambda:self.edit_state(oid))
        if cancelled:
            add('Reactivar operación…',lambda:self.reactivate_order(oid))
        add('OC del cliente / relacionar ramas',lambda:self.customer_pos(oid))
        add('Registrar entrega real de productos',lambda:self.capture_delivery(node))
        if not cancelled:
            tracking=self.store.order_fulfillment(oid)['tracking']
            if tracking['reopened']:add('Terminar revisión / habilitar cierre automático',lambda:self.tracking_control(oid,False))
            else:add('Reabrir seguimiento / revisar incidencia',lambda:self.tracking_control(oid,True))
        if kind=='quote':
            add('Editar cotización',lambda:self.requote(node['record_id'],'edit'))
            add('Corregir cotización',lambda:self.requote(node['record_id'],'correct'))
            add('Dividir cotización',lambda:self.requote(node['record_id'],'split'))
        if node['kind'] in ('delivery','delivery_assumed','delivery_pending'):add('Ver cotizado vs entregado',lambda:self.open_document(node,'VER'))
        add('Relacionar o adjuntar factura / complemento',lambda:self.documents(oid))
        add('Refacturación · factura o complemento',lambda:self.refactoring(node))
        if node['kind']=='correction':
            add('Adjuntar acuse de corrección',lambda:self.attach_correction_ack(node))
            add('Aplicar refacturación registrada',lambda:self.apply_refactoring(node))
        if kind=='invoice':add('Registrar carga al portal',lambda:self.portal_record(node))
        elif node['kind']=='portal':add('Identificar factura / registrar carga al portal',lambda:self.choose_portal_invoice(node))
        add('Entregas parciales y fechas de pago',lambda:self.fulfillment(node))
        add('Registrar cobro',lambda:self.collect(node))
        if kind=='payment':add('Relacionar este cobro con una factura',lambda:self.link_payment(node))
        add('Relacionar otro registro (referencia visual)',lambda:self.reference(node))
        add('Añadir nota',lambda:self.note(node))
        menu.addSeparator();add('Cancelar cotización / operación…',lambda:self.cancel_order(oid))
        if kind=='payment':add('Anular este cobro…',lambda:self.void_payment(node))
        # Popup nativo no bloqueante: conserva el lienzo y los avisos animados activos.
        self.context_popup=menu;menu.aboutToHide.connect(menu.deleteLater);menu.popup(position)
        return menu
    def act(self,action):
        try:action();self.host.refresh_all();self.host.show_timeline();self.refresh_board(force=True)
        except Exception as exc:self.show_error(exc)
    def documents(self,oid):
        from .flow_ui import ClassifiedDocumentDialog
        dialog=ClassifiedDocumentDialog(self.host,self.store,oid)
        if dialog.exec():dialog.confirm_deliveries(self);self.host.toast('Comprobante declarado y guardado.')
    def refactoring(self,node):
        from .flow_ui import ClassifiedDocumentDialog
        from .ui import FormDialog
        originals=[i for i in self.store.all(Invoice) if i['kind'] in ('I','P') and i['active']]
        with self.store.sessions() as s:originals=[i for i in originals if node['order_id'] in self.store._invoice_orders(s,s.get(Invoice,i['id']))]
        if not originals:raise ValueError('Adjunta primero la factura o complemento original.')
        choices=[(('Del complemento' if i['kind']=='P' else 'De la factura')+' · '+i['uuid'],i['id']) for i in originals]
        form=FormDialog(self,'Refacturación',[('original','Documento original',choices,node['record_id'] if node['record_type']=='invoice' and node['record_id'] in {i['id'] for i in originals} else choices[0][1])])
        if form.exec():ClassifiedDocumentDialog(self,self.store,node['order_id'],original_id=form.result_data['original']).exec()
    def apply_refactoring(self,node):
        from .models import Correction
        from .ui import FormDialog
        correction=next((c for c in self.store.all(Correction) if c['replacement_id']==node['record_id']),None) if node['record_type']=='invoice' else None
        if not correction:raise ValueError('Adjunta el XML corregido para aplicar una sustitución fiscal; el PDF o la confirmación manual conservan solo la evidencia administrativa.')
        def save(v):
            if not v['confirm']:raise ValueError('Confirma la sustitución local después de revisar original y corregido.')
            self.store.apply_correction(correction['id'],v['payments'])
        FormDialog(self,'Aplicar refacturación',[('confirm','Confirmo la sustitución local del comprobante','bool',False),('payments','Conservar y trasladar los cobros de la factura anterior','bool',False)],
            correction['reason']+'\nConserva el historial y actualiza los saldos locales. El acuse y la vigencia SAT se comprueban por separado.',validator=save).exec()
    def attach_correction_ack(self,node):
        from PySide6.QtWidgets import QFileDialog
        from .models import Correction
        correction=next((c for c in self.store.all(Correction) if c['replacement_id']==node['record_id']),None) if node['record_type']=='invoice' else None
        if correction:
            replacement=self.store.get(Invoice,correction['replacement_id']);kind='Complemento corregido' if replacement['kind']=='P' else 'Factura corregida'
            original=correction['original_id'];invoice_id=replacement['id'];folio=replacement['folio'] or replacement['uuid']
        else:kind=node['correction_kind'];original=node['original_id'];invoice_id=None;folio=node['correction_folio']
        path,_=QFileDialog.getOpenFileName(self,'Acuse de corrección opcional','','PDF (*.pdf)')
        if path:self.store.declare_operation_document(node['order_id'],kind,folio=folio,invoice_id=invoice_id,original_id=original,path=path,notes='Acuse de corrección. Adjuntado por el usuario.')
    def portal_record(self,node):
        from .ui import FormDialog
        from .models import InvoiceProgress
        from .validation import today
        progress=next((p for p in self.store.all(InvoiceProgress) if p['invoice_id']==node['record_id']),{})
        dialog=FormDialog(self,'Carga al portal por factura / complemento',[
            ('date','Fecha real de carga (vacía = por confirmar)','date',progress.get('portal_date') or today()),
            ('notes','Fuente / comentario *','multiline',progress.get('notes',''))],
            self.store.get(Invoice,node['record_id'])['uuid'],validator=lambda v:self.store.set_invoice_portal(node['record_id'],v['date'],v['notes']))
        dialog.exec()
    def choose_portal_invoice(self,node):
        from .ui import FormDialog
        invoices=[i for i in self.store.order_fulfillment(node['order_id'])['invoices'] if i['active']]
        if not invoices:raise ValueError('Adjunta primero la factura para registrar su carga al portal por UUID.')
        choices=[(i['uuid']+' · '+i['concepts'],i['id']) for i in invoices]
        dialog=FormDialog(self,'Factura subida al portal',[('invoice_id','Factura',choices,choices[0][1])],
            'El estado general se conserva como historial. Registra la fecha real de carga para el folio seleccionado.')
        if dialog.exec():self.portal_record(dict(node,record_type='invoice',record_id=dialog.result_data['invoice_id']))
    def customer_pos(self,oid):
        from .order_hierarchy_ui import CustomerPOManager
        CustomerPOManager(self.host,self.store,oid).exec()
    def capture_delivery(self,node):
        from .fulfillment_ui import DeliveryDialog
        data=self.store.order_fulfillment(node['order_id']);dialog=DeliveryDialog(self.host,self.store,data)
        if node['record_type']=='invoice':
            inv=next((i for i in data['invoices'] if i['id']==node['record_id']),None)
            if inv:
                dialog.invoice.setCurrentIndex(dialog.invoice.findData(inv['id']))
                if len(inv['purchase_order_ids'])==1:dialog.purchase_order.setCurrentIndex(dialog.purchase_order.findData(inv['purchase_order_ids'][0]))
        elif node.get('purchase_order_key') is not None:
            dialog.purchase_order.setCurrentIndex(dialog.purchase_order.findData(node['purchase_order_key']))
        dialog.exec()
    def tracking_control(self,oid,reopen):
        from .ui import FormDialog
        action=self.store.reopen_tracking if reopen else self.store.resume_tracking_auto
        title='Reabrir seguimiento' if reopen else 'Terminar revisión'
        hint='Conserva documentos, cobros y estados anteriores. Registra el motivo de la incidencia.' if reopen else 'El cierre se recalcula: las ramas con saldo, entregas parciales o correcciones pendientes siguen abiertas.'
        dialog=FormDialog(self,title,[('reason','Motivo *','multiline','')],hint,validator=lambda v:action(oid,v['reason']));dialog.exec()
    def edit_state(self,oid):
        from .order_workflow_ui import OrderWorkflowDialog
        dialog=OrderWorkflowDialog(self.host,self.store,self.store.get(Order,oid))
        if dialog.exec():self.host.toast('Seguimiento actualizado.')
    def reactivate_order(self,oid):
        from .ui import FormDialog
        from .models import Quote,Invoice
        order=self.store.get(Order,oid)
        quotes=[q for q in self.store.all(Quote) if q['order_id']==oid and q['accepted']]
        invoices=[i for i in self.store.all(Invoice) if i['order_id']==oid and i['direction']=='Emitida' and i['kind']=='I' and i['active']]
        basis='CFDI activo' if invoices else 'cotización vigente' if quotes else 'sin cotización vigente ni factura activa'
        choices=[(state,state) for state in STATES if not state.startswith('D.')]
        default='C. Pendiente'
        def save(values):
            target=values['state'];data={'state':target,'comments':order['comments']+'\nReactivación: '+values['reason']}
            if target=='C. Pendiente':data['pending']=values['pending'].strip() or 'Revisar entrega, documentos y estado de cobro después de la reactivación.'
            self.store.update_order(oid,data)
        dialog=FormDialog(self,'Reactivar operación',[
            ('state','Estado que corresponde a la operación',choices,default),
            ('pending','Pendiente de revisar (si aplica)','multiline',''),
            ('reason','Motivo de reactivación *','multiline','')],
            f'Base vigente detectada: {basis}. La mercancía entregada requiere cantidades capturadas; los estados de pago requieren sus cobros y complementos conciliados.',validator=save)
        if dialog.exec():self.host.toast('Operación reactivada; se conservaron sus documentos y movimientos.')
    def requote(self,ident,mode='edit'):
        from .ui import QuoteDialog
        dialog=QuoteDialog(self.host,self.store,self.store.get(Quote,ident),activate_revision=True,flow_mode=mode)
        if dialog.exec():
            quote=self.store.get(Quote,dialog.created_id)
            self.host.generated_quote(dialog.created_id);self.refresh_recent();self.select_quote(dialog.created_id)
            self.host.toast('Revisión vigente; futuras entregas usarán sus partidas.' if quote['accepted'] else
                'Revisión guardada como alternativa; resuelve primero las entregas o CFDI activos.')
    def fulfillment(self,node):
        ident=node['record_id'] if node['record_type']=='invoice' else None
        self.host.open_fulfillment(node['order_id'],0 if node['record_type']=='delivery' else 1,ident,due_id=node['record_id'] if node['record_type']=='due' else None)
    def collect(self,node):
        if node['record_type']=='invoice':
            inv=self.store.get(Invoice,node['record_id'])
            if inv['kind']=='I':self.host.payment_form(current=inv);return
        if node['record_type']=='due':
            due=next(d for d in self.store.order_fulfillment(node['order_id'])['dues'] if d['id']==node['record_id'])
            self.host.payment_form(current=self.store.get(Invoice,due['invoice_id']),due=due);return
        # Varias facturas requieren elegir la correcta; no crea un abono ambiguo por defecto.
        data=self.store.order_fulfillment(node['order_id']);invoices=[i for i in data['invoices'] if i['active'] and i['balance']]
        if invoices:
            from .ui import FormDialog
            options=[(i['uuid']+' · '+cash(i['balance'],i['currency']),i['id']) for i in invoices]
            dialog=FormDialog(self,'Factura que se cobrará',[('invoice_id','Factura',options,options[0][1])])
            if dialog.exec():self.host.payment_form(current=self.store.get(Invoice,dialog.result_data['invoice_id']))
        else:self.host.payment_form(order=next(o for o in self.store.orders() if o['id']==node['order_id']))
    def link_payment(self,node):
        from .ui import FormDialog
        options=[(i['uuid'],i['id']) for i in self.store.order_fulfillment(node['order_id'])['invoices'] if i['active']]
        if not options:raise ValueError('Adjunta primero la factura de esta cotización.')
        dialog=FormDialog(self,'Relacionar cobro existente',[('invoice_id','Factura',options,options[0][1])],validator=lambda v:self.store.link_payment(node['record_id'],v['invoice_id']));dialog.exec()
    def note(self,node):
        from .ui import FormDialog
        kind=node['record_type'] if node['record_type'] in SOURCE_MODELS else 'order';ident=node['record_id'] if kind==node['record_type'] else node['order_id']
        dialog=FormDialog(self,'Nota de seguimiento',[('text','Nota *','multiline','')],validator=lambda v:add_board_note(self.store,node['order_id'],kind,ident,v['text']))
        if dialog.exec():self.host.toast('Nota guardada en la bitácora.')
    def reference(self,node):
        from .ui import FormDialog
        source_type=node['record_type'] if node['record_type'] in SOURCE_MODELS else 'order';source_id=node['record_id'] if source_type==node['record_type'] else node['order_id']
        original=self.store.get(Order,node['order_id']);orders={o['id'] for o in self.store.all(Order) if o['client_id']==original['client_id'] and o['currency']==original['currency']}
        choices=[]
        for kind,model in SOURCE_MODELS.items():
            if kind=='due':continue
            for record in self.store.all(model):
                oid=record['id'] if kind=='order' else record.get('order_id')
                if oid not in orders or (kind,record['id'])==(source_type,source_id):continue
                label=record.get('folio') or record.get('uuid') or record.get('code') or '#'+str(record['id'])
                choices.append((kind+' · '+str(label),(kind,record['id'])))
        if not choices:raise ValueError('No hay otros registros del mismo cliente y moneda para relacionar.')
        def save(v):kind,ident=v['target'];add_board_reference(self.store,node['order_id'],source_type,source_id,kind,ident,v['notes'])
        dialog=FormDialog(self,'Relacionar otro registro',[('target','Registro',choices,choices[0][1]),('notes','Motivo / relación *','multiline','')],
            'Crea una referencia visual. Para conciliar facturas, cobros y complementos utiliza las acciones fiscales del menú; esta referencia no cambia saldos.',validator=save);dialog.exec()
    def cancel_order(self,oid):
        from .ui import FormDialog
        def save(v):
            required(v['reason'],'Motivo')
            if not v['confirm']:raise ValueError('Marca la confirmación de cancelación.')
            order=self.store.get(Order,oid)
            self.store.update_order(oid,dict(state='D. Cotización cancelada',comments=order['comments']+'\nCancelación: '+v['reason']))
        dialog=FormDialog(self,'Cancelar cotización / operación',[('reason','Motivo *','multiline',''),('confirm','Confirmo cancelar la operación y conservar su historial','bool',False)],validator=save);dialog.exec()
    def void_payment(self,node):
        from .ui import FormDialog
        dialog=FormDialog(self,'Anular cobro',[('reason','Motivo *','multiline','')],'La anulación conserva el historial y vuelve a calcular el saldo.',validator=lambda v:self.store.void_payment(node['record_id'],v['reason']));dialog.exec()
    def open_document(self,node,fmt):
        try:
            if fmt in ('VER','LISTA'):
                from .flow_ui import DeliveryComparisonDialog
                dialog=DeliveryComparisonDialog(self,self.store,node['order_id'],node['record_id'] if node['record_type']=='delivery' else None,node['record_id'] if node['kind']=='delivery_assumed' else None,support_id=node.get('operation_document_id'),quote_id=node.get('comparison_quote_id'))
                if fmt=='LISTA':dialog.pdf()
                else:dialog.exec()
                self.host.refresh_all();self.refresh_board(force=True);return
            from PySide6.QtCore import QUrl
            from .ui import FormDialog
            kind=node['record_type'];ident=node['record_id'];docs=[]
            if fmt in node.get('support_documents',{}):
                docs=[self.store.get(Attachment,i) for i in node['support_documents'][fmt]]
                if not docs:raise ValueError('No hay acuse adjunto para este comprobante.')
                if len(docs)>1:
                    dialog=FormDialog(self,'Acuse de corrección',[('id','Archivo',[(d['name'],d['id']) for d in docs],docs[0]['id'])])
                    if not dialog.exec():return
                    doc=next(d for d in docs if d['id']==dialog.result_data['id'])
                else:doc=docs[0]
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.tax_document_path(doc))));return
            if node.get('support_attachment_id'):
                doc=self.store.get(Attachment,node['support_attachment_id']);QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.tax_document_path(doc))));return
            if node['kind']=='purchase_order':
                key=node.get('purchase_order_key')
                po=next((p for p in self.store.order_fulfillment(node['order_id'])['purchase_orders'] if p['id']==key),None)
                docs=[d for d in po['documents'] if Path(d['name']).suffix[1:].upper()==fmt] if po else []
            if kind=='quote':
                quote=self.store.get(Quote,ident);path=self.store.pdfs/(quote['folio']+'.pdf')
                if path.is_symlink() or path.resolve().parent!=self.store.pdfs.resolve():raise ValueError('Ruta de cotización inválida.')
                self.host.generated_quote(ident);return
            if kind=='invoice':docs=[d for d in self.store.invoice_documents(ident) if d['kind']==fmt]
            elif kind=='payment':
                if fmt=='RECIBO':self.host.open_payment_receipt(ident);return
                docs=[d for d in self.store.payment_documents(ident) if d['active'] and Path(d['name']).suffix[1:].upper()==fmt]
            elif kind=='delivery':
                batch=self.store.get(Delivery,ident)
                if batch['proof_id']:docs=[self.store.get(Attachment,batch['proof_id'])]
            if not docs:raise ValueError('Ese archivo no está adjunto. Usa Relacionar o adjuntar factura / complemento.')
            doc=docs[0]
            if len(docs)>1:
                dialog=FormDialog(self,'Elegir documento',[('id','Archivo',[(d['name'],d['id']) for d in docs],doc['id'])])
                if not dialog.exec():return
                doc=next(d for d in docs if d['id']==dialog.result_data['id'])
            path=self.store.tax_document_path(doc);QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as exc:self.show_error(exc)
    def shutdown(self):
        self.timer.stop()
        if self.busy():self.worker.requestInterruption();return self.worker.wait(20000)
        return True


class BubbleToast(QFrame):
    def __init__(self,parent):
        super().__init__(parent);self.setObjectName('boardToast');self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout=QVBoxLayout(self);layout.setContentsMargins(17,12,17,12);self.label=QLabel();self.label.setWordWrap(True);layout.addWidget(self.label)
        self.effect=QGraphicsOpacityEffect(self);self.setGraphicsEffect(self.effect);self.animation=QPropertyAnimation(self.effect,b'opacity',self);self.animation.setDuration(180)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.hide);self.hide()
    def present(self,text,error=False):
        self.label.setText(('Revisar · ' if error else '✓  ')+str(text)[:350]);self.setFixedWidth(min(460,max(280,self.parent().width()-60)));self.adjustSize()
        self.move(max(15,(self.parent().width()-self.width())//2),max(15,self.parent().height()-self.height()-50));self.show();self.raise_()
        self.animation.stop();self.animation.setStartValue(0.0);self.animation.setEndValue(1.0);self.animation.start();self.timer.start(6500 if error else 3800)


def install_timeline_shell(host):
    old=host.takeCentralWidget();old.setParent(host);old.hide();host._legacy_container=old;host.sidebar.hide()
    host.legacy_sidebar=host.sidebar
    old.layout().removeWidget(host.stack);host.stack.setParent(None)
    for index in range(host.stack.count()):
        page_layout=host.stack.widget(index).layout()
        if page_layout:page_layout.setContentsMargins(12,5,12,5);page_layout.setSpacing(5)
    shell=QWidget();shell.setObjectName('timelineShell');layout=QVBoxLayout(shell);layout.setContentsMargins(10,9,10,4);layout.setSpacing(9)
    top=QFrame();top.setObjectName('timelineHeader');bar=QHBoxLayout(top);bar.setContentsMargins(9,6,9,6)
    menu=QPushButton('☰');menu.setObjectName('bubble');menu.setToolTip('Cotizaciones recientes');menu.setAccessibleName('Abrir o cerrar cotizaciones recientes');bar.addWidget(menu)
    brand=QLabel('SERVINORTE');brand.setStyleSheet('font-size:13pt;font-weight:800;color:#344d76;');bar.addWidget(brand)
    caption=QLabel('TIMELINE  /  ARCHIFY');caption.setStyleSheet('color:#8b98ae;font-size:8pt;');bar.addWidget(caption);bar.addStretch()
    back=QPushButton('Lienzo de cotizaciones');back.setObjectName('bubble');back.clicked.connect(lambda:host.show_timeline());bar.addWidget(back)
    search=QPushButton('⌕  Buscar');search.setObjectName('bubble');search.clicked.connect(host.quick_search);bar.addWidget(search)
    gear=QToolButton();gear.setText('⚙');gear.setObjectName('bubble');gear.setAccessibleName('Configuración y Google Calendar');gear.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    settings=QMenu(gear);settings.addAction('Google Calendar y sincronización',host.google_calendar.open);settings.addAction('Sincronizar ahora',lambda:host.google_calendar.start())
    settings.addSeparator();settings.addAction('Datos fiscales y respaldos',lambda:host.show_section(11));settings.addAction('Diagnóstico',lambda:host.show_section(10));settings.addAction('Guía de trabajo',lambda:host.show_guide());gear.setMenu(settings);bar.addWidget(gear);layout.addWidget(top)
    middle=QHBoxLayout();rail=QFrame();rail.setObjectName('timelineRail');rail.setFixedWidth(62);rail_layout=QVBoxLayout(rail);rail_layout.setContentsMargins(4,10,4,10)
    host.sidebar=rail
    def group(icon,title,entries):
        tool=QToolButton();tool.setText(icon);tool.setObjectName('bubble');tool.setToolTip(title);tool.setAccessibleName(title);tool.setFixedSize(52,49);tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        popup=QMenu(tool)
        for label,target in entries:popup.addAction(label,lambda checked=False,page=target:host.show_section(page))
        tool.setMenu(popup);rail_layout.addWidget(tool);return tool
    host.money_bubble=group('💰','Cobros, pagos y RESICO',[('Resumen financiero',0),('Cobros y pagos',8),('Gastos e inversiones',7),('RESICO y declaraciones mensuales / anuales',9)])
    host.shop_bubble=group('🏪','Clientes, productos y registros',[('Clientes',4),('Productos y servicios',5),('Proveedores',6),('Cotizador en tabla',1),('Seguimiento y bitácora',2),('Facturas y XML',3)])
    host.shop_bubble.menu().addAction('Calendario',host.open_activity_calendar)
    calendar=QPushButton('▦');calendar.setObjectName('bubble');calendar.setToolTip('Calendario');calendar.clicked.connect(host.open_activity_calendar);rail_layout.addWidget(calendar)
    rail_layout.addStretch();help_button=QPushButton('?');help_button.setObjectName('bubble');help_button.clicked.connect(host.show_guide);rail_layout.addWidget(help_button);middle.addWidget(rail)
    host.workspace_stack=QStackedWidget();host.workspace_stack.addWidget(host.stack);host.timeline_board=TimelineBoard(host);host.workspace_stack.addWidget(host.timeline_board);middle.addWidget(host.workspace_stack,1);layout.addLayout(middle,1)
    host.setCentralWidget(shell);host.setStyleSheet(BOARD_STYLE);host.board_toast=BubbleToast(shell)
    def show_timeline():host.workspace_stack.setCurrentWidget(host.timeline_board);host.timeline_board.refresh_recent()
    host.show_timeline=show_timeline;host.toast=host.board_toast.present
    def legacy_page(index):host.workspace_stack.setCurrentWidget(host.stack)
    host.nav.currentRowChanged.connect(legacy_page)
    # También permite volver a abrir la misma sección después de regresar al lienzo.
    def jump(page):host.workspace_stack.setCurrentWidget(host.stack);host.nav.setCurrentRow(page)
    host.show_section=jump
    def show_help():
        dialog=AdaptiveDialog(host);dialog.setWindowTitle('Cómo usar · Lienzo Timeline');dialog.resize(760,590);body=QVBoxLayout(dialog)
        text=QTextEdit();text.setReadOnly(True);text.setMarkdown((host.base/'docs/TIMELINE_UX.md').read_text());body.addWidget(text)
        close=QPushButton('Entendido');close.clicked.connect(dialog.accept);body.addWidget(close);dialog.exec();dialog.deleteLater()
    host.show_timeline_help=show_help
    def toggle_drawer():
        if host.workspace_stack.currentWidget() is not host.timeline_board:host.show_timeline();host.timeline_board.drawer.show()
        else:host.timeline_board.drawer.setVisible(not host.timeline_board.drawer.isVisible())
    menu.clicked.connect(toggle_drawer)
    host.burger_button=menu;host.settings_bubble=gear
    QApplication.instance().aboutToQuit.connect(host.timeline_board.shutdown)
    show_timeline()
