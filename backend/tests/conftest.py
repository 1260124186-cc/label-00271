"""
conftest — 测试公共 fixtures
测试环境使用 SQLite 内存库，无需 MySQL。
"""
import os
os.environ.setdefault('USE_SQLITE_FOR_TEST', '1')

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()

# 测试环境放宽限流，避免测试间互相干扰
TEST_THROTTLE_RATES = {
    'login': '1000/min',
    'password_reset': '1000/hour',
    'export': '1000/hour',
    'report': '1000/min',
}


@pytest.fixture(autouse=True)
def _relax_throttle(settings):
    """所有测试自动放宽限流并清理 throttle 缓存"""
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        'DEFAULT_THROTTLE_RATES': TEST_THROTTLE_RATES,
    }
    from rest_framework.throttling import SimpleRateThrottle, ScopedRateThrottle
    if hasattr(SimpleRateThrottle, 'cache'):
        try:
            SimpleRateThrottle.cache.clear()
        except Exception:
            pass
    ScopedRateThrottle.THROTTLE_RATES = TEST_THROTTLE_RATES


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def admin_user(db):
    return User.objects.create_user(
        username='test_admin', password='Admin@12345678',
        email='admin@test.com', role='admin',
    )


@pytest.fixture
def manager_user(db):
    return User.objects.create_user(
        username='test_manager', password='Manager@12345678',
        email='manager@test.com', role='manager',
    )


@pytest.fixture
def viewer_user(db):
    return User.objects.create_user(
        username='test_viewer', password='Viewer@12345678',
        email='viewer@test.com', role='viewer',
    )


def get_auth_header(user):
    """生成 JWT Authorization header"""
    refresh = RefreshToken.for_user(user)
    return {'HTTP_AUTHORIZATION': f'Bearer {refresh.access_token}'}


@pytest.fixture
def admin_client(api_client, admin_user):
    api_client.credentials(**get_auth_header(admin_user))
    return api_client


@pytest.fixture
def manager_client(db):
    """独立的 manager client（不共享 api_client 实例）"""
    user = User.objects.create_user(
        username='test_manager_c', password='Manager@12345678',
        email='manager_c@test.com', role='manager',
    )
    client = APIClient()
    client.credentials(**get_auth_header(user))
    client._user = user
    return client


@pytest.fixture
def viewer_client(api_client, viewer_user):
    api_client.credentials(**get_auth_header(viewer_user))
    return api_client
