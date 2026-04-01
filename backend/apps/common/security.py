"""
安全扫描模块 — 依赖漏洞检测 + Django 安全配置审计 + 安全头检查

提供三个层面的安全扫描能力：

1. 依赖漏洞扫描（DependencyScanner）:
   - 使用 pip-audit 扫描 Python 依赖中的已知 CVE 漏洞
   - 支持 JSON 输出，可集成到 CI/CD 流水线
   - 管理命令: python manage.py security_scan --dependencies

2. Django 安全配置审计（DjangoConfigAuditor）:
   - 检查 DEBUG、SECRET_KEY、ALLOWED_HOSTS 等关键配置
   - 检查安全中间件是否启用
   - 检查 HTTPS/HSTS/Cookie 安全设置
   - 管理命令: python manage.py security_scan --config

3. 安全响应头检查（SecurityHeadersMiddleware）:
   - 自动添加安全响应头（CSP、X-Content-Type-Options 等）
   - 生产环境强制启用
"""
import json
import logging
import subprocess
import sys
from dataclasses import dataclass, field
from enum import Enum
from typing import List

from django.conf import settings

logger = logging.getLogger('apps')


class Severity(str, Enum):
    """漏洞严重程度"""
    CRITICAL = 'critical'
    HIGH = 'high'
    MEDIUM = 'medium'
    LOW = 'low'
    INFO = 'info'


@dataclass
class ScanFinding:
    """
    扫描发现项。

    属性:
        category:    分类（dependency / config / header）
        severity:    严重程度
        title:       标题
        description: 详细描述
        remediation: 修复建议
    """
    category: str
    severity: Severity
    title: str
    description: str
    remediation: str = ''


@dataclass
class ScanReport:
    """
    扫描报告。

    属性:
        findings:  发现项列表
        scan_time: 扫描耗时（秒）
        scanner:   扫描器名称
    """
    findings: List[ScanFinding] = field(default_factory=list)
    scan_time: float = 0.0
    scanner: str = ''

    @property
    def critical_count(self):
        return sum(1 for f in self.findings if f.severity == Severity.CRITICAL)

    @property
    def high_count(self):
        return sum(1 for f in self.findings if f.severity == Severity.HIGH)

    @property
    def has_critical(self):
        return self.critical_count > 0

    def to_dict(self):
        return {
            'scanner': self.scanner,
            'scan_time': round(self.scan_time, 2),
            'summary': {
                'total': len(self.findings),
                'critical': self.critical_count,
                'high': self.high_count,
                'medium': sum(1 for f in self.findings if f.severity == Severity.MEDIUM),
                'low': sum(1 for f in self.findings if f.severity == Severity.LOW),
                'info': sum(1 for f in self.findings if f.severity == Severity.INFO),
            },
            'findings': [
                {
                    'category': f.category,
                    'severity': f.severity.value,
                    'title': f.title,
                    'description': f.description,
                    'remediation': f.remediation,
                }
                for f in self.findings
            ],
        }


class DependencyScanner:
    """
    Python 依赖漏洞扫描器。

    使用 pip-audit 检查已安装包中的已知 CVE 漏洞。
    pip-audit 数据源为 PyPI Advisory Database 和 OSV。

    前置条件:
        pip install pip-audit

    用法:
        scanner = DependencyScanner()
        report = scanner.scan()
        if report.has_critical:
            print('发现严重漏洞！')
    """

    def scan(self) -> ScanReport:
        """
        执行依赖漏洞扫描。

        返回:
            ScanReport: 扫描报告

        流程:
            1. 调用 pip-audit --format=json
            2. 解析 JSON 输出
            3. 将每个漏洞映射为 ScanFinding
        """
        import time
        start = time.monotonic()
        report = ScanReport(scanner='pip-audit')

        try:
            result = subprocess.run(
                [sys.executable, '-m', 'pip_audit', '--format=json', '--progress-spinner=off'],
                capture_output=True, text=True, timeout=120,
            )
            # pip-audit 返回码: 0=无漏洞, 1=有漏洞, 其他=错误
            if result.returncode not in (0, 1):
                report.findings.append(ScanFinding(
                    category='dependency',
                    severity=Severity.INFO,
                    title='pip-audit 执行异常',
                    description=f'返回码: {result.returncode}, stderr: {result.stderr[:500]}',
                    remediation='请确认 pip-audit 已安装: pip install pip-audit',
                ))
            else:
                self._parse_results(result.stdout, report)
        except FileNotFoundError:
            report.findings.append(ScanFinding(
                category='dependency',
                severity=Severity.INFO,
                title='pip-audit 未安装',
                description='无法执行依赖漏洞扫描',
                remediation='安装: pip install pip-audit',
            ))
        except subprocess.TimeoutExpired:
            report.findings.append(ScanFinding(
                category='dependency',
                severity=Severity.INFO,
                title='pip-audit 执行超时',
                description='扫描超过 120 秒未完成',
                remediation='请手动执行: pip-audit',
            ))
        except Exception as e:
            report.findings.append(ScanFinding(
                category='dependency',
                severity=Severity.INFO,
                title='依赖扫描异常',
                description=str(e)[:300],
            ))

        report.scan_time = time.monotonic() - start
        return report

    @staticmethod
    def _parse_results(stdout, report):
        """解析 pip-audit JSON 输出"""
        if not stdout.strip():
            return
        try:
            data = json.loads(stdout)
            # pip-audit JSON 格式: {"dependencies": [...]}
            deps = data if isinstance(data, list) else data.get('dependencies', [])
            for dep in deps:
                vulns = dep.get('vulns', [])
                for vuln in vulns:
                    vuln_id = vuln.get('id', 'UNKNOWN')
                    fix_versions = vuln.get('fix_versions', [])
                    severity = Severity.HIGH  # pip-audit 默认不提供 CVSS，保守标记为 HIGH
                    report.findings.append(ScanFinding(
                        category='dependency',
                        severity=severity,
                        title=f'{dep.get("name", "?")}=={dep.get("version", "?")} — {vuln_id}',
                        description=vuln.get('description', vuln_id)[:500],
                        remediation=f'升级到: {", ".join(fix_versions)}' if fix_versions else '请查看漏洞详情',
                    ))
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            report.findings.append(ScanFinding(
                category='dependency',
                severity=Severity.INFO,
                title='pip-audit 输出解析失败',
                description=str(e)[:200],
            ))


