"""نقشه‌ی URL بخش سئو — `/seo/api/...`."""
from django.urls import path

from . import api, views

app_name = 'seo'

urlpatterns = [
    path('projects/<int:pk>/keywords/', views.keywords_tab, name='keywords_tab'),
    path('projects/<int:pk>/page/', views.page_detail, name='page_detail'),
    path('keywords/<int:pk>/', views.keyword_detail, name='keyword_detail'),
    path('extension/', views.extension_page, name='extension'),
    path('extension/download/', views.extension_download, name='extension_download'),
    path('extension/reset/', views.extension_reset, name='extension_reset'),
    path('api/keywords/bulk/', api.keyword_bulk, name='keyword_bulk'),
    path('api/ext/queue/', api.ext_queue, name='ext_queue'),
    path('api/keywords/', api.keyword_add, name='keyword_add'),
    path('api/keywords/<int:pk>/', api.keyword_edit, name='keyword_edit'),
    path('api/keywords/<int:pk>/history/', api.keyword_history, name='keyword_history'),
    path('api/pages/rename/', api.page_rename, name='page_rename'),
    path('api/pages/star/', api.page_star, name='page_star'),
    path('api/tracked-domains/', api.tracked_domains, name='tracked_domains'),
    path('api/rank-ingest/', api.rank_ingest, name='rank_ingest'),
]
