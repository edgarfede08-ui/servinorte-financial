#!/usr/bin/env python3
import argparse
import logging
import os
from pathlib import Path
import sys

def main():
    parser=argparse.ArgumentParser(description='SERVINORTE Financial V0.1')
    parser.add_argument('--data-dir',type=Path,help='Directorio de datos local alternativo')
    parser.add_argument('--smoke',action='store_true',help='Verifica arranque y cierra')
    parser.add_argument('--screenshot',type=Path,help='Guarda una captura al iniciar')
    args=parser.parse_args()
    base=Path(__file__).resolve().parent
    data=(args.data_dir or base/'data').resolve();data.mkdir(parents=True,exist_ok=True,mode=0o700)
    from logging.handlers import RotatingFileHandler
    handler=RotatingFileHandler(data/'application.log',maxBytes=2_000_000,backupCount=3,encoding='utf-8')
    logging.basicConfig(level=logging.INFO,handlers=[handler],format='%(asctime)s %(levelname)s %(message)s',datefmt='%d-%m-%Y %H:%M:%S')
    os.umask(0o077)
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtCore import QTimer, Qt
    from financial.service import Store
    from financial.ui import MainWindow, STYLE
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app=QApplication(sys.argv[:1]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    try:
        store=Store(data);window=MainWindow(store,base);window.show()
    except Exception as exc:
        logging.exception('Error de inicio')
        if args.smoke:raise
        QMessageBox.critical(None,'Error de inicio',str(exc)+'\nRevisa data/application.log.');return 1
    def startup_action():
        if args.screenshot:
            args.screenshot.parent.mkdir(parents=True,exist_ok=True)
            window.grab().save(str(args.screenshot))
        if args.smoke:
            print('Arranque GUI correcto; '+str(data));app.quit()
    if args.smoke or args.screenshot:QTimer.singleShot(900,startup_action)
    if not args.smoke:QTimer.singleShot(1500,window.google_calendar.auto_start)
    result=app.exec()
    # Destruir los widgets mientras el intérprete y QApplication siguen activos.
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    for widget in app.topLevelWidgets():
        if shiboken6.isValid(widget):shiboken6.delete(widget)
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    store.engine.dispose()
    return result

if __name__=='__main__':sys.exit(main())