class DjangoConfigAuditor:
    """
    Django 安全配置审计器。

    检查项:
        1. DEBUG 模式是否关闭
        2. SECRET_KEY 是否为默认值或过短
        3. ALLOWED_HOSTS 是否配置
        4. 安全中间件是否启用
        5. HTTPS/HSTS 配置
        6. Cookie 安全设置
        7. 密码哈希算法
        8. 数据库连接安全
    """

    def audit(self) -> ScanReport:
        """执行 Django 安全配置审计"""
        import time
        start = time.monotonic()
        report = ScanReport(scanner='django-config-auditor')

        self._check_debug(report)
        self._check_secret_key(report)
        self._check_allowed_hosts(report)
        self._check_middleware(report)
        self._check_https_settings(report)
        self._check_password_hashers(report)
        self._check_database(report)
        self._check_session_cookie(report)

        report.scan_time = time.monotonic() - start
        return report

    @staticmethod
    def _check_debug(report):
        if settings.DEBUG:
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.CRITICAL,
                title='DEBUG 模式已开启',
                description='生产环境中 DEBUG=True 会泄露敏感信息（堆栈、设置、SQL 等）',
                remediation='设置环境变量 DJANGO_DEBUG=False',
            ))

    @staticmethod
    def _check_secret_key(report):
        key = settings.SECRET_KEY
        if len(key) < 32:
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.HIGH,
                title='SECRET_KEY 过短',
                description=f'当前长度 {len(key)}，建议至少 50 个字符',
                remediation='使用 python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())" 生成',
            ))
        if 'django-insecure' in key or key == 'change-me':
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.CRITICAL,
                title='SECRET_KEY 使用默认值',
                description='使用默认或不安全的 SECRET_KEY 会导致 token/session 可被伪造',
                remediation='生成并设置随机 SECRET_KEY',
            ))

    @staticmethod
    def _check_allowed_hosts(report):
        hosts = getattr(settings, 'ALLOWED_HOSTS', [])
        if '*' in hosts:
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.HIGH,
                title='ALLOWED_HOSTS 包含通配符 *',
                description='允许任意 Host 头可能导致 Host Header 注入攻击',
                remediation='设置为具体的域名列表',
            ))
        elif not hosts:
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.MEDIUM,
                title='ALLOWED_HOSTS 为空',
                description='未配置 ALLOWED_HOSTS',
                remediation='设置为服务器域名/IP 列表',
            ))

    @staticmethod
    def _check_middleware(report):
        mw = getattr(settings, 'MIDDLEWARE', [])
        required = [
            ('django.middleware.security.SecurityMiddleware', '安全中间件'),
            ('corsheaders.middleware.CorsMiddleware', 'CORS 中间件'),
        ]
        for mw_path, name in required:
            if mw_path not in mw:
                report.findings.append(ScanFinding(
                    category='config',
                    severity=Severity.MEDIUM,
                    title=f'{name}未启用',
                    description=f'{mw_path} 不在 MIDDLEWARE 列表中',
                    remediation=f'在 settings.py MIDDLEWARE 中添加 {mw_path}',
                ))

    @staticmethod
    def _check_https_settings(report):
        if settings.DEBUG:
            return  # 开发环境跳过 HTTPS 检查

        checks = [
            ('SECURE_SSL_REDIRECT', '未启用 HTTPS 重定向', '设置 SECURE_SSL_REDIRECT=True'),
            ('SECURE_HSTS_SECONDS', '未启用 HSTS', '设置 SECURE_HSTS_SECONDS=31536000'),
            ('SECURE_BROWSER_XSS_FILTER', '未启用 XSS 过滤', '设置 SECURE_BROWSER_XSS_FILTER=True'),
            ('SECURE_CONTENT_TYPE_NOSNIFF', '未启用 Content-Type 嗅探保护', '设置 SECURE_CONTENT_TYPE_NOSNIFF=True'),
        ]
        for attr, title, fix in checks:
            val = getattr(settings, attr, False)
            if not val:
                report.findings.append(ScanFinding(
                    category='config',
                    severity=Severity.MEDIUM,
                    title=title,
                    description=f'{attr} 未设置或为 False',
                    remediation=fix,
                ))

    @staticmethod
    def _check_password_hashers(report):
        hashers = getattr(settings, 'PASSWORD_HASHERS', [])
        if hashers and 'Argon2' not in hashers[0]:
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.LOW,
                title='未使用 Argon2 作为首选密码哈希',
                description=f'当前首选: {hashers[0] if hashers else "默认"}',
                remediation='将 Argon2PasswordHasher 放在 PASSWORD_HASHERS 列表首位',
            ))

    @staticmethod
    def _check_database(report):
        db = settings.DATABASES.get('default', {})
        if db.get('ENGINE', '').endswith('sqlite3'):
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.MEDIUM,
                title='使用 SQLite 数据库',
                description='SQLite 不适合生产环境（并发性能差、无网络访问控制）',
                remediation='迁移到 MySQL 或 PostgreSQL',
            ))
        conn_max_age = db.get('CONN_MAX_AGE', 0)
        if conn_max_age == 0:
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.INFO,
                title='数据库连接未持久化',
                description='CONN_MAX_AGE=0 表示每次请求都新建连接',
                remediation='设置 CONN_MAX_AGE=600 启用连接池',
            ))

    @staticmethod
    def _check_session_cookie(report):
        if settings.DEBUG:
            return
        if not getattr(settings, 'CSRF_COOKIE_SECURE', False):
            report.findings.append(ScanFinding(
                category='config',
                severity=Severity.LOW,
                title='CSRF Cookie 未设置 Secure 标志',
                description='CSRF_COOKIE_SECURE=False，Cookie 可能通过 HTTP 传输',
                remediation='设置 CSRF_COOKIE_SECURE=True',
            ))


