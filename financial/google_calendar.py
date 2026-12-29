"""Copia unidireccional de la agenda a un calendario propio de la aplicación.
No cambia registros financieros. Credenciales fuera de SQL y de sus respaldos.
"""
from contextlib import contextmanager
from datetime import date, timedelta, datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo
import fcntl
import json
import logging
import os
import tempfile
import uuid

from .activity_calendar import calendar_events, local_day
from .models import Quote, Event, Expense, TaxPeriod, TaxDeclaration, TaxPayment,Invoice
from .validation import display_dates_text, cash, STATES

ACCOUNT = os.environ.get('SERVINORTE_GOOGLE_ACCOUNT', 'business@example.com').strip().lower()
SCOPES = ['https://www.googleapis.com/auth/calendar.app.created', 'openid',
          'https://www.googleapis.com/auth/userinfo.email']
API = 'https://www.googleapis.com/calendar/v3'
COLORS = dict(expected='5', delivery='7', invoice='9', rep='3', payment='10',
              quotation='8', status='8', expense='11', tax='6')


class SyncError(Exception):
    pass


class ApiError(SyncError):
    def __init__(self, status):
        self.status = status
        messages = {401: 'La autorización de Google venció. Usa Conectar / volver a autorizar.',
                    403: 'Google rechazó el permiso. Comprueba Calendar API, la cuenta y los permisos OAuth.',
                    404: 'No se encuentra el calendario. Revisa su ID en Configuración.',
                    429: 'Google limitó las solicitudes. Vuelve a sincronizar más tarde.'}
        super().__init__(messages.get(status, f'Google respondió HTTP {status}. Vuelve a intentar la sincronización.'))


def private_json(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.calendar-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2); stream.flush(); os.fsync(stream.fileno())
        os.replace(name, path); path.chmod(0o600)
    finally:
        Path(name).unlink(missing_ok=True)


class CalendarFiles:
    def __init__(self, directory):
        self.folder = Path(directory) / 'integrations' / 'google-calendar'
        self.config = self.folder / 'config.json'; self.client = self.folder / 'client.json'
        self.token = self.folder / 'token.json'

    def read(self):
        if not self.config.exists():
            return dict(account=ACCOUNT, auto=False, namespace='', calendar_id='', last_sync='', last_result='', aliases={})
        try:
            data = json.loads(self.config.read_text())
            if not isinstance(data, dict) or data.get('account') != ACCOUNT: raise ValueError()
            if not isinstance(data.get('aliases', {}), dict): raise ValueError()
            if not isinstance(data.get('namespace', ''), str) or not isinstance(data.get('calendar_id', ''), str): raise ValueError()
            return data
        except (ValueError, AssertionError):
            raise SyncError('Configuración de Google dañada. Conserva integrations/google-calendar y revisa config.json.')

    def save(self, config):
        private_json(self.config, config)

    @contextmanager
    def lock(self):
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700); self.folder.chmod(0o700)
        with open(self.folder / 'sync.lock', 'a') as handle:
            os.chmod(handle.name, 0o600)
            try: fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise SyncError('Otra ventana de SERVINORTE ya está sincronizando. Espera a que termine.')
            try: yield
            finally: fcntl.flock(handle, fcntl.LOCK_UN)

    def import_client(self, path):
        with self.lock():
            try:
                data = json.loads(Path(path).read_text())
                installed = data['installed']
                if not installed.get('client_id') or not installed.get('client_secret'): raise ValueError()
                if installed.get('auth_uri') != 'https://accounts.google.com/o/oauth2/auth': raise ValueError()
                if installed.get('token_uri') != 'https://oauth2.googleapis.com/token': raise ValueError()
            except (ValueError, KeyError, TypeError):
                raise SyncError('Selecciona el JSON OAuth de tipo Aplicación de escritorio descargado de Google Cloud.')
            if self.token.exists():
                raise SyncError('Desconecta la cuenta antes de cambiar el cliente OAuth.')
            private_json(self.client, data)

    def set_auto(self, enabled):
        with self.lock():
            config = self.read(); config['auto'] = bool(enabled); self.save(config)

    def disconnect(self):
        with self.lock():
            self.token.unlink(missing_ok=True)
            config = self.read(); config['auto'] = False; self.save(config)


