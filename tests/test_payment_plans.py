from decimal import Decimal as D
from pathlib import Path
import zipfile
import pytest
from pypdf import PdfReader
from financial.models import Order, Payment, PaymentPlan, AdministrativeReceipt, Quote
from financial.payment_plans import schedule, WITHOUT_CFDI
from financial.fiscal import monthly

BASE=Path(__file__).resolve().parents[1]

@pytest.fixture
def sale(store,quote):
    ident=store.get(Quote,quote)['order_id']
    store.update_order(ident,dict(fiscal_mode=WITHOUT_CFDI,total='30000'))
    return ident


def pay(store,sale,amount='4000',**kwargs):
    return store.add_payment(dict(order_id=sale,date='01-09-2026',amount=amount,bank='Transferencia',**kwargs))


def test_schedule_month_end_leap_and_cents():
    rows=schedule('100','31-01-2028',3,'Mensual')
    assert [r['due_date'] for r in rows]==['2028-01-31','2028-02-29','2028-03-31']
    assert [r['amount'] for r in rows]==[D('33.34'),D('33.33'),D('33.33')]
    assert sum(r['amount'] for r in rows)==100
    assert schedule(100,'31-12-2026',2,'Mensual')[-1]['due_date']=='2027-01-31'


@pytest.mark.parametrize('frequency,dates',[
 ('Semanal',['2026-09-01','2026-09-08','2026-09-15']),
 ('Quincenal (cada 15 días)',['2026-09-01','2026-09-16','2026-10-01'])])
def test_weekly_fortnightly(frequency,dates):
    assert [r['due_date'] for r in schedule(100,'01-09-2026',3,frequency)]==dates


@pytest.mark.parametrize('kwargs',[
 dict(count=0),dict(count='1.5'),dict(count=361),dict(advance=100),dict(advance=-1),
 dict(total='.01',count=2),dict(first_date='31-02-2026'),dict(frequency='Desconocido'),
 dict(advance=20,advance_date='02-09-2026')])
def test_bad_schedule(kwargs):
    args=dict(total=100,first_date='01-09-2026',count=3,frequency='Mensual');args.update(kwargs)
    with pytest.raises(ValueError):schedule(**args)


def test_plan_does_not_change_money_until_real_abono(store,sale):
    rows=schedule(30000,'01-09-2026',6,'Mensual',6000,'01-08-2026')
    store.save_payment_plan(sale,rows,'Mensual')
    assert store.orders()[0]['received']==0 and not store.all(Payment)
    assert store.account_statement('2026-09')['rows']==[]
    first=pay(store,sale,'6000');second=pay(store,sale)
    calendar=store.payment_calendar(sale)
    assert [r['received'] for r in calendar[:3]]==[D('6000'),D('4000'),D(0)]
    assert [r['state'] for r in calendar[:3]]==['Pagada','Pagada','Vencida']
    assert store.orders()[0]['received']==10000 and store.orders()[0]['balance']==20000
    assert sum(r['balance'] for r in calendar)==20000
    assert monthly(store,'2026-09')['totals']['income']==0
    receipt=store.administrative_receipt(second)
    assert receipt['snapshot']['balance_before']=='24000.00' and receipt['snapshot']['balance_after']=='20000.00'
    assert receipt['snapshot']['received']=='10000.00'
    assert first!=second


def test_partial_overlapping_quota_and_void_reopens(store,sale):
    store.save_payment_plan(sale,schedule(30000,'01-01-2026',3,'Mensual'))
    one=pay(store,sale,'12000');pay(store,sale,'1000')
    rows=store.payment_calendar(sale)
    assert rows[0]['state']=='Pagada' and rows[1]['received']==3000
    store.void_payment(one,'Captura equivocada')
    rows=store.payment_calendar(sale)
    assert rows[0]['received']==1000 and rows[1]['received']==0
    assert store.orders()[0]['balance']==29000
    assert not store.administrative_receipt(one)['active']


