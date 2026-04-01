"""
性能监控 + 安全扫描 测试用例

覆盖：
    1. MetricsCollector — 指标记录、获取、重置
    2. QueryCountMiddleware — DB 查询计数、慢查询检测
    3. SecurityHeadersMiddleware — 安全响应头注入
    4. HealthCheckView — 健康检查接口
    5. MetricsView — 指标接口权限控制
    6. SecurityScanView — 安全扫描接口权限控制
    7. DjangoConfigAuditor — 配置审计逻辑
    8. DependencyScanner — 依赖扫描结果解析
    9. security_scan 管理命令
"""
import json
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
from django.test import RequestFactory, override_settings
from rest_framework.test import APIClient

from apps.common.monitoring import MetricsCollector, QueryCountMiddleware, get_system_health
from apps.common.security import (
    DependencyScanner,
    DjangoConfigAuditor,
    ScanFinding,
    ScanReport,
    SecurityHeadersMiddleware,
    Severity,
    run_full_security_scan,
)

from .conftest import get_auth_header


# ============================================================
# MetricsCollector 单元测试
# ============================================================

class TestMetricsCollector:
    """MetricsCollector 指标收集器测试"""

    def setup_method(self):
        """每个测试前重置单例"""
        self.collector = MetricsCollector.get_instance()
        self.collector.reset()

    def test_singleton(self):
        """单例模式：多次获取返回同一实例"""
        c1 = MetricsCollector.get_instance()
        c2 = MetricsCollector.get_instance()
        assert c1 is c2

    def test_record_and_get(self):
        """记录指标后能正确获取"""
        self.collector.record(
            endpoint='/api/test/', method='GET',
            duration=0.5, status_code=200, db_queries=3,
        )
        metrics = self.collector.get_metrics()
        assert metrics['global']['total_requests'] == 1
        assert metrics['global']['total_errors'] == 0

        ep = metrics['endpoints']['GET /api/test/']
        assert ep['request_count'] == 1
        assert ep['avg_duration'] == 0.5
        assert ep['total_db_queries'] == 3
        assert ep['error_count'] == 0

    def test_error_counting(self):
        """4xx/5xx 状态码计入错误"""
        self.collector.record('/api/a/', 'GET', 0.1, 200)
        self.collector.record('/api/a/', 'GET', 0.1, 404)
        self.collector.record('/api/a/', 'GET', 0.1, 500)

        metrics = self.collector.get_metrics()
        assert metrics['global']['total_errors'] == 2
        ep = metrics['endpoints']['GET /api/a/']
        assert ep['error_count'] == 2
        assert ep['error_rate'] == round(2 / 3 * 100, 2)

    def test_max_duration(self):
        """最大响应时间正确记录"""
        self.collector.record('/api/b/', 'POST', 0.1, 200)
        self.collector.record('/api/b/', 'POST', 2.5, 200)
        self.collector.record('/api/b/', 'POST', 0.3, 200)

        ep = self.collector.get_metrics()['endpoints']['POST /api/b/']
        assert ep['max_duration'] == 2.5

    def test_reset(self):
        """重置后指标清空"""
        self.collector.record('/api/c/', 'GET', 0.1, 200)
        self.collector.reset()
        metrics = self.collector.get_metrics()
        assert metrics['global']['total_requests'] == 0
        assert len(metrics['endpoints']) == 0

    def test_slow_query_count(self):
        """慢查询计数"""
        self.collector.record('/api/d/', 'GET', 0.1, 200, slow_queries=2)
        ep = self.collector.get_metrics()['endpoints']['GET /api/d/']
        assert ep['slow_query_count'] == 2


# ============================================================
# SecurityHeadersMiddleware 测试
# ============================================================