def export_events(store):
    """Incluye toda la historia fechada de negocio; las previsiones solo vigentes.
    No se generan fechas fiscales inferidas, ni eventos para registros sin fecha.
    """
    result = calendar_events(store, document_dates='uploaded', include_history=True)
    rows = result['events']; orders = {o['id']: o for o in store.orders()}
    from .calendar_invoice_detail import invoice_forecast_detail
    invoices={i['id']:i for i in store.all(Invoice)}
    for row in rows:
        if row['kind']!='expected':continue
        invoice=invoices.get(row.get('invoice_id'))
        if not invoice and row['id'].startswith('expected:'):
            candidates=[i for i in invoices.values() if i['order_id']==row.get('order_id') and i['active'] and i['kind']=='I' and i['direction']=='Emitida']
            if len(candidates)==1:invoice=candidates[0]
        if invoice:
            row['title'],detail=invoice_forecast_detail(invoice,row)
            row['details']=detail+'\n\nSEGUIMIENTO DEL VENCIMIENTO\n'+row.get('details','')[:900]
    def add(key, dated, kind, title, order_id=None, **extra):
        dated = local_day(dated)
        if not dated: return
        order = orders.get(order_id, {})
        row = dict(id=key, date=dated, kind=kind, title=title,
                   client=order.get('client', ''), order_code=order.get('code', ''),
                   state='', reference='', details='', amount=None, currency='MXN')
        row.update(extra); rows.append(row)
    for q in store.all(Quote):
        add('quote:' + str(q['id']), q['date'], 'quotation', 'Cotización · ' + q['folio'], q['order_id'],
            reference=q['folio'], details='Cotización generada; no representa un cobro.', amount=q['total'], currency=q['currency'])
    # Los cambios de estado usan su bitácora real, sin reconstruir fechas de memoria.
    for e in store.all(Event):
        if e['order_id'] and e['action'] in STATES and not e['action'].startswith('0.'):
            add('status:' + str(e['id']), e['created'], 'status', e['action'], e['order_id'], details=e['notes'])
    for e in store.all(Expense):
        add('expense:' + str(e['id']), e['date'], 'expense', e['kind'] + ' · ' + e['concept'], e['order_id'],
            amount=e['amount'], state='Registrado' if e['active'] else 'Anulado', details=e['category'] + ' · ' + e['supplier'])
    periods = {p['id']: p for p in store.all(TaxPeriod)}
    for d in store.all(TaxDeclaration):
        p = periods[d['period_id']]
        label = str(p['year']) + (f' / {p["month"]:02d}' if p['frequency'] != 'Anual' else ' anual')
        add('tax-declaration:' + str(d['id']), d['filed_date'], 'tax', 'Declaración · ' + label,
            reference=d['operation'], state=d['state'], details=d['kind'] + ' · ' + d['obligation'] + ' · revisión ' + str(d['revision']))
    for p in store.all(TaxPayment):
        add('tax-payment:' + str(p['id']), p['date'], 'tax', 'Pago de impuestos',
            amount=p['amount'], reference=p['movement'], state='Confirmado' if p['active'] else 'Anulado')
    return dict(events=rows, undated=result['undated'])


def event_body(row, namespace):
    start = date.fromisoformat(row['date']); end = start + timedelta(days=1)
    parts = ['SERVINORTE Financial', row.get('order_code', ''), row.get('client', ''),
             row.get('state', ''), row.get('reference', '')]
    if row.get('amount') is not None: parts.append(cash(row['amount'], row.get('currency') or 'MXN'))
    parts.append(row.get('details', ''))
    parts.append('Copia de la aplicación. Actualiza la información en SERVINORTE; los cambios hechos aquí se reemplazan en la próxima sincronización.')
    body = dict(summary=(row['title'] + (' · ' + row['order_code'] if row.get('order_code') else ''))[:500],
                description=display_dates_text('\n'.join(str(p) for p in parts if p))[:8000],
                start={'date': start.isoformat()}, end={'date': end.isoformat()},
                colorId=COLORS[row['kind']], transparency='transparent', visibility='private',
                reminders={'useDefault': False},
                extendedProperties={'private': {'servinorte': namespace, 'key': row['id']}})
    return body


