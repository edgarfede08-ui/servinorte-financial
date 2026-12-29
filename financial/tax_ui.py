"""Vistas de declaraciones y conciliación, sin envío al SAT."""
from functools import wraps
from datetime import date
import logging
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QTabWidget,
    QSpinBox,QFileDialog,QMessageBox,QTextEdit)
from .models import TaxPeriod,TaxDeclaration,TaxPayment
from .declarations import ANNUAL_BASES,AMOUNT_MODES,annual_adjustment,RMF_SOURCE,REPORTED_STATUSES,DECLARATION_KINDS
from .compact_widgets import Disclosure
from .fiscal import annual
from .validation import today,cash,display_date,display_dates_text,period


def tax_guard(fn):
    @wraps(fn)
    def call(self,*args,**kwargs):
        try: return fn(self,*args,**kwargs)
        except Exception as exc:
            logging.exception('Declaraciones: %s',fn.__name__)
            QMessageBox.warning(self,'Revisar datos',str(exc))
    return call


class TaxUIMixin:
    def build_tax_sections(self):
        from .ui import table,button
        page=QWidget();layout=QVBoxLayout(page);bar=QHBoxLayout()
        for title,fn in [('Nuevo expediente mensual',self.new_monthly_case),('Abrir seguimiento',lambda:self.open_tax_case()),('Importar historial',self.import_tax_history),('Actualizar',self.calculate),('Exportar',lambda:self.export(self.monthly_cases))]:
            bar.addWidget(button(title,fn))
        bar.addStretch();layout.addLayout(bar)
        documents_bar=QHBoxLayout();documents_bar.addWidget(button('Adjuntar declaración mensual',lambda:self.attach_tax_from_section('Mensual',True),True));documents_bar.addWidget(button('Analizar mes seleccionado',self.analyze_selected_tax_month));documents_bar.addWidget(button('Adjuntar carpeta de acuses',self.attach_tax_folder));documents_bar.addStretch();layout.addLayout(documents_bar)
        label=QLabel('Selecciona una declaración para consultar sus revisiones, adjuntos y pagos. Estatus reportados y banco confirmado se muestran por separado. ISR/IVA negativos indican importes a favor capturados; no son pagos negativos.');label.setWordWrap(True);layout.addWidget(label)
        self.monthly_cases=table(['ID','Periodo','Estatus ISR','ISR capturado','IVA capturado','Pagado banco confirmado','Saldo por conciliar','Conciliación','Estatus IVA','Cargos','Total declarado','Sin distribuir','Revisión','Vencimientos capturados','Total fuente','Línea de captura'])
        layout.addWidget(self.monthly_cases,1);self.monthly_cases.doubleClicked.connect(lambda _:self.open_tax_case())
        self.analytics_tabs.addTab(page,'Declaraciones mensuales')
        page=QWidget();layout=QVBoxLayout(page);bar=QHBoxLayout();self.annual_year=QSpinBox();self.annual_year.setRange(2022,2100);self.annual_year.setValue(int(today()[:4]))
        bar.addWidget(QLabel('Ejercicio'));bar.addWidget(self.annual_year)
        bar.addWidget(button('Analizar año',self.refresh_annual_analysis,True));bar.addWidget(button('Declaración anual / ISR',self.new_annual_case));bar.addWidget(button('Exportar meses',lambda:self.export(self.annual_months)));bar.addStretch();layout.addLayout(bar)
        self.table_space_buttons=[]
        self.table_space_button(bar)
        documents_bar=QHBoxLayout();documents_bar.addWidget(button('Adjuntar declaración anual',lambda:self.attach_tax_from_section('Anual'),True));documents_bar.addStretch();layout.addLayout(documents_bar)
        summary_body=QWidget();summary_layout=QVBoxLayout(summary_body);summary_layout.setContentsMargins(6,4,6,4)
        self.annual_summary=QLabel();self.annual_summary.setWordWrap(True);summary_layout.addWidget(self.annual_summary)
        hint=QLabel('Consolidado de los 12 meses. El IVA se declara mensualmente. Para ISR anual, confirma el supuesto aplicable: RESICO PF puede estar relevado de anual (RMF 2026, 3.13.7). Los créditos del ajuste se capturan del SAT y requieren revisión.');hint.setWordWrap(True);summary_layout.addWidget(hint)
        self.annual_summary_panel=Disclosure('Totales del año / criterios fiscales',summary_body,height=110);layout.addWidget(self.annual_summary_panel)
        self.annual_views=QTabWidget();layout.addWidget(self.annual_views,1)
        self.annual_months=table(['Mes','Base cobrada','ISR bruto mensual','ISR retenido','ISR estimado','IVA estimado a cargo','IVA estimado a favor','ISR declarado','IVA declarado','ISR pagado banco','IVA pagado banco','Estado mensual','Estatus ISR','Estatus IVA'])
        self.annual_views.addTab(self.annual_months,'Meses del ejercicio')
        self.annual_cases=table(['ID','Ejercicio','Supuesto anual','ISR declarado','Cargos','Total','Pagado banco','Pendiente','Estado','Estatus ISR'])
        self.annual_cases.doubleClicked.connect(lambda _:self.open_tax_case(annual_case=True));self.annual_views.addTab(self.annual_cases,'Declaraciones anuales')
        self.annual_documents=table(['Fecha efectiva','Estado fiscal local','UUID','Origen','Tipo','Método','Importe del pago','Total CFDI','Fecha factura','Complemento / relacionado','Motivo / acción'])
        self.annual_views.addTab(self.annual_documents,'CFDI del ejercicio')
        self.analytics_tabs.addTab(page,'Análisis anual')
        page=QWidget();layout=QVBoxLayout(page)
        self.issue_views=QTabWidget();layout.addWidget(self.issue_views,1)
        issue_page=QWidget();issue_layout=QVBoxLayout(issue_page);issue_layout.setContentsMargins(5,5,5,5)
        self.fiscal_warnings=QTextEdit();self.fiscal_warnings.setReadOnly(True)
        self.issue_views.addTab(issue_page,'Tabla de inconsistencias')
        self.issue_views.addTab(self.fiscal_warnings,'Advertencias y fuentes')
        self.tax_issue_hint=QLabel();self.tax_issue_hint.setWordWrap(True);issue_layout.addWidget(self.tax_issue_hint)
        self.tax_issues=table(['Nivel','Periodo / registro','Inconsistencia / acción']);issue_layout.addWidget(self.tax_issues,1)
        self.tax_issue_detail=QTextEdit();self.tax_issue_detail.setReadOnly(True)
        self.issue_detail_panel=Disclosure('Detalle del registro seleccionado',self.tax_issue_detail,height=80);issue_layout.addWidget(self.issue_detail_panel)
        self.tax_issues.itemSelectionChanged.connect(self.update_issue_detail)
        bar=QHBoxLayout();bar.addWidget(button('Volver a revisar',self.calculate));bar.addWidget(button('Exportar inconsistencias',lambda:self.export(self.tax_issues)));bar.addStretch();self.table_space_button(bar);layout.addLayout(bar)
        self.analytics_tabs.addTab(page,'Inconsistencias')

    def analytics_tab_changed(self,index):
        # El resumen y la simulación son mensuales; cada análisis conserva sus propios controles.
        monthly_view=index<3
        self.analytics_controls.setVisible(monthly_view)
        self.monthly_summary_panel.setVisible(monthly_view and not(index==1 and self.evidence_views.currentIndex()>0))

    def table_space_button(self,layout):
        from .ui import button
        control=button('Ampliar tabla',self.toggle_table_sidebar)
        control.setToolTip('Oculta el menú lateral para ganar ancho; pulsa de nuevo para recuperarlo.')
        self.table_space_buttons.append(control);layout.addWidget(control)

    def toggle_table_sidebar(self):
        visible=self.sidebar.isHidden()
        self.sidebar.setVisible(visible)
        for control in self.table_space_buttons:control.setText('Ampliar tabla' if visible else 'Mostrar menú lateral')

    def update_issue_detail(self):
        row=self.tax_issues.currentRow()
        if row<0 or not self.tax_issues.item(row,0):self.tax_issue_detail.clear();return
        data=self.tax_issues.item(row,0).data(Qt.ItemDataRole.UserRole)
        self.tax_issue_detail.setPlainText(display_dates_text(f'{data["level"]} · {data["record"]}\n\n{data["detail"]}'))

    def refresh_tax_sections(self, selected_period, result):
        from .ui import fill
        year=int(selected_period[:4])
        if getattr(self,'_tax_period_year',None)!=year:self.annual_year.setValue(year)
        self._tax_period_year=year
        fill(self.monthly_cases,self.store.tax_cases(year,'Mensual'),['id','period','isr_status','captured_isr','captured_iva','paid','balance','status','iva_status','charges','total','unallocated','revision','due_date','source_total','capture_line'])
        self.monthly_cases.setColumnWidth(0,60);self.monthly_cases.setColumnWidth(1,125);self.monthly_cases.setColumnWidth(2,250);self.monthly_cases.setColumnWidth(7,295);self.monthly_cases.setColumnWidth(8,250)
        self.refresh_annual_analysis()

    @tax_guard
    def analyze_selected_tax_month(self):
        from .ui import selected
        row=selected(self.monthly_cases);self.month.setText(display_date(f'{row["year"]}-{row["month"]:02d}-01'));self.calculate();self.analytics_tabs.setCurrentIndex(1);self.evidence_views.setCurrentIndex(3)

    @tax_guard
    def attach_tax_from_section(self,frequency,selected_monthly=False):
        from .ui import selected
        if frequency=='Mensual' and selected_monthly:
            ident=selected(self.monthly_cases)['id']
        elif frequency=='Mensual':
            value=period(self.month.text());ident=self.store.ensure_tax_period('Mensual',int(value[:4]),int(value[5:]))
        else:ident=self.store.ensure_tax_period('Anual',self.annual_year.value())
        dialog=TaxCaseDialog(self,self.store,ident)
        try:dialog.attach_document()
        finally:dialog.deleteLater()
        if frequency=='Mensual':
            p=self.store.get(TaxPeriod,ident);self.month.setText(display_date(f'{p["year"]}-{p["month"]:02d}-01'))
        self.calculate()

    @tax_guard
    def attach_tax_folder(self):
        from .tax_ingest import attach_tax_pdf_folder
        folder=QFileDialog.getExistingDirectory(self,'Carpeta de acuses mensuales',str(self.base.parent/'SAT/Declaracion/Mensual'))
        if not folder:return
        rows=attach_tax_pdf_folder(self.store,folder);self.calculate()
        self.show_text('Resultado de archivo de acuses','\n'.join(r['status']+' · '+r['file']+'\n'+r['detail'] for r in rows))

    @tax_guard
    def link_monthly_detected_payment(self):
        from .ui import selected,FormDialog
        from .models import Payment,Invoice
        row=selected(self.monthly_calculation)
        if row.get('action')!='link_payment':raise ValueError('Selecciona una fila Vínculo pendiente de cobro.')
        p=self.store.get(Payment,row['payment_id']);inv=self.store.get(Invoice,row['invoice_id'])
        dialog=FormDialog(self,'Confirmar vínculo de cobro',[('confirm','Confirmo que el cobro corresponde a este CFDI','bool',False)],
            f'Cobro #{p["id"]}: {cash(p["amount"])} del {display_date(p["date"])}\nCFDI {inv["uuid"]}\nSe conserva fecha, importe, banco y comprobantes; se incluirá en su periodo fiscal.',
            validator=lambda values:self.confirm_monthly_payment_link(values,p['id'],inv['id']))
        if dialog.exec():self.refresh_all()

    def confirm_monthly_payment_link(self,values,payment_id,invoice_id):
        if not values.get('confirm'):raise ValueError('Confirma la relación antes de vincular el cobro.')
        self.store.link_payment(payment_id,invoice_id)

    @tax_guard
    def refresh_annual_analysis(self):
        from .ui import fill
        year=self.annual_year.value();a=annual(self.store,year);self.annual_result=a;t=a['totals']
        self.annual_summary.setText(f'Ejercicio: {display_date(a["period"]["start"])} al {display_date(a["period"]["end"])}. {a["period"]["annual_note"]}\n'
            f'Base cobrada del ejercicio: {cash(t["income"])} · ISR bruto (suma mensual): {cash(t["isr_gross"])} · ISR retenido: {cash(t["withheld_isr"])}\n'
            f'ISR estimado (suma mensual): {cash(t["isr_due"])} · Pagos bancarios distribuidos a ISR mensual: {cash(t["bank_isr"])}\n'
            f'IVA a cargo (suma mensual): {cash(t["vat_due"])} · IVA a favor (suma mensual): {cash(t["vat_favor"])} · IVA pagado banco: {cash(t["bank_iva"])}. Saldos por mes, sin compensación automática.')
        fill(self.annual_months,a['rows'],['month','income','isr_gross','withheld_isr','isr_due','vat_due','vat_favor','declared_isr','declared_iva','bank_isr','bank_iva','status','isr_status','iva_status'],sortable=False)
        self.annual_months.setColumnWidth(0,125)
        fill(self.annual_cases,self.store.tax_cases(year,'Anual'),['id','period','annual_basis','captured_isr','charges','total','paid','balance','status','isr_status'])
        self.annual_cases.setColumnWidth(2,260)
        fill(self.annual_documents,a['documents'],['date','state','uuid','direction','kind','method','amount','document_total','invoice_date','complement_uuid','reason'])
        self.annual_documents.setColumnWidth(1,235);self.annual_documents.setColumnWidth(2,300);self.annual_documents.setColumnWidth(10,600)
        self.tax_issue_hint.setText(f'Todos los expedientes registrados · Evidencia de CFDI del ejercicio {year}')
        rows=[dict(level=l,record=r,detail=d) for l,r,d in self.store.tax_diagnostics()]
        for warning in a['warnings']:
            if not warning.startswith('El consolidado suma'): rows.append(dict(level='REVISAR',record=str(year),detail=warning))
        if not rows: rows=[dict(level='INFO',record=str(year),detail='No se detectaron inconsistencias en los expedientes registrados. Consulta también las advertencias de los CFDI.')]
        fill(self.tax_issues,rows,['level','record','detail']);self.tax_issues.setColumnWidth(0,105);self.tax_issues.setColumnWidth(1,150);self.tax_issues.setColumnWidth(2,850)
        self.tax_issues.setWordWrap(False)

    @tax_guard
    def import_tax_history(self):
        from .ui import FormDialog,table,fill
        from .tax_history import read_history,import_history
        path,_=QFileDialog.getOpenFileName(self,'Histórico fiscal tabulado','','Tabla de texto (*.txt *.tsv *.csv)')
        if not path:return
        rows=read_history(path)
        result={}
        d=FormDialog(self,'Importar histórico fiscal',[('paid_scope','«Pagada» en la fuente confirma',['ISR','ISR e IVA'],'ISR'),
            ('annual_year_mode','Año de la fila anual',['Ejercicio declarado','Año de presentación'],'Ejercicio declarado')],
            'Los estados se conservan como reportados. No se crean pagos sin fecha bancaria ni se inventan fechas de presentación. Se señalan faltantes para adjuntar después.',
            validator=lambda v:result.update(import_history(self.store,path,**v)))
        preview=table(['Periodo','Tipo fuente','ISR','IVA','Total fuente','Estatus ISR','Vencimiento'])
        fill(preview,rows,['label','kind','isr','iva','total','isr_status','due_date']);preview.setMinimumHeight(260)
        d.form.addRow(preview);d.resize(1040,780)
        if d.exec():
            self.calculate();QMessageBox.information(self,'Histórico fiscal','El archivo ya estaba importado; no se duplicaron registros.' if result['repeated'] else f'{result["declarations"]} declaraciones y {result["placeholders"]} periodos sin datos importados. Los pagos requieren conciliación bancaria.')

    @tax_guard
    def new_monthly_case(self):
        from .ui import FormDialog
        month=period(self.month.text());data={}
        def create(v):
            value=period(v['date']);data['id']=self.store.ensure_tax_period('Mensual',int(value[:4]),int(value[5:]))
        dialog=FormDialog(self,'Expediente mensual',[('date','Cualquier fecha del mes a declarar','date',month+'-01')],validator=create)
        if dialog.exec(): self.calculate();self.open_tax_case(data['id'])

    @tax_guard
    def new_annual_case(self):
        ident=self.store.ensure_tax_period('Anual',self.annual_year.value());self.refresh_annual_analysis();self.annual_views.setCurrentIndex(1);self.open_tax_case(ident)

    @tax_guard
    def open_tax_case(self, ident=None, annual_case=False):
        from .ui import selected
        if ident is None: ident=selected(self.annual_cases if annual_case else self.monthly_cases)['id']
        dialog=TaxCaseDialog(self,self.store,ident);dialog.exec();self.calculate()