class TestSecurityHeadersMiddleware:
    """安全响应头中间件测试"""

    def setup_method(self):
        self.factory = RequestFactory()

    def _get_response(self, request):
        from django.http import HttpResponse
        return HttpResponse('ok')

    def test_adds_security_headers(self):
        """正常请求添加所有安全头"""
        middleware = SecurityHeadersMiddleware(self._get_response)
        request = self.factory.get('/api/test/')
        response = middleware(request)

        assert response['X-Content-Type-Options'] == 'nosniff'
        assert response['X-Frame-Options'] == 'DENY'
        assert response['X-XSS-Protection'] == '1; mode=block'
        assert response['Referrer-Policy'] == 'strict-origin-when-cross-origin'
        assert 'camera=()' in response['Permissions-Policy']

    def test_csp_api_endpoint(self):
        """API 端点使用严格 CSP"""
        middleware = SecurityHeadersMiddleware(self._get_response)
        request = self.factory.get('/api/data/')
        response = middleware(request)

        assert "default-src 'none'" in response['Content-Security-Policy']

    def test_csp_swagger_relaxed(self):
        """Swagger UI 使用放宽的 CSP"""
        middleware = SecurityHeadersMiddleware(self._get_response)
        request = self.factory.get('/api/docs/')
        response = middleware(request)

        csp = response['Content-Security-Policy']
        assert "'self'" in csp
        assert 'cdn.jsdelivr.net' in csp

    def test_does_not_overwrite_existing(self):
        """不覆盖已有的安全头"""
        def custom_response(request):
            from django.http import HttpResponse
            resp = HttpResponse('ok')
            resp['X-Frame-Options'] = 'SAMEORIGIN'
            return resp

        middleware = SecurityHeadersMiddleware(custom_response)
        request = self.factory.get('/api/test/')
        response = middleware(request)

        assert response['X-Frame-Options'] == 'SAMEORIGIN'


# ============================================================
# DjangoConfigAuditor 测试
# ============================================================

class TestDjangoConfigAuditor:
    """Django 安全配置审计测试"""

    def test_debug_true_is_critical(self):
        """DEBUG=True 应报告 CRITICAL"""
        with override_settings(DEBUG=True):
            report = DjangoConfigAuditor().audit()
            debug_findings = [f for f in report.findings if 'DEBUG' in f.title]
            assert len(debug_findings) == 1
            assert debug_findings[0].severity == Severity.CRITICAL

    def test_debug_false_no_finding(self):
        """DEBUG=False 不应报告 DEBUG 问题"""
        with override_settings(DEBUG=False, SECURE_SSL_REDIRECT=True,
                               SECURE_HSTS_SECONDS=31536000,
                               SECURE_BROWSER_XSS_FILTER=True,
                               SECURE_CONTENT_TYPE_NOSNIFF=True,
                               CSRF_COOKIE_SECURE=True):
            report = DjangoConfigAuditor().audit()
            debug_findings = [f for f in report.findings if 'DEBUG' in f.title]
            assert len(debug_findings) == 0

    def test_short_secret_key(self):
        """短 SECRET_KEY 应报告 HIGH"""
        with override_settings(SECRET_KEY='short'):
            report = DjangoConfigAuditor().audit()
            key_findings = [f for f in report.findings if 'SECRET_KEY' in f.title]
            assert any(f.severity == Severity.HIGH for f in key_findings)

    def test_wildcard_allowed_hosts(self):
        """ALLOWED_HOSTS 包含 * 应报告 HIGH"""
        with override_settings(ALLOWED_HOSTS=['*']):
            report = DjangoConfigAuditor().audit()
            host_findings = [f for f in report.findings if 'ALLOWED_HOSTS' in f.title]
            assert len(host_findings) == 1
            assert host_findings[0].severity == Severity.HIGH

    def test_argon2_first_no_finding(self):
        """Argon2 在首位不应报告密码哈希问题"""
        with override_settings(PASSWORD_HASHERS=[
            'django.contrib.auth.hashers.Argon2PasswordHasher',
        ]):
            report = DjangoConfigAuditor().audit()
            hash_findings = [f for f in report.findings if 'Argon2' in f.title]
            assert len(hash_findings) == 0


# ============================================================
# DependencyScanner 测试
# ============================================================

class TestDependencyScanner:
    """依赖漏洞扫描器测试"""

    def test_parse_clean_results(self):
        """无漏洞时 findings 为空"""
        scanner = DependencyScanner()
        report = ScanReport(scanner='pip-audit')
        scanner._parse_results('{"dependencies": []}', report)
        assert len(report.findings) == 0

    def test_parse_vuln_results(self):
        """有漏洞时正确解析"""
        scanner = DependencyScanner()
        report = ScanReport(scanner='pip-audit')
        data = json.dumps({'dependencies': [
            {
                'name': 'requests',
                'version': '2.25.0',
                'vulns': [
                    {
                        'id': 'CVE-2023-12345',
                        'description': 'Test vulnerability',
                        'fix_versions': ['2.31.0'],
                    }
                ],
            }
        ]})
        scanner._parse_results(data, report)
        assert len(report.findings) == 1
        assert 'requests' in report.findings[0].title
        assert 'CVE-2023-12345' in report.findings[0].title
        assert '2.31.0' in report.findings[0].remediation

    def test_parse_invalid_json(self):
        """无效 JSON 不崩溃"""
        scanner = DependencyScanner()
        report = ScanReport(scanner='pip-audit')
        scanner._parse_results('not json', report)
        assert len(report.findings) == 1
        assert '解析失败' in report.findings[0].title

    def test_parse_empty_stdout(self):
        """空输出不崩溃"""
        scanner = DependencyScanner()
        report = ScanReport(scanner='pip-audit')
        scanner._parse_results('', report)
        assert len(report.findings) == 0

    @patch('subprocess.run')
    def test_scan_pip_audit_not_found(self, mock_run):
        """pip-audit 未安装时优雅处理"""
        mock_run.side_effect = FileNotFoundError()
        scanner = DependencyScanner()
        report = scanner.scan()
        assert len(report.findings) == 1
        assert '未安装' in report.findings[0].title


