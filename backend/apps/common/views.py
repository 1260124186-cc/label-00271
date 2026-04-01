"""
监控视图 — 健康检查 + 性能指标 + 安全扫描

提供三个端点：
    GET /api/health/         — 系统健康检查（无需认证，供负载均衡器/K8s 探针使用）
    GET /api/metrics/        — 端点级性能指标（仅 admin）
    POST /api/security-scan/ — 安全扫描（仅 admin）
"""
from drf_spectacular.utils import extend_schema, OpenApiExample, OpenApiParameter
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.audit.decorators import audit_log
from apps.common.monitoring import MetricsCollector, get_system_health
from apps.common.permissions import IsAdmin
from apps.common.response import success_response
from apps.common.security import run_full_security_scan


class HealthCheckView(APIView):
    """
    GET /api/health/
    系统健康检查 — 无需认证，供 LB / K8s 探针调用
    """
    permission_classes = []
    authentication_classes = []

    @extend_schema(
        tags=['监控'],
        summary='系统健康检查',
        description=(
            '返回系统各组件的健康状态，无需认证。\n\n'
            '**检查项**：\n'
            '| 组件 | 说明 |\n'
            '|------|------|\n'
            '| database | MySQL 连接及延迟 |\n'
            '| cache | Redis 连接及延迟 |\n'
            '| memory | 进程内存使用 |\n'
            '| disk | 导出目录磁盘空间 |\n\n'
            '**状态值**：\n'
            '- `healthy` — 所有组件正常\n'
            '- `degraded` — 部分组件异常但核心功能可用\n'
            '- `unhealthy` — 核心组件（如数据库）不可用'
        ),
        examples=[
            OpenApiExample(
                '健康状态',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'status': 'healthy',
                        'checks': {
                            'database': {'status': 'ok', 'latency_ms': 1.2},
                            'cache': {'status': 'ok', 'latency_ms': 0.5},
                            'memory': {'status': 'ok', 'rss_mb': 128.5},
                            'disk': {'status': 'ok', 'free_gb': 45.2},
                        },
                        'timestamp': '2025-01-01T00:00:00Z',
                    },
                },
                response_only=True,
            ),
        ],
    )
    def get(self, request):
        health = get_system_health()
        status_code = 200 if health['status'] != 'unhealthy' else 503
        return success_response(data=health, status_code=status_code)


class MetricsView(APIView):
    """
    GET /api/metrics/
    端点级性能指标 — 仅 admin 可访问
    """
    permission_classes = [IsAuthenticated, IsAdmin]

    @extend_schema(
        tags=['监控'],
        summary='性能指标（仅 admin）',
        description=(
            '返回端点级性能指标，包括请求次数、平均响应时间、错误率、DB 查询统计等。\n\n'
            '**全局指标**：\n'
            '| 字段 | 说明 |\n'
            '|------|------|\n'
            '| total_requests | 总请求数 |\n'
            '| total_errors | 总错误数 |\n'
            '| start_time | 指标收集开始时间 |\n\n'
            '**端点指标**（每个端点）：\n'
            '| 字段 | 说明 |\n'
            '|------|------|\n'
            '| request_count | 请求次数 |\n'
            '| error_count | 错误次数 |\n'
            '| error_rate | 错误率（%） |\n'
            '| avg_duration | 平均响应时间（秒） |\n'
            '| max_duration | 最大响应时间（秒） |\n'
            '| total_db_queries | 累计 DB 查询次数 |\n'
            '| avg_db_queries | 平均每请求 DB 查询次数 |\n'
            '| slow_query_count | 慢查询次数 |'
        ),
        examples=[
            OpenApiExample(
                '指标示例',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'global': {
                            'total_requests': 5280,
                            'total_errors': 42,
                            'start_time': '2025-01-01T00:00:00',
                        },
                        'endpoints': {
                            'GET /api/reports/cards/': {
                                'request_count': 1200,
                                'error_count': 3,
                                'error_rate': 0.25,
                                'avg_duration': 0.35,
                                'max_duration': 2.1,
                                'total_db_queries': 9600,
                                'avg_db_queries': 8.0,
                                'slow_query_count': 2,
                            },
                        },
                    },
                },
                response_only=True,
            ),
        ],
    )
    @audit_log('metrics_view')
    def get(self, request):
        collector = MetricsCollector.get_instance()
        return success_response(data=collector.get_metrics())


