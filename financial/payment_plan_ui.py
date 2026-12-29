"""Edición de calendarios con vista previa y fechas DD-MM-YYYY."""
from PySide6.QtCore import Qt, QDate
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QComboBox, QLineEdit, QDateEdit, QSpinBox, QTextEdit, QAbstractItemView)
from .ui import button, table, fill
from .payment_plans import schedule, FREQUENCIES
from .validation import today, cash


class PaymentPlanDialog(QDialog):
    def __init__(self, parent, store, order):
        super().__init__(parent); self.store = store; self.order = order; self.plan_id = None
        self.setWindowTitle('Calendario de pagos - ' + order['code']); self.resize(820, 650)
        self.setMinimumSize(680, 500)
        layout = QVBoxLayout(self)
        title = QLabel(f'{order["client"]}\n{order["concept"]}\nTotal: {cash(order["total"])} | Recibido: {cash(order["received"])} | Saldo: {cash(order["balance"])}')
        title.setTextFormat(Qt.TextFormat.PlainText); title.setWordWrap(True); layout.addWidget(title)
        hint = QLabel('El calendario cubre el total de la operación, incluidos los abonos previos. Los cobros reales se aplican a las cuotas más antiguas. Programar una cuota no registra un ingreso. Puedes editar fechas, importes y conceptos en la vista previa.')
        hint.setWordWrap(True); layout.addWidget(hint)
        form = QFormLayout(); self.frequency = QComboBox(); self.frequency.addItems(FREQUENCIES[:-1])
        self.frequency.setCurrentText('Mensual')
        self.first = QDateEdit(QDate.fromString(today(), 'yyyy-MM-dd')); self.first.setDisplayFormat('dd-MM-yyyy'); self.first.setCalendarPopup(True)
        self.count = QSpinBox(); self.count.setRange(1, 360); self.count.setValue(6)
        self.advance = QLineEdit('0'); self.advance_date = QDateEdit(self.first.date()); self.advance_date.setDisplayFormat('dd-MM-yyyy'); self.advance_date.setCalendarPopup(True)
        controls = QHBoxLayout()
        for text, widget in [('Periodicidad', self.frequency), ('Primera cuota', self.first), ('Número de cuotas', self.count)]:
            controls.addWidget(QLabel(text)); controls.addWidget(widget)
        layout.addLayout(controls)
        second = QHBoxLayout()
        second.addWidget(QLabel('Anticipo programado MXN')); second.addWidget(self.advance)
        second.addWidget(QLabel('Fecha anticipo')); second.addWidget(self.advance_date)
        second.addWidget(button('Generar vista previa', self.preview)); layout.addLayout(second)
        self.rows = table(['Vencimiento DD-MM-YYYY', 'Importe MXN', 'Concepto de cuota'])
        self.rows.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.rows.itemChanged.connect(self.edited); layout.addWidget(self.rows, 1)
        self.preview_info = QLabel(); layout.addWidget(self.preview_info)
        self.reason = QLineEdit(); self.reason.setPlaceholderText('Obligatorio al sustituir un calendario anterior')
        self.notes = QLineEdit(); form.addRow('Motivo del nuevo calendario', self.reason); form.addRow('Notas del acuerdo', self.notes); layout.addLayout(form)
        self.error = QLabel(); self.error.setWordWrap(True); self.error.setStyleSheet('color:#a32630'); layout.addWidget(self.error)
        actions = QHBoxLayout(); actions.addStretch(); actions.addWidget(button('Cancelar', self.reject)); actions.addWidget(button('Guardar calendario', self.save, True)); layout.addLayout(actions)
        self.customized = False; self.preview()

    def edited(self, *args):
        self.customized = True; self.preview_info.setText('Fechas o importes personalizados. Guarda esta vista previa o vuelve a generarla.')

    def preview(self):
        try:
            rows = schedule(self.order['total'], self.first.date().toString('yyyy-MM-dd'), self.count.value(),
                            self.frequency.currentText(), self.advance.text(), self.advance_date.date().toString('yyyy-MM-dd'))
            self.rows.blockSignals(True)
            fill(self.rows, rows, ['due_date', 'amount', 'label'], sortable=False)
            self.rows.setColumnWidth(0, 235); self.rows.setColumnWidth(1, 160)
            self.rows.blockSignals(False); self.customized = False
            self.preview_parameters = self.parameters()
            self.preview_info.setText(f'{len(rows)} vencimientos | Total programado: {cash(sum(r["amount"] for r in rows))}')
            self.error.clear()
        except Exception as exc:
            self.rows.setRowCount(0); self.error.setText(str(exc))

    def parameters(self):
        return (self.frequency.currentText(), self.first.date().toString('yyyy-MM-dd'), self.count.value(),
                self.advance.text(), self.advance_date.date().toString('yyyy-MM-dd'))

    def save(self):
        try:
            if getattr(self, 'preview_parameters', None) != self.parameters():
                raise ValueError('Cambiaste las condiciones: pulsa Generar vista previa antes de guardar.')
            rows = [dict(due_date=self.rows.item(i, 0).text(), amount=self.rows.item(i, 1).text().replace(',', ''), label=self.rows.item(i, 2).text())
                    for i in range(self.rows.rowCount())]
            self.plan_id = self.store.save_payment_plan(self.order['id'], rows,
                'Personalizado' if self.customized else self.frequency.currentText(), self.notes.text(), self.reason.text())
            self.accept()
        except Exception as exc: self.error.setText(str(exc))
