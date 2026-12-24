"""نقشه‌ی URL گزارش‌ها + API + لینک عمومی."""
from django.urls import path

from . import views

app_name = 'reports'

urlpatterns = [
    path('', views.ReportListView.as_view(), name='list'),
    path('add/', views.ReportCreateView.as_view(), name='add'),
    path('<int:pk>/', views.ReportDetailView.as_view(), name='detail'),
    path('<int:pk>/preview/', views.ReportPreviewView.as_view(), name='preview'),

    # API
    path('api/<int:pk>/pull-tasks/', views.pull_tasks, name='pull_tasks'),
    path('api/<int:pk>/items/', views.add_items, name='add_items'),
    path('api/<int:pk>/manual/', views.add_manual, name='add_manual'),
    path('api/<int:pk>/reorder/', views.reorder, name='reorder'),
    path('api/<int:pk>/save-all/', views.save_all, name='save_all'),
    path('api/<int:pk>/update/', views.report_update, name='update'),
    path('api/<int:pk>/upload-image/', views.upload_image, name='upload_image'),
    path('api/<int:pk>/receipt/', views.report_receipt, name='receipt'),
    path('api/items/<int:pk>/', views.item_edit, name='item_edit'),
    path('api/<int:pk>/delete/', views.report_delete, name='delete'),
    # سکشن‌های سفارشی + کلماتِ کلیدی
    path('api/<int:pk>/sections/', views.section_add, name='section_add'),
    path('api/sections/<int:pk>/', views.section_edit, name='section_edit'),
    path('api/<int:pk>/keywords/', views.keyword_add, name='keyword_add'),
    path('api/<int:pk>/keywords/pick/', views.keyword_pick, name='keyword_pick'),
    path('api/<int:pk>/keywords/refresh/', views.keyword_refresh, name='keyword_refresh'),
    path('api/<int:pk>/keywords/reorder/', views.keyword_reorder, name='keyword_reorder'),
    path('api/keywords/<int:pk>/', views.keyword_edit, name='keyword_edit'),
]
