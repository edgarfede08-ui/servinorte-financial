from pathlib import Path
import uuid
from decimal import Decimal as D
from xml.etree.ElementTree import Element, SubElement, ElementTree
import pytest
from financial.service import Store

@pytest.fixture
def store(tmp_path):
    value=Store(tmp_path/'data')
    yield value
    value.engine.dispose()

@pytest.fixture
def client(store):
    return store.save_client(dict(name='CLIENTE DEMOSTRACIÓN',kind='Moral',rfc='DEM010101AA1',postal_code='25315',
        regime='601',use_cfdi='G03',phone='8441234567',email='contacto@example.com',contact='Compras',address='Saltillo',notes='',active=True))

@pytest.fixture
def quote(store,client):
    return store.create_quote(client,[dict(name='Agujas de demostración',sku='DEM-001',description='Caja de agujas',quantity='2',price='500',vat_rate='.16',unit='Caja')],
        dict(date='2026-09-01',valid_until='2026-12-31',concept='Refacciones',isr_rate='.0125',requires_po=True))

@pytest.fixture
def xml_factory(tmp_path):
    def make(kind='I',uuid_value=None,total='1147.50',subtotal='1000',vat='160',isr='12.50',vat_ret='0',
             issued='2026-09-01T12:00:00',method='PPD',direction='Emitida',currency='MXN',docs=None,discount='0',relations=None,version='4.0'):
        ns='http://www.sat.gob.mx/cfd/4' if version=='4.0' else 'http://www.sat.gob.mx/cfd/3'
        tag=lambda x:f'{{{ns}}}{x}'
        root=Element(tag('Comprobante'),dict(Version=version,Fecha=issued,SubTotal=subtotal,Total=total,Moneda=currency,
            TipoDeComprobante=kind,MetodoPago=method,Descuento=discount,LugarExpedicion='25000'))
        issuer='XAXX010101000' if direction=='Emitida' else 'DEM010101AA1'
        receiver='DEM010101AA1' if direction=='Emitida' else 'XAXX010101000'
        SubElement(root,tag('Emisor'),dict(Rfc=issuer,Nombre='EMISOR DEMO',RegimenFiscal='626' if direction=='Emitida' else '601'))
        SubElement(root,tag('Receptor'),dict(Rfc=receiver,Nombre='CLIENTE DEMOSTRACIÓN',DomicilioFiscalReceptor='25315',RegimenFiscalReceptor='601',UsoCFDI='G03'))
        concepts=SubElement(root,tag('Conceptos'));SubElement(concepts,tag('Concepto'),dict(Descripcion='Prueba',Cantidad='1',ValorUnitario=subtotal,Importe=subtotal))
        if kind!='P':
            taxes=SubElement(root,tag('Impuestos'),dict(TotalImpuestosTrasladados=vat,TotalImpuestosRetenidos=str(D(isr)+D(vat_ret))))
            transfers=SubElement(taxes,tag('Traslados'));SubElement(transfers,tag('Traslado'),dict(Impuesto='002',Importe=vat,TasaOCuota='.160000',TipoFactor='Tasa'))
            rets=SubElement(taxes,tag('Retenciones'))
            if D(isr):SubElement(rets,tag('Retencion'),dict(Impuesto='001',Importe=isr))
            if D(vat_ret):SubElement(rets,tag('Retencion'),dict(Impuesto='002',Importe=vat_ret))
        if relations:
            rs=SubElement(root,tag('CfdiRelacionados'),dict(TipoRelacion='04'))
            for u in relations:SubElement(rs,tag('CfdiRelacionado'),dict(UUID=u))
        comp=SubElement(root,tag('Complemento'));uid=uuid_value or str(uuid.uuid4())
        SubElement(comp,'{http://www.sat.gob.mx/TimbreFiscalDigital}TimbreFiscalDigital',dict(UUID=uid,Version='1.1'))
        if kind=='P':
            rep='http://www.sat.gob.mx/Pagos20';p=lambda x:f'{{{rep}}}{x}'
            pagos=SubElement(comp,p('Pagos'),dict(Version='2.0'))
            for doc in docs or []:
                pay=SubElement(pagos,p('Pago'),dict(FechaPago=doc.get('date','2026-09-15')+'T12:00:00',MonedaP=doc.get('payment_currency','MXN'),Monto=doc['amount']))
                dr=SubElement(pay,p('DoctoRelacionado'),dict(IdDocumento=doc['uuid'],MonedaDR=doc.get('currency','MXN'),NumParcialidad='1',ImpSaldoAnt=doc.get('before','1147.50'),ImpPagado=doc['amount'],ImpSaldoInsoluto=doc.get('after','0'),ObjetoImpDR='02'))
                if doc.get('vat'):
                    it=SubElement(dr,p('ImpuestosDR'));tr=SubElement(it,p('TrasladosDR'))
                    SubElement(tr,p('TrasladoDR'),dict(ImpuestoDR='002',ImporteDR=doc['vat'],BaseDR=doc.get('base','1000'),TipoFactorDR='Tasa',TasaOCuotaDR='.160000'))
                    ret=SubElement(it,p('RetencionesDR'));SubElement(ret,p('RetencionDR'),dict(ImpuestoDR='001',ImporteDR=doc.get('isr','12.50')))
        path=tmp_path/(uid+'.xml');ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
        return path
    return make

from PySide6.QtWidgets import QApplication
from financial.ui import STYLE

@pytest.fixture(scope='session')
def app():
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion');app.setStyleSheet(STYLE)
    yield app
    import gc
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    for widget in app.topLevelWidgets():
        if shiboken6.isValid(widget):
            widget.close()
            shiboken6.delete(widget)
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    gc.collect()
    shiboken6.delete(app)