class TaxCaseDialog(QDialog):
    def __init__(self,parent,store,ident):
        from .ui import table,button
        super().__init__(parent);self.store=store;self.ident=ident;self.resize(1300,780)
        self.setWindowTitle('Seguimiento de declaraciones');layout=QVBoxLayout(self)
        self.summary=QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        bar=QHBoxLayout()
        for label,fn in [('Nueva declaración',self.new_declaration),('Corrección / complementaria',lambda:self.new_declaration(True)),('Editar borrador',self.edit_draft),('Estados / fecha',self.edit_evidence),('Contexto / notas',self.context),('Actualizar',self.refresh)]:bar.addWidget(button(label,fn))
        bar.addStretch();layout.addLayout(bar)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        page=QWidget();box=QVBoxLayout(page)
        self.revisions=table(['ID','Revisión','Deriva de ID','Impuesto','Tipo','Estado','Presentación','Vencimiento','Confirmado','Caduca línea','Interpretación','ISR cargo','IVA cargo','ISR favor','IVA favor','Recargos','Actualización','Otros cargos','Operación','Línea captura','Motivo','Notas'])
        box.addWidget(self.revisions,1);bar=QHBoxLayout();bar.addWidget(button('Ver detalle / ajuste ISR',self.declaration_detail));bar.addWidget(button('Excluir registro incorrecto',self.exclude_declaration));bar.addStretch();box.addLayout(bar);self.tabs.addTab(page,'Declaraciones y correcciones')
        page=QWidget();box=QVBoxLayout(page);bar=QHBoxLayout();bar.addWidget(button('Registrar pago bancario',self.payment,True));bar.addWidget(button('Anular pago incorrecto',self.void_payment));bar.addStretch();box.addLayout(bar)
        self.payments=table(['ID','Declaración ID','Fecha','Pago total','A ISR','A IVA','A cargos','Banco','Movimiento','Vigente','Notas']);box.addWidget(self.payments,1);self.tabs.addTab(page,'Pagos bancarios')
        page=QWidget();box=QVBoxLayout(page);bar=QHBoxLayout()
        for label,fn in [('Adjuntar PDF / XML',self.attach_document),('Abrir documento',self.open_document),('Conciliar captura con acuse',self.reconcile_capture),('Excluir adjunto incorrecto',self.exclude_document)]:bar.addWidget(button(label,fn))
        bar.addStretch();box.addLayout(bar)
        self.documents=table(['ID','Tipo','Archivo','Declaración ID','Pago ID','Vigente','Fecha adjunto']);box.addWidget(self.documents,1);self.documents.doubleClicked.connect(lambda _:self.open_document());self.tabs.addTab(page,'Documentos')
        self.events=table(['Fecha','Acción','Declaración ID','Pago ID','Detalle']);self.tabs.addTab(self.events,'Bitácora')
        hint=QLabel('Una modificación presentada al SAT se registra como otra revisión. Para reparar una captura local use Documentos → Conciliar captura con acuse: muestra los cambios y conserva los valores anteriores en bitácora. Los pagos bancarios se registran por separado.');hint.setWordWrap(True);layout.addWidget(hint)
        bar=QHBoxLayout();bar.addStretch();bar.addWidget(button('Cerrar',self.accept));layout.addLayout(bar);self.refresh()

    def refresh(self):
        from .ui import fill
        self.case=self.store.tax_case(self.ident);c=self.case;p=c['period'];self.setWindowTitle('Declaración '+p['frequency'].lower()+' '+c['period_label'])
        self.summary.setText(f'{p["frequency"]} {c["period_label"]} · {c["status"]}\nISR declarado: {cash(c["expected"]["isr"])} · IVA declarado: {cash(c["expected"]["iva"])} · Cargos: {cash(c["expected"]["charges"])}\n'
            f'Pagado en banco: {cash(c["paid_total"])} · Pendiente por conciliar: {cash(c["balance"])} · Pago sin distribuir: {cash(c["unallocated"])}\n'
            f'Pendiente ISR: {cash(c["outstanding"]["isr"])} · IVA: {cash(c["outstanding"]["iva"])} · Cargos: {cash(c["outstanding"]["charges"])}\n'
            f'Saldo declarado a favor ISR: {cash(c["favor"]["isr"])} · IVA: {cash(c["favor"]["iva"])} · Supuesto anual: {p["annual_basis"] if p["frequency"]=="Anual" else "No aplica"}')
        fill(self.revisions,c['declarations'],['id','revision','parent_id','obligation','kind','state','filed_date','due_date','due_confirmed','capture_expires','amount_mode','isr_due','iva_due','isr_favor','iva_favor','surcharges','adjustment','other_charges','operation','capture_line','reason','notes'])
        for col,width in [(0,60),(1,90),(2,115),(3,125),(4,250),(5,145),(6,125),(7,125),(9,125),(10,260)]:self.revisions.setColumnWidth(col,width)
        fill(self.payments,c['payments'],['id','declaration_id','date','amount','isr_amount','iva_amount','charges_amount','bank','movement','active','notes'])
        self.payments.setColumnWidth(7,200);self.payments.setColumnWidth(8,220)
        fill(self.documents,c['documents'],['id','kind','name','declaration_id','payment_id','active','created'])
        fill(self.events,c['events'],['created','action','declaration_id','payment_id','notes'],sortable=False)
        self.events.setColumnWidth(0,235);self.events.setColumnWidth(4,600)

    @tax_guard
    def context(self):
        from .ui import FormDialog
        p=self.case['period'];fields=[('notes','Notas / conciliación del expediente','multiline',p['notes'])]
        if p['frequency']=='Anual':fields.insert(0,('annual_basis','Supuesto anual confirmado',ANNUAL_BASES,p['annual_basis']))
        d=FormDialog(self,'Contexto fiscal',fields,'RMF 2026 3.13.7: pagos mensuales definitivos RESICO PF; confirme supuestos especiales y otros ingresos.\n'+RMF_SOURCE,
            validator=lambda v:self.store.update_tax_period(self.ident,v.get('annual_basis',p['annual_basis']),v['notes']))
        if d.exec():self.refresh()

    @tax_guard
    def edit_evidence(self):
        from .ui import FormDialog,selected
        row=selected(self.revisions);reports=row['reported_statuses']
        fields=[('confirm_presented','Confirmo que esta declaración fue presentada','bool',row['state']=='Presentada'),('filed_date','Fecha de presentación según acuse','date',row['filed_date']),
            ('ISR','Estatus ISR reportado',REPORTED_STATUSES,reports.get('ISR','Por confirmar')),
            ('IVA','Estatus IVA reportado',REPORTED_STATUSES,reports.get('IVA','Por confirmar')),
            ('digital_seal','Sello digital','multiline',row['digital_seal']),('reason','Fuente / motivo de actualización *','multiline','')]
        d=FormDialog(self,'Completar estado / evidencia',fields,'Los estados reportados no crean ni anulan movimientos bancarios. Registre el pago real en Pagos bancarios. Una modificación presentada al SAT requiere otra revisión; para reparar captura local use Documentos → Conciliar captura con acuse.',validator=lambda v:self.store.set_tax_evidence(row['id'],v))
        if row['state']=='Presentada':d.widgets['confirm_presented'].setEnabled(False)
        if self.case['period']['frequency']=='Anual':d.widgets['IVA'].setEnabled(False)
        if d.exec():self.refresh()

    @tax_guard
    def new_declaration(self, correction=False): self.declaration_form(correction=correction)

    @tax_guard
    def edit_draft(self):
        from .ui import selected
        row=selected(self.revisions)
        if row['state']!='Borrador':raise ValueError('La declaración presentada se corrige con una nueva revisión.')
        self.declaration_form(row)

    def declaration_form(self,row=None,correction=False):
        from .ui import FormDialog,button
        row=row or {};p=self.case['period'];annual_case=p['frequency']=='Anual';current=self.case['current']
        if correction and not current:raise ValueError('Registre primero una declaración normal presentada.')
        due=''
        if not annual_case:
            year=p['year']+(p['month']==12);month=p['month']%12+1;due=date(year,month,17).isoformat()
        scope='ISR' if annual_case else ('ISR e IVA' if not current else current['obligation'])
        if not correction and not row and current and 'ISR e IVA' not in self.case['currents']:
            scope='IVA' if 'ISR' in self.case['currents'] else 'ISR'
        defaults=dict(obligation=scope,kind='Complementaria: Modificación de obligaciones' if correction else 'Normal',state='Borrador',filed_date='',due_date=due,due_confirmed=False,amount_mode=AMOUNT_MODES[0])
        defaults.update(row)
        specs=[('obligation','Impuesto del acuse',['ISR'] if annual_case else ['ISR e IVA','ISR','IVA']),('kind','Tipo',DECLARATION_KINDS),('state','Estado del registro',['Borrador','Presentada','No presentada','Por confirmar']),('historical','Histórico: fecha / acuse pendientes','bool'),
            ('filed_date','Fecha de presentación','date'),('due_date','Vencimiento de obligación (verificar)','date'),('due_confirmed','Verifiqué el vencimiento aplicable','bool'),
            ('capture_expires','Vigencia de la línea de captura','date'),('operation','Número de operación SAT','text'),('capture_line','Línea de captura','text'),('amount_mode','Interpretación de los importes',AMOUNT_MODES),
            ('isr_due','ISR a cargo, después de créditos','number'),('isr_favor','ISR a favor declarado','number')]
        if not annual_case:specs.extend([('iva_due','IVA a cargo declarado','number'),('iva_favor','IVA a favor declarado','number')])
        specs.extend([('surcharges','Recargos según SAT','number'),('adjustment','Actualización según SAT','number'),('other_charges','Otros cargos según SAT','number'),('reason','Motivo de corrección','multiline'),('notes','Notas / diferencias con estimación','multiline'),('reported_isr','Estatus ISR reportado',REPORTED_STATUSES),('reported_iva','Estatus IVA reportado',REPORTED_STATUSES),('digital_seal','Sello digital del acuse','multiline')])
        reports=row.get('reported_statuses',{})
        defaults.update(reported_isr=reports.get('ISR','Por confirmar'),reported_iva=reports.get('IVA','Por confirmar'))
        fields=[(k,l,t,defaults.get(k,0 if t=='number' else False if t=='bool' else 'Por confirmar' if k.startswith('reported_') else '')) for k,l,t in specs]
        a=row.get('annual_data',{})
        if annual_case:
            fields.extend([('annual_enabled','Conciliar ajuste anual con créditos capturados','bool',a.get('enabled',False))])
            fields.extend(('annual_'+k,label,'number',a.get(k,0)) for k,label in [('determined','ISR anual determinado antes de créditos'),('monthly_credits','Pagos mensuales acreditables según SAT'),('withholding_credits','Retenciones acreditables según SAT'),('other_credits','Otros créditos procedentes según SAT')])
        def save(v):
            v['reported_statuses']={'ISR':v.pop('reported_isr'),'IVA':v.pop('reported_iva')}
            if annual_case:v['annual_data']={k:v.pop('annual_'+k) for k in ('enabled','determined','monthly_credits','withholding_credits','other_credits')}
            self.store.save_tax_declaration(self.ident,v,row.get('id'))
        text='Seleccione ISR e IVA para un acuse conjunto; ISR o IVA si son acuses independientes. Mantenga ese formato en las correcciones. Capture los importes del documento SAT. Acumulado: total corregido del periodo, se restan los pagos previos una vez. Adicional: exclusivamente la diferencia nueva; se suma al cargo anterior. La fecha 17 del mes siguiente es una sugerencia: confirme el vencimiento y la vigencia de la línea. Marque Presentada solo si ya la presentó.'
        d=FormDialog(self,'Corrección / declaración',fields,text,validator=save);d.resize(780,820)
        if annual_case:
            def adjust():
                try:
                    result=annual_adjustment({k:d.widgets['annual_'+k].text() for k in ('determined','monthly_credits','withholding_credits','other_credits')})
                    d.widgets['isr_due'].setText(str(result['due']));d.widgets['isr_favor'].setText(str(result['favor']));d.widgets['annual_enabled'].setChecked(True)
                    d.error.setText('Ajuste conciliado. Confirme que estos créditos son procedentes y no se repiten.')
                except ValueError as exc:d.error.setText(str(exc))
            d.form.addRow(button('Calcular ajuste con estos créditos',adjust))
        def scope_fields():
            scope=d.widgets['obligation'].currentData()
            for tax in ('isr','iva'):
                for suffix in ('due','favor'):
                    w=d.widgets.get(tax+'_'+suffix)
                    if w:
                        enabled=tax.upper() in scope;w.setEnabled(enabled)
                        if not enabled:w.setText('0')
        d.widgets['obligation'].currentIndexChanged.connect(lambda _:scope_fields());scope_fields()
        d.widgets['obligation'].setEnabled(not bool(row))
        if annual_case:d.widgets['reported_iva'].setEnabled(False)
        if d.exec():self.refresh()

    @tax_guard
    def declaration_detail(self):
        from .ui import selected
        row=selected(self.revisions);a=row.get('annual_data',{})
        labels=dict(historical='Registro histórico',reported_statuses='Estados reportados',digital_seal='Sello digital',id='ID',period_id='Expediente ID',revision='Revisión',parent_id='Revisión original ID',obligation='Impuesto',kind='Tipo',state='Estado',filed_date='Presentación',due_date='Vencimiento',due_confirmed='Vencimiento confirmado',capture_expires='Caducidad línea',operation='Operación SAT',capture_line='Línea de captura',amount_mode='Interpretación de importes',isr_due='ISR a cargo',iva_due='IVA a cargo',isr_favor='ISR a favor',iva_favor='IVA a favor',surcharges='Recargos',adjustment='Actualización',other_charges='Otros cargos',reason='Motivo',notes='Notas',created='Fecha de registro',enabled='Conciliación anual activada',determined='ISR anual determinado',monthly_credits='Créditos de pagos mensuales',withholding_credits='Créditos de retenciones',other_credits='Otros créditos',net='Diferencia',due='A cargo',favor='A favor',income='Base cobrada',vat='IVA cobrado',withheld_isr='ISR retenido',withheld_vat='IVA retenido',credit_vat='IVA acreditable',vat_due='IVA estimado a cargo',vat_favor='IVA estimado a favor',isr_gross='ISR bruto mensual / suma mensual',isr_retention_excess='Exceso de retención ISR',annual_income='Base acumulada del año',isr_rate='Tasa ISR',isr_net='ISR neto',vat_balance='IVA neto',paid_expenses='Gastos administrativos',investment='Inversión',bank_isr='ISR mensual pagado banco',bank_iva='IVA mensual pagado banco')
        text='\n'.join(f'{labels.get(k,k)}: {v}' for k,v in row.items() if k not in ('issuer_snapshot','estimate_snapshot','annual_data','source_data'))
        if self.case['period']['frequency']=='Anual':text+='\n\nAjuste ISR anual (créditos capturados):\n'+'\n'.join(f'{labels.get(k,k)}: {v}' for k,v in a.items())
        text+='\n\nEstimación conservada al capturar:\n'+'\n'.join(f'{labels.get(k,k)}: {v}' for k,v in row['estimate_snapshot'].items() if not k.startswith(('projected_','forecast_')))
        dialog=QDialog(self);dialog.setWindowTitle('Detalle de declaración');layout=QVBoxLayout(dialog)
        from PySide6.QtWidgets import QTextEdit
        view=QTextEdit();view.setReadOnly(True);view.setPlainText(display_dates_text(text));layout.addWidget(view);dialog.resize(800,650);dialog.exec()

    @tax_guard
    def payment(self):
        from .ui import FormDialog,button
        choices=[(f'Revisión {d["revision"]} · {d["obligation"]} · {d["kind"]} · {display_date(d["filed_date"])}',d['id']) for d in self.case['declarations'] if d['state']=='Presentada']
        if not choices:raise ValueError('Registre primero la declaración presentada.')
        c=self.case;current=c['current'];fields=[('declaration_id','Declaración pagada',choices,current['id']),('date','Fecha del pago real','date',today()),
            ('amount','Importe total pagado en banco','number',c['balance']),('isr_amount','Distribuido a ISR','number',c['outstanding']['isr']),
            ('iva_amount','Distribuido a IVA','number',c['outstanding']['iva']),('charges_amount','Distribuido a recargos / actualización / otros','number',c['outstanding']['charges']),
            ('bank','Banco','text',''),('movement','Número de movimiento / referencia bancaria','text',''),('notes','Comentarios','multiline','')]
        proof={};d=FormDialog(self,'Pago de declaración',fields,'Registre el movimiento bancario y/o adjunte comprobante. La distribución es manual; deje importes sin distribuir si todavía no puede conciliarlos.',validator=lambda v:self.store.add_tax_payment(self.ident,v,proof.get('path')))
        label=QLabel('Sin comprobante seleccionado');label.setWordWrap(True)
        def pick():
            path,_=QFileDialog.getOpenFileName(d,'Comprobante bancario','','Comprobantes (*.pdf *.xml *.png *.jpg *.jpeg)')
            if path:proof['path']=path;label.setText(path)
        d.form.addRow(button('Seleccionar comprobante',pick));d.form.addRow(label)
        if d.exec():self.refresh();self.tabs.setCurrentIndex(1)

    def reason_dialog(self,title,callback):
        from .ui import FormDialog
        d=FormDialog(self,title,[('reason','Motivo (obligatorio)','multiline','')],validator=lambda v:callback(v['reason']))
        if d.exec():self.refresh()

    @tax_guard
    def void_payment(self):
        from .ui import selected
        row=selected(self.payments);self.reason_dialog('Anular pago registrado por error',lambda reason:self.store.void_tax_payment(row['id'],reason))

    @tax_guard
    def exclude_declaration(self):
        from .ui import selected
        row=selected(self.revisions);self.reason_dialog('Excluir registro incorrecto del cálculo',lambda reason:self.store.void_tax_declaration(row['id'],reason))

    @tax_guard
    def attach_document(self):
        from .ui import FormDialog
        declarations=[('Documento general del expediente',None)]+[(f'Revisión {r["revision"]}: {r["obligation"]} / {r["kind"]} ({r["state"]})',r['id']) for r in self.case['declarations']]
        payments=[('No corresponde a un pago',None)]+[(f'Pago {r["id"]}: {cash(r["amount"])} / {display_date(r["date"])}',r['id']) for r in self.case['payments']]
        cur=self.case['current'];fields=[('kind','Tipo documento',['Declaración / acuse','Corrección / complementaria','Línea de captura','Comprobante bancario','Otro documento'],'Declaración / acuse' if cur else 'Otro documento'),
            ('declaration_id','Revisión relacionada',declarations,cur['id'] if cur else None),('payment_id','Pago relacionado (solo comprobante bancario)',payments,None)]
        data={};d=FormDialog(self,'Relacionar documento',fields,validator=lambda v:data.update(v))
        if not d.exec():return
        if data['kind']!='Comprobante bancario':data['payment_id']=None
        paths,_=QFileDialog.getOpenFileNames(self,'Adjuntar documentos','','PDF / XML / imágenes bancarias (*.pdf *.xml *.png *.jpg *.jpeg)')
        errors=[]
        for path in paths:
            try:self.store.attach_tax_document(self.ident,path,**data)
            except ValueError as exc:errors.append(str(path)+': '+str(exc))
        self.refresh()
        if errors:QMessageBox.warning(self,'Archivos por revisar','\n'.join(errors))

    @tax_guard
    def reconcile_capture(self):
        from .ui import selected,FormDialog
        from .tax_capture import tax_capture_preview,reconcile_tax_capture
        doc=selected(self.documents);plan=tax_capture_preview(self.store,doc['id'])
        if not plan['changes']:
            QMessageBox.information(self,'Captura conciliada','Los campos legibles del acuse ya coinciden con la captura.');return
        detail='\n'.join(f'{v["label"]}: {v["before"] or "sin dato"} → {v["after"]}' for v in plan['changes'].values())
        def confirm(values):
            if not values['confirm']:raise ValueError('Confirma los cambios de captura mostrados.')
            reconcile_tax_capture(self.store,doc['id'],values['reason'],expected=plan)
        dialog=FormDialog(self,'Reparar captura local con acuse',[
            ('confirm','Confirmo que esta captura debe coincidir con el acuse mostrado','bool',False),
            ('reason','Motivo / fuente *','multiline','Conciliación de captura con '+doc['name'])],
            display_dates_text(doc['name']+'\n\n'+detail+'\n\nRepara datos locales de esta presentación. Conserva los valores anteriores, documentos, pagos y cálculo histórico. No envía una declaración ni crea una complementaria en SAT.'),validator=confirm)
        if dialog.exec():self.refresh()

    @tax_guard
    def open_document(self):
        from .ui import selected
        doc=selected(self.documents);path=self.store.tax_document_path(doc);QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    @tax_guard
    def exclude_document(self):
        from .ui import selected
        row=selected(self.documents);self.reason_dialog('Excluir adjunto incorrecto',lambda reason:self.store.exclude_tax_document(row['id'],reason))
