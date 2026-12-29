"""Calendario mensual con indicadores, agenda filtrable y detalle de la selección."""
from collections import Counter,defaultdict
import logging
from PySide6.QtCore import Qt,QDate,QLocale,QRect,QTimer
from PySide6.QtGui import QColor,QFont,QPainter
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QCalendarWidget,QLineEdit,
    QComboBox,QCheckBox,QSplitter,QTextEdit,QPushButton)
from .activity_calendar import calendar_events,KINDS
from .validation import display_date,display_dates_text,cash,today


class EventCalendar(QCalendarWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.by_day={};self.setLocale(QLocale('es_MX'));self.setGridVisible(True)
        self.setFirstDayOfWeek(Qt.DayOfWeek.Monday);self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
        self.setNavigationBarVisible(False);self.setMinimumSize(390,300)
        self.setSelectedDate(QDate.fromString(today(),'yyyy-MM-dd'))
    def set_events(self,events):
        grouped=defaultdict(list)
        for row in events:grouped[row['date']].append(row)
        self.by_day=dict(grouped);self.updateCells()
    def paintCell(self,painter,rect,dated):
        painter.save();painter.setClipRect(rect);painter.fillRect(rect,QColor('#ffffff' if dated.month()==self.monthShown() else '#f3f6f8'))
        selected=dated==self.selectedDate();current=dated.toString('yyyy-MM-dd')==today()
        if selected:painter.fillRect(rect.adjusted(1,1,-1,-1),QColor('#e0f2f1'))
        painter.setFont(QFont('DejaVu Sans',8,QFont.Weight.Bold if selected or current else QFont.Weight.Normal))
        painter.setPen(QColor('#087f8c' if current else '#213c50' if dated.month()==self.monthShown() else '#8196a3'))
        painter.drawText(rect.adjusted(4,1,-3,-rect.height()+17),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,str(dated.day()))
        events=self.by_day.get(dated.toString('yyyy-MM-dd'),[]);counts=Counter(e['kind'] for e in events)
        active=[kind for kind in KINDS if counts[kind]];capacity=max(1,(rect.height()-20)//13)
        visible=active[:capacity if len(active)<=capacity else max(0,capacity-1)]
        short=dict(expected='Prev.',delivery='Entr.',invoice='Fact.',rep='Compl.',payment='Cobro')
        painter.setFont(QFont('DejaVu Sans',7))
        for index,kind in enumerate(visible):
            area=QRect(rect.left()+3,rect.top()+18+index*13,max(1,rect.width()-6),12)
            painter.fillRect(area,QColor(dict(expected='#fff2d9',delivery='#e3f4f5',invoice='#e6effb',rep='#f0eafa',payment='#e3f5ed')[kind]));painter.setPen(QColor(KINDS[kind][1]))
            text=f'{short[kind]} {counts[kind]}'
            if kind=='expected' and any(e['kind']==kind and e['date']<today() for e in events):text+=' !'
            painter.drawText(area.adjusted(2,0,0,0),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text)
        if capacity==1 and len(active)>1:
            area=QRect(rect.left()+3,rect.top()+18,rect.width()-6,12);painter.fillRect(area,QColor('#f1f5f8'))
            x=area.left();compact=dict(expected='P',delivery='E',invoice='F',rep='C',payment='$')
            for kind in active:
                text=f'{compact[kind]}{counts[kind]}';width=painter.fontMetrics().horizontalAdvance(text)+4
                if x+width>area.right():break
                painter.setPen(QColor(KINDS[kind][1]));painter.drawText(QRect(x,area.top(),width,12),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text);x+=width
        elif len(active)>len(visible):
            painter.setPen(QColor('#466375'));area=QRect(rect.left()+4,rect.top()+18+len(visible)*13,rect.width()-5,12)
            count=sum(counts[k] for k in active[len(visible):]);painter.drawText(area,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,f'+{count} eventos')
        if selected or current:
            painter.setPen(QColor('#0f8d94' if selected else '#7dc7c5'));painter.drawRect(rect.adjusted(1,1,-2,-2))
        painter.restore()


class ActivityCalendarWidget(QWidget):
    def __init__(self,host):
        super().__init__(host);self.host=host;self.store=host.store;self.events=[];self.filtered_events=[];self.undated=[]
        from .ui import table,button
        layout=QVBoxLayout(self);layout.setContentsMargins(7,7,7,7);layout.setSpacing(5)
        bar=QHBoxLayout();bar.addWidget(button('‹',lambda:self.shift(-1)));self.month_label=QLabel();self.month_label.setStyleSheet('font-size:13pt;font-weight:bold;');bar.addWidget(self.month_label,1)
        bar.addWidget(button('›',lambda:self.shift(1)));bar.addWidget(button('Hoy',self.go_today));bar.addWidget(button('Ir a fecha',self.go_date));bar.addWidget(button('Actualizar',self.refresh));layout.addLayout(bar)
        filters=QHBoxLayout();self.toggles={}
        for kind,(title,color) in KINDS.items():
            check=QCheckBox(title);check.setChecked(True);check.setStyleSheet(f'color:{color};font-size:8pt;font-weight:bold;padding:2px;')
            check.toggled.connect(self.apply_filters);filters.addWidget(check);self.toggles[kind]=check
        filters.addStretch();layout.addLayout(filters)
        filters=QHBoxLayout();self.search=QLineEdit();self.search.setClearButtonEnabled(True);self.search.setPlaceholderText('Buscar cliente, orden, folio o UUID…')
        self.date_mode=QComboBox();self.date_mode.addItem('Documentos: fecha de carga','uploaded');self.date_mode.addItem('Documentos: fecha de emisión','issued')
        self.history=QCheckBox('Ver excluidos');filters.addWidget(self.search,1);filters.addWidget(self.date_mode);filters.addWidget(self.history);layout.addLayout(filters)
        split=QSplitter(Qt.Orientation.Horizontal);self.splitter=split;self.calendar=EventCalendar();split.addWidget(self.calendar)
        right=QWidget();box=QVBoxLayout(right);box.setContentsMargins(5,0,0,0);box.setSpacing(4)
        self.day_only=QCheckBox('Solo el día seleccionado');self.day_only.toggled.connect(self.show_agenda);box.addWidget(self.day_only)
        self.agenda_title=QLabel();self.agenda_title.setWordWrap(True);box.addWidget(self.agenda_title)
        detail_split=QSplitter(Qt.Orientation.Vertical);self.agenda=table(['Fecha / tipo','Evento']);self.agenda.setMinimumHeight(100)
        self.agenda.setWordWrap(False);detail_split.addWidget(self.agenda);self.detail=QTextEdit();self.detail.setReadOnly(True);self.detail.setMinimumHeight(85);detail_split.addWidget(self.detail)
        detail_split.setSizes([190,140]);box.addWidget(detail_split,1)
        actions=QHBoxLayout();self.open_order_button=button('Abrir orden',self.open_order);self.open_files_button=button('Ver archivos',self.open_files)
        actions.addWidget(self.open_order_button);actions.addWidget(self.open_files_button);box.addLayout(actions)
        right.setMinimumWidth(265);split.addWidget(right);split.setStretchFactor(0,3);split.setStretchFactor(1,2);split.setSizes([460,310]);layout.addWidget(split,1)
        self.hint=QLabel('P = pago estimado · E = entrega · F = factura · C = complemento · $ = cobro real. Clic en día para filtrar; doble clic en evento para ampliar.');self.hint.setWordWrap(True);self.hint.setStyleSheet('color:#647c90;font-size:8pt;');layout.addWidget(self.hint)
        self.calendar.currentPageChanged.connect(lambda *_:self.show_agenda())
        self.calendar.selectionChanged.connect(self.select_day);self.agenda.itemSelectionChanged.connect(self.show_detail)
        self.agenda.doubleClicked.connect(lambda _:self.expand_detail())
        self.search.textChanged.connect(self.apply_filters);self.date_mode.currentIndexChanged.connect(self.refresh);self.history.toggled.connect(self.refresh)
        self.timer=QTimer(self);self.timer.setInterval(30000);self.timer.timeout.connect(lambda:self.refresh() if self.isVisible() else None);self.timer.start()
        self.refresh()
    def refresh(self,*_):
        try:
            result=calendar_events(self.store,self.date_mode.currentData(),self.history.isChecked());self.events=result['events'];self.undated=result['undated'];self.pending_forecasts=result['pending_forecasts'];self.apply_filters()
        except Exception as exc:
            logging.exception('No se pudo actualizar el calendario')
            self.agenda_title.setText('Agenda sin actualizar')
            self.detail.setPlainText('No se pudo actualizar la agenda: '+str(exc))
    def apply_filters(self,*_):
        from .service import normalize
        tokens=normalize(self.search.text()).split()
        self.filtered_events=[e for e in self.events if self.toggles[e['kind']].isChecked() and all(t in normalize(' '.join(str(e.get(k,'')) for k in ('title','client','counterparty','order_code','reference','details'))) for t in tokens)]
        self.calendar.set_events(self.filtered_events);self.show_agenda()
    def show_agenda(self,*_):
        from .ui import fill
        selected=self.calendar.selectedDate().toString('yyyy-MM-dd');month=f'{self.calendar.yearShown():04d}-{self.calendar.monthShown():02d}'
        rows=[dict(e,when=display_date(e['date'])+'\n'+e['type'],summary=e['title']+'\n'+(cash(e['amount'],e['currency']) if e['amount'] is not None else e.get('formats','') or e['state'])) for e in self.filtered_events if e['date']==selected and self.day_only.isChecked() or e['date'].startswith(month) and not self.day_only.isChecked()]
        self.month_label.setText(QLocale('es_MX').toString(QDate(self.calendar.yearShown(),self.calendar.monthShown(),1),'MMMM yyyy').capitalize())
        self.agenda_title.setText(('Día '+display_date(selected) if self.day_only.isChecked() else 'Agenda del mes')+f' · {len(rows)} eventos')
        fill(self.agenda,rows,['when','summary'],sortable=False);self.agenda.verticalHeader().setDefaultSectionSize(44)
        self.agenda.setColumnWidth(0,118);self.agenda.setColumnWidth(1,140)
        for row,e in enumerate(rows):
            color='#81919b' if not e['active'] else '#b83d3d' if e['kind']=='expected' and e['date']<today() else KINDS[e['kind']][1]
            for col in range(2):self.agenda.item(row,col).setForeground(QColor(color))
        if self.agenda.currentRow()<0 and rows:self.agenda.selectRow(0)
        self.show_detail()
    def select_day(self):
        self.day_only.setChecked(True);self.show_agenda()
    def shift(self,delta):
        self.day_only.setChecked(False)
        self.calendar.showPreviousMonth() if delta<0 else self.calendar.showNextMonth()
    def go_today(self):
        self.day_only.setChecked(False);value=QDate.fromString(today(),'yyyy-MM-dd');self.calendar.setSelectedDate(value);self.calendar.setCurrentPage(value.year(),value.month());self.day_only.setChecked(False);self.show_agenda()
    def go_date(self):
        from .ui import FormDialog
        value={};dialog=FormDialog(self,'Ir a fecha',[('date','Fecha DD-MM-YYYY','date',today())],validator=lambda v:value.update(v))
        if dialog.exec():
            dated=QDate.fromString(value['date'],'yyyy-MM-dd');self.calendar.setSelectedDate(dated);self.calendar.setCurrentPage(dated.year(),dated.month());self.day_only.setChecked(True);self.show_agenda()
    def current_event(self):
        item=self.agenda.item(self.agenda.currentRow(),0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None
    def show_detail(self):
        event=self.current_event();self.open_order_button.setEnabled(bool(event and event['order_ids']));self.open_files_button.setEnabled(bool(event and (event['invoice_id'] or event['attachment_id'])))
        if not event:
            note='No hay eventos con estos filtros. Cambia de mes o activa otro tipo de evento.'
            if self.undated:note+=f' Hay {len(self.undated)} CFDI sin fecha recuperable de carga; consulta la vista por emisión.'
            if getattr(self,'pending_forecasts',[]):note+=f' Hay {len(self.pending_forecasts)} facturas con saldo sin vencimiento propio. Revise Pendientes → Programar pago por factura.'
            self.detail.setPlainText(note);return
        amount=cash(event['amount'],event['currency']) if event['amount'] is not None else 'Movimiento de mercancía' if event['kind']=='delivery' else 'Ver documentos; no se suma como otro cobro'
        self.detail.setPlainText(display_dates_text(f'{event["type"]} · {event["date"]}\n{event["title"]}\n{event["state"]}\n\nCliente / contraparte: {event["client"] or event.get("counterparty","") or "Sin orden vinculada"}\nOrden: {event["order_code"] or "Sin vincular"}\nImporte: {amount}\nFolio / referencia: {event["reference"]}\n\n{event["details"]}'))
    def open_order(self):
        event=self.current_event()
        if not event or not event['order_ids']:return
        if event.get('due_id') and event['order_id']:
            self.host.open_fulfillment(event['order_id'],1,event['invoice_id'],due_id=event['due_id']);self.refresh();return
        ident=event['order_id']
        if ident is None:
            from .ui import FormDialog
            options=[(o['code']+' · '+o['client'],o['id']) for o in self.store.orders() if o['id'] in event['order_ids']];chosen={}
            dialog=FormDialog(self,'El complemento relaciona varias órdenes',[('order_id','Orden',options,options[0][1])],validator=lambda v:chosen.update(v))
            if not dialog.exec():return
            ident=chosen['order_id']
        self.host.open_search_result(dict(page=2,ident=ident,query=''))
    def expand_detail(self):
        if not self.current_event():return
        from .compact_widgets import AdaptiveDialog
        from .ui import button
        dialog=AdaptiveDialog(self);dialog.setWindowTitle('Detalle del evento');dialog.resize(720,530);layout=QVBoxLayout(dialog)
        text=QTextEdit();text.setReadOnly(True);text.setPlainText(self.detail.toPlainText());layout.addWidget(text);layout.addWidget(button('Cerrar',dialog.accept));dialog.exec()
    def open_files(self):
        event=self.current_event()
        if not event:return
        from .ui import table,fill,button,selected
        from .models import Attachment
        from PySide6.QtWidgets import QDialog,QMessageBox
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        rows=self.store.invoice_documents(event['invoice_id']) if event['invoice_id'] else [self.store.get(Attachment,event['attachment_id'])]
        dialog=QDialog(self);dialog.setWindowTitle('Archivos del evento');dialog.resize(800,420);layout=QVBoxLayout(dialog)
        docs=table(['Archivo','Formato','Cargado']);fill(docs,rows,['name','kind','created']);docs.setColumnWidth(0,430);layout.addWidget(docs)
        def open_checked():
            try:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.tax_document_path(selected(docs)))))
            except ValueError as exc:QMessageBox.warning(dialog,'Revisar archivo',str(exc))
        layout.addWidget(button('Abrir seleccionado',open_checked));layout.addWidget(button('Cerrar',dialog.accept));dialog.exec()
