"""
data URL 路由
"""
from django.urls import path

from . import views

app_name = 'data'

urlpatterns = [
    path('all-history/', views.AllHistoryDataListView.as_view(), name='all_history_list'),
    path('main/', views.MainDataListView.as_view(), name='main_data_list'),
]
