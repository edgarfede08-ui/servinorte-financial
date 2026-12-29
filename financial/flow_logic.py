"""Versiones lineales, divisiones explícitas y comparación de recepciones."""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal as D
from sqlalchemy import select
from .models import (Quote,QuoteFlow,Order,Client,Delivery,DeliveryLine,DeliveryInvoice,Invoice,
    OperationDocument,Attachment,Event,CustomerPurchaseOrder,InvoicePurchaseOrder,Correction,DeliveryInvoiceLine)
from .validation import required,number,today,day

DOCUMENT_TYPES=['Factura','Factura corregida','Complemento de pago','Complemento corregido','Recibo','Confirmación manual']


def item_key(item,xml=False):
    from .service import normalize
    sku=normalize(item.get('NoIdentificacion' if xml else 'sku','')).strip().lstrip('#')
    if sku:return 'sku:'+sku
    return 'name:'+normalize(item.get('Descripcion' if xml else 'name','')).strip()


def item_description(item):
    name=str(item.get('name',''));detail=str(item.get('description','')).strip()
    return name+(' · '+detail if detail and detail.casefold()!=name.casefold() else '')


def specification_differences(quoted,documented):
    import re
    from .service import normalize
    def specs(text):
        values=defaultdict(set)
        for value,unit in re.findall(r'(\d+(?:[.,]\d+)?)\s*(ml|pulgadas?|inches?|inch|mm|cm|kg|volts?|v)\b',normalize(text)):
            unit='pulgadas' if unit.startswith(('pulg','inch')) else 'v' if unit.startswith('volt') else unit
            values[unit].add(value.replace(',','.'))
        return values
    q=specs(quoted);x=specs(documented)
    return '; '.join(unit+': cotizado '+', '.join(sorted(q[unit]))+' / XML '+', '.join(sorted(x[unit])) for unit in q.keys()&x.keys() if q[unit]!=x[unit])


def quote_branches(quotes,flows):
    by_id={q['id']:q for q in quotes};metadata={f['quote_id']:f for f in flows};cache={}
    def branch(ident,seen=None):
        if ident in cache:return cache[ident]
        seen=set() if seen is None else seen
        if ident in seen:raise ValueError('Ciclo en el historial de cotizaciones.')
        seen.add(ident);q=by_id[ident];parent=q['parent_id']
        result=ident if metadata.get(ident,{}).get('mode')=='split' or parent not in by_id else branch(parent,seen)
        cache[ident]=result;return result
    groups=defaultdict(list)
    for q in quotes:groups[branch(q['id'])].append(q)
    return {root:sorted(rows,key=lambda q:q['id']) for root,rows in groups.items()}