# ============================================================
# ScanReport 测试
# ============================================================

class TestScanReport:
    """扫描报告测试"""

    def test_severity_counts(self):
        report = ScanReport(scanner='test')
        report.findings = [
            ScanFinding('test', Severity.CRITICAL, 'c1', 'desc'),
            ScanFinding('test', Severity.CRITICAL, 'c2', 'desc'),
            ScanFinding('test', Severity.HIGH, 'h1', 'desc'),
            ScanFinding('test', Severity.LOW, 'l1', 'desc'),
        ]
        assert report.critical_count == 2
        assert report.high_count == 1
        assert report.has_critical is True

    def test_to_dict(self):
        report = ScanReport(scanner='test', scan_time=1.234)
        report.findings = [
            ScanFinding('dep', Severity.HIGH, 'vuln1', 'desc1', 'fix1'),
        ]
        d = report.to_dict()
        assert d['scanner'] == 'test'
        assert d['scan_time'] == 1.23
        assert d['summary']['high'] == 1
        assert d['findings'][0]['remediation'] == 'fix1'


# ============================================================
# run_full_security_scan 测试
# ============================================================

class TestFullSecurityScan:
    """完整安全扫描测试"""

    @patch.object(DependencyScanner, 'scan')
    def test_overall_pass(self, mock_dep_scan):
        """无严重问题时 overall_status=pass"""
        mock_dep_scan.return_value = ScanReport(scanner='pip-audit')
        with override_settings(
            DEBUG=False, SECRET_KEY='a' * 50,
            ALLOWED_HOSTS=['example.com'],
            SECURE_SSL_REDIRECT=True,
            SECURE_HSTS_SECONDS=31536000,
            SECURE_BROWSER_XSS_FILTER=True,
            SECURE_CONTENT_TYPE_NOSNIFF=True,
            CSRF_COOKIE_SECURE=True,
            PASSWORD_HASHERS=['django.contrib.auth.hashers.Argon2PasswordHasher'],
            DATABASES={'default': {'ENGINE': 'django.db.backends.mysql', 'CONN_MAX_AGE': 600}},
        ):
            result = run_full_security_scan()
            assert result['overall_status'] == 'pass'

    @patch.object(DependencyScanner, 'scan')
    def test_overall_critical_on_debug(self, mock_dep_scan):
        """DEBUG=True 时 overall_status=critical"""
        mock_dep_scan.return_value = ScanReport(scanner='pip-audit')
        with override_settings(DEBUG=True, SECRET_KEY='a' * 50):
            result = run_full_security_scan()
            assert result['overall_status'] == 'critical'


# ============================================================
# 健康检查视图测试
# ============================================================

@pytest.mark.django_db
class TestHealthCheckView:
    """健康检查接口测试"""

    def test_health_no_auth_required(self):
        """健康检查不需要认证"""
        client = APIClient()
        resp = client.get('/api/health/')
        assert resp.status_code == 200
        data = resp.json()['data']
        assert data['status'] in ('healthy', 'degraded', 'unhealthy')
        assert 'database' in data['checks']
        assert 'timestamp' in data

    def test_health_database_check(self):
        """数据库检查返回延迟"""
        client = APIClient()
        resp = client.get('/api/health/')
        db_check = resp.json()['data']['checks']['database']
        assert db_check['status'] == 'ok'
        assert 'latency_ms' in db_check


# ============================================================
# 指标视图权限测试
# ============================================================

