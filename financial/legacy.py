"""Carga transaccional del historial administrativo; no crea CFDI ni deduce pagos."""
import csv
from pathlib import Path
from decimal import Decimal
from sqlalchemy import select
from .models import Order, Client, Payment, Event
from .validation import required, number, money, day, STATES

HEADERS=['requisition','document_code','client','client_rfc','concept','total','received','payment_date','delivery_date','due_date','invoice_uuid','rep_uuid','investment','comments','original_state']

def import_tracking(store,path):
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not all(k in (reader.fieldnames or []) for k in ('requisition','client','concept','total','received')):
            raise ValueError('CSV inválido. Usa las columnas del archivo docs/seguimiento_inicial.csv.')
        rows=list(reader)
    count=0
    with store.transaction() as s:
        for n,row in enumerate(rows,2):
            req=required(row['requisition'],f'Requisición fila {n}')
            code='HIST-'+req
            if s.scalar(select(Order).where(Order.code==code)):continue
            total=money(number(row['total']));received=money(number(row['received']))
            if received>total:raise ValueError(f'Fila {n}: recibido excede el total.')
            name=required(row['client'],'Cliente')
            client=s.scalar(select(Client).where(Client.name==name))
            if not client:
                from .validation import rfc
                client=Client(name=name,kind='Moral',rfc=rfc(row.get('client_rfc','')))
                s.add(client);s.flush()
            delivery=day(row.get('delivery_date',''),True);due=day(row.get('due_date',''),True)
            payment_date=day(row.get('payment_date',''),True)
            original=row.get('original_state','')
            notes=(row.get('comments','')+'\nEstado original: '+original+'\nFolio factura histórico (sin XML): '+row.get('invoice_uuid','')+'\nFolio complemento histórico (sin XML): '+row.get('rep_uuid','')).strip()
            obj=Order(client_id=client.id,code=code,concept=row['concept'],total=total,budget_total=total,requires_po=True,
                      requisition=req,document_code=row.get('document_code',''),delivery_date=delivery,due_date=due,
                      state='C. Pendiente',pending='Conciliar historial con XML y fechas reales de cobro.',comments=notes,
                      po_status='CUMPLIDA' if received==total else 'AUTORIZADA')
            s.add(obj);s.flush()
            if received:
                s.add(Payment(order_id=obj.id,date=payment_date,amount=received,source='Histórico',notes='Cobro del historial sin CFDI; fecha pendiente de confirmar.' if not payment_date else 'Cobro histórico sin CFDI.'))
            investment=row.get('investment','')
            if investment:
                obj.comments+='\nInversión histórica de referencia: '+str(money(number(investment)))+' MXN (capturar movimiento con fecha real).'
            s.add(Event(order_id=obj.id,action='Historial importado',notes=notes))
            count+=1
    return count
