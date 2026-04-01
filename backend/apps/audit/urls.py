"""审计日志 URL 配置"""
from django.urls import path

from .views import AuditLogListView, AuditLogStatsView

urlpatterns = [
    path('', AuditLogListView.as_view(), name='audit-log-list'),
    path('stats/', AuditLogStatsView.as_view(), name='audit-log-stats'),
]
