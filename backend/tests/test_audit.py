"""
审计日志测试
"""
import pytest
from django.urls import reverse

from apps.audit.models import AuditLog


@pytest.mark.django_db
class TestAuditLog:

    def test_login_failure_creates_audit_log(self, api_client):
        """登录失败应产生审计日志"""
        from django.contrib.auth import get_user_model
        User = get_user_model()
        User.objects.create_user(
            username='audituser', password='Audit@12345678',
            email='audit@test.com',
        )
        url = reverse('accounts:login')
        api_client.post(url, {
            'username': 'audituser',
            'password': 'WrongPassword',
        }, format='json')

        logs = AuditLog.objects.filter(action='login_failed')
        assert logs.exists()

    def test_login_success_creates_audit_log(self, api_client):
        """登录成功应产生审计日志"""
        from django.contrib.auth import get_user_model
        User = get_user_model()
        User.objects.create_user(
            username='audituser2', password='Audit@12345678',
            email='audit2@test.com',
        )
        url = reverse('accounts:login')
        api_client.post(url, {
            'username': 'audituser2',
            'password': 'Audit@12345678',
        }, format='json')

        logs = AuditLog.objects.filter(action='login_success')
        assert logs.exists()

    def test_audit_log_no_sensitive_data(self, api_client):
        """审计日志中不应包含明文密码"""
        from django.contrib.auth import get_user_model
        User = get_user_model()
        User.objects.create_user(
            username='audituser3', password='Secret@12345678',
            email='audit3@test.com',
        )
        url = reverse('accounts:login')
        api_client.post(url, {
            'username': 'audituser3',
            'password': 'Secret@12345678',
        }, format='json')

        for log in AuditLog.objects.all():
            assert 'Secret@12345678' not in log.request_summary
            assert 'password' not in log.request_summary or '***' in log.request_summary
