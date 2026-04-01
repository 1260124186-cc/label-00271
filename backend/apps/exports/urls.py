"""
exports URL 路由
"""
from django.urls import path

from . import views

app_name = 'exports'

urlpatterns = [
    path('all-history/', views.ExportAllHistoryView.as_view(), name='export_all_history'),
    path('main-data/', views.ExportMainDataView.as_view(), name='export_main_data'),
    path('<str:task_id>/status/', views.ExportStatusView.as_view(), name='export_status'),
    path('download/<str:token>/', views.ExportDownloadView.as_view(), name='export_download'),
]
