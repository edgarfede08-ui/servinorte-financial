"""Paneles desplegables acotados para reservar espacio a las tablas."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QToolButton,QScrollArea,QFrame

class Disclosure(QWidget):
    def __init__(self,title,content,parent=None,expanded=False,height=110):
        super().__init__(parent)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3)
        self.toggle=QToolButton();self.toggle.setText(title);self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setStyleSheet('QToolButton { padding:4px 6px; font-weight:bold; color:#24536c; }')
        self.body=QScrollArea();self.body.setWidgetResizable(True);self.body.setFrameShape(QFrame.Shape.NoFrame)
        self.body.setFixedHeight(height);self.body.setWidget(content)
        layout.addWidget(self.toggle);layout.addWidget(self.body)
        self.toggle.toggled.connect(self.set_expanded);self.set_expanded(expanded)

    def set_expanded(self,expanded):
        self.toggle.setChecked(expanded)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.body.setVisible(expanded)

from PySide6.QtCore import QObject,QEvent,Slot
from PySide6.QtWidgets import QLabel,QDialog,QApplication
from shiboken6 import isValid

class EmptyTableHint(QObject):
    def __init__(self,table):
        super().__init__(table);self.table=table
        self.label=QLabel('Aún no hay registros en esta vista.\nUsa las acciones superiores o revisa el filtro de búsqueda.',table.viewport())
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter);self.label.setWordWrap(True)
        self.label.setStyleSheet('color:#718399; padding:18px; font-size:10pt;')
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        table.viewport().installEventFilter(self)
        for signal in (table.model().rowsInserted,table.model().rowsRemoved,table.model().modelReset):signal.connect(self.update)
        self.update()
    @Slot()
    def update(self,*args):
        # El modelo puede emitir rowsRemoved mientras Qt destruye la tabla.
        if not hasattr(self,'table') or not hasattr(self,'label') or not isValid(self.table) or not isValid(self.label):return
        self.label.setGeometry(self.table.viewport().rect());self.label.setVisible(self.table.rowCount()==0)
    def eventFilter(self,obj,event):
        if event.type()==QEvent.Type.Resize:self.update()
        return False

class AdaptiveDialog(QDialog):
    """Ajusta formularios a la pantalla conservando el desplazamiento interior."""
    def showEvent(self,event):
        screen=self.screen() or QApplication.primaryScreen();area=screen.availableGeometry()
        self.resize(min(self.width(),max(400,area.width()-36)),min(self.height(),max(360,area.height()-76)))
        super().showEvent(event)
