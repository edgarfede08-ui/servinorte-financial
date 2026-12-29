"""Archivo de acuses por contenido; las discrepancias históricas no se sobrescriben."""
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil,hashlib
from .models import TaxPeriod,TaxDeclaration,TaxDocument,TaxEvent
from .tax_pdf import extract_tax_pdf
from .declarations import AMOUNT_MODES


def attach_tax_pdf_folder(store,folder):
    folder=Path(folder).expanduser().resolve()
    if not folder.is_dir():raise ValueError('La carpeta de declaraciones no existe.')
    files=[f for f in folder.rglob('*') if f.is_file() and not f.is_symlink() and f.suffix.lower() in ('.pdf','.pdr')]
    if len(files)>500:raise ValueError('Selecciona una carpeta con hasta 500 PDF.')
    prepared=[];result=[]
    for file in files:
        try:
            meta=extract_tax_pdf(file)
            if not meta.get('format') or len(meta.get('year',[]))!=1 or not meta.get('frequency') or meta['frequency']=='Mensual' and len(meta.get('month',[]))!=1:
                result.append(dict(file=str(file),status='Revisión manual',detail='No se identificó con certeza periodo/ejercicio.',period_id=None,declaration_id=None));continue
            if store.settings('issuer')['rfc'] not in meta.get('rfc',[]):
                result.append(dict(file=str(file),status='Otro RFC',detail='No se archivó en este contribuyente.',period_id=None,declaration_id=None));continue
            prepared.append((meta.get('filed_date',''),str(file),meta))
        except Exception as exc:result.append(dict(file=str(file),status='Error de lectura',detail=str(exc),period_id=None,declaration_id=None))
    for _,name,meta in sorted(prepared):
        file=Path(name);period_id=None;declaration_id=None
        try:
            year=int(meta['year'][0]);frequency=meta['frequency'];month=int(meta['month'][0]) if frequency=='Mensual' else 0
            period_id=store.ensure_tax_period(frequency,year,month)
            digest=hashlib.sha256(file.read_bytes()).hexdigest()
            previous=next((d for d in store.all(TaxDocument) if d['active'] and d['period_id']==period_id and d['sha256']==digest),None)
            if previous:
                result.append(dict(file=name,status='Ya adjunto',detail=f'{frequency} {year}-{month:02d}',period_id=period_id,declaration_id=previous['declaration_id']));continue
            declarations=[d for d in store.all(TaxDeclaration) if d['period_id']==period_id and d['state']!='Anulada']
            matches=[d for d in declarations if d['operation'] and d['operation']==meta.get('operation')]
            if not matches:
                matches=[d for d in declarations if not d['operation'] and (d['kind']=='Normal')==(meta.get('declaration_type')=='Normal')]
            chosen=matches[0] if len(matches)==1 else None
            kind='Corrección / complementaria' if meta.get('declaration_type')=='Complementaria' else 'Declaración / acuse'
            # Se archiva primero: si falta la revisión se conserva como evidencia del periodo.
            with TemporaryDirectory() as temporary:
                source=file
                if file.suffix.lower()=='.pdr':source=Path(temporary)/(file.stem+'.pdf');shutil.copyfile(file,source)
                doc_id=store.attach_tax_document(period_id,source,kind if chosen else 'Otro documento',chosen['id'] if chosen else None)
            detail=f'{frequency} {year}-{month:02d} · '+meta.get('declaration_type','')
            status='Adjunto'
            if chosen:declaration_id=chosen['id']
            elif frequency=='Mensual' and meta.get('declaration_type')=='Complementaria' and any(d['state']=='Presentada' and d['kind']=='Normal' for d in declarations):
                corrections={'MODIFICACION DE OBLIGACIONES':'Complementaria: Modificación de obligaciones','DEJAR SIN EFECTO OBLIGACION':'Complementaria: Dejar sin efecto obligación','OBLIGACION NO PRESENTADA':'Complementaria: Obligación no presentada'}
                correction_kind=corrections.get(meta.get('correction_type',''))
                amounts=meta.get('amounts',{});taxes=[tax for tax in ('ISR','IVA') if any(k.startswith(tax.lower()+'_') for k in amounts)]
                if correction_kind and taxes:
                    values={k:amounts.get(k,'0') for k in ('isr_due','iva_due','isr_favor','iva_favor')}
                    values.update(meta.get('charges',{}));values.update(state='Presentada',kind=correction_kind,obligation=' e '.join(taxes),
                        filed_date=meta['filed_date'],due_date=meta.get('due_date',''),due_confirmed=bool(meta.get('due_date')),capture_expires=meta.get('capture_expires',''),
                        operation=meta.get('operation',''),amount_mode=AMOUNT_MODES[0],reason='Revisión respaldada por el acuse PDF: '+file.name,
                        source_data={'pdf_file':file.name,'read_summary_only':True})
                    declaration_id=store.save_tax_declaration(period_id,values)
                    with store.transaction() as s:
                        doc=s.get(TaxDocument,doc_id);doc.declaration_id=declaration_id;doc.kind=kind
                        s.add(TaxEvent(period_id=period_id,declaration_id=declaration_id,action='Acuse de corrección relacionado',notes=file.name+'; original y recargos separados conservados.'))
                    status='Corrección registrada';detail+=' · Revisión nueva, sin duplicar el cargo anterior.'
                else:status='Adjunto por conciliar';detail+=' · Tipo de corrección o importes insuficientes; revisión manual.'
            else:status='Adjunto por conciliar';detail+=' · Sin revisión compatible; se conserva como documento del expediente.'
            result.append(dict(file=name,status=status,detail=detail,period_id=period_id,declaration_id=declaration_id))
        except Exception as exc:
            result.append(dict(file=name,status='Revisión pendiente',detail=str(exc),period_id=period_id,declaration_id=declaration_id))
    return result