class SecurityHeadersMiddleware:
    """
    安全响应头中间件。

    自动为所有响应添加安全头：
        - X-Content-Type-Options: nosniff
        - X-Frame-Options: DENY
        - X-XSS-Protection: 1; mode=block
        - Referrer-Policy: strict-origin-when-cross-origin
        - Permissions-Policy: 限制浏览器 API 访问
        - Content-Security-Policy: 基础 CSP 策略（仅 API 场景）

    注意：
        CSP 策略较为严格（default-src 'none'），适合纯 API 服务。
        如果有前端页面，需要根据实际情况调整。
    """

    # 安全头配置
    SECURITY_HEADERS = {
        'X-Content-Type-Options': 'nosniff',
        'X-Frame-Options': 'DENY',
        'X-XSS-Protection': '1; mode=block',
        'Referrer-Policy': 'strict-origin-when-cross-origin',
        'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
    }

    # CSP 策略 — 纯 API 服务使用严格策略
    CSP_POLICY = "default-src 'none'; frame-ancestors 'none'"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # 添加安全头（不覆盖已有的）
        for header, value in self.SECURITY_HEADERS.items():
            if header not in response:
                response[header] = value

        # CSP — Swagger/ReDoc 页面需要放宽策略
        if 'Content-Security-Policy' not in response:
            if request.path.startswith(('/api/docs/', '/api/redoc/')):
                # Swagger UI / ReDoc 需要加载脚本和样式
                response['Content-Security-Policy'] = (
                    "default-src 'self'; "
                    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                    "img-src 'self' data:; "
                    "font-src 'self' https://cdn.jsdelivr.net"
                )
            else:
                response['Content-Security-Policy'] = self.CSP_POLICY

        return response


def run_full_security_scan():
    """
    执行完整安全扫描（依赖 + 配置）。

    返回:
        dict: {
            'dependency_scan': {...},
            'config_audit': {...},
            'overall_status': 'pass' | 'fail',
        }
    """
    dep_report = DependencyScanner().scan()
    config_report = DjangoConfigAuditor().audit()

    has_critical = dep_report.has_critical or config_report.has_critical
    has_high = dep_report.high_count > 0 or config_report.high_count > 0

    if has_critical:
        overall = 'critical'
    elif has_high:
        overall = 'warning'
    else:
        overall = 'pass'

    return {
        'dependency_scan': dep_report.to_dict(),
        'config_audit': config_report.to_dict(),
        'overall_status': overall,
    }
