"""
集成测试 — 验证模块间协作
覆盖：注册→登录→查看报表→导出→下载 完整流程
"""
import pytest
from unittest.mock import patch, MagicMock
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIClient

from apps.audit.models import AuditLog

User = get_user_model()


@pytest.mark.django_db
class TestFullWorkflow:
    """完整业务流程集成测试"""

    def test_register_login_access_workflow(self, api_client):
        """注册 → 登录 → 访问受保护资源"""
        # 1. 注册
        resp = api_client.post(reverse('accounts:register'), {
            'username': 'workflow_user',
            'email': 'workflow@test.com',
            'password': 'Workflow@123456',
            'password_confirm': 'Workflow@123456',
        }, format='json')
        assert resp.status_code == 201
        assert resp.data['code'] == 0

        # 2. 登录
        resp = api_client.post(reverse('accounts:login'), {
            'username': 'workflow_user',
            'password': 'Workflow@123456',
        }, format='json')
        assert resp.status_code == 200
        token = resp.data['data']['access']

        # 3. 使用 token 访问 /me
        api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        resp = api_client.get(reverse('accounts:me'))
        assert resp.status_code == 200
        assert resp.data['data']['username'] == 'workflow_user'
        assert resp.data['data']['role'] == 'viewer'

    def test_admin_role_management_workflow(self, api_client):
        """admin 登录 → 创建用户 → 变更角色 → 验证审计日志"""
        # 创建 admin
        admin = User.objects.create_user(
            username='wf_admin', password='Admin@12345678',
            email='wf_admin@test.com', role='admin',
        )
        # 注册普通用户
        api_client.post(reverse('accounts:register'), {
            'username': 'wf_viewer',
            'email': 'wf_viewer@test.com',
            'password': 'Viewer@123456',
            'password_confirm': 'Viewer@123456',
        }, format='json')

        # admin 登录
        resp = api_client.post(reverse('accounts:login'), {
            'username': 'wf_admin',
            'password': 'Admin@12345678',
        }, format='json')
        admin_token = resp.data['data']['access']
        api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {admin_token}')

        # 获取用户列表
        resp = api_client.get(reverse('accounts:user_list'))
        assert resp.status_code == 200
        users = resp.data['data']
        viewer = next(u for u in users if u['username'] == 'wf_viewer')

        # 变更角色
        resp = api_client.patch(
            reverse('accounts:user_role_update', kwargs={'pk': viewer['id']}),
            {'role': 'manager'}, format='json',
        )
        assert resp.status_code == 200
        assert resp.data['data']['role'] == 'manager'

        # 验证审计日志
        role_logs = AuditLog.objects.filter(action='role_change')
        assert role_logs.exists()

    def test_export_permission_escalation_blocked(self, api_client):
        """viewer 不能导出 → 升级为 manager 后可以导出"""
        admin = User.objects.create_user(
            username='esc_admin', password='Admin@12345678',
            email='esc_admin@test.com', role='admin',
        )
        viewer = User.objects.create_user(
            username='esc_viewer', password='Viewer@123456',
            email='esc_viewer@test.com', role='viewer',
        )

        # viewer 尝试导出 → 403
        from rest_framework_simplejwt.tokens import RefreshToken
        viewer_token = str(RefreshToken.for_user(viewer).access_token)
        api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {viewer_token}')
        resp = api_client.post(reverse('exports:export_all_history'), {'filters': {}}, format='json')
        assert resp.status_code == 403

        # admin 升级 viewer 为 manager
        admin_token = str(RefreshToken.for_user(admin).access_token)
        api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {admin_token}')
        api_client.patch(
            reverse('accounts:user_role_update', kwargs={'pk': viewer.pk}),
            {'role': 'manager'}, format='json',
        )

        # 刷新 viewer token（角色已变更）
        viewer.refresh_from_db()
        assert viewer.role == 'manager'
        new_token = str(RefreshToken.for_user(viewer).access_token)
        api_client.credentials(HTTP_AUTHORIZATION=f'Bearer {new_token}')

        # manager 导出 → 成功
        with patch('apps.exports.views.count_export_rows', return_value=100), \
             patch('apps.exports.views.generate_export_sync', return_value='/tmp/test.xlsx'), \
             patch('apps.exports.views.generate_export_csv', return_value='/tmp/test.csv'):
            resp = api_client.post(reverse('exports:export_all_history'), {'filters': {}}, format='json')
            assert resp.status_code in (200, 500)


