"""Historial local de claves capturadas, con conservación de las descripciones previas."""
from sqlalchemy import select
from .models import Product,Quote,SatCodeHistory,stamp
from .catalogs import sat_reference

class SatCatalogStore:
    def _remember_sat_code(self,s,value,description=''):
        code,name=sat_reference(value)
        if not code:return
        name=name or str(description or '').strip()
        item=s.scalar(select(SatCodeHistory).where(SatCodeHistory.code==code))
        if not item:item=SatCodeHistory(code=code,description=name);s.add(item)
        elif name:item.description=name
        item.updated=stamp();s.flush()

    def sat_code_options(self):
        choices={}
        def remember(value,description=''):
            try:code,name=sat_reference(value)
            except ValueError:return
            name=name or description
            if code and (name or code not in choices):choices[code]=name
        with self.sessions() as s:
            for product in s.scalars(select(Product)):
                remember(product.sat_code,product.sat_description)
            for quote in s.scalars(select(Quote)):
                for item in quote.items:remember(item.get('sat_code',''),item.get('sat_description',''))
            for history in s.scalars(select(SatCodeHistory).order_by(SatCodeHistory.updated)):
                remember(history.code,history.description)
        return [(code+' - '+name if name else code,code+' - '+name if name else code) for code,name in sorted(choices.items())]