class GoogleApi:
    def __init__(self, files, interactive=False):
        # El servidor OAuth de la librería registra la URL de retorno a nivel INFO.
        # Puede contener el código temporal: nunca debe llegar a application.log.
        logging.getLogger('google_auth_oauthlib.flow').setLevel(logging.WARNING)
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import AuthorizedSession
        from google_auth_oauthlib.flow import InstalledAppFlow
        self.files = files
        if interactive:
            if not files.client.exists(): raise SyncError('Primero selecciona el JSON OAuth de Google Cloud.')
            flow = InstalledAppFlow.from_client_secrets_file(str(files.client), SCOPES, autogenerate_code_verifier=True)
            original_request = flow.oauth2session.request
            def bounded_request(method, url, **kwargs):
                kwargs.setdefault('timeout', (10, 30))
                return original_request(method, url, **kwargs)
            flow.oauth2session.request = bounded_request
            creds = flow.run_local_server(host='127.0.0.1', port=0, timeout_seconds=150,
                authorization_prompt_message='Autoriza SERVINORTE en el navegador.',
                success_message='Autorización recibida. Puedes cerrar esta pestaña y volver a SERVINORTE.',
                login_hint=ACCOUNT, prompt='select_account consent', access_type='offline')
        else:
            if not files.token.exists(): raise SyncError('Conecta la cuenta de Google primero.')
            creds = Credentials.from_authorized_user_file(str(files.token), SCOPES)
        if creds.token_uri != 'https://oauth2.googleapis.com/token':
            raise SyncError('El acceso guardado no usa el servidor oficial de Google. Vuelve a conectar.')
        self.creds = creds
        self.session = AuthorizedSession(creds, refresh_timeout=30)
        # El login_hint no restringe la cuenta: comprobar el propietario de verdad.
        try: info = self.request('GET', 'https://www.googleapis.com/oauth2/v2/userinfo')
        except Exception:
            self.close(); raise
        if info.get('email', '').lower() != ACCOUNT or not info.get('verified_email'):
            self.close(); raise SyncError('Seleccionaste otra cuenta. Autoriza con ' + ACCOUNT + '.')
        if not creds.refresh_token:
            self.close(); raise SyncError('Google no entregó acceso renovable. Vuelve a autorizar con consentimiento.')
        private_json(files.token, json.loads(creds.to_json()))

    def request(self, method, path, **kwargs):
        response = self.session.request(method, path if path.startswith('https://') else API + path,
                                        timeout=(10, 30), **kwargs)
        if response.status_code >= 400: raise ApiError(response.status_code)
        return response.json() if response.content else {}

    def close(self):
        self.session.close()


