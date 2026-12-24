"""نقشه‌ی URL حسابداری + API."""
from django.urls import path

from . import views

app_name = 'finance'

urlpatterns = [
    path('', views.FinanceDashboardView.as_view(), name='dashboard'),
    path('transactions/', views.TransactionListView.as_view(), name='transactions'),
    path('banks/', views.BankListView.as_view(), name='banks'),
    path('import/', views.ImportView.as_view(), name='import'),
    path('payroll/', views.PayrollMonthView.as_view(), name='payroll'),
    path('payroll/all/', views.PayrollListView.as_view(), name='payroll_all'),
    path('payroll/person/<int:pk>/', views.PayrollPersonView.as_view(), name='payroll_person'),
    path('projects/', views.ProjectAccountsView.as_view(), name='project_accounts'),
    path('projects/<int:pk>/', views.ProjectAccountView.as_view(), name='project_account'),
    path('checks/', views.ChecksView.as_view(), name='checks'),
    path('history/', views.TxHistoryView.as_view(), name='history'),
    path('report/detail/', views.report_detail, name='report_detail'),
    path('api/tx/restore/', views.tx_restore, name='tx_restore'),
    path('payroll/new/', views.PayrollFormView.as_view(), name='payroll_new'),
    path('payroll/<int:pk>/', views.PayrollFormView.as_view(), name='payroll_edit_page'),
    path('ledger/', views.LedgerView.as_view(), name='ledger'),
    path('invoices/', views.InvoiceListView.as_view(), name='invoices'),
    path('notes/', views.FinanceNotesView.as_view(), name='notes'),
    path('invoices/new/', views.InvoiceFormView.as_view(), name='invoice_new'),
    path('invoices/<int:pk>/', views.InvoiceFormView.as_view(), name='invoice_edit_page'),

    # API
    path('api/banks/', views.bank_create, name='bank_create'),
    path('api/banks/<int:pk>/', views.bank_edit, name='bank_edit'),
    path('api/categories/', views.category_create, name='category_create'),
    path('api/categories/<int:pk>/', views.category_edit, name='category_edit'),
    path('api/tx/<int:pk>/', views.tx_edit, name='tx_edit'),
    path('api/tx/<int:pk>/info/', views.tx_info, name='tx_info'),
    path('api/tx/<int:pk>/split/', views.tx_split, name='tx_split'),
    path('api/tx/bulk/', views.tx_bulk, name='tx_bulk'),
    path('api/tx/apply-suggestions/', views.tx_apply_suggestions, name='tx_apply_suggestions'),
    path('api/tx/rereview/', views.tx_rereview, name='tx_rereview'),
    path('api/import/preview/', views.import_preview, name='import_preview'),
    path('api/import/confirm/', views.import_confirm, name='import_confirm'),
    path('api/payroll/', views.payroll_create, name='payroll_create'),
    path('api/payroll/copy-month/', views.payroll_copy_month, name='payroll_copy_month'),
    path('api/payroll/<int:pk>/', views.payroll_edit, name='payroll_edit'),
    path('api/invoices/', views.invoice_create, name='invoice_create'),
    path('api/invoices/<int:pk>/', views.invoice_edit, name='invoice_edit'),
    path('api/invoices/<int:pk>/data/', views.invoice_data, name='invoice_data'),
    path('api/project-ledger/', views.project_ledger_api, name='project_ledger'),
    path('api/notes/', views.note_create, name='note_create'),
    path('api/notes/<int:pk>/', views.note_edit, name='note_edit'),
]
