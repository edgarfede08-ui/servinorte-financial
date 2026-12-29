from pathlib import Path
import pytest
from financial.ui import MainWindow

@pytest.mark.parametrize('size',[(1366,768),(1280,720),(1152,648),(1024,600)])
def test_tables_keep_real_viewport_on_small_screens(app,store,size):
    window=MainWindow(store,Path(__file__).resolve().parents[1]);window.nav.setCurrentRow(9);window.show()
    for index in (3,4):
        window.analytics_tabs.setCurrentIndex(index);window.resize(*size);app.processEvents()
        target=window.annual_months if index==3 else window.tax_issues
        assert window.height()<=size[1]
        assert target.viewport().height()>=200
        assert target.verticalHeader().defaultSectionSize()==28
        assert window.monthly_summary_panel.isHidden() and window.analytics_controls.isHidden()
    window.annual_views.setCurrentIndex(1);window.analytics_tabs.setCurrentIndex(3);app.processEvents()
    assert window.annual_cases.isVisible() and window.annual_cases.viewport().height()>=200
    window.close()


def test_expandable_summaries_and_sidebar_restore(app,store):
    window=MainWindow(store,Path(__file__).resolve().parents[1]);window.nav.setCurrentRow(9)
    window.analytics_tabs.setCurrentIndex(3);window.resize(1280,720);window.show();app.processEvents()
    assert window.annual_summary_panel.body.isHidden()
    window.annual_summary_panel.toggle.click();app.processEvents()
    assert not window.annual_summary_panel.body.isHidden() and window.annual_months.viewport().height()>=200
    original=window.annual_months.viewport().width()
    window.table_space_buttons[0].click();app.processEvents()
    # El menú de Timeline es una columna de burbujas de 62 px, antes medía 205 px.
    assert window.sidebar.isHidden() and window.annual_months.viewport().width()>original+window.sidebar.width()-10
    assert all(b.text()=='Mostrar menú lateral' for b in window.table_space_buttons)
    window.table_space_buttons[0].click();app.processEvents();assert not window.sidebar.isHidden()
    window.analytics_tabs.setCurrentIndex(0);app.processEvents();assert not window.monthly_summary_panel.isHidden()
    window.close()


def test_issue_details_and_sources_remain_available(app,store):
    ident=store.ensure_tax_period('Mensual',2026,8)
    store.save_tax_declaration(ident,dict(state='Presentada',filed_date='01-09-2026',due_date='17-09-2026',due_confirmed=True,isr_due=100,iva_due=200))
    window=MainWindow(store,Path(__file__).resolve().parents[1]);window.nav.setCurrentRow(9)
    window.analytics_tabs.setCurrentIndex(4);window.resize(1280,720);window.show();app.processEvents()
    assert window.tax_issues.rowCount()>0 and window.issue_detail_panel.body.isHidden()
    window.tax_issues.selectRow(0);app.processEvents()
    assert window.tax_issue_detail.toPlainText()
    window.issue_detail_panel.toggle.click();app.processEvents()
    assert not window.issue_detail_panel.body.isHidden() and window.tax_issues.viewport().height()>=200
    window.issue_views.setCurrentIndex(1);app.processEvents()
    assert window.fiscal_warnings.isVisible() and 'Fuente:' in window.fiscal_warnings.toPlainText()
    window.close()
