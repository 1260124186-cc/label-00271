"""
accounts URL 路由
"""
from django.urls import path

from . import views

app_name = 'accounts'

urlpatterns = [
    # 认证（无需鉴权）
    path('login/', views.LoginView.as_view(), name='login'),
    path('register/', views.RegisterView.as_view(), name='register'),
    path('token/refresh/', views.TokenRefreshAPIView.as_view(), name='token_refresh'),
    path('password-reset/request/', views.PasswordResetRequestView.as_view(), name='password_reset_request'),
    path('password-reset/confirm/', views.PasswordResetConfirmView.as_view(), name='password_reset_confirm'),

    # 当前用户
    path('me/', views.MeView.as_view(), name='me'),

    # 用户管理（仅 admin）
    path('users/', views.UserListView.as_view(), name='user_list'),
    path('users/<int:pk>/', views.UserDetailView.as_view(), name='user_detail'),
    path('users/<int:pk>/role/', views.UserRoleUpdateView.as_view(), name='user_role_update'),
]
