"""
审计日志完整覆盖 + 安全扫描增强 测试用例

覆盖：
    1. 审计日志装饰器覆盖范围验证
    2. AUDIT_PATTERNS 路径匹配扩展验证
    3. AuditLog ACTION_CHOICES 完整性
    4. 审计日志查询接口（列表 + 统计）
    5. 安全扫描结果持久化
    6. 定时安全扫描 Celery 任务
"""
import re
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.test import RequestFactory
from django.utils import timezone

from apps.audit.middleware import AUDIT_PATTERNS
from apps.audit.models import AuditLog


# ============================================================
# AuditLog ACTION_CHOICES 完整性测试
# ============================================================

class TestAuditLogActionChoices:
    """验证 ACTION_CHOICES 覆盖所有需要审计的动作"""

    def test_auth_actions_exist(self):
        """认证相关动作应存在"""
        actions = {c[0] for c in AuditLog.ACTION_CHOICES}
        assert 'login_success' in actions
        assert 'login_failed' in actions
        assert 'register' in actions
        assert 'token_refresh' in actions

    def test_password_actions_exist(self):
        """密码相关动作应存在"""
        actions = {c[0] for c in AuditLog.ACTION_CHOICES}
        assert 'password_reset_request' in actions
        assert 'password_reset_done' in actions

    def test_user_management_actions_exist(self):
        """用户管理动作应存在"""
        actions = {c[0] for c in AuditLog.ACTION_CHOICES}
        assert 'user_create' in actions
        assert 'user_update' in actions
        assert 'user_delete' in actions
        assert 'role_change' in actions

    def test_data_actions_exist(self):
        """数据操作动作应存在"""
        actions = {c[0] for c in AuditLog.ACTION_CHOICES}
        assert 'sensitive_query' in actions
        assert 'report_view' in actions

    def test_export_actions_exist(self):
        """导出动作应存在"""
        actions = {c[0] for c in AuditLog.ACTION_CHOICES}
        assert 'export_request' in actions
        assert 'export_download' in actions

    def test_security_actions_exist(self):
        """安全和监控动作应存在"""
        actions = {c[0] for c in AuditLog.ACTION_CHOICES}
        assert 'security_scan' in actions
        assert 'metrics_view' in actions
        assert 'audit_query' in actions


# ============================================================
# AUDIT_PATTERNS 路径匹配测试
# ============================================================

class TestAuditPatterns:
    """验证 AUDIT_PATTERNS 覆盖所有关键路径"""

    def _match(self, path):
        """模拟中间件的路径匹配逻辑"""
        for pattern, action in AUDIT_PATTERNS:
            if pattern.search(path):
                return action
        return None

    def test_login_path(self):
        assert self._match('/api/accounts/login/') == 'login_success'

    def test_register_path(self):
        assert self._match('/api/accounts/register/') == 'register'

    def test_password_reset_request_path(self):
        assert self._match('/api/accounts/password-reset/request/') == 'password_reset_request'

    def test_password_reset_confirm_path(self):
        assert self._match('/api/accounts/password-reset/confirm/') == 'password_reset_done'

    def test_token_refresh_path(self):
        assert self._match('/api/accounts/token/refresh/') == 'token_refresh'

    def test_role_change_path(self):
        """角色变更路径应优先于用户更新"""
        assert self._match('/api/accounts/users/5/role/') == 'role_change'

    def test_user_update_path(self):
        assert self._match('/api/accounts/users/') == 'user_update'

    def test_export_download_path(self):
        """下载路径应优先于导出请求"""
        assert self._match('/api/exports/download/abc123/') == 'export_download'

    def test_export_request_path(self):
        assert self._match('/api/exports/all-history/') == 'export_request'

    def test_report_path(self):
        assert self._match('/api/reports/cards/') == 'report_view'
        assert self._match('/api/reports/charts/daily-new-anchors/') == 'report_view'

    def test_data_query_path(self):
        assert self._match('/api/data/all-history/') == 'sensitive_query'

    def test_security_scan_path(self):
        assert self._match('/api/security-scan/') == 'security_scan'

    def test_metrics_path(self):
        assert self._match('/api/metrics/') == 'metrics_view'

    def test_audit_logs_path(self):
        assert self._match('/api/audit-logs/') == 'audit_query'

    def test_health_not_audited(self):
        """健康检查不应被审计"""
        assert self._match('/api/health/') is None

    def test_docs_not_audited(self):
        """API 文档不应被审计"""
        assert self._match('/api/docs/') is None


# ============================================================
# 审计日志查询接口测试
# ============================================================

