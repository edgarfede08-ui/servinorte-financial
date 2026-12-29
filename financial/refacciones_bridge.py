"""Importación explícita del catálogo revisado; nunca sobrescribe precios existentes."""
import json,re,unicodedata
from pathlib import Path
from sqlalchemy import select
from .models import Product,Event

def key(value):
    value=''.join(c for c in unicodedata.normalize('NFKD',str(value)).casefold() if not unicodedata.combining(c))
    return re.sub('[^a-z0-9]','',value).upper()

def reviewed_products(path):
    path=Path(path)
    if path.stat().st_size>30_000_000:raise ValueError('El catálogo JSON supera 30 MB.')
    payload=json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(payload,dict) or payload.get('schema')!='servinorte.parts.v1':raise ValueError('Exporta un JSON desde el visor de refacciones SERVINORTE.')
    parts=payload.get('parts',[])
    if not isinstance(parts,list) or len(parts)>50_000:raise ValueError('Lista de refacciones inválida o demasiado grande.')
    rows=[];seen=set()
    for p in parts:
        if not isinstance(p,dict):raise ValueError('Registro de refacción inválido.')
        if p.get('status')!='Revisada':continue
        brand=str(p.get('brand','')).strip();number=str(p.get('number','')).strip();name=str(p.get('name_es') or p.get('name') or '').strip()
        if not brand or not number or not name or len(brand)>100 or len(number)>100 or len(name)>1000:raise ValueError('Revisa marca, número y nombre de cada refacción.')
        sku='REF-'+key(brand)+'-'+key(number)
        if len(sku)>100 or not key(brand) or not key(number):raise ValueError('La clave OEM no puede convertirse a una clave de producto.')
        if sku in seen:continue
        seen.add(sku)
        fits=p.get('fits',[]);evidence=p.get('evidence',[])
        if not isinstance(fits,list) or not isinstance(evidence,list):raise ValueError('Compatibilidades o evidencia inválidas.')
        compat='; '.join(str(f.get('brand',''))+' '+str(f.get('model',''))+' '+str(f.get('variant','')) for f in fits if isinstance(f,dict) and f.get('status')=='Confirmada')
        refs='; '.join(str(e.get('title',''))+' p. '+str(e.get('page','')) for e in evidence[:10] if isinstance(e,dict))
        description=f'OEM: {brand} {number}. Compatibilidad confirmada: {compat or "Pendiente de verificación"}. Fuentes: {refs or p.get("notes","")}. Catálogo: {path.name}.'
        rows.append(dict(sku=sku,name=(brand+' '+number+' - '+name)[:250],description=description[:6000],category='Refacciones',
            unit='Pieza',sat_code='',sat_unit='H87',price='0',cost='0',vat_rate='0.16',active=True,vat_retention_service=False))
    return rows

def import_reviewed(store,path):
    rows=reviewed_products(path);added=0;skipped=0
    with store.transaction() as s:
        for row in rows:
            if s.scalar(select(Product).where(Product.sku==row['sku'])):skipped+=1;continue
            obj=Product(**row);s.add(obj);s.flush();added+=1
            s.add(Event(action='Refacción revisada importada',notes=f'Producto {obj.id}: {obj.sku}; catálogo {Path(path).name}; precio/costo pendientes.'))
    return added,skipped
