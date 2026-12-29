"""Comprobantes de cobros y pagos comerciales, sin alterar ni aplicar CFDI."""
import hashlib
from pathlib import Path
from sqlalchemy import select
from defusedxml import ElementTree as ET
from .models import Payment,PaymentDocument,Event
from .validation import required

class ReceiptStore:
    def _payment_document(self,s,payment_id,source):
        pay=s.get(Payment,payment_id)
        if not pay:raise ValueError('Pago inexistente.')
        source=Path(source);ext=source.suffix.lower()
        if ext not in ('.pdf','.xml','.png','.jpg','.jpeg') or not source.is_file() or source.stat().st_size>30*1024*1024:
            raise ValueError('Adjunte PDF / XML / PNG / JPG de hasta 30 MB.')
        raw=source.read_bytes()
        if ext=='.pdf' and not raw.lstrip().startswith(b'%PDF-'):raise ValueError('PDF inválido.')
        if ext=='.xml':
            try:ET.fromstring(raw,forbid_dtd=True,forbid_entities=True,forbid_external=True)
            except Exception as exc:raise ValueError('XML inválido o inseguro.') from exc
        sha=hashlib.sha256(raw).hexdigest()
        existing=s.scalar(select(PaymentDocument).where(PaymentDocument.payment_id==payment_id,PaymentDocument.sha256==sha))
        if existing:
            if existing.active:return existing.id
            raise ValueError('El documento está excluido: adjunte el comprobante correcto o revise el historial.')
        duplicate=s.scalar(select(PaymentDocument.id).join(Payment,Payment.id==PaymentDocument.payment_id).where(PaymentDocument.sha256==sha,PaymentDocument.active==True,Payment.active==True))
        if duplicate:raise ValueError('El comprobante ya está relacionado con otro pago activo. Revise antes de duplicarlo.')
        target=self.attachments/(sha+ext)
        if target.exists() and (target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest()!=sha):raise ValueError('Adjunto archivado alterado; restaure el respaldo.')
        relative,digest=self.save_attachment(source)
        if digest!=sha:raise ValueError('El archivo cambió al adjuntarlo.')
        obj=PaymentDocument(payment_id=payment_id,name=source.name,path=relative,sha256=sha);s.add(obj);s.flush()
        s.add(Event(order_id=pay.order_id,action='Comprobante de pago adjunto',notes=f'Pago {payment_id}: {source.name}'))
        return obj.id

    def attach_payment_document(self,payment_id,source):
        with self.transaction() as s:return self._payment_document(s,payment_id,source)

    def payment_documents(self,payment_id):
        return [r for r in self.all(PaymentDocument) if r['payment_id']==payment_id]

    def payment_document_path(self,doc):return self.tax_document_path(doc)

    def exclude_payment_document(self,ident,reason):
        reason=required(reason,'Motivo de exclusión')
        with self.transaction() as s:
            obj=s.get(PaymentDocument,ident)
            if not obj or not obj.active:raise ValueError('Documento inexistente o excluido.')
            obj.active=False;pay=s.get(Payment,obj.payment_id)
            s.add(Event(order_id=pay.order_id,action='Comprobante de pago excluido',notes=f'Pago {pay.id}: {reason}'))

    def set_payment_bank(self,ident,bank,movement,reason):
        bank=str(bank).strip();movement=str(movement).strip();reason=required(reason,'Motivo / fuente')
        if not bank and not movement:raise ValueError('Indique banco / medio o movimiento.')
        with self.transaction() as s:
            pay=s.get(Payment,ident)
            if not pay:raise ValueError('Pago inexistente.')
            if movement and any(p.movement.casefold()==movement.casefold() and ''.join(p.bank.casefold().split())==''.join(bank.casefold().split()) for p in s.scalars(select(Payment).where(Payment.active==True,Payment.id!=ident))):
                raise ValueError('El banco / movimiento ya pertenece a otro pago activo.')
            old=pay.bank+' / '+pay.movement;pay.bank=bank;pay.movement=movement
            s.add(Event(order_id=pay.order_id,action='Datos bancarios completados',notes=f'Pago {ident}: {old} → {bank} / {movement}. {reason}'))

    def receipt_diagnostics(self):
        rows=[]
        for doc in self.all(PaymentDocument):
            if not doc['active']:continue
            try:self.payment_document_path(doc)
            except ValueError as exc:rows.append(('ERROR','Pago '+str(doc['payment_id']),doc['name']+': '+str(exc)))
        return rows
