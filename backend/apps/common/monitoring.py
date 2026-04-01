"""
性能监控模块 — 端点级指标收集 + DB 查询分析 + 内存监控

功能概述：
    1. MetricsCollector: 单例指标收集器，记录每个端点的请求次数、响应时间、错误率
    2. QueryCountMiddleware: 记录每个请求的 DB 查询次数和慢查询
    3. 健康检查视图: /api/health/ 返回系统健康状态
    4. 指标视图: /api/metrics/ 返回端点级性能指标（仅 admin）

指标存储：
    使用内存字典 + threading.Lock 保证线程安全。
    生产环境建议接入 Prometheus / StatsD 等外部监控系统。
"""
import logging
import os
import threading
import time
from collections import defaultdict
from datetime import datetime

from django.conf import settings
from django.db import connection

logger = logging.getLogger('apps')


class MetricsCollector:
    """
    端点级指标收集器（线程安全单例）。

    收集的指标：
        - request_count: 请求总数
        - error_count: 错误数（4xx/5xx）
        - total_duration: 累计响应时间（秒）
        - max_duration: 最大响应时间（秒）
        - db_query_count: 累计 DB 查询次数
        - slow_query_count: 慢查询次数（超过阈值）

    使用方式：
        collector = MetricsCollector.get_instance()
        collector.record(endpoint='/api/reports/cards/', method='GET',
                         duration=0.35, status_code=200, db_queries=5)
    """
    _instance = None
    _lock = threading.Lock()

    # DB 慢查询阈值（秒）
    SLOW_QUERY_THRESHOLD = float(os.environ.get('SLOW_QUERY_THRESHOLD', '0.5'))

    def __init__(self):
        self._metrics = defaultdict(lambda: {
            'request_count': 0,
            'error_count': 0,
            'total_duration': 0.0,
            'max_duration': 0.0,
            'db_query_count': 0,
            'slow_query_count': 0,
        })
        self._global = {
            'total_requests': 0,
            'total_errors': 0,
            'start_time': datetime.utcnow().isoformat(),
        }
        self._data_lock = threading.Lock()

    @classmethod
    def get_instance(cls):
        """获取单例实例（双重检查锁定）"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def record(self, endpoint, method, duration, status_code, db_queries=0, slow_queries=0):
        """
        记录一次请求的指标。

        参数:
            endpoint:    请求路径（如 /api/reports/cards/）
            method:      HTTP 方法（GET/POST 等）
            duration:    响应时间（秒）
            status_code: HTTP 状态码
            db_queries:  本次请求的 DB 查询次数
            slow_queries: 本次请求中的慢查询次数
        """
        key = f'{method} {endpoint}'
        is_error = status_code >= 400

        with self._data_lock:
            m = self._metrics[key]
            m['request_count'] += 1
            m['total_duration'] += duration
            m['max_duration'] = max(m['max_duration'], duration)
            m['db_query_count'] += db_queries
            m['slow_query_count'] += slow_queries
            if is_error:
                m['error_count'] += 1

            self._global['total_requests'] += 1
            if is_error:
                self._global['total_errors'] += 1

    def get_metrics(self):
        """
        获取所有端点的指标快照。

        返回:
            dict: {
                'global': {...},
                'endpoints': {
                    'GET /api/reports/cards/': {
                        'request_count': 100,
                        'avg_duration': 0.35,
                        ...
                    }
                }
            }
        """
        with self._data_lock:
            endpoints = {}
            for key, m in self._metrics.items():
                count = m['request_count']
                endpoints[key] = {
                    'request_count': count,
                    'error_count': m['error_count'],
                    'error_rate': round(m['error_count'] / count * 100, 2) if count else 0,
                    'avg_duration': round(m['total_duration'] / count, 4) if count else 0,
                    'max_duration': round(m['max_duration'], 4),
                    'total_db_queries': m['db_query_count'],
                    'avg_db_queries': round(m['db_query_count'] / count, 1) if count else 0,
                    'slow_query_count': m['slow_query_count'],
                }
            return {
                'global': dict(self._global),
                'endpoints': endpoints,
            }

    def reset(self):
        """重置所有指标（用于测试或定期清理）"""
        with self._data_lock:
            self._metrics.clear()
            self._global['total_requests'] = 0
            self._global['total_errors'] = 0
            self._global['start_time'] = datetime.utcnow().isoformat()


class QueryCountMiddleware:
    """
    DB 查询计数中间件。

    功能：
        1. 统计每个请求执行的 SQL 查询次数
        2. 检测慢查询（超过 SLOW_QUERY_THRESHOLD）
        3. 将指标记录到 MetricsCollector
        4. 在响应头中添加 X-DB-Query-Count（DEBUG 模式下）
        5. 慢查询或查询数过多时记录 WARNING 日志

    配置：
        SLOW_QUERY_THRESHOLD: 慢查询阈值（秒），默认 0.5
        DB_QUERY_WARN_THRESHOLD: 单请求查询数告警阈值，默认 20

    注意：
        此中间件依赖 Django 的 connection.queries，
        仅在 DEBUG=True 或显式设置 CONN_HEALTH_CHECKS=True 时记录查询详情。
        生产环境中查询计数通过 connection.queries_log 获取。
    """
    # 单请求查询数告警阈值
    DB_QUERY_WARN_THRESHOLD = int(os.environ.get('DB_QUERY_WARN_THRESHOLD', '20'))

    def __init__(self, get_response):
        self.get_response = get_response
        self.collector = MetricsCollector.get_instance()

    def __call__(self, request):
        # 重置查询日志计数
        initial_queries = len(connection.queries)

        start_time = time.monotonic()
        response = self.get_response(request)
        duration = time.monotonic() - start_time

        # 统计查询
        final_queries = len(connection.queries)
        query_count = final_queries - initial_queries

        # 检测慢查询
        slow_count = 0
        if settings.DEBUG and query_count > 0:
            for q in connection.queries[initial_queries:]:
                try:
                    q_time = float(q.get('time', 0))
                    if q_time > self.collector.SLOW_QUERY_THRESHOLD:
                        slow_count += 1
                        request_id = getattr(request, 'request_id', '-')
                        logger.warning(
                            f'慢SQL [{request_id}] {q_time:.3f}s: '
                            f'{q.get("sql", "")[:200]}'
                        )
                except (ValueError, TypeError):
                    pass

        # 查询数过多告警
        if query_count > self.DB_QUERY_WARN_THRESHOLD:
            request_id = getattr(request, 'request_id', '-')
            logger.warning(
                f'查询数过多 [{request_id}] {request.method} {request.path} '
                f'queries={query_count} (阈值={self.DB_QUERY_WARN_THRESHOLD})'
            )

        # 记录到指标收集器
        self.collector.record(
            endpoint=request.path,
            method=request.method,
            duration=duration,
            status_code=response.status_code,
            db_queries=query_count,
            slow_queries=slow_count,
        )

        # DEBUG 模式下在响应头中添加查询计数
        if settings.DEBUG:
            response['X-DB-Query-Count'] = str(query_count)

        return response


def get_system_health():
    """
    获取系统健康状态。

    检查项：
        1. database: MySQL 连接是否正常
        2. cache: Redis 连接是否正常
        3. memory: 进程内存使用情况
        4. disk: 导出目录磁盘空间

    返回:
        dict: {
            'status': 'healthy' | 'degraded' | 'unhealthy',
            'checks': {
                'database': {'status': 'ok', 'latency_ms': 1.2},
                'cache': {'status': 'ok', 'latency_ms': 0.5},
                ...
            },
            'timestamp': '2025-01-01T00:00:00Z'
        }
    """
    checks = {}
    overall_status = 'healthy'

    # 1. 数据库检查
    try:
        start = time.monotonic()
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        latency = (time.monotonic() - start) * 1000
        checks['database'] = {
            'status': 'ok',
            'latency_ms': round(latency, 2),
        }
    except Exception as e:
        checks['database'] = {
            'status': 'error',
            'error': str(e)[:200],
        }
        overall_status = 'unhealthy'

    # 2. Redis 缓存检查
    try:
        from django.core.cache import cache
        start = time.monotonic()
        cache.set('_health_check', '1', 5)
        val = cache.get('_health_check')
        latency = (time.monotonic() - start) * 1000
        checks['cache'] = {
            'status': 'ok' if val == '1' else 'degraded',
            'latency_ms': round(latency, 2),
        }
        if val != '1':
            overall_status = 'degraded'
    except Exception as e:
        checks['cache'] = {
            'status': 'error',
            'error': str(e)[:200],
        }
        if overall_status == 'healthy':
            overall_status = 'degraded'

    # 3. 内存使用
    try:
        import resource
        # getrusage 返回的 ru_maxrss 在 macOS 上是字节，Linux 上是 KB
        usage = resource.getrusage(resource.RUSAGE_SELF)
        import sys
        if sys.platform == 'darwin':
            mem_mb = usage.ru_maxrss / (1024 * 1024)
        else:
            mem_mb = usage.ru_maxrss / 1024
        checks['memory'] = {
            'status': 'ok' if mem_mb < 512 else 'warning',
            'rss_mb': round(mem_mb, 1),
        }
        if mem_mb >= 512 and overall_status == 'healthy':
            overall_status = 'degraded'
    except Exception:
        checks['memory'] = {'status': 'unavailable'}

    # 4. 磁盘空间（导出目录）
    try:
        export_dir = getattr(settings, 'EXPORT_FILE_DIR', '')
        if export_dir and os.path.exists(export_dir):
            stat = os.statvfs(export_dir)
            free_gb = (stat.f_bavail * stat.f_frsize) / (1024 ** 3)
            checks['disk'] = {
                'status': 'ok' if free_gb > 1 else 'warning',
                'free_gb': round(free_gb, 2),
                'path': export_dir,
            }
            if free_gb <= 1 and overall_status == 'healthy':
                overall_status = 'degraded'
        else:
            checks['disk'] = {'status': 'skipped', 'reason': '导出目录不存在'}
    except Exception:
        checks['disk'] = {'status': 'unavailable'}

    return {
        'status': overall_status,
        'checks': checks,
        'timestamp': datetime.utcnow().isoformat() + 'Z',
    }
