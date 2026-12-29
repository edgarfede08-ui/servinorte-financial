"""Propiedades históricas por partida: la instantánea de cada cotización es la fuente."""
from copy import deepcopy
from decimal import Decimal
import json
from .models import Quote,Order
from .service import normalize
from .validation import display_dates_text,display_date
from .catalogs import UNITS,label


def quote_item_history(store,query='',unregistered_only=True,quote_id=None):
    orders={o['id']:o for o in store.all(Order)};tokens=normalize(query).split();rows=[]
    for quote in store.all(Quote):
        if quote_id is not None and quote['id']!=quote_id:continue
        order=orders.get(quote['order_id'],{})
        for index,item in enumerate(quote['items']):
            if unregistered_only and item.get('product_id'):continue
            row=dict(id=f'{quote["id"]}:{index}',quote_id=quote['id'],item_index=index,order_id=quote['order_id'],folio=quote['folio'],
                date=quote['date'],client=quote['client_snapshot'].get('name',''),order_code=order.get('code',''),
                currency=quote['currency'],accepted=quote['accepted'],cancelled=order.get('state','').startswith('D.'),
                item=deepcopy(item),name=item.get('name',''),sku=item.get('sku',''),description=item.get('description',''),
                sat_code=item.get('sat_code',''),sat_description=item.get('sat_description',''),unit=item.get('unit',''),
                sat_unit=item.get('sat_unit',''),unit_label=label(item['sat_unit'],UNITS) if item.get('sat_unit') else 'Por confirmar',
                origin='Catálogo' if item.get('product_id') else 'Sin catálogo')
            for key in ('price','quantity','amount','vat_rate','discount_pct'):
                try:row[key]=Decimal(str(item[key])) if key in item else None
                except (ValueError,ArithmeticError):row[key]=None
            haystack=normalize(display_dates_text(json.dumps({k:v for k,v in row.items() if k!='item'},ensure_ascii=False,default=str)))
            if all(t in haystack for t in tokens):rows.append(row)
    return sorted(rows,key=lambda r:(r['date'],r['quote_id'],r['item_index']),reverse=True)


def item_properties(row):
    item=row['item'];lines=[f'Cotización: {row["folio"]} · {display_date(row["date"])}',
        f'Cliente: {row["client"]}',f'Orden: {row["order_code"]} · Moneda: {row["currency"]}',
        f'Origen: {row["origin"]} · '+('Cotización cancelada' if row['cancelled'] else 'Revisión vigente' if row['accepted'] else 'Revisión / alternativa'),
        'Los valores pertenecen a esta cotización; no se actualizan al modificar el catálogo.','']
    names=dict(name='Producto / servicio',sku='Referencia del producto',description='Descripción',sat_code='Clave SAT',sat_description='Descripción SAT',
        unit='Unidad',sat_unit='Clave unidad SAT',quantity='Cantidad',price='Precio unitario sin IVA',discount_pct='Descuento %',
        vat_rate='Tasa IVA',vat='IVA de la partida',amount='Importe sin IVA',vat_retention_service='Servicio sujeto a retención de IVA',
        product_id='Producto de catálogo ID',source_quote_folio='Reutilizado desde cotización')
    for key,title in names.items():
        value=item.get(key)
        if key in ('sat_code','sat_unit') and not value:value='Por confirmar; no se guardó en esta partida'
        if value is not None:
            if key=='vat_rate':
                try:value=f'{Decimal(str(value))*100:g}%'
                except (ValueError,ArithmeticError):pass
            lines.append(title+': '+('Sí' if value is True else 'No' if value is False else str(value)))
    for key,value in item.items():
        if key not in names:lines.append(key+': '+json.dumps(value,ensure_ascii=False,default=str))
    return display_dates_text('\n'.join(lines))
