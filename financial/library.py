"""Agrupación local por folio, lectura acotada de ZIP y materialización temporal segura."""
from pathlib import Path, PurePosixPath
from contextlib import contextmanager
from tempfile import TemporaryDirectory
import hashlib
import re
import zipfile
from .cfdi import parse_cfdi

UUID_PATTERN=re.compile(r'(?i)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
MAX_FILE=30*1024*1024
MAX_ARCHIVE_EXPANDED=60*1024*1024
ALLOWED={'.pdf','.xml','.zip'}

def stem_key(name):
    stem=Path(name).stem
    uid=UUID_PATTERN.search(stem)
    if uid:return uid.group().upper()
    return re.sub(r'\s+\(\d+\)$','',stem).casefold()

def zip_members(path):
    path=Path(path)
    if path.stat().st_size>MAX_FILE:raise ValueError('ZIP supera 30 MB.')
    with zipfile.ZipFile(path) as archive:
        infos=archive.infolist()
        if len(infos)>200:raise ValueError('ZIP con demasiadas entradas (máximo 200).')
        if sum(x.file_size for x in infos)>MAX_ARCHIVE_EXPANDED:raise ValueError('ZIP expandido supera 60 MB.')
        result=[]
        for info in infos:
            normalized=info.filename.replace('\\','/')
            parts=PurePosixPath(normalized)
            if parts.is_absolute() or '..' in parts.parts or ':' in normalized or (info.external_attr>>16)&0o170000==0o120000:
                raise ValueError('El ZIP contiene rutas inseguras o enlaces.')
            if info.flag_bits&1:raise ValueError('ZIP protegido con contraseña no admitido.')
            if info.file_size>MAX_FILE or (info.file_size>1024*1024 and info.file_size/max(info.compress_size,1)>200):
                raise ValueError('Archivo del ZIP supera el límite de tamaño o compresión.')
            if not info.is_dir() and Path(info.filename).suffix.lower() in ('.pdf','.xml'):
                result.append(info.filename)
        if not result:raise ValueError('El ZIP no contiene PDF ni XML.')
        return result

def source_bytes(source):
    path=Path(source['path'])
    if not path.is_file():raise ValueError('El archivo '+source['name']+' ya no está disponible. Actualiza la carpeta y vuelve a seleccionar el folio.')
    if source.get('member'):
        allowed=zip_members(path)
        if source['member'] not in allowed:raise ValueError('El documento ya no está en el ZIP seleccionado.')
        with zipfile.ZipFile(path) as archive:return archive.read(source['member'])
    if source.get('kind')=='ZIP':zip_members(path)
    if path.stat().st_size>MAX_FILE:raise ValueError('Documento supera 30 MB.')
    return path.read_bytes()

def parse_source(source):
    with TemporaryDirectory(prefix='servinorte-xml-') as directory:
        target=Path(directory)/'documento.xml';target.write_bytes(source_bytes(source));return parse_cfdi(target)

def inspect_files(paths,canceled=None):
    sources=[];errors=[]
    for entry in paths:
        if canceled and canceled():return {'groups':[],'errors':errors,'canceled':True}
        path=Path(entry).resolve()
        if path.suffix.lower() not in ALLOWED or not path.is_file():continue
        try:
            if path.stat().st_size>MAX_FILE:raise ValueError('Archivo supera 30 MB.')
            if path.suffix.lower()=='.zip':
                for member in zip_members(path):
                    sources.append(dict(path=str(path),member=member,name=Path(member.replace('\\','/')).name,
                                        kind=Path(member).suffix.lower()[1:].upper()))
            else:sources.append(dict(path=str(path),member=None,name=path.name,kind=path.suffix[1:].upper()))
        except Exception as exc:errors.append(f'{path.name}: {exc}')
    groups={};aliases={};archive_groups={}
    def group(key):
        return groups.setdefault(key,dict(key=key,uuid=key if UUID_PATTERN.fullmatch(key) else '',folio=key,
            kind='',date='',client='',parsed=None,files=[],formats='',problem=''))
    for source in [x for x in sources if x['kind']=='XML']:
        if canceled and canceled():return {'groups':[],'errors':errors,'canceled':True}
        try:
            parsed=parse_source(source);key=parsed['uuid'];g=group(key)
            if g['parsed'] and g['parsed']!=parsed:
                g['problem']='Hay XML distintos con el mismo UUID. Revisa los documentos.'
            else:
                g.update(uuid=key,folio=parsed['folio'] or key,kind=parsed['kind'],date=parsed['date'],
                         client=parsed['receiver_name'],parsed=parsed)
            g['files'].append(source)
            alias=(str(Path(source['path']).parent),stem_key(source['name']))
            aliases.setdefault(alias,set()).add(key)
            if source['member']:archive_groups.setdefault(source['path'],set()).add(key)
        except Exception as exc:errors.append(f'{source["name"]}: {exc}')
    for source in [x for x in sources if x['kind']=='PDF']:
        uid=UUID_PATTERN.search(source['name'])
        alias=(str(Path(source['path']).parent),stem_key(source['name']))
        matches=aliases.get(alias,set())
        zip_uid=UUID_PATTERN.search(Path(source['path']).name) if source['member'] else None
        if source['member'] and not matches:
            matches=aliases.get((str(Path(source['path']).parent),stem_key(Path(source['path']).name)),set())
        if uid:key=uid.group().upper()
        elif len(matches)==1:key=next(iter(matches))
        elif zip_uid and not archive_groups.get(source['path']):key=zip_uid.group().upper()
        elif source['member'] and len(archive_groups.get(source['path'],set()))==1:
            key=next(iter(archive_groups[source['path']]))
        elif source['member'] and len(archive_groups.get(source['path'],set()))>1:
            errors.append(f'{source["name"]}: PDF sin folio inequívoco en ZIP con varios CFDI; no se asoció automáticamente.');continue
        else:key='PDF:'+str(Path(source['path']) if source['member'] else Path(source['path']).parent)+':'+stem_key(source['name'])
        g=group(key)
        if not g['uuid']:g['folio']=Path(source['name']).stem
        g['files'].append(source)
        if source['member']:archive_groups.setdefault(source['path'],set()).add(key)
    for archive,keys in archive_groups.items():
        for key in keys:
            group(key)['files'].append(dict(path=archive,member=None,name=Path(archive).name,kind='ZIP'))
    for g in groups.values():
        g['files']=list({(x['path'],x.get('member')):x for x in g['files']}.values())
        g['formats']=' + '.join(kind for kind in ('PDF','XML','ZIP') if any(x['kind']==kind for x in g['files']))
        g['status']=g['problem'] or ('Listo' if g['parsed'] else 'Solo evidencia; falta XML fiscal')
        g['corrects']=', '.join(uid for r in (g['parsed'] or {}).get('data',{}).get('relations',[]) if r['type']=='04' for uid in r['uuids'])
    return dict(groups=sorted(groups.values(),key=lambda g:(g['date'],g['folio']),reverse=True),errors=errors,canceled=False)

def scan_folder(folder,recursive=True,canceled=None):
    root=Path(folder).expanduser().resolve()
    if not root.is_dir():raise ValueError('Selecciona una carpeta existente para la biblioteca de folios.')
    iterator=root.rglob('*') if recursive else root.iterdir()
    paths=[]
    for path in iterator:
        if canceled and canceled():return dict(groups=[],errors=[],canceled=True)
        if path.is_file() and not path.is_symlink() and path.suffix.lower() in ALLOWED:
            paths.append(path)
            if len(paths)>10000:raise ValueError('La carpeta supera 10,000 archivos; selecciona una carpeta más específica.')
    return inspect_files(paths,canceled)

@contextmanager
def materialize_bundle(bundle):
    if bundle.get('problem'):raise ValueError(bundle['problem'])
    with TemporaryDirectory(prefix='servinorte-folio-') as directory:
        result=[];seen=set()
        for index,source in enumerate(bundle['files']):
            data=source_bytes(source);digest=hashlib.sha256(data).hexdigest()
            key=(digest,source['kind'])
            if key in seen:continue
            seen.add(key)
            if source['kind']=='ZIP':target=Path(source['path'])
            else:
                suffix='.'+source['kind'].lower();target=Path(directory)/(str(index)+'-'+digest+suffix);target.write_bytes(data)
            result.append(dict(source=source,path=target,sha256=digest))
        xmls=[x for x in result if x['source']['kind']=='XML']
        for item in xmls:
            parsed=parse_cfdi(item['path'])
            if parsed['uuid']!=bundle.get('uuid') or parsed!=bundle.get('parsed'):
                raise ValueError('El XML cambió desde el escaneo; actualiza la lista de folios y vuelve a seleccionarlo.')
        if bundle.get('parsed') and not xmls:raise ValueError('El XML seleccionado ya no está disponible.')
        yield result