def test_replacement_requires_reason_and_preserves_history(store,sale):
    rows=schedule(30000,'01-11-2026',3,'Mensual')
    old=store.save_payment_plan(sale,rows);pay(store,sale,'1500')
    with pytest.raises(ValueError,match='Motivo'):store.save_payment_plan(sale,rows)
    new=store.save_payment_plan(sale,schedule(30000,'01-12-2026',6,'Mensual'),reason='Nuevo acuerdo')
    plans=store.all(PaymentPlan)
    assert len(plans)==2 and sum(p['active'] for p in plans)==1
    assert next(p for p in plans if p['id']==old)['reason']=='Sustituido: Nuevo acuerdo'
    assert sum(r['received'] for r in store.payment_calendar(sale) if r['active'])==1500
    store.cancel_payment_plan(new,'Compra cancelada')
    assert all(r['state']=='Cancelado' for r in store.payment_calendar(sale))
    assert store.orders()[0]['received']==1500


def test_personalized_validation_atomic(store,sale):
    rows=[dict(due_date='01-11-2026',amount=15000,label='Primer abono'),dict(due_date='15-12-2026',amount=15000,label='Liquidación')]
    store.save_payment_plan(sale,rows)
    for bad in [[],rows[::-1],[{**rows[0],'amount':0},rows[1]],[rows[0]]]:
        with pytest.raises(ValueError):store.save_payment_plan(sale,bad,reason='Prueba inválida')
    assert len(store.all(PaymentPlan))==1 and store.all(PaymentPlan)[0]['active']


def test_only_explicit_without_cfdi_mode(store,quote,xml_factory):
    order=store.get(Quote,quote)['order_id']
    with pytest.raises(ValueError,match='Sin comprobante fiscal'):store.save_payment_plan(order,schedule('1147.50','01-11-2026',3,'Mensual'))
    ordinary=pay(store,order,'100')
    with pytest.raises(ValueError):store.administrative_receipt(ordinary)
    inv,_=store.import_xml(xml_factory(),order_id=order)
    with pytest.raises(ValueError,match='facturas'):store.update_order(order,dict(fiscal_mode=WITHOUT_CFDI))
    assert not store.payment_plan_eligible(order)


def test_invoice_link_requires_changing_mode_first(store,sale,xml_factory):
    store.save_payment_plan(sale,schedule(30000,'01-11-2026',3,'Mensual'))
    p=pay(store,sale)
    path=xml_factory()
    with pytest.raises(ValueError,match='marcada'):store.import_xml(path,order_id=sale)
    inv,_=store.import_xml(path)
    with pytest.raises(ValueError,match='marcada'):store.link_invoice(inv,sale)
    store.update_order(sale,dict(fiscal_mode='Con comprobante fiscal'))
    assert not store.payment_plan_eligible(sale) and all(not r['active'] for r in store.payment_calendar(sale))
    store.link_invoice(inv,sale)
    assert store.administrative_receipt(p)['snapshot']['amount']=='4000.00'
    # No recibos nuevos para abonos con factura o modalidad fiscal.
    with pytest.raises(ValueError):pay(store,sale,'1') # factura menor que los cobros previos


def test_receipt_snapshot_immutable_and_reprint_idempotent(store,sale,tmp_path):
    one=pay(store,sale,'6000');original=store.administrative_receipt(one)
    pay(store,sale,'4000')
    store.update_order(sale,dict(concept='Descripción actualizada'))
    path=store.administrative_receipt_pdf(one,BASE/'assets')
    text='\n'.join(p.extract_text() for p in PdfReader(path).pages)
    assert 'SIN EFECTOS FISCALES' in text and '24,000.00' in text and '01-09-2026' in text
    assert 'Descripción actualizada' not in text
    store.administrative_receipt_pdf(one,BASE/'assets')
    assert store.administrative_receipt(one)==original and len(store.all(Payment))==2
    assert len(store.all(AdministrativeReceipt))==2
    store.void_payment(one,'Duplicado de captura')
    void=store.administrative_receipt_pdf(one,BASE/'assets')
    assert void!=path and path.exists() and 'ANULADO' in PdfReader(void).pages[0].extract_text()
    backup=tmp_path/'backup.zip';store.backup(backup)
    with zipfile.ZipFile(backup) as z:assert 'data/recibos/'+void.name in z.namelist()


def test_bank_required_overpayment_future_and_bad_proof_atomic(store,sale,tmp_path):
    for bad in [dict(bank=''),dict(amount=30001),dict(date='31-12-2099')]:
        data=dict(order_id=sale,date='01-09-2026',amount=100,bank='Efectivo');data.update(bad)
        with pytest.raises(ValueError):store.add_payment(data)
    bad=tmp_path/'bad.pdf';bad.write_text('invalid')
    with pytest.raises(ValueError):store.add_payment(dict(order_id=sale,date='01-09-2026',amount=100,bank='Efectivo'),bad)
    assert not store.all(Payment) and not store.all(AdministrativeReceipt)


