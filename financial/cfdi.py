"""Lectura local segura; no valida sellos, XSD ni vigencia en SAT."""
from pathlib import Path
from uuid import UUID
from defusedxml import ElementTree as ET
from .validation import number, money, rfc, day

CFDI = {'3.3': 'http://www.sat.gob.mx/cfd/3', '4.0': 'http://www.sat.gob.mx/cfd/4'}
REP = {'1.0': 'http://www.sat.gob.mx/Pagos', '2.0': 'http://www.sat.gob.mx/Pagos20'}
TFD = 'http://www.sat.gob.mx/TimbreFiscalDigital'

def uuid(value):
    try:
        return str(UUID(value)).upper()
    except (ValueError, TypeError, AttributeError):
        raise ValueError('UUID fiscal inválido o ausente.')

def parse_cfdi(path):
    data = Path(path).read_bytes()
    if len(data) > 10 * 1024 * 1024:
        raise ValueError('XML demasiado grande (máximo 10 MB).')
    root = ET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    version = root.get('Version')
    ns = CFDI.get(version)
    if not ns or root.tag != f'{{{ns}}}Comprobante':
        raise ValueError('Se requiere un CFDI 3.3 o 4.0 con espacio de nombres del SAT.')
    def find(name):
        return root.find(f'{{{ns}}}{name}')
    issuer = find('Emisor'); receiver = find('Receptor')
    if issuer is None or receiver is None:
        raise ValueError('Falta Emisor o Receptor.')
    stamp = root.find(f'.//{{{TFD}}}TimbreFiscalDigital')
    if stamp is None:
        raise ValueError('El CFDI no contiene TimbreFiscalDigital.')
    kind = root.get('TipoDeComprobante')
    if kind not in ('I', 'E', 'P'):
        raise ValueError('Solo se administran CFDI de ingreso, egreso y pago (I, E, P).')
    issued = root.get('Fecha', '')
    day(issued[:10])
    from datetime import datetime
    datetime.fromisoformat(issued)
    taxes = find('Impuestos')
    def tax_sum(branch, name, code):
        if taxes is None:
            return money(0)
        return money(sum((number(x.get('Importe', '0')) for x in taxes.findall(
            f'{{{ns}}}{branch}/{{{ns}}}{name}') if x.get('Impuesto') == code), start=number(0)))
    subtotal = money(number(root.get('SubTotal', 0))); discount = money(number(root.get('Descuento', 0)))
    if discount > subtotal:
        raise ValueError('El descuento excede el subtotal.')
    vat = tax_sum('Traslados', 'Traslado', '002')
    wrisr = tax_sum('Retenciones', 'Retencion', '001')
    wrvat = tax_sum('Retenciones', 'Retencion', '002')
    total = money(number(root.get('Total', 0)))
    transfers = number(taxes.get('TotalImpuestosTrasladados', 0)) if taxes is not None else number(0)
    retentions = number(taxes.get('TotalImpuestosRetenidos', 0)) if taxes is not None else number(0)
    warnings = []
    if kind != 'P' and abs(total - (subtotal - discount + transfers - retentions)) > number('.02'):
        raise ValueError('Total del XML inconsistente con subtotal, descuentos e impuestos globales.')
    if kind != 'P' and (transfers != vat or retentions != wrisr + wrvat):
        warnings.append('Contiene impuestos adicionales a IVA/ISR; revisar estimación.')
    payments = []
    for rep_version, rep_ns in REP.items():
        container = root.find(f'.//{{{rep_ns}}}Pagos')
        if container is None:
            continue
        for pi, pay in enumerate(container.findall(f'{{{rep_ns}}}Pago')):
            day(pay.get('FechaPago', '')[:10])
            for di, doc in enumerate(pay.findall(f'{{{rep_ns}}}DoctoRelacionado')):
                paid = money(doc.get('ImpPagado', '0'))
                before = money(doc.get('ImpSaldoAnt', '0')); remaining = money(doc.get('ImpSaldoInsoluto', '0'))
                if paid <= 0 or abs(before - paid - remaining) > number('.02'):
                    raise ValueError('Complemento con saldos inconsistentes.')
                payments.append(dict(index=f'{pi}-{di}', invoice_uuid=uuid(doc.get('IdDocumento')),
                    date=pay.get('FechaPago')[:10], amount=str(paid), currency=doc.get('MonedaDR', ''),
                    balance_before=str(before), balance_after=str(remaining), partiality=doc.get('NumParcialidad', ''),
                    payment_currency=pay.get('MonedaP', ''), exchange=pay.get('TipoCambioP', '1'),
                    equivalence=doc.get('EquivalenciaDR', doc.get('TipoCambioDR', '1')),
                    taxes=[dict(x.attrib, node=x.tag.rsplit('}', 1)[-1]) for x in doc.iter()
                           if x.tag.rsplit('}', 1)[-1] in ('TrasladoDR', 'RetencionDR')]))
    if kind == 'P' and not payments:
        raise ValueError('El comprobante P no contiene documentos relacionados de pagos 1.0/2.0.')
    relations = [dict(type=x.get('TipoRelacion'), uuids=[uuid(d.get('UUID')) for d in x])
                 for x in root.findall(f'{{{ns}}}CfdiRelacionados')]
    def tax_rows(container):
        if container is None:return []
        return [dict(x.attrib,node=x.tag.rsplit('}',1)[-1]) for x in container.iter()
                if x.tag in (f'{{{ns}}}Traslado',f'{{{ns}}}Retencion')]
    return dict(uuid=uuid(stamp.get('UUID')), kind=kind, date=issued, folio=(root.get('Serie','') + root.get('Folio','')),
                issuer_rfc=rfc(issuer.get('Rfc',''), False), receiver_rfc=rfc(receiver.get('Rfc',''), False),
                issuer_name=issuer.get('Nombre',''), receiver_name=receiver.get('Nombre',''),
                currency=root.get('Moneda',''), exchange_rate=str(number(root.get('TipoCambio', 1))),
                method=root.get('MetodoPago',''), subtotal=str(subtotal), discount=str(discount), vat=str(vat),
                withheld_isr=str(wrisr), withheld_vat=str(wrvat), total=str(total),
                data=dict(version=version, issuer=dict(issuer.attrib), receiver=dict(receiver.attrib),
                          items=[dict(x.attrib,taxes=tax_rows(x.find(f'{{{ns}}}Impuestos'))) for x in root.findall(f'{{{ns}}}Conceptos/{{{ns}}}Concepto')],
                          global_taxes=tax_rows(taxes),
                          payments=payments, relations=relations, warnings=warnings))
