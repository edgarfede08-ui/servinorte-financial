import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import date, datetime
from zoneinfo import ZoneInfo

CENT = Decimal('.01')
ZERO = Decimal('0')

def today():
    return datetime.now(ZoneInfo('America/Mexico_City')).date().isoformat()

def number(value, name='Importe', minimum=ZERO, maximum=None):
    try:
        value = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f'{name}: escribe un número con punto decimal, sin símbolos ni separadores de miles.')
    if not value.is_finite() or (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise ValueError(f'{name}: valor fuera del rango permitido.')
    if abs(value) > Decimal('999999999999'):
        raise ValueError(f'{name}: importe demasiado grande.')
    return value

def money(value):
    return number(value, minimum=None).quantize(CENT, rounding=ROUND_HALF_UP)

def cash(value, currency='MXN'):
    return f'${Decimal(value):,.2f} {currency}'

def day(value, optional=False):
    value = str(value).strip()
    if optional and not value:
        return ''
    try:
        if re.fullmatch(r'\d{2}-\d{2}-\d{4}', value):
            return datetime.strptime(value, '%d-%m-%Y').date().isoformat()
        if re.fullmatch(r'\d{2}/\d{2}/\d{4}', value):
            return datetime.strptime(value, '%d/%m/%Y').date().isoformat()
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            return date.fromisoformat(value).isoformat()
        raise ValueError()
    except ValueError:
        raise ValueError('Fecha inválida; usa DD-MM-YYYY o DD/MM/YYYY, por ejemplo 13/10/2026.')

def display_date(value):
    value = str(value or '')
    if re.match(r'^\d{4}-\d{2}-\d{2}', value):
        try:
            formatted = date.fromisoformat(value[:10]).strftime('%d-%m-%Y')
            return formatted + value[10:].replace('T', ' ', 1)
        except ValueError:
            pass
    return value

def display_dates_text(value):
    result=re.sub(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)', lambda m: display_date(m.group()), str(value))
    return re.sub(r'(\d{2}-\d{2}-\d{4})T(?=\d{2}:\d{2})',r'\1 ',result)

def period(value):
    value = str(value).strip()
    if re.fullmatch(r'\d{4}-\d{2}', value):
        day(value + '-01')
        return value
    return day(value)[:7]

def rfc(value, optional=True):
    value = value.strip().upper()
    if not value and optional:
        return ''
    if not re.fullmatch(r'[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}', value):
        raise ValueError('RFC inválido: debe tener 12 o 13 caracteres y fecha de seis dígitos.')
    return value

def postal(value):
    value = value.strip()
    if value and not re.fullmatch(r'\d{5}', value):
        raise ValueError('El código postal debe tener cinco dígitos.')
    return value

def required(value, label):
    value = str(value).strip()
    if not value:
        raise ValueError(f'{label} es obligatorio.')
    return value

QUOTE_RECEIVABLE = 'E. Cotización por cobrar'
PARTIAL_DELIVERY = '3P. Mercancía parcialmente entregada'
STATES = ['0. Cotización generada', '1. Cotización enviada', '2. Orden de compra recibida',
          '3. Mercancía entregada', '4. Factura subida al portal', '5. Pago recibido',
          '6. Complemento de pago subido', 'A. Pedido en proceso', 'B. Refacturación',
          'C. Pendiente', 'D. Cotización cancelada', QUOTE_RECEIVABLE, PARTIAL_DELIVERY]

def receivable_order(order):
    """Una propuesta generada/enviada o cancelada no es una cuenta por cobrar."""
    return order.get('state') not in STATES[:2] and not order.get('state','').startswith('D.')

def quote_totals(items, isr_rate=0, vat_retention_rate=0, service_retention=False):
    if not items:
        raise ValueError('Agrega al menos un producto o servicio.')
    subtotal = ZERO; vat = ZERO; service_vat = ZERO; result = []
    for row in items:
        from .catalogs import normalize_sat_fields
        row=normalize_sat_fields(row)
        if len(str(row.get('description',''))) > 1500 or len(str(row.get('name',''))) > 250 or len(str(row.get('sku',''))) > 100:
            raise ValueError('Una partida admite nombre de hasta 250 caracteres, descripción de hasta 1500 y clave de hasta 100. Divide textos extensos en varias partidas.')
        qty = number(row['quantity'], 'Cantidad', Decimal('.0001'))
        price = number(row['price'], 'Precio')
        rate = number(row.get('vat_rate', '.16'), 'Tasa IVA', maximum=Decimal('1'))
        discount = number(row.get('discount_pct', 0), 'Descuento %', maximum=Decimal(100))
        amount = money(qty * price * (1 - discount / 100))
        tax = money(amount * rate)
        subtotal += amount; vat += tax
        if row.get('vat_retention_service', False):
            service_vat += tax
        result.append({**row, 'name': required(row['name'], 'Producto'), 'quantity': str(qty),
                       'price': str(price), 'vat_rate': str(rate), 'discount_pct': str(discount),
                       'amount': str(amount), 'vat': str(tax)})
    isr = money(subtotal * number(isr_rate, 'Retención ISR', maximum=Decimal('1')))
    manual_rate = number(vat_retention_rate, 'Retención IVA', maximum=Decimal('1'))
    if service_retention and manual_rate:
        raise ValueError('Usa retención de servicios o tasa manual; no ambas a la vez.')
    withheld_vat = money(service_vat * Decimal(2) / Decimal(3)) if service_retention else money(subtotal * manual_rate)
    if withheld_vat > vat:
        raise ValueError('La retención de IVA no puede exceder el IVA trasladado.')
    return dict(items=result, subtotal=subtotal, vat=vat, withheld_isr=isr,
                withheld_vat=withheld_vat, total=subtotal + vat - isr - withheld_vat)