def test_changes_are_diagnosed_and_cancelled_operations_stop_new_abonos(store,sale):
    store.save_payment_plan(sale,schedule(30000,'01-01-2026',3,'Mensual'))
    store.update_order(sale,dict(total=31000))
    assert any('total cambió' in r[2] for r in store.payment_plan_diagnostics())
    store.update_order(sale,dict(state='D. Cotización cancelada'))
    assert all(not r['active'] for r in store.payment_calendar(sale))
    with pytest.raises(ValueError,match='cancelada'):pay(store,sale)


def test_calendar_dialog_custom_dates_and_stale_preview(app,store,sale):
    from financial.payment_plan_ui import PaymentPlanDialog
    dialog=PaymentPlanDialog(None,store,store.orders()[0])
    dialog.count.setValue(3);dialog.save()
    assert 'vista previa' in dialog.error.text() and not store.all(PaymentPlan)
    dialog.preview()
    dialog.rows.item(0,0).setText('01-01-2027')
    dialog.rows.item(1,0).setText('03-02-2027')
    dialog.rows.item(2,0).setText('07-03-2027')
    dialog.save()
    assert dialog.plan_id and store.all(PaymentPlan)[0]['frequency']=='Personalizado'
    assert store.payment_calendar(sale)[0]['due_date']=='2027-01-01'
    dialog.close()


def test_mode_selector_receipt_button_and_calendar_view(app,store,sale):
    from financial.ui import MainWindow,QuoteDialog
    pay(store,sale,'6000')
    store.save_payment_plan(sale,schedule(30000,'01-09-2026',6,'Mensual',6000,'01-08-2026'))
    window=MainWindow(store,BASE);window.nav.setCurrentRow(8);window.resize(1024,600);window.show();app.processEvents()
    assert window.receipt_pdf_button.isEnabled()
    window.payment_tabs.setCurrentIndex(1);app.processEvents()
    assert window.calendar.rowCount()==7 and window.calendar.viewport().height()>=160
    assert window.height()==600
    window.calendar_state.setCurrentText('Vencida');assert window.calendar.rowCount()>=1
    window.receipt_search.setText('no existe');assert window.calendar.rowCount()==0
    window.receipt_search.clear()
    dialog=QuoteDialog(window,store);assert dialog.fiscal_mode.currentText()=='Por definir'
    assert dialog.fiscal_mode.findText(WITHOUT_CFDI)>=0
    dialog.close();window.close()


def test_concurrent_abonos_cannot_exceed_order_total(store,sale):
    from concurrent.futures import ThreadPoolExecutor
    def attempt(_):
        try: return pay(store,sale,'20000')
        except ValueError: return None
    with ThreadPoolExecutor(max_workers=2) as pool: result=list(pool.map(attempt,range(2)))
    assert sum(r is not None for r in result)==1
    assert store.orders()[0]['received']==20000 and len(store.all(AdministrativeReceipt))==1


def test_additive_migration_preserves_previous_rows(store,quote):
    import sqlite3
    from financial.service import Store
    path=store.dbpath;directory=store.directory
    before=store.get(Quote,quote)
    store.engine.dispose()
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE installments');db.execute('DROP TABLE payment_plans');db.execute('DROP TABLE administrative_receipts')
        db.execute('ALTER TABLE orders DROP COLUMN fiscal_mode')
    migrated=Store(directory)
    assert migrated.get(Quote,quote)==before
    assert migrated.orders()[0]['fiscal_mode']=='Por definir'
    migrated.engine.dispose()
    again=Store(directory)
    assert again.get(Quote,quote)==before and not again.all(PaymentPlan)
    again.engine.dispose()


def test_folio_import_guard_including_existing_xml(store,sale,xml_factory):
    from financial.library import inspect_files
    path=xml_factory();bundle=inspect_files([path])['groups'][0]
    with pytest.raises(ValueError,match='marcada'):store.import_bundle(bundle,order_id=sale)
    inv,_=store.import_xml(path)
    # Un folio ya importado tampoco permite eludir la modalidad de la operación.
    with pytest.raises(ValueError,match='marcada'):store.import_bundle(bundle,order_id=sale)
