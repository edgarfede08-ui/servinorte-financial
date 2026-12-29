"""Conexión OAuth explícita y sincronización de inicio sin bloquear la ventana."""
from pathlib import Path
from collections import Counter
from PySide6.QtCore import QObject, QThread, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QFileDialog,
                              QPushButton, QLineEdit, QMessageBox)
from .compact_widgets import AdaptiveDialog
from .google_calendar import CalendarFiles, ACCOUNT, SyncError, run_sync, export_events


class CalendarWorker(QThread):
    result = Signal(bool, str)
    progress = Signal(str)
    def __init__(self, store, files, interactive, parent):
        super().__init__(parent); self.store = store; self.files = files; self.interactive = interactive
    def run(self):
        try:
            counts = run_sync(self.store, self.files, self.interactive, self.isInterruptionRequested, self.progress.emit)
            self.result.emit(True, f'{counts["created"]} nuevos · {counts["updated"]} actualizados · {counts["removed"]} retirados · {counts["unchanged"]} sin cambios')
        except SyncError as exc: self.result.emit(False, str(exc))
        except Exception:
            # No imprimir objetos HTTP/OAuth: pueden contener secretos o URL de retorno.
            self.result.emit(False, 'No se completó la conexión con Google. Revisa internet, Calendar API y el JSON OAuth. Si Google revocó el acceso, usa Conectar / volver a autorizar. Los datos locales se conservan.')


class CalendarSyncController(QObject):
    changed = Signal()
    def __init__(self, host):
        super().__init__(host); self.host = host; self.files = CalendarFiles(host.store.directory)
        self.worker = None; self.message = 'Google Calendar: sin conectar'; self.ok = None
    def busy(self):
        return self.worker is not None and self.worker.isRunning()
    def auto_start(self):
        try:
            config = self.files.read()
            if config.get('auto') and self.files.token.exists(): self.start()
        except (SyncError, OSError):
            self.message = 'No se pudo leer la configuración de Google. Revisa Configuración → Google Calendar.'; self.changed.emit()
    def start(self, interactive=False):
        if self.busy(): return
        self.message = 'Abre el navegador para autorizar Google…' if interactive else 'Sincronizando Google Calendar…'
        self.worker = CalendarWorker(self.host.store, self.files, interactive, self)
        self.worker.progress.connect(self.progress); self.worker.result.connect(self.done)
        self.worker.finished.connect(self.changed.emit); self.changed.emit(); self.worker.start()
    def progress(self, message):
        self.message = message; self.changed.emit()
    def done(self, ok, message):
        self.ok = ok; self.message = ('Google Calendar: ' if ok else 'Google Calendar pendiente: ') + message
        self.host.statusBar().showMessage(self.message, 20000); self.changed.emit()
        if hasattr(self.host,'toast'):self.host.toast(self.message,error=not ok)
    def open(self):
        dialog = CalendarSyncDialog(self.host, self); dialog.exec(); dialog.deleteLater()


