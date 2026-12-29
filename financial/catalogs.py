"""Listas locales de claves y nombres; no sustituyen validación de compatibilidad al timbrar."""
REGIMES = [
 ('601','General de Ley Personas Morales'),('603','Personas Morales con Fines no Lucrativos'),
 ('605','Sueldos y Salarios e Ingresos Asimilados a Salarios'),('606','Arrendamiento'),
 ('607','Régimen de Enajenación o Adquisición de Bienes'),('608','Demás ingresos'),
 ('610','Residentes en el Extranjero sin Establecimiento Permanente en México'),
 ('611','Ingresos por Dividendos (socios y accionistas)'),
 ('612','Personas Físicas con Actividades Empresariales y Profesionales'),
 ('614','Ingresos por intereses'),('615','Régimen de los ingresos por obtención de premios'),
 ('616','Sin obligaciones fiscales'),('620','Sociedades Cooperativas de Producción que optan por diferir sus ingresos'),
 ('621','Incorporación Fiscal'),('622','Actividades Agrícolas, Ganaderas, Silvícolas y Pesqueras'),
 ('623','Opcional para Grupos de Sociedades'),('624','Coordinados'),
 ('625','Régimen de las Actividades Empresariales con ingresos a través de Plataformas Tecnológicas'),
 ('626','Régimen Simplificado de Confianza')]
USES = [
 ('G01','Adquisición de mercancías'),('G02','Devoluciones, descuentos o bonificaciones'),('G03','Gastos en general'),
 ('I01','Construcciones'),('I02','Mobiliario y equipo de oficina por inversiones'),('I03','Equipo de transporte'),
 ('I04','Equipo de cómputo y accesorios'),('I05','Dados, troqueles, moldes, matrices y herramental'),
 ('I06','Comunicaciones telefónicas'),('I07','Comunicaciones satelitales'),('I08','Otra maquinaria y equipo'),
 ('D01','Honorarios médicos, dentales y gastos hospitalarios'),('D02','Gastos médicos por incapacidad o discapacidad'),
 ('D03','Gastos funerales'),('D04','Donativos'),('D05','Intereses reales efectivamente pagados por créditos hipotecarios (casa habitación)'),
 ('D06','Aportaciones voluntarias al SAR'),('D07','Primas por seguros de gastos médicos'),
 ('D08','Gastos de transportación escolar obligatoria'),('D09','Depósitos en cuentas para el ahorro, primas que tengan como base planes de pensiones'),
 ('D10','Pagos por servicios educativos (colegiaturas)'),('S01','Sin efectos fiscales'),('CP01','Pagos'),('CN01','Nómina')]
EXPENSE_CATEGORIES=['Adquisición de mercancía','Equipos','Consumibles','Impuestos','Otro']

def options(catalog,blank=False):
    return ([('Sin especificar','')] if blank else [])+[(f'{code} - {name}',code) for code,name in catalog]

def label(code,catalog):
    return next((f'{code} - {name}' for key,name in catalog if key==code),code or 'Sin especificar')

# Selección frecuente local; claves y nombres se mantienen separados al guardar.
UNITS = [('H87','Pieza'),('E48','Unidad de servicio'),('C62','Uno'),('XPK','Paquete'),
         ('A76','Galón'),('GLL','Galón (EUA)'),('KGM','Kilogramo'),('LTR','Litro'),
         ('MTR','Metro'),('XBX','Caja')]

class EditableOptions(list):
    """Sugerencias buscables que admiten una entrada nueva, sin selección oculta."""


def sat_reference(value,unit=False):
    import re
    value=str(value or '').strip()
    if not value:return '',''
    pattern=r'([A-Z0-9]{1,3})' if unit else r'([0-9]{8})'
    match=re.fullmatch(pattern+r'(?:\s*[-–—]\s*(.+))?',value,re.IGNORECASE)
    if not match:raise ValueError('Clave unidad SAT: usa clave o clave - nombre.' if unit else 'Clave producto SAT: escribe 8 dígitos o clave - descripción.')
    code=match.group(1).upper();description=(match.group(2) or '').strip()
    if len(description)>600:raise ValueError('La descripción SAT admite hasta 600 caracteres.')
    return code,description


def unit_name_key(value):
    import unicodedata
    text=''.join(c for c in unicodedata.normalize('NFKD',str(value).casefold()) if not unicodedata.combining(c))
    text=' '.join(text.split())
    return {'servicio':'unidad de servicio','piezas':'pieza','galones':'galon','paquetes':'paquete','kilo':'kilogramo','kg':'kilogramo','litros':'litro','metros':'metro'}.get(text,text)


def unit_code_for_name(value):
    return next((code for code,name in UNITS if unit_name_key(name)==unit_name_key(value)),None)


def normalize_sat_fields(data):
    """Valida sintaxis y coherencia de unidades conocidas; no certifica todo el catálogo SAT."""
    result=dict(data)
    if 'sat_code' in result:
        code,description=sat_reference(result['sat_code'])
        result['sat_code']=code;result['sat_description']=description or str(result.get('sat_description','')).strip() if code else ''
        if len(result['sat_description'])>600:raise ValueError('La descripción SAT admite hasta 600 caracteres.')
    if 'sat_unit' in result:
        code,description=sat_reference(result['sat_unit'],unit=True)
        if not code:raise ValueError('Selecciona la clave de unidad SAT.')
        expected=unit_code_for_name(description) if description else None
        if expected and expected!=code:raise ValueError(f'La unidad {description} corresponde a {expected}. Revisa la clave de unidad SAT.')
        name=str(result.get('unit','')).strip()
        expected=unit_code_for_name(name) if name else None
        if expected and expected!=code:raise ValueError(f'La unidad {name} corresponde a {expected}, no a {code}. Selecciona la unidad correcta.')
        result['sat_unit']=code
        result['unit']=name or dict(UNITS).get(code,description or code)
    return result
