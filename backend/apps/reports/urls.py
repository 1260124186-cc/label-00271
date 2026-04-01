"""
reports URL 路由
"""
from django.urls import path

from . import views

app_name = 'reports'

urlpatterns = [
    # 卡片
    path('cards/', views.ReportCardsView.as_view(), name='cards'),
    # 图表
    path('charts/daily-new-anchors/', views.DailyNewAnchorsChartView.as_view(), name='chart_daily_new'),
    path('charts/daily-collected-anchors/', views.DailyCollectedAnchorsChartView.as_view(), name='chart_daily_collected'),
    path('charts/daily-heat-rank/', views.DailyHeatRankChartView.as_view(), name='chart_heat_rank'),
    path('charts/status-distribution/', views.StatusDistributionChartView.as_view(), name='chart_status_dist'),
]