@pytest.mark.django_db
class TestAuditLogListView:
    """审计日志列表接口测试"""

    def test_admin_can_query(self, admin_client):
        """admin 可以查询审计日志"""
        AuditLog.objects.create(
            username='testuser', ip_address='127.0.0.1',
            action='login_success', result='success',
        )
        resp = admin_client.get('/api/audit-logs/')
        assert resp.status_code == 200
        data = resp.json()['data']
        assert data['total'] >= 1
        assert len(data['results']) >= 1

    def test_viewer_denied(self, api_client):
        """非 admin 被拒绝"""
        resp = api_client.get('/api/audit-logs/')
        assert resp.status_code == 403

    def test_filter_by_action(self, admin_client):
        """按动作类型筛选"""
        AuditLog.objects.create(
            username='u1', ip_address='1.1.1.1',
            action='login_success', result='success',
        )
        AuditLog.objects.create(
            username='u2', ip_address='2.2.2.2',
            action='export_request', result='success',
        )
        resp = admin_client.get('/api/audit-logs/?action=login_success')
        data = resp.json()['data']
        for r in data['results']:
            assert r['action'] == 'login_success'

    def test_filter_by_username(self, admin_client):
        """按用户名模糊筛选"""
        AuditLog.objects.create(
            username='alice_test', ip_address='1.1.1.1',
            action='login_success', result='success',
        )
        resp = admin_client.get('/api/audit-logs/?username=alice')
        data = resp.json()['data']
        assert data['total'] >= 1

    def test_filter_by_result(self, admin_client):
        """按结果筛选"""
        AuditLog.objects.create(
            username='u1', ip_address='1.1.1.1',
            action='login_failed', result='failure',
        )
        resp = admin_client.get('/api/audit-logs/?result=failure')
        data = resp.json()['data']
        for r in data['results']:
            assert r['result'] == 'failure'

    def test_pagination(self, admin_client):
        """分页功能"""
        for i in range(5):
            AuditLog.objects.create(
                username=f'u{i}', ip_address='1.1.1.1',
                action='login_success', result='success',
            )
        resp = admin_client.get('/api/audit-logs/?page=1&page_size=2')
        data = resp.json()['data']
        assert data['page_size'] == 2
        assert len(data['results']) == 2


@pytest.mark.django_db
class TestAuditLogStatsView:
    """审计日志统计接口测试"""

    def test_stats_response_structure(self, admin_client):
        """统计响应结构正确"""
        AuditLog.objects.create(
            username='u1', ip_address='1.1.1.1',
            action='login_success', result='success',
        )
        resp = admin_client.get('/api/audit-logs/stats/')
        assert resp.status_code == 200
        data = resp.json()['data']
        assert 'by_action' in data
        assert 'by_result' in data
        assert 'daily_trend' in data
        assert 'top_users' in data


# ============================================================
# 安全扫描持久化测试
# ============================================================

@pytest.mark.django_db
class TestSecurityScanPersistence:
    """安全扫描结果持久化测试"""

    def test_scan_result_created(self):
        """扫描结果应被持久化"""
        from apps.common.models import SecurityScanResult
        SecurityScanResult.objects.create(
            trigger='manual',
            overall_status='pass',
            critical_count=0,
            high_count=0,
            total_findings=3,
            result_json={'overall_status': 'pass'},
        )
        assert SecurityScanResult.objects.count() == 1

    def test_scan_history_view(self, admin_client):
        """扫描历史接口返回正确数据"""
        from apps.common.models import SecurityScanResult
        SecurityScanResult.objects.create(
            trigger='scheduled',
            overall_status='warning',
            high_count=2,
            total_findings=5,
            result_json={},
        )
        resp = admin_client.get('/api/security-scan/history/')
        assert resp.status_code == 200
        data = resp.json()['data']
        assert len(data) >= 1
        assert data[0]['overall_status'] == 'warning'


# ============================================================
# 定时安全扫描 Celery 任务测试
# ============================================================

@pytest.mark.django_db
class TestScheduledSecurityScan:
    """定时安全扫描任务测试"""

    @patch('apps.common.tasks.run_full_security_scan')
    def test_task_creates_record(self, mock_scan):
        """任务应创建 SecurityScanResult 记录"""
        mock_scan.return_value = {
            'dependency_scan': {'findings': [
                {'severity': 'high', 'package': 'test', 'description': 'CVE-2025-001'},
            ]},
            'config_audit': {'findings': [
                {'severity': 'medium', 'setting': 'DEBUG', 'description': 'DEBUG=True'},
            ]},
            'overall_status': 'warning',
        }

        from apps.common.tasks import scheduled_security_scan
        result = scheduled_security_scan()

        assert result['overall_status'] == 'warning'
        assert result['total_findings'] == 2

        from apps.common.models import SecurityScanResult
        record = SecurityScanResult.objects.get(id=result['scan_id'])
        assert record.trigger == 'scheduled'
        assert record.high_count == 1
        assert record.medium_count == 1

    @patch('apps.common.tasks.run_full_security_scan')
    def test_task_pass_status(self, mock_scan):
        """无问题时状态为 pass"""
        mock_scan.return_value = {
            'dependency_scan': {'findings': []},
            'config_audit': {'findings': []},
            'overall_status': 'pass',
        }

        from apps.common.tasks import scheduled_security_scan
        result = scheduled_security_scan()

        assert result['overall_status'] == 'pass'
        assert result['total_findings'] == 0


# ============================================================
# LoginView 审计装饰器测试
# ============================================================

@pytest.mark.django_db
class TestLoginAuditLog:
    """登录审计日志测试"""

    def test_login_failure_creates_audit(self, api_client):
        """登录失败应创建审计记录"""
        api_client.post(
            '/api/accounts/login/',
            data={'username': 'nonexistent', 'password': 'wrong'},
            format='json',
        )
        logs = AuditLog.objects.filter(action='login_failed')
        assert logs.exists()
        assert logs.first().username == 'nonexistent'