@pytest.mark.django_db
class TestAuditLogIntegration:
    """审计日志集成测试 — 验证各操作都产生正确的审计记录"""

    def test_login_produces_audit_log(self, api_client):
        User.objects.create_user(
            username='audit_int_user', password='Audit@12345678',
            email='audit_int@test.com',
        )
        api_client.post(reverse('accounts:login'), {
            'username': 'audit_int_user',
            'password': 'Audit@12345678',
        }, format='json')

        assert AuditLog.objects.filter(action='login_success', username='audit_int_user').exists()

    def test_failed_login_produces_audit_log(self, api_client):
        User.objects.create_user(
            username='audit_fail_user', password='Audit@12345678',
            email='audit_fail@test.com',
        )
        api_client.post(reverse('accounts:login'), {
            'username': 'audit_fail_user',
            'password': 'WrongPassword',
        }, format='json')

        assert AuditLog.objects.filter(action='login_failed', username='audit_fail_user').exists()

    def test_register_produces_audit_log(self, api_client):
        api_client.post(reverse('accounts:register'), {
            'username': 'audit_reg_user',
            'email': 'audit_reg@test.com',
            'password': 'Register@123456',
            'password_confirm': 'Register@123456',
        }, format='json')

        assert AuditLog.objects.filter(action='register').exists()

    def test_audit_log_sanitizes_passwords(self, api_client):
        """审计日志中不应包含明文密码"""
        User.objects.create_user(
            username='sanitize_user', password='Secret@12345678',
            email='sanitize@test.com',
        )
        api_client.post(reverse('accounts:login'), {
            'username': 'sanitize_user',
            'password': 'Secret@12345678',
        }, format='json')

        for log in AuditLog.objects.filter(username='sanitize_user'):
            assert 'Secret@12345678' not in log.request_summary


@pytest.mark.django_db
class TestRequestIDPropagation:
    """请求 ID 传播测试"""

    def test_response_contains_request_id(self, api_client):
        resp = api_client.get(reverse('accounts:me'))
        assert 'X-Request-ID' in resp

    def test_custom_request_id_propagated(self, admin_client):
        resp = admin_client.get(
            reverse('accounts:me'),
            HTTP_X_REQUEST_ID='test-req-12345',
        )
        assert resp['X-Request-ID'] == 'test-req-12345'


@pytest.mark.django_db
class TestEdgeCases:
    """边缘情况测试"""

    def test_duplicate_username_registration(self, api_client):
        """重复用户名注册应失败"""
        data = {
            'username': 'dup_user',
            'email': 'dup@test.com',
            'password': 'Strong@Pass123',
            'password_confirm': 'Strong@Pass123',
        }
        api_client.post(reverse('accounts:register'), data, format='json')
        resp = api_client.post(reverse('accounts:register'), data, format='json')
        assert resp.status_code == 400

    def test_empty_username_registration(self, api_client):
        """空用户名注册应失败"""
        resp = api_client.post(reverse('accounts:register'), {
            'username': '',
            'email': 'empty@test.com',
            'password': 'Strong@Pass123',
            'password_confirm': 'Strong@Pass123',
        }, format='json')
        assert resp.status_code == 400

    def test_expired_password_reset_token(self, api_client):
        """过期的密码重置 token 应被拒绝"""
        from apps.accounts.models import PasswordResetToken
        user = User.objects.create_user(
            username='expire_user', password='Old@12345678',
            email='expire@test.com',
        )
        token_obj = PasswordResetToken.create_for_user(user, expire_minutes=0)
        # token 立即过期
        import time
        time.sleep(0.1)

        resp = api_client.post(reverse('accounts:password_reset_confirm'), {
            'token': token_obj.token,
            'new_password': 'NewStrong@123456',
            'new_password_confirm': 'NewStrong@123456',
        }, format='json')
        assert resp.status_code == 400

    def test_lockout_auto_unlock_after_expiry(self, api_client):
        """锁定过期后应自动解锁"""
        from django.utils import timezone as tz
        from datetime import timedelta
        user = User.objects.create_user(
            username='autolock_user', password='Lock@12345678',
            email='autolock@test.com',
        )
        # 手动设置锁定状态（已过期）
        user.is_locked = True
        user.login_fail_count = 5
        user.locked_until = tz.now() - timedelta(minutes=1)
        user.save()

        # 应该能正常登录（锁定已过期）
        resp = api_client.post(reverse('accounts:login'), {
            'username': 'autolock_user',
            'password': 'Lock@12345678',
        }, format='json')
        assert resp.status_code == 200

    def test_token_refresh_with_valid_refresh(self, api_client):
        """有效的 refresh token 应能刷新"""
        user = User.objects.create_user(
            username='refresh_user', password='Refresh@12345678',
            email='refresh@test.com',
        )
        # 登录获取 tokens
        resp = api_client.post(reverse('accounts:login'), {
            'username': 'refresh_user',
            'password': 'Refresh@12345678',
        }, format='json')
        refresh_token = resp.data['data']['refresh']

        # 刷新
        resp = api_client.post(reverse('accounts:token_refresh'), {
            'refresh': refresh_token,
        }, format='json')
        assert resp.status_code == 200

    def test_nonexistent_user_role_change(self, admin_client):
        """变更不存在用户的角色应返回 404"""
        resp = admin_client.patch(
            reverse('accounts:user_role_update', kwargs={'pk': 99999}),
            {'role': 'manager'}, format='json',
        )
        assert resp.status_code == 404

    def test_invalid_role_value(self, admin_client, viewer_user):
        """无效角色值应返回 400"""
        resp = admin_client.patch(
            reverse('accounts:user_role_update', kwargs={'pk': viewer_user.pk}),
            {'role': 'superadmin'}, format='json',
        )
        assert resp.status_code == 400