class SecurityScanView(APIView):
    """
    POST /api/security-scan/
    执行安全扫描 — 仅 admin 可访问
    """
    permission_classes = [IsAuthenticated, IsAdmin]

    @extend_schema(
        tags=['监控'],
        summary='安全扫描（仅 admin）',
        description=(
            '执行完整安全扫描，包括依赖漏洞检测和 Django 安全配置审计。\n\n'
            '**扫描内容**：\n'
            '1. 依赖漏洞扫描 — 使用 pip-audit 检查已知 CVE\n'
            '2. Django 配置审计 — 检查 DEBUG、SECRET_KEY、HTTPS 等安全设置\n\n'
            '**严重程度**：critical > high > medium > low > info\n\n'
            '**注意**：扫描可能需要 10-30 秒（依赖扫描需要网络请求）'
        ),
        examples=[
            OpenApiExample(
                '扫描结果',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'overall_status': 'pass',
                        'dependency_scan': {
                            'scanner': 'pip-audit',
                            'scan_time': 5.2,
                            'summary': {'total': 0, 'critical': 0, 'high': 0},
                            'findings': [],
                        },
                        'config_audit': {
                            'scanner': 'django-config-auditor',
                            'scan_time': 0.01,
                            'summary': {'total': 1, 'critical': 0, 'high': 0, 'medium': 0, 'low': 1},
                            'findings': [
                                {
                                    'category': 'config',
                                    'severity': 'low',
                                    'title': 'CSRF Cookie 未设置 Secure 标志',
                                    'description': 'CSRF_COOKIE_SECURE=False',
                                    'remediation': '设置 CSRF_COOKIE_SECURE=True',
                                },
                            ],
                        },
                    },
                },
                response_only=True,
            ),
        ],
    )
    @audit_log('security_scan')
    def post(self, request):
        import time
        start = time.monotonic()
        result = run_full_security_scan()
        duration = time.monotonic() - start

        # 持久化扫描结果
        try:
            from apps.common.models import SecurityScanResult
            dep_findings = result.get('dependency_scan', {}).get('findings', [])
            config_findings = result.get('config_audit', {}).get('findings', [])
            all_findings = dep_findings + config_findings
            counts = {'critical': 0, 'high': 0, 'medium': 0, 'low': 0, 'info': 0}
            for f in all_findings:
                sev = f.get('severity', 'info')
                if sev in counts:
                    counts[sev] += 1

            SecurityScanResult.objects.create(
                trigger='manual',
                overall_status=result.get('overall_status', 'pass'),
                critical_count=counts['critical'],
                high_count=counts['high'],
                medium_count=counts['medium'],
                low_count=counts['low'],
                info_count=counts['info'],
                total_findings=len(all_findings),
                result_json=result,
                scan_duration=round(duration, 2),
            )
        except Exception:
            pass  # 持久化失败不影响返回结果

        return success_response(data=result)


class SecurityScanHistoryView(APIView):
    """
    GET /api/security-scan/history/
    安全扫描历史记录 — 仅 admin 可访问
    """
    permission_classes = [IsAuthenticated, IsAdmin]

    @extend_schema(
        tags=['监控'],
        summary='安全扫描历史',
        description=(
            '查询安全扫描历史记录，支持分页。\n\n'
            '**权限**：仅 admin\n\n'
            '**参数**：\n'
            '| 参数 | 类型 | 默认值 | 说明 |\n'
            '|------|------|--------|------|\n'
            '| page_size | int | 20 | 每页条数（最大100） |\n'
            '| status | string | - | 筛选状态：pass/warning/critical |'
        ),
        parameters=[
            OpenApiParameter(name='page_size', description='每页条数（默认20）', type=int),
            OpenApiParameter(name='status', description='筛选状态', type=str),
        ],
    )
    def get(self, request):
        from apps.common.models import SecurityScanResult

        request_id = getattr(request, 'request_id', '')
        qs = SecurityScanResult.objects.all()

        status_filter = request.query_params.get('status')
        if status_filter and status_filter in ('pass', 'warning', 'critical'):
            qs = qs.filter(overall_status=status_filter)

        page_size = min(int(request.query_params.get('page_size', 20)), 100)
        results = qs[:page_size]

        data = [
            {
                'id': r.id,
                'trigger': r.trigger,
                'overall_status': r.overall_status,
                'critical_count': r.critical_count,
                'high_count': r.high_count,
                'medium_count': r.medium_count,
                'low_count': r.low_count,
                'total_findings': r.total_findings,
                'scan_duration': r.scan_duration,
                'created_at': r.created_at.isoformat(),
            }
            for r in results
        ]

        return success_response(data=data, request_id=request_id)
