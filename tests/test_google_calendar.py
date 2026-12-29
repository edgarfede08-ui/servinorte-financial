from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import zipfile
import pytest
from financial.google_calendar import (CalendarFiles, SyncError, ApiError, synchronize,
    event_body, export_events, ACCOUNT, private_json)
from financial.models import Quote, Invoice, Payment, Order


class FakeApi:
    def __init__(self, namespace='test', events=()):
        self.namespace = namespace; self.events = {e['id']: deepcopy(e) for e in events}; self.calls = []; self.deleted = set()
        self.fail = None; self.pages = None
    def request(self, method, path, **kwargs):
        self.calls.append((method, path, deepcopy(kwargs)))
        if self.fail: self.fail(method, path, kwargs)
        if path == '/calendars': return dict(id='test@group.calendar.google.com')
        if '/events' not in path: return dict(description='Identificador: '+self.namespace)
        ident = path.rsplit('/', 1)[-1]
        if method == 'GET' and ident == 'events':
            if self.pages:
                token = kwargs.get('params', {}).get('pageToken'); return deepcopy(self.pages[1 if token else 0])
            return dict(items=[deepcopy(e) for e in self.events.values() if e['id'] not in self.deleted])
        if method == 'GET':
            if ident in self.deleted: raise ApiError(410)
            if ident not in self.events: raise ApiError(404)
            return deepcopy(self.events[ident])
        if method == 'POST':
            body = deepcopy(kwargs['json']); ident = body['id']
            if ident in self.events: raise ApiError(409)
            self.events[ident] = body; return body
        if method == 'PATCH': self.events[ident].update(deepcopy(kwargs['json'])); return self.events[ident]
        if method == 'DELETE': self.deleted.add(ident); return {}
        raise AssertionError(method)


def setup(store):
    files = CalendarFiles(store.directory)
    config = files.read(); config.update(namespace='test', calendar_id='test@group.calendar.google.com'); files.save(config)
    return files, config, FakeApi()


def test_all_day_stable_identity_colors_and_readable_dates():
    row = dict(id='invoice:1', date='2026-12-31', kind='invoice', title='Factura', order_code='ORD-1',
               details='Emitida 2026-12-31', amount='1160', currency='MXN')
    body = event_body(row, 'test')
    assert body['start'] == {'date':'2026-12-31'} and body['end'] == {'date':'2027-01-01'}
    assert '31-12-2026' in body['description'] and '1,160.00' in body['description']
    assert body['visibility']=='private' and body['colorId']=='9' and 'attendees' not in body and 'attachments' not in body


def test_repeated_sync_updates_and_does_not_duplicate_or_write_ledger(store, quote):
    files, config, api = setup(store); before = (store.all(Quote), store.all(Order), store.all(Payment))
    one = synchronize(store, files, api, config); assert one['created']==1
    two = synchronize(store, files, api, config); assert two['unchanged']==1 and two['created']==0
    store.update_order(store.get(Quote,quote)['order_id'],dict(state='1. Cotización enviada'))
    three = synchronize(store, files, api, config); assert three['created']==1
    assert store.all(Quote)==before[0] and store.all(Payment)==before[2]
    assert files.read()['last_sync'] and len(api.events)==2


def test_forecast_date_moves_then_disappears_on_payment_without_deleting_other_events(store, quote, xml_factory):
    order = store.get(Quote,quote)['order_id']; inv, _ = store.import_xml(xml_factory(), order)
    store.update_order(order, dict(state='2. Orden de compra recibida', document_code='OC-DEMO', due_date='13-11-2026'))
    files, config, api = setup(store); synchronize(store,files,api,config)
    expected = next(e for e in api.events.values() if e['extendedProperties']['private']['key']=='expected:'+str(order))
    foreign = deepcopy(expected); foreign['id']='foreign'; foreign['extendedProperties']['private']['servinorte']='other'; api.events['foreign']=foreign
    store.update_order(order, dict(due_date='30-11-2026')); result=synchronize(store,files,api,config)
    assert result['updated']==1 and api.events[expected['id']]['start']['date']=='2026-11-30'
    store.add_payment(dict(invoice_id=inv,order_id=order,date='25-10-2026',amount='1147.50'))
    result=synchronize(store,files,api,config)
    assert expected['id'] in api.deleted and 'foreign' not in api.deleted
    assert store.get(Invoice,inv)['total']==pytest.approx(1147.50)