def synchronize(store, files, api, config, canceled=lambda: False, progress=lambda text: None):
    """Se ejecuta bajo lock; ID estable y propiedades privadas recuperan reintentos."""
    def check():
        if canceled(): raise SyncError('Sincronización interrumpida. Al volver a abrir se completarán los cambios pendientes.')
    check(); progress('Preparando eventos…')
    rows = export_events(store)['events']
    desired = {r['id']: event_body(r, config['namespace']) for r in rows}
    if not config.get('calendar_id'):
        if config.get('creation_pending'):
            raise SyncError('La creación anterior no se confirmó. Revisa Google Calendar y recupera su ID desde Configuración para evitar duplicar el calendario.')
        config['creation_pending'] = True; files.save(config)
        try:
            cal = api.request('POST', '/calendars', json=dict(summary='SERVINORTE Financial', timeZone='America/Mexico_City',
                description='Agenda administrativa de SERVINORTE. Identificador: ' + config['namespace']))
        except ApiError as exc:
            if 400 <= exc.status < 500 and exc.status != 408:
                # Una denegación explícita no creó el calendario; permite corregir
                # Calendar API/permisos y reintentar sin exigir recuperar un ID.
                config['creation_pending'] = False; files.save(config)
            raise
        config.update(calendar_id=cal['id'], creation_pending=False); files.save(config)
    calendar_path = '/calendars/' + quote(config['calendar_id'], safe='')
    calendar = api.request('GET', calendar_path)
    if 'Identificador: ' + config['namespace'] not in calendar.get('description', ''):
        raise SyncError('Ese calendario no corresponde a esta instalación de SERVINORTE. Revisa el ID; no se modificaron sus eventos.')
    base = calendar_path + '/events'
    # Completar TODAS las páginas antes de decidir qué retirar.
    remote = []; token = None
    while True:
        check(); progress('Consultando calendario…')
        params = dict(privateExtendedProperty='servinorte=' + config['namespace'], maxResults=2500, showDeleted='false')
        if token: params['pageToken'] = token
        page = api.request('GET', base, params=params); remote.extend(page.get('items', [])); token = page.get('nextPageToken')
        if not token: break
    indexed = {}
    for event in remote:
        tags = event.get('extendedProperties', {}).get('private', {})
        if tags.get('servinorte') == config['namespace'] and tags.get('key'):
            indexed.setdefault(tags['key'], []).append(event)
    counts = dict(created=0, updated=0, removed=0, unchanged=0)
    aliases = config.setdefault('aliases', {})
    for index, (key, body) in enumerate(desired.items(), 1):
        check(); progress(f'Sincronizando evento {index} de {len(desired)}…')
        existing = indexed.get(key, [])
        if existing:
            current = existing[0]
            if all(current.get(k) == v for k, v in body.items()): counts['unchanged'] += 1
            else:
                api.request('PATCH', base + '/' + quote(current['id'], safe=''), json=body, params={'sendUpdates': 'none'})
                counts['updated'] += 1
        else:
            ident = aliases.get(key) or sha256((config['namespace'] + ':' + key).encode()).hexdigest()
            try: api.request('POST', base, json={'id': ident, **body}, params={'sendUpdates': 'none'})
            except ApiError as exc:
                if exc.status != 409: raise
                try: current = api.request('GET', base + '/' + quote(ident, safe=''))
                except ApiError as lookup:
                    if lookup.status != 410: raise
                    current = {'status': 'cancelled'}
                tags = current.get('extendedProperties', {}).get('private', {})
                if current.get('status') == 'cancelled':
                    # Google conserva tombstones; un ID cancelado no se reutiliza.
                    ident = uuid.uuid4().hex; aliases[key] = ident; files.save(config)
                    api.request('POST', base, json={'id': ident, **body}, params={'sendUpdates': 'none'})
                elif tags.get('servinorte') == config['namespace'] and tags.get('key') == key:
                    api.request('PATCH', base + '/' + quote(ident, safe=''), json=body, params={'sendUpdates': 'none'})
                else: raise SyncError('Conflicto de identificador ajeno a SERVINORTE; no se modificó ese evento.')
            counts['created'] += 1
    # Solo retira eventos identificados por ESTA instalación, tras subir todo.
    for key, events in indexed.items():
        for stale in events[1:] if key in desired else events:
            check()
            try: api.request('DELETE', base + '/' + quote(stale['id'], safe=''), params={'sendUpdates': 'none'})
            except ApiError as exc:
                if exc.status not in (404, 410): raise
            counts['removed'] += 1
    config['last_sync'] = datetime.now(ZoneInfo('America/Mexico_City')).strftime('%d-%m-%Y %H:%M:%S')
    config['last_result'] = f'{counts["created"]} nuevos · {counts["updated"]} actualizados · {counts["removed"]} retirados · {counts["unchanged"]} sin cambios'
    files.save(config)
    return counts


def run_sync(store, files, interactive=False, canceled=lambda: False, progress=lambda text: None):
    with files.lock():
        config = files.read()
        if not config.get('namespace'): config['namespace'] = uuid.uuid4().hex; files.save(config)
        api = None
        try:
            api = GoogleApi(files, interactive)
            result = synchronize(store, files, api, config, canceled, progress)
            if interactive: config['auto'] = True; files.save(config)
            return result
        finally:
            if api:
                private_json(files.token, json.loads(api.creds.to_json()))
                api.close()