class FlowStore:
    def link_operation_document_delivery(self,document_id,delivery_id):
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');doc=s.get(OperationDocument,document_id);batch=s.get(Delivery,delivery_id)
            if not doc or not batch or not batch.active or doc.order_id!=batch.order_id:raise ValueError('El comprobante y la recepción deben pertenecer a la misma cotización / grupo.')
            if doc.delivery_id and doc.delivery_id!=delivery_id:raise ValueError('El documento ya tiene una recepción relacionada; revisa primero la anterior.')
            doc.delivery_id=delivery_id
            if doc.invoice_id and doc.kind=='Factura':self._link_delivery_invoice(s,batch,doc.invoice_id,'Comprobante relacionado por el usuario con cantidades confirmadas.')
            s.add(Event(order_id=batch.order_id,action='Comprobante relacionado con recepción',notes=f'{doc.kind} {doc.folio} → entrega #{delivery_id}.'))
    def pending_quote_revisions(self,order_id):
        quotes=[q for q in self.all(Quote) if q['order_id']==order_id];flows=self.all(QuoteFlow);meta={f['quote_id']:f for f in flows}
        pending=[]
        for rows in quote_branches(quotes,flows).values():
            ids={r['id'] for r in rows}
            split=any(q['parent_id'] in ids and meta.get(q['id'],{}).get('mode')=='split' and q['accepted'] for q in quotes)
            if not rows[-1]['accepted'] and not split:pending.append(rows[-1]['folio'])
        return pending

    def _active_line_mappings(self,s,invoice_id):
        return list(s.scalars(select(DeliveryInvoiceLine).join(DeliveryLine,DeliveryLine.id==DeliveryInvoiceLine.delivery_line_id).join(Delivery,Delivery.id==DeliveryLine.delivery_id).join(DeliveryInvoice,(DeliveryInvoice.delivery_id==Delivery.id)&(DeliveryInvoice.invoice_id==DeliveryInvoiceLine.invoice_id)).where(DeliveryInvoiceLine.invoice_id==invoice_id,Delivery.active==True,DeliveryInvoice.active==True)))

    def _match_delivery_invoice_lines(self,s,delivery_id,invoice):
        s.flush();items=invoice.data.get('items',[]);choices=defaultdict(list)
        for index,item in enumerate(items):choices[item_key(item,True)].append(index)
        for line in s.scalars(select(DeliveryLine).where(DeliveryLine.delivery_id==delivery_id)):
            options=choices[item_key(line.snapshot)]
            if len(options)!=1:continue
            index=options[0];xml=items[index];qunit=line.snapshot.get('sat_unit','');xunit=xml.get('ClaveUnidad','')
            if qunit!=xunit and not {qunit,xunit}<={'C62','H87'}:continue
            existing=s.scalar(select(DeliveryInvoiceLine).where(DeliveryInvoiceLine.delivery_line_id==line.id,DeliveryInvoiceLine.invoice_id==invoice.id,DeliveryInvoiceLine.xml_index==index))
            if existing:continue
            used=sum((m.xml_quantity for m in self._active_line_mappings(s,invoice.id) if m.xml_index==index),D(0))
            assigned=s.scalars(select(DeliveryInvoiceLine).join(Invoice,Invoice.id==DeliveryInvoiceLine.invoice_id).join(DeliveryInvoice,(DeliveryInvoice.delivery_id==delivery_id)&(DeliveryInvoice.invoice_id==DeliveryInvoiceLine.invoice_id)).where(DeliveryInvoiceLine.delivery_line_id==line.id,Invoice.active==True,DeliveryInvoice.active==True)).all()
            remaining=line.quantity-sum((m.quantity for m in assigned),D(0));quantity=min(remaining,number(xml['Cantidad'],'Cantidad XML')-used)
            if quantity<=0:continue
            s.add(DeliveryInvoiceLine(delivery_line_id=line.id,invoice_id=invoice.id,xml_index=index,quantity=quantity,xml_quantity=quantity,notes='Referencia única y cantidad compatible; correspondencia declarada al relacionar la recepción.'));s.flush()

    def link_delivery_invoice_line(self,delivery_line_id,invoice_id,xml_index,quantity,xml_quantity,notes):
        notes=required(notes,'Correspondencia de partida / conversión de unidad')
        qty=number(quantity,'Cantidad entregada',D('.0001'));xqty=number(xml_quantity,'Cantidad del XML',D('.0001'))
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');line=s.get(DeliveryLine,delivery_line_id);inv=s.get(Invoice,invoice_id)
            if not line or not inv or not inv.active or inv.kind!='I':raise ValueError('Selecciona una recepción y factura vigentes.')
            batch=s.get(Delivery,line.delivery_id)
            if not batch.active or batch.order_id!=inv.order_id:raise ValueError('La partida y factura deben pertenecer a la misma operación.')
            if not isinstance(xml_index,int) or not 0<=xml_index<len(inv.data.get('items',[])):raise ValueError('Partida XML inválida.')
            self._link_delivery_invoice(s,batch,invoice_id,notes)
            maps=self._active_line_mappings(s,invoice_id);existing=next((m for m in maps if m.delivery_line_id==line.id and m.xml_index==xml_index),None)
            if sum((m.xml_quantity for m in maps if m.xml_index==xml_index and m is not existing),D(0))+xqty>number(inv.data['items'][xml_index]['Cantidad'],'Cantidad XML'):
                raise ValueError('La asignación excede la cantidad de esta partida XML.')
            all_maps=list(s.scalars(select(DeliveryInvoiceLine).join(Invoice,Invoice.id==DeliveryInvoiceLine.invoice_id).join(DeliveryInvoice,(DeliveryInvoice.delivery_id==batch.id)&(DeliveryInvoice.invoice_id==DeliveryInvoiceLine.invoice_id)).where(DeliveryInvoiceLine.delivery_line_id==line.id,Invoice.active==True,DeliveryInvoice.active==True)))
            if sum((m.quantity for m in all_maps if m is not existing),D(0))+qty>line.quantity:raise ValueError('La asignación supera la cantidad recibida; corrige primero los vínculos de esa partida.')
            if not existing:existing=DeliveryInvoiceLine(delivery_line_id=line.id,invoice_id=invoice_id,xml_index=xml_index);s.add(existing)
            existing.quantity=qty;existing.xml_quantity=xqty;existing.notes=notes
            s.add(Event(order_id=inv.order_id,action='Partida de entrega relacionada con XML',notes=f'Recepción #{batch.id}, partida #{line.id} → {inv.uuid}, concepto {xml_index+1}: {qty} entregados = {xqty} del XML. {notes}'))

    def quote_flow(self,quote_id,mode,nickname=''):
        if mode not in ('edit','correct','split'):raise ValueError('Tipo de cambio de cotización inválido.')
        with self.transaction() as s:
            q=s.get(Quote,quote_id)
            if not q:raise ValueError('Cotización inexistente.')
            flow=s.get(QuoteFlow,quote_id)
            if not flow:flow=QuoteFlow(quote_id=quote_id);s.add(flow)
            flow.mode=mode;flow.nickname=str(nickname).strip()[:250]

    def _adopt_linear_quote(self,s,quote):
        """Reubica recepciones por referencia exacta; nunca por importes parecidos."""
        from .service import record
        order=s.get(Order,quote.order_id);quotes=list(s.scalars(select(Quote).where(Quote.order_id==order.id)))
        flows=[record(f) for f in s.scalars(select(QuoteFlow).where(QuoteFlow.quote_id.in_([q.id for q in quotes])))]
        groups=quote_branches([record(q) for q in quotes],flows)
        members=next(rows for rows in groups.values() if any(q['id']==quote.id for q in rows));ids={q['id'] for q in members}
        if members[-1]['id']!=quote.id:raise ValueError('Las versiones anteriores son informativas. Utiliza la última versión de esta línea.')
        metadata={f['quote_id']:f for f in flows}
        if metadata.get(quote.id,{}).get('mode')=='split' and quote.parent_id:
            parent=s.get(Quote,quote.parent_id)
            # La primera división reemplaza la base padre: no duplica su importe.
            # Otras hijas explícitas pueden coexistir como partes independientes.
            parent_rows=next(rows for rows in groups.values() if any(q['id']==parent.id for q in rows))
            if any(q['accepted'] for q in parent_rows):ids.update(q['id'] for q in parent_rows)
        choices=defaultdict(list)
        for index,item in enumerate(quote.items):choices[item_key(item)].append(index)
        lines=list(s.scalars(select(DeliveryLine).join(Delivery,Delivery.id==DeliveryLine.delivery_id).where(Delivery.order_id==order.id,Delivery.active==True,DeliveryLine.quote_id.in_(ids))))
        plan=[];counts=defaultdict(lambda:D(0))
        for line in lines:
            candidates=choices[item_key(line.snapshot)]
            if len(candidates)!=1:raise ValueError('La última revisión no permite ubicar una recepción anterior por referencia única. Revisa los productos de la entrega #'+str(line.delivery_id)+'.')
            index=candidates[0];counts[index]+=line.quantity;plan.append((line,index))
        for index,qty in counts.items():
            if qty>number(quote.items[index]['quantity'],'Cantidad'):
                raise ValueError('La última revisión cotiza menos de lo ya entregado: '+quote.items[index]['name']+'. Revisa la comparación antes de adoptarla.')
        income=list(s.scalars(select(Invoice).where(Invoice.order_id==order.id,Invoice.active==True,Invoice.kind=='I')))
        other=[q for q in quotes if q.accepted and q.id not in ids]
        totals=self._quote_lines_by_identity([i for q in other+[quote] for i in q.items])
        fiscal=defaultdict(lambda:D(0))
        for inv in income:
            for key,qty in self._quote_lines_by_identity(inv.data.get('items',[]),invoice=True).items():fiscal[key]+=qty
        # Las diferencias entre claves de unidad SAT se revisan en comparación;
        # las referencias exactas y los importes impiden reducir una base ya facturada.
        if income:
            commercial=defaultdict(lambda:D(0))
            for q in other+[quote]:
                for item in q.items:commercial[item_key(item)]+=number(item['quantity'],'Cantidad')
            billed=defaultdict(lambda:D(0))
            for inv in income:
                for item in inv.data.get('items',[]):billed[item_key(item,True)]+=number(item['Cantidad'],'Cantidad')
            if any(qty>commercial[key] for key,qty in billed.items()) or sum(q.total for q in other+[quote])<sum(i.total for i in income):
                raise ValueError('La última revisión no respalda las cantidades o el importe de las facturas activas. Revisa la comparación de mercancía.')
        for line,index in plan:line.quote_id=quote.id;line.item_index=index
        for po in s.scalars(select(CustomerPurchaseOrder).where(CustomerPurchaseOrder.order_id==order.id,CustomerPurchaseOrder.quote_id.in_(ids))):po.quote_id=quote.id
        for q in quotes:
            if q.id in ids:q.accepted=q.id==quote.id
        s.flush();order.budget_total=sum(q.total for q in quotes if q.accepted)
        self._sync_total(s,order.id)
        s.add(Event(order_id=order.id,action='Última revisión adoptada',notes=quote.folio+'; las anteriores quedan informativas. Recepciones conservadas por referencia exacta.'))

    def adopt_latest_quote(self,quote_id):
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');q=s.get(Quote,quote_id)
            if not q:raise ValueError('Cotización inexistente.')
            self._adopt_linear_quote(s,q)

    def delivery_balance(self,order_id,quote_id=None):
        """Saldo acumulado por partida operativa; nunca cuenta el XML como recepción."""
        data=self.order_fulfillment(order_id)
        progress=[p for p in data['progress'] if quote_id is None or p['quote_id']==quote_id]
        if quote_id is not None and not progress:raise ValueError('La cotización no tiene partidas operativas en esta operación.')
        batches=[b for b in data['deliveries'] if b['active']]
        lines={l['id']:l for b in batches for l in b['items']}
        invoices={i['id']:i for i in data['invoices'] if i['active']}
        documents=defaultdict(lambda:D(0));folios=defaultdict(set);xml_names=defaultdict(set);xml_units=defaultdict(set);received_names=defaultdict(set)
        for line in lines.values():received_names[(line['quote_id'],line['item_index'])].add(item_description(line['snapshot']))
        with self.sessions() as s:
            for ident,inv in invoices.items():
                for mapping in self._active_line_mappings(s,ident):
                    line=lines.get(mapping.delivery_line_id)
                    if not line or mapping.xml_index>=len(inv['data'].get('items',[])):continue
                    key=(line['quote_id'],line['item_index']);item=inv['data']['items'][mapping.xml_index]
                    documents[key]+=mapping.xml_quantity;folios[key].add(inv['uuid'])
                    xml_names[key].add(item['Descripcion']);xml_units[key].add((item.get('ClaveUnidad','')+' '+item.get('Unidad','')).strip())
        rows=[]
        for p in progress:
            key=(p['quote_id'],p['item_index']);qname=item_description(p['snapshot']);xname='; '.join(sorted(xml_names[key]))
            specs=specification_differences(qname,xname)
            status='Pendiente de entrega' if not p['delivered'] else 'Entrega parcial' if p['remaining'] else 'Entregada'
            if p['delivered']>p['delivery_limit']:status='Cantidad excedida'
            if specs:status+=' · revisar especificación'
            rows.append(dict(id=p['id'],name='; '.join(sorted(received_names[key])) or qname,quoted_name=qname,
                document_name=xname,specification_difference=specs,reference=p['sku'],quoted=p['ordered'],
                documented=documents[key] if key in documents else None,delivered=p['delivered'],delivered_total=p['delivered'],
                remaining=p['remaining'],unit=p['unit'],xml_unit='; '.join(sorted(xml_units[key])),status=status,
                folios=', '.join(sorted(folios[key])),quote_id=p['quote_id'],item_index=p['item_index']))
        return dict(order=data['order'],client=self.get(Client,data['order']['client_id']),issuer=self.settings('issuer'),
            rows=rows,batch=None,invoices=list(invoices.values()),latest=list(dict.fromkeys(p['folio'] for p in progress)),scope='balance')

    def delivery_comparison(self,order_id,delivery_id=None,invoice_id=None,quote_id=None):
        if delivery_id is None and invoice_id is None:return self.delivery_balance(order_id,quote_id)
        data=self.order_fulfillment(order_id);groups=quote_branches([q for q in self.all(Quote) if q['order_id']==order_id],self.all(QuoteFlow))
        batch=next((b for b in data['deliveries'] if b['id']==delivery_id),None)
        if delivery_id and not batch:raise ValueError('La recepción no pertenece a esta operación.')
        if batch:
            quote_ids={line['quote_id'] for line in batch['items']}
            groups={root:versions for root,versions in groups.items() if any(q['id'] in quote_ids for q in versions)}
        scope_ids={q['id'] for versions in groups.values() for q in versions}
        latest=[rows[-1] for rows in groups.values()];quoted=defaultdict(list)
        for q in latest:
            for index,item in enumerate(q['items']):quoted[item_key(item)].append((q,index,item))
        if invoice_id and invoice_id not in {i['id'] for i in data['invoices']}:raise ValueError('La factura no pertenece a esta operación.')
        ids={invoice_id} if invoice_id else set(batch['invoice_ids']) if batch else set()
        invoices=[i for i in data['invoices'] if i['id'] in ids]
        with self.sessions() as s:
            maps=[m for ident in ids for m in self._active_line_mappings(s,ident) if batch and m.delivery_line_id in {l['id'] for l in batch['items']}]
        line_keys={l['id']:item_key(l['snapshot']) for l in batch['items']} if batch else {}
        equivalent=defaultdict(lambda:D(0));conversions=set()
        actual=defaultdict(lambda:D(0));documented=defaultdict(lambda:D(0));names={};unit_xml={};folios=defaultdict(list);xml_names=defaultdict(set)
        for line in batch['items'] if batch else []:
            key=item_key(line['snapshot']);actual[key]+=line['quantity'];names[key]=item_description(line['snapshot'])
        for inv in invoices:
            for index,item in enumerate(inv['data'].get('items',[])):
                scoped=[m for m in maps if m.invoice_id==inv['id'] and m.xml_index==index]
                entries=[(line_keys[m.delivery_line_id],m.xml_quantity,m.quantity) for m in scoped] or [(item_key(item,True),number(item['Cantidad'],'Cantidad'),number(item['Cantidad'],'Cantidad'))]
                for key,xml_qty,delivery_qty in entries:
                    documented[key]+=xml_qty;equivalent[key]+=delivery_qty
                    if xml_qty!=delivery_qty:conversions.add(key)
                    names.setdefault(key,item['Descripcion']);unit_xml[key]=item.get('ClaveUnidad','')+' '+item.get('Unidad','');folios[key].append(inv['uuid']);xml_names[key].add(item['Descripcion'])
        rows=[]
        for key in sorted(set(quoted)|set(actual)|set(documented)):
            refs=quoted.get(key,[]);ordered=sum((number(i['quantity'],'Cantidad') for q,index,i in refs),D(0))
            sent=actual[key];xml=documented[key];status='Por confirmar' if not batch and xml else 'Pendiente de entrega' if not sent else 'Entrega parcial' if sent<ordered else 'Cantidad excedida' if sent>ordered else 'Entregada'
            if batch and ids and sent!=equivalent[key]:status+=' · diferencia con XML'
            if key in conversions:status+=' · conversión confirmada'
            if not refs and (sent or xml):status='Producto fuera de última cotización'
            qname=item_description(refs[0][2]) if refs else '';xname='; '.join(sorted(xml_names[key]));specs=specification_differences(qname,xname)
            if specs:status+=' · revisar especificación'
            cumulative=[p for p in data['progress'] if p['quote_id'] in scope_ids and item_key(p['snapshot'])==key]
            total_received=sum((p['delivered'] for p in cumulative),D(0))
            remaining=sum((p['remaining'] for p in cumulative),D(0)) if cumulative else max(D(0),ordered-sent)
            rows.append(dict(id=key,name=names.get(key) or refs[0][2]['name'],quoted_name=qname,document_name=xname,specification_difference=specs,reference=refs[0][2].get('sku','') if refs else key.removeprefix('sku:'),quoted=ordered,documented=xml,delivered=sent if batch else None,delivered_total=total_received,
                remaining=remaining,unit=refs[0][2].get('unit','') if refs else '',xml_unit=unit_xml.get(key,''),status=status,folios=', '.join(sorted(set(folios[key]))),documented_equivalent=equivalent[key],
                quote_id=refs[0][0]['id'] if len(refs)==1 else None,item_index=refs[0][1] if len(refs)==1 else None))
        return dict(order=data['order'],client=self.get(Client,data['order']['client_id']),issuer=self.settings('issuer'),rows=rows,batch=batch,invoices=invoices,latest=[q['folio'] for q in latest])

    def flow_audit(self):
        issues=[];quotes=self.all(Quote);flows=self.all(QuoteFlow)
        for oid,data in self.fulfillment_overview().items():
            if data['order']['state'].startswith('D.'):continue
            label=data['order']['code'];add=lambda kind,detail,**extra:issues.append(dict(order_id=oid,order=label,kind=kind,detail=detail,**extra))
            if data['has_deliveries'] and not data['delivery_complete']:
                add('Entrega parcial','; '.join(f'{r["remaining"]:g} {r["unit"]} · {r["name"]}' for r in data['progress'] if r['remaining']))
            for batch in data['deliveries']:
                if batch['active'] and not batch['invoice_ids']:
                    supports=[d for d in self.all(OperationDocument) if d['delivery_id']==batch['id']]
                    if not supports:add('Entrega sin comprobante','Entrega #'+str(batch['id'])+' · '+batch['concepts'],delivery_id=batch['id'])
                if batch['active'] and batch['invoice_ids']:
                    for row in self.delivery_comparison(oid,batch['id'])['rows']:
                        if row['specification_difference']:add('Especificación cotizada / XML','Entrega #'+str(batch['id'])+' · '+row['name']+' · '+row['specification_difference'],delivery_id=batch['id'])
                        if row['documented'] and row['documented_equivalent']!=row['delivered']:
                            if not row['quoted'] and not row['delivered']:add('Partida XML sin correspondencia','Entrega #'+str(batch['id'])+' · '+row['document_name']+': usa Relacionar partida XML para confirmar su referencia. La recepción capturada se conserva.',delivery_id=batch['id'])
                            else:add('Diferencia entrega / XML','Entrega #'+str(batch['id'])+' · '+row['name']+f': XML {row["documented"]}, recibido {row["delivered"]}.',delivery_id=batch['id'])
            metadata={f['quote_id']:f for f in flows}
            for root,rows in quote_branches([q for q in quotes if q['order_id']==oid],flows).items():
                superseded=any(q['parent_id'] in {r['id'] for r in rows} and metadata.get(q['id'],{}).get('mode')=='split' and q['accepted'] for q in quotes)
                if not rows[-1]['accepted'] and not superseded:add('Última revisión pendiente',rows[-1]['folio']+' aún no es la base operativa. Revisa cantidades contra entregas y facturas.',quote_id=rows[-1]['id'])
            for inv in data['invoices']:
                if inv['active'] and not inv['delivery_ids']:add('XML por confirmar','Factura '+inv['uuid']+': confirma cantidades y fecha real de recepción.',invoice_id=inv['id'])
            for doc in self.all(OperationDocument):
                if doc['order_id']==oid and not doc['delivery_id'] and not doc['invoice_id'] and doc['kind'] in ('Recibo','Factura','Confirmación manual'):
                    add('Comprobante sin cantidades',doc['kind']+' '+doc['folio']+': registra la recepción y relaciona sus productos.')
        return issues

    def repair_flow_history(self):
        """Normaliza versiones y vínculos inequívocos; devuelve lo que requiere revisión."""
        from .service import record
        changes=[];pending=[]
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            for q in s.scalars(select(Quote)):
                if not s.get(QuoteFlow,q.id):
                    order=s.get(Order,q.order_id)
                    s.add(QuoteFlow(quote_id=q.id,mode='edit' if q.parent_id else 'original',nickname=order.concept[:250]))
        quotes=self.all(Quote);flows=self.all(QuoteFlow)
        for root,rows in quote_branches(quotes,flows).items():
            last=rows[-1]
            if not last['accepted']:
                try:self.adopt_latest_quote(last['id']);changes.append('Última versión adoptada: '+last['folio'])
                except ValueError as exc:pending.append(last['folio']+': '+str(exc))
        for oid,data in self.fulfillment_overview().items():
            for batch in data['deliveries']:
                if not batch['active']:continue
                if batch['invoice_ids']:
                    for ident in batch['invoice_ids']:self.link_delivery_invoice(batch['id'],ident,'Revisión de la correspondencia de partidas existentes.')
                    continue
                actual=defaultdict(lambda:D(0))
                for line in batch['items']:actual[item_key(line['snapshot'])]+=line['quantity']
                candidates=[]
                for inv in data['invoices']:
                    if not inv['active']:continue
                    documented=defaultdict(lambda:D(0))
                    for item in inv['data'].get('items',[]):documented[item_key(item,True)]+=number(item['Cantidad'],'Cantidad')
                    if dict(actual)==dict(documented):candidates.append(inv)
                if len(candidates)==1:
                    self.link_delivery_invoice(batch['id'],candidates[0]['id'],'Reparación solicitada: referencias exactas y cantidades idénticas; único CFDI activo compatible. Revisar las unidades y descripciones en Ver.')
                    changes.append('Entrega #'+str(batch['id'])+' → '+candidates[0]['uuid'])
                else:pending.append('Entrega #'+str(batch['id'])+': '+str(len(candidates))+' candidatos inequívocos; requiere seleccionar comprobante o recibo.')
        return dict(changes=changes,pending=pending,issues=self.flow_audit())

    def declare_operation_document(self,order_id,kind,folio='',invoice_id=None,delivery_id=None,path=None,original_id=None,notes='',date=None,session=None):
        if kind not in DOCUMENT_TYPES:raise ValueError('Declara el tipo de documento.')
        dated=day(date or today())
        if dated>today():raise ValueError('La fecha real del comprobante no puede ser futura.')
        with self.transaction_or_existing(session) as s:
            if session is None:s.connection().exec_driver_sql('BEGIN IMMEDIATE')
            if not s.get(Order,order_id):raise ValueError('Operación inexistente.')
            inv=s.get(Invoice,invoice_id) if invoice_id else None
            if inv and order_id not in self._invoice_orders(s,inv):raise ValueError('El comprobante no pertenece a esta operación.')
            if inv and inv.kind!=('P' if 'Complemento' in kind else 'I') and kind not in ('Confirmación manual','Recibo'):raise ValueError('El tipo declarado no coincide con el XML.')
            if delivery_id:
                b=s.get(Delivery,delivery_id)
                if not b or b.order_id!=order_id or not b.active:raise ValueError('Selecciona una recepción vigente de esta operación.')
            doc_id=None
            if path:
                from pathlib import Path
                file=Path(path)
                if file.suffix.lower() not in ('.pdf','.xml','.zip','.png','.jpg','.jpeg'):raise ValueError('Formato de comprobante no admitido.')
                relative,digest=self.save_attachment(file)
                a=Attachment(order_id=order_id,kind=kind,name=file.name,path=relative,sha256=digest);s.add(a);s.flush();doc_id=a.id
            text=folio.strip() or (inv.folio or inv.uuid if inv else '')
            if not text:raise ValueError('Captura un folio o referencia del recibo / confirmación.')
            if kind=='Confirmación manual':required(notes,'Detalle de lo confirmado manualmente')
            if 'corregid' in kind.lower():
                if not original_id:raise ValueError('Selecciona la factura o complemento que se corrige.')
                original=s.get(Invoice,original_id)
                if not original or order_id not in self._invoice_orders(s,original):raise ValueError('El original debe pertenecer a esta operación.')
                if original.kind!=('P' if 'Complemento' in kind else 'I'):raise ValueError('El original no corresponde al tipo de refacturación elegido.')
                if inv:self._register_correction(s,original_id,inv.id,required(notes,'Motivo de corrección'))
            evidence=OperationDocument(order_id=order_id,kind=kind,folio=text,invoice_id=invoice_id,delivery_id=delivery_id,attachment_id=doc_id,original_id=original_id,notes=notes,date=dated)
            s.add(evidence);s.flush();s.add(Event(order_id=order_id,action='Documento declarado',notes=f'{kind}: {text}. {notes}. Confirmación administrativa; no crea cobros.'))
            return evidence.id

    def register_classified_documents(self,order_id,kind,paths=(),invoice_id=None,delivery_id=None,original_id=None,folio='',notes='',date=None,ack=None,bundles=()):
        from .library import inspect_files,materialize_bundle
        if kind not in DOCUMENT_TYPES:raise ValueError('Selecciona qué documento estás adjuntando.')
        if ack and 'corregid' not in kind.lower():raise ValueError('El acuse de corrección corresponde a una factura o complemento corregido.')
        inspected=inspect_files(paths) if paths else dict(groups=[],errors=[])
        inspected['groups']+=list(bundles)
        if inspected['errors']:raise ValueError('\n'.join(inspected['errors']))
        if not inspected['groups'] and not invoice_id and kind!='Confirmación manual':raise ValueError('Adjunta un documento o elige un folio registrado.')
        for bundle in inspected['groups']:
            if bundle.get('problem'):raise ValueError(bundle['problem'])
            parsed=bundle.get('parsed')
            if parsed and (kind in ('Recibo','Confirmación manual') or parsed['kind']!=('P' if 'Complemento' in kind else 'I')):
                raise ValueError('El tipo declarado no coincide con el XML. Un CFDI P debe declararse complemento de pago.')
        with self.transaction() as s:
            s.connection().exec_driver_sql('BEGIN IMMEDIATE');ids=[]
            for bundle in inspected['groups']:
                with materialize_bundle(bundle) as files:
                    if kind in ('Recibo','Confirmación manual'):
                        for file in files:
                            ids.append(self.declare_operation_document(order_id,kind,folio=folio,delivery_id=delivery_id,path=file['path'],notes=notes,date=date,session=s))
                    else:
                        result=self._import_materialized(s,bundle,files,None if 'corregid' in kind.lower() and bundle.get('parsed') else order_id)
                        inv=s.get(Invoice,result['invoice_id']) if result['invoice_id'] else None
                        if inv and 'corregid' in kind.lower():
                            original=s.get(Invoice,original_id) if original_id else None
                            if not original or order_id not in self._invoice_orders(s,original):raise ValueError('Selecciona el original de esta operación.')
                            self._register_correction(s,original.id,inv.id,required(notes,'Motivo de corrección'))
                        path=None if inv else next((f['path'] for f in files if f['source']['kind']=='PDF'),files[0]['path'])
                        ids.append(self.declare_operation_document(order_id,kind,folio=folio or bundle['folio'],invoice_id=inv.id if inv else None,delivery_id=delivery_id,path=path,original_id=original_id,notes=notes,date=date,session=s))
            if not inspected['groups']:
                ids.append(self.declare_operation_document(order_id,kind,folio=folio,invoice_id=invoice_id,delivery_id=delivery_id,original_id=original_id,notes=notes,date=date,session=s))
            if ack:
                from pathlib import Path
                if Path(ack).suffix.lower()!='.pdf':raise ValueError('El acuse de corrección debe ser PDF.')
                base=s.get(OperationDocument,ids[-1]);ids.append(self.declare_operation_document(order_id,kind,folio=base.folio,invoice_id=base.invoice_id,delivery_id=delivery_id,path=ack,original_id=original_id,notes='Acuse de corrección. '+notes,date=date,session=s))
            s.flush()
            if delivery_id:
                for ident in ids:
                    doc=s.get(OperationDocument,ident)
                    if doc.invoice_id and kind=='Factura':self._link_delivery_invoice(s,s.get(Delivery,delivery_id),doc.invoice_id,'Correspondencia confirmada al declarar el documento')
            return ids