def test_pagination_failure_never_removes_events(store, quote):
    files,config,api=setup(store); synchronize(store,files,api,config)
    api.pages=[dict(items=list(api.events.values()),nextPageToken='next'),dict(items=[])]
    def fail(method,path,kwargs):
        if kwargs.get('params',{}).get('pageToken'): raise ApiError(503)
    api.fail=fail
    with pytest.raises(ApiError):synchronize(store,files,api,config)
    assert not api.deleted
    assert not [c for c in api.calls[-2:] if c[0]=='DELETE']


def test_partial_network_failure_retry_has_no_duplicates(store, quote):
    files,config,api=setup(store); original=api.request; failed=[False]
    def request(method,path,**kwargs):
        result=original(method,path,**kwargs)
        if method=='POST' and not failed[0]:failed[0]=True;raise TimeoutError()
        return result
    api.request=request
    with pytest.raises(TimeoutError):synchronize(store,files,api,config)
    result=synchronize(store,files,api,config)
    assert result['unchanged']==1 and len(api.events)==1


def test_calendar_creation_unknown_requires_recovery_instead_of_duplicate(store, quote):
    files,config,api=setup(store); config['calendar_id']=''; api.fail=lambda *args: (_ for _ in ()).throw(TimeoutError())
    with pytest.raises(TimeoutError):synchronize(store,files,api,config)
    assert files.read()['creation_pending']
    api.fail=None
    with pytest.raises(SyncError,match='creación anterior'):synchronize(store,files,api,config)
    assert len([c for c in api.calls if c[0]=='POST'])==1


def test_tombstone_recreated_once_and_alias_survives_retry(store,quote):
    files,config,api=setup(store); synchronize(store,files,api,config)
    old=next(iter(api.events));api.deleted.add(old)
    result=synchronize(store,files,api,config); assert result['created']==1
    assert files.read()['aliases'] and len(api.events)==2
    result=synchronize(store,files,api,config); assert result['unchanged']==1 and len(api.events)==2


def test_foreign_calendar_is_never_modified(store,quote):
    files,config,api=setup(store);api.namespace='someone-else'
    with pytest.raises(SyncError,match='no corresponde'):synchronize(store,files,api,config)
    assert not [c for c in api.calls if c[0]!='GET']


def test_parallel_process_lock_and_private_permissions(store,tmp_path):
    files,config,api=setup(store)
    with files.lock():
        with pytest.raises(SyncError,match='Otra ventana'):
            with CalendarFiles(store.directory).lock(): pass
    assert files.config.stat().st_mode&0o777==0o600 and files.folder.stat().st_mode&0o777==0o700
    private_json(files.token,dict(refresh_token='SECRET'))
    target=store.backup(tmp_path/'backup.zip')
    with zipfile.ZipFile(target) as archive: assert not any('token.json' in n or 'integrations/' in n for n in archive.namelist())


def test_client_rejects_web_credentials_and_changed_endpoints(store,tmp_path):
    files,_,_=setup(store);path=tmp_path/'oauth.json'
    path.write_text(json.dumps({'web':{'client_id':'abc'}}))
    with pytest.raises(SyncError):files.import_client(path)
    installed=dict(client_id='abc',client_secret='def',auth_uri='https://accounts.google.com/o/oauth2/auth',token_uri='https://oauth2.googleapis.com/token')
    path.write_text(json.dumps({'installed':installed}));files.import_client(path);assert files.client.exists()
    installed['token_uri']='https://example.com/token';path.write_text(json.dumps({'installed':installed}))
    with pytest.raises(SyncError):files.import_client(path)
    private_json(files.token,{'secret':'keep'}); files.set_auto(True);files.disconnect()
    assert not files.token.exists() and files.read()['auto'] is False and files.read()['namespace']=='test'


def test_controller_does_not_connect_without_setup_and_dialog_fits(app,store):
    from financial.ui import MainWindow
    from financial.google_calendar_ui import CalendarSyncDialog
    window=MainWindow(store,Path(__file__).resolve().parents[1]);window.resize(1024,600);window.show()
    window.google_calendar.auto_start(); assert not window.google_calendar.busy()
    dialog=CalendarSyncDialog(window,window.google_calendar);dialog.show();app.processEvents()
    assert not dialog.connect_button.isEnabled() and not dialog.sync_button.isEnabled()
    assert ACCOUNT in dialog.findChildren(__import__('PySide6.QtWidgets',fromlist=['QLabel']).QLabel)[1].text()
    assert dialog.height()<=app.primaryScreen().availableGeometry().height()
    dialog.close();window.close()