class CalendarSyncDialog(AdaptiveDialog):
    def __init__(self, host, controller):
        super().__init__(host); self.controller = controller; self.files = controller.files; self.setWindowTitle('Google Calendar · SERVINORTE')
        self.resize(800, 630); layout = QVBoxLayout(self)
        title = QLabel('Agenda de SERVINORTE en Google Calendar'); title.setStyleSheet('font-size:14pt;font-weight:bold;'); layout.addWidget(title)
        description = QLabel('Cuenta: ' + ACCOUNT + '\nCalendario: SERVINORTE Financial · eventos de día completo y colores por tipo.\n'
            'Se copian fechas, clientes, conceptos, folios e importes. Los PDF y XML permanecen en esta computadora. '
            'Actualiza los datos en SERVINORTE; la sincronización reemplaza su copia en Google.'); description.setWordWrap(True); layout.addWidget(description)
        instructions = QLabel('Primera conexión:\n1. Abre la guía y crea en Google Cloud un cliente OAuth de tipo Aplicación de escritorio, con Calendar API habilitada.\n'
            '2. Descarga su JSON y selecciónalo aquí.\n3. Pulsa Conectar y autoriza con la cuenta indicada. Se activará la actualización al abrir la app.'); instructions.setWordWrap(True); layout.addWidget(instructions)
        row = QHBoxLayout(); self.guide = QPushButton('Abrir guía de conexión'); self.guide.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(host.base) / 'docs/GOOGLE_CALENDAR.md')))); row.addWidget(self.guide)
        self.import_button = QPushButton('Seleccionar JSON OAuth…'); self.import_button.clicked.connect(self.import_client); row.addWidget(self.import_button); layout.addLayout(row)
        self.preview = QLabel(); self.preview.setWordWrap(True); layout.addWidget(self.preview)
        self.auto = QCheckBox('Sincronizar automáticamente cada vez que abra SERVINORTE'); self.auto.toggled.connect(self.change_auto); layout.addWidget(self.auto)
        self.status = QLabel(); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.last = QLabel(); self.last.setWordWrap(True); layout.addWidget(self.last)
        self.recovery = QLineEdit(); self.recovery.setPlaceholderText('ID del calendario creado (solo para recuperar una creación interrumpida)'); layout.addWidget(self.recovery)
        self.recover_button = QPushButton('Recuperar ID del calendario'); self.recover_button.clicked.connect(self.recover); layout.addWidget(self.recover_button)
        layout.addStretch(); row = QHBoxLayout()
        self.connect_button = QPushButton('Conectar / volver a autorizar'); self.connect_button.clicked.connect(lambda: controller.start(True)); row.addWidget(self.connect_button)
        self.sync_button = QPushButton('Sincronizar ahora'); self.sync_button.clicked.connect(controller.start); row.addWidget(self.sync_button)
        self.disconnect_button = QPushButton('Desconectar'); self.disconnect_button.clicked.connect(self.disconnect); row.addWidget(self.disconnect_button)
        close = QPushButton('Cerrar'); close.clicked.connect(self.accept); row.addWidget(close); layout.addLayout(row)
        counts = Counter(e['kind'] for e in export_events(host.store)['events'])
        names = dict(expected='pagos estimados', delivery='entregas', invoice='cargas de CFDI', rep='cargas de complementos',
                     payment='cobros/pagos', quotation='cotizaciones', status='cambios de estado', expense='gastos', tax='declaraciones/pagos fiscales')
        self.preview.setText('Se sincronizarán: ' + (' · '.join(f'{n} {names[k]}' for k, n in counts.items()) or 'ningún evento fechado todavía') + '.')
        controller.changed.connect(self.refresh); self.refresh()
    def refresh(self):
        busy = self.controller.busy()
        try:
            config = self.files.read()
            self.auto.blockSignals(True); self.auto.setChecked(bool(config.get('auto'))); self.auto.blockSignals(False)
            self.auto.setEnabled(not busy and self.files.token.exists())
            self.last.setText('Última sincronización completa: ' + (config.get('last_sync') or 'pendiente') + '\n' + config.get('last_result', ''))
            recovery = bool(config.get('creation_pending')); self.recovery.setVisible(recovery); self.recover_button.setVisible(recovery); self.recover_button.setEnabled(not busy)
        except SyncError as exc: self.last.setText(str(exc))
        self.status.setText(self.controller.message)
        self.import_button.setEnabled(not busy); self.connect_button.setEnabled(not busy and self.files.client.exists())
        self.sync_button.setEnabled(not busy and self.files.token.exists()); self.disconnect_button.setEnabled(not busy and self.files.token.exists())
    def error(self, message):
        QMessageBox.warning(self, 'Google Calendar', str(message))
    def import_client(self):
        path, _ = QFileDialog.getOpenFileName(self, 'JSON OAuth de Google Cloud', '', 'JSON (*.json)')
        if not path: return
        try: self.files.import_client(path); self.controller.message = 'JSON preparado. Pulsa Conectar.'; self.refresh()
        except (SyncError, OSError) as exc: self.error(exc)
    def change_auto(self, checked):
        try: self.files.set_auto(checked)
        except SyncError as exc: self.error(exc)
        self.refresh()
    def disconnect(self):
        try:
            self.files.disconnect(); self.controller.message = 'Desconectado en esta computadora. El calendario de Google se conserva. Para revocar el permiso, usa Seguridad → Conexiones de tu cuenta Google.'; self.refresh()
        except SyncError as exc: self.error(exc)
    def recover(self):
        ident = self.recovery.text().strip()
        if not ident or '@group.calendar.google.com' not in ident:
            self.error('Copia el ID desde Configuración del calendario → Integrar el calendario, en Google Calendar.'); return
        try:
            with self.files.lock():
                config = self.files.read(); config['calendar_id'] = ident; config['creation_pending'] = False; self.files.save(config)
            self.controller.message = 'ID recuperado. Pulsa Sincronizar ahora.'; self.refresh()
        except SyncError as exc: self.error(exc)


def install_google_calendar(host):
    host.google_calendar = CalendarSyncController(host)
    host.google_button = QPushButton('Google Calendar'); host.google_button.setMaximumHeight(20)
    host.google_button.setStyleSheet('font-size:8pt;padding:1px 8px;'); host.statusBar().addPermanentWidget(host.google_button)
    host.google_button.clicked.connect(host.google_calendar.open)
    def status(): host.google_button.setToolTip(host.google_calendar.message)
    host.google_calendar.changed.connect(status)
