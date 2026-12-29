"""Orden visual de versiones: solo Dividir abre una rama de cotización."""
from .flow_logic import quote_branches


def quote_sequence(data,result):
    oid=result['nodes'][0]['order_id'];quotes=[q for q in data['Quote'] if q['order_id']==oid]
    groups=quote_branches(quotes,data.get('QuoteFlow',[]));meta={f['quote_id']:f for f in data.get('QuoteFlow',[])}
    nodes={n['id']:n for n in result['nodes']};latest={}
    for root,versions in groups.items():
        previous=None
        for q in versions:
            ident='quote_'+str(q['id']);latest[q['id']]=versions[-1]['id'];node=nodes[ident]
            if previous:node['parent']='quote_'+str(previous['id'])
            mode=meta.get(q['id'],{}).get('mode','edit' if q['parent_id'] else 'original')
            node['stage_label']=('Cotización dividida' if mode=='split' else 'Corrección de cotización' if mode=='correct' else 'Edición de cotización' if previous else 'Cotización')
            node['status']='Informativa' if q!=versions[-1] else 'Vigente' if q['accepted'] else 'Última · revisar cantidades'
            nickname=meta.get(q['id'],{}).get('nickname','')
            node['caption']=' · '.join(x for x in (nickname,q['client_snapshot']['name']) if x)
            previous=q
    # Las recepciones y las OC dependen de la última versión de su línea.
    for node in result['nodes']:
        if node['record_type']=='quote':continue
        parent=node.get('parent','') or ''
        if parent.startswith('quote_'):
            qid=int(parent.split('_')[1])
            if qid in latest:node['parent']='quote_'+str(latest[qid])
    return latest


def correction_sequence(data,result):
    nodes=result['nodes'];by_id={n['id']:n for n in nodes};oid=nodes[0]['order_id']
    primary={n['record_id']:n for n in nodes if n['kind'] in ('invoice','rep')}
    for correction in data['Correction']:
        original=primary.get(correction['original_id']);replacement=primary.get(correction['replacement_id'])
        node=by_id.get(f'o{oid}_correction_{correction["id"]}')
        if not node or not original or not replacement:continue
        if original['kind']=='invoice' and replacement['parent'].startswith('delivery_'):
            original['parent']=replacement['parent']
        node['parent']=original['id'];replacement['parent']=node['id']
        node['stage_label']='Refacturación del complemento' if original['kind']=='rep' else 'Refacturación de factura'
        node['status']=correction['status'];node['formats']=[];node['amount']=''
        docs=[d for d in data.get('OperationDocument',[]) if d['invoice_id']==correction['replacement_id'] and d['attachment_id']]
        node['support_documents']={'ACUSE':[d['attachment_id'] for d in docs if d['notes'].startswith('Acuse')]}
        if node['support_documents']['ACUSE']:node['formats'].append('ACUSE')
        removed={'assumed_delivery_'+str(correction['replacement_id'])}
        if not original['parent'].startswith('assumed_delivery_'):removed.add('assumed_delivery_'+str(correction['original_id']))
        nodes[:]=[n for n in nodes if n['id'] not in removed]
        if correction['status']=='Aplicada':
            original.update(amount='',status='Sustituida · histórica',stage_label='Complemento sustituido' if original['kind']=='rep' else 'Factura sustituida')
    from collections import defaultdict
    groups=defaultdict(list)
    for doc in data.get('OperationDocument',[]):
        if doc['order_id']!=oid or doc['invoice_id'] or 'corregid' not in doc['kind'].lower():continue
        groups[(doc['original_id'],doc['kind'],doc['folio'])].append(doc)
    for docs in groups.values():
        doc=docs[0];original=primary.get(doc['original_id']);ident='administrative_correction_'+str(doc['id'])
        files={'PDF':[d['attachment_id'] for d in docs if d['attachment_id'] and not d['notes'].startswith('Acuse')],
            'ACUSE':[d['attachment_id'] for d in docs if d['attachment_id'] and d['notes'].startswith('Acuse')]}
        nodes.append(dict(id=ident,parent=original['id'] if original else 'order_'+str(oid),kind='correction',title='Refacturación · '+doc['folio'],
            date=doc['date'],order_id=oid,record_type='order',record_id=oid,caption=doc['notes'],status='XML corregido pendiente',amount='',formats=[k for k,v in files.items() if v],detail=doc['kind']+'\n'+doc['notes']+'\nEvidencia administrativa; la sustitución fiscal requiere el XML.',support_documents=files,original_id=doc['original_id'],correction_kind=doc['kind'],correction_folio=doc['folio']))
