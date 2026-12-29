import json
import pytest
from financial.refacciones_bridge import reviewed_products,import_reviewed
from financial.models import Product

def file(tmp_path,parts,schema='servinorte.parts.v1'):
    p=tmp_path/'refacciones.json';p.write_text(json.dumps(dict(schema=schema,parts=parts)));return p
def part(**kw):return dict(dict(brand='JUKI',number='B1109-552-000',name='THROAT PLATE',name_es='Placa de aguja',status='Revisada',fits=[],evidence=[],notes='Prueba'),**kw)
def test_reviewed_import_idempotent_preserves_commercial_data(store,tmp_path):
    path=file(tmp_path,[part(),part(number='229-01250',status='Por revisar')])
    assert import_reviewed(store,path)==(1,0);p=store.all(Product)[0]
    assert p['sku']=='REF-JUKI-B1109552000';assert p['price']==0
    store.save_product(dict(p,price='500',cost='100',sat_code='23121600'),p['id'])
    assert import_reviewed(store,path)==(0,1);assert store.get(Product,p['id'])['price']==500
def test_only_confirmed_variant_is_described(tmp_path):
    path=file(tmp_path,[part(fits=[dict(brand='JUKI',model='DDL-8700',variant='H',status='Confirmada'),dict(brand='JUKI',model='FALSO',status='Referencia documental')])])
    row=reviewed_products(path)[0];assert 'DDL-8700 H' in row['description'];assert 'FALSO' not in row['description']
def test_reject_unknown_schema_and_malformed_without_partial_import(store,tmp_path):
    with pytest.raises(ValueError):import_reviewed(store,file(tmp_path,[part()],schema='other'))
    with pytest.raises(ValueError):import_reviewed(store,file(tmp_path,[part(),part(number='')]))
    assert store.all(Product)==[]
def test_same_oem_other_brand_and_duplicate_normalized_key(store,tmp_path):
    path=file(tmp_path,[part(),part(number='B1109552000'),part(brand='Brother')])
    assert import_reviewed(store,path)==(2,0)
