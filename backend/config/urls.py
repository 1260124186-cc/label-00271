"""
URL Configuration — 主路由
包含 API 路由 + Swagger/ReDoc 文档路由 + 监控路由
"""
from django.urls import path, include
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

from apps.common.views import HealthCheckView, MetricsView, SecurityScanView, SecurityScanHistoryView

urlpatterns = [
    # ---- API 路由 ----
    path('api/accounts/', include('apps.accounts.urls')),
    path('api/data/', include('apps.data.urls')),
    path('api/reports/', include('apps.reports.urls')),
    path('api/exports/', include('apps.exports.urls')),
    path('api/audit-logs/', include('apps.audit.urls')),

    # ---- 监控路由 ----
    path('api/health/', HealthCheckView.as_view(), name='health-check'),
    path('api/metrics/', MetricsView.as_view(), name='metrics'),
    path('api/security-scan/', SecurityScanView.as_view(), name='security-scan'),
    path('api/security-scan/history/', SecurityScanHistoryView.as_view(), name='security-scan-history'),

    # ---- API 文档 ----
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
]