@pytest.mark.django_db
class TestMetricsView:
    """性能指标接口测试"""

    def test_metrics_requires_auth(self):
        """未认证返回 401"""
        client = APIClient()
        resp = client.get('/api/metrics/')
        assert resp.status_code in (401, 403)

    def test_metrics_requires_admin(self, viewer_user):
        """viewer 角色返回 403"""
        client = APIClient()
        client.credentials(**get_auth_header(viewer_user))
        resp = client.get('/api/metrics/')
        assert resp.status_code == 403

    def test_metrics_admin_access(self, admin_user):
        """admin 可以访问"""
        client = APIClient()
        client.credentials(**get_auth_header(admin_user))
        resp = client.get('/api/metrics/')
        assert resp.status_code == 200
        data = resp.json()['data']
        assert 'global' in data
        assert 'endpoints' in data


# ============================================================
# 安全扫描视图权限测试
# ============================================================

@pytest.mark.django_db
class TestSecurityScanView:
    """安全扫描接口测试"""

    def test_scan_requires_auth(self):
        """未认证返回 401"""
        client = APIClient()
        resp = client.post('/api/security-scan/')
        assert resp.status_code in (401, 403)

    def test_scan_requires_admin(self, viewer_user):
        """viewer 角色返回 403"""
        client = APIClient()
        client.credentials(**get_auth_header(viewer_user))
        resp = client.post('/api/security-scan/')
        assert resp.status_code == 403

    @patch.object(DependencyScanner, 'scan')
    def test_scan_admin_access(self, mock_dep_scan, admin_user):
        """admin 可以执行扫描"""
        mock_dep_scan.return_value = ScanReport(scanner='pip-audit')
        client = APIClient()
        client.credentials(**get_auth_header(admin_user))
        resp = client.post('/api/security-scan/')
        assert resp.status_code == 200
        data = resp.json()['data']
        assert 'overall_status' in data
        assert 'dependency_scan' in data
        assert 'config_audit' in data


# ============================================================
# get_system_health 单元测试
# ============================================================

class TestGetSystemHealth:
    """系统健康检查函数测试"""

    def test_returns_required_fields(self):
        """返回必要字段"""
        health = get_system_health()
        assert 'status' in health
        assert 'checks' in health
        assert 'timestamp' in health
        assert health['status'] in ('healthy', 'degraded', 'unhealthy')

    @patch('apps.common.monitoring.connection')
    def test_database_failure(self, mock_conn):
        """数据库连接失败时状态为 unhealthy"""
        mock_cursor = MagicMock()
        mock_cursor.__enter__ = MagicMock(side_effect=Exception('Connection refused'))
        mock_cursor.__exit__ = MagicMock(return_value=False)
        mock_conn.cursor.return_value = mock_cursor
        health = get_system_health()
        assert health['checks']['database']['status'] == 'error'
        assert health['status'] == 'unhealthy'


# ============================================================
# security_scan 管理命令测试
# ============================================================

@pytest.mark.django_db
class TestSecurityScanCommand:
    """security_scan 管理命令测试"""

    @patch.object(DependencyScanner, 'scan')
    def test_json_output(self, mock_dep_scan):
        """--format=json 输出有效 JSON"""
        mock_dep_scan.return_value = ScanReport(scanner='pip-audit')
        from django.core.management import call_command
        out = StringIO()
        call_command('security_scan', format='json', stdout=out)
        result = json.loads(out.getvalue())
        assert 'dependency_scan' in result
        assert 'config_audit' in result

    @patch.object(DependencyScanner, 'scan')
    def test_text_output(self, mock_dep_scan):
        """--format=text 输出包含关键信息"""
        mock_dep_scan.return_value = ScanReport(scanner='pip-audit')
        from django.core.management import call_command
        out = StringIO()
        call_command('security_scan', format='text', stdout=out)
        output = out.getvalue()
        assert '依赖漏洞扫描' in output or '配置审计' in output or '总体状态' in output

    @patch.object(DependencyScanner, 'scan')
    def test_config_only(self, mock_dep_scan):
        """--config 仅执行配置审计"""
        from django.core.management import call_command
        out = StringIO()
        call_command('security_scan', config=True, format='json', stdout=out)
        result = json.loads(out.getvalue())
        assert 'config_audit' in result
        assert 'dependency_scan' not in result
        mock_dep_scan.assert_not_called()

    @patch.object(DependencyScanner, 'scan')
    def test_dependencies_only(self, mock_dep_scan):
        """--dependencies 仅执行依赖扫描"""
        mock_dep_scan.return_value = ScanReport(scanner='pip-audit')
        from django.core.management import call_command
        out = StringIO()
        call_command('security_scan', dependencies=True, format='json', stdout=out)
        result = json.loads(out.getvalue())
        assert 'dependency_scan' in result
        assert 'config_audit' not in result