def test_wrong_google_account_is_rejected_before_saving_token(store,monkeypatch):
    from financial.google_calendar import GoogleApi
    from google.oauth2.credentials import Credentials
    import google.auth.transport.requests
    files=CalendarFiles(store.directory)
    private_json(files.token,dict(token='old',refresh_token='old-refresh',client_id='id',client_secret='secret',token_uri='https://oauth2.googleapis.com/token'))
    before=files.token.read_bytes();closed=[]
    class Session:
        def __init__(self,*args,**kwargs):pass
        def request(self,*args,**kwargs):
            class Response:
                status_code=200;content=b'json'
                def json(self):return dict(email='another@gmail.com',verified_email=True)
            return Response()
        def close(self):closed.append(True)
    monkeypatch.setattr(google.auth.transport.requests,'AuthorizedSession',Session)
    with pytest.raises(SyncError,match='otra cuenta'):GoogleApi(files)
    assert files.token.read_bytes()==before and closed


def test_auth_callback_log_level_does_not_record_codes(store,monkeypatch):
    import logging
    from financial.google_calendar import GoogleApi
    files=CalendarFiles(store.directory)
    with pytest.raises(SyncError):GoogleApi(files,True)
    assert logging.getLogger('google_auth_oauthlib.flow').getEffectiveLevel()>=logging.WARNING


def test_pagination_includes_all_pages_before_retiring_stale(store,quote):
    files,config,api=setup(store);synchronize(store,files,api,config)
    existing=deepcopy(next(iter(api.events.values())))
    extra=deepcopy(existing);extra['id']='obsolete';extra['extendedProperties']['private']['key']='not-local';api.events['obsolete']=extra
    api.pages=[dict(items=[existing],nextPageToken='second'),dict(items=[extra])]
    result=synchronize(store,files,api,config)
    assert result['unchanged']==1 and result['removed']==1 and api.deleted=={'obsolete'}


def test_each_invoice_forecast_keeps_its_identity_on_partial_payment(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id']
    one,_=store.import_xml(xml_factory(),order);two,_=store.import_xml(xml_factory(),order)
    store.update_order(order,dict(state='A. Pedido en proceso'))
    store.save_invoice_schedule(one,[dict(due_date='13-11-2026',amount='1147.50')])
    store.save_invoice_schedule(two,[dict(due_date='30-11-2026',amount='1147.50')])
    files,config,api=setup(store);synchronize(store,files,api,config)
    due_events=[e for e in api.events.values() if e['extendedProperties']['private']['key'].startswith('invoice-due:')]
    assert len(due_events)==2 and {e['start']['date'] for e in due_events}=={'2026-11-13','2026-11-30'}
    store.add_payment(dict(invoice_id=one,order_id=order,date='25-10-2026',amount='100'))
    result=synchronize(store,files,api,config)
    assert result['updated']==1
    assert any('1,047.50' in api.events[e['id']]['description'] for e in due_events)


def test_creation_permission_denied_can_retry_after_enabling_api(store,quote):
    files,config,api=setup(store);config['calendar_id']=''
    def deny(method,path,kwargs):
        if path=='/calendars':raise ApiError(403)
    api.fail=deny
    with pytest.raises(ApiError):synchronize(store,files,api,config)
    assert not files.read()['creation_pending']
    api.fail=None;result=synchronize(store,files,api,config)
    assert result['created']==1 and files.read()['calendar_id']


def test_auto_start_only_when_enabled_and_authorized(app,store,monkeypatch):
    from financial.ui import MainWindow
    window=MainWindow(store,Path(__file__).resolve().parents[1]);controller=window.google_calendar;seen=[]
    monkeypatch.setattr(controller,'start',lambda:seen.append(True))
    controller.files.set_auto(True);controller.auto_start();assert not seen
    private_json(controller.files.token,dict(fake='test-only'))
    controller.auto_start();assert seen==[True]
    controller.files.set_auto(False);controller.auto_start();assert seen==[True]
    window.close()
