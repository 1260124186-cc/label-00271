"""
RequestID 中间件 + 性能监控中间件

RequestIDMiddleware:
    为每个请求分配唯一 ID，用于全链路追踪。
    - 如果客户端在请求头中提供了 X-Request-ID，则沿用
    - 否则自动生成 UUID v4
    - 在响应头中返回 X-Request-ID，方便客户端关联请求和响应
    - request_id 会被审计日志、异常处理器、业务日志引用

PerformanceMonitorMiddleware:
    记录慢请求，帮助发现性能瓶颈。
    - 使用 time.monotonic() 计时（不受系统时钟调整影响）
    - 超过阈值（默认 2 秒）的请求记录 WARNING 日志
    - 在响应头中添加 X-Response-Time，方便前端/运维监控
    - 日志包含：请求 ID、HTTP 方法、路径、耗时、用户名、状态码
"""
import logging
import time
import uuid

logger = logging.getLogger('apps')


class RequestIDMiddleware:
    """
    请求 ID 中间件。

    在 Django 请求处理链的最前端运行（MIDDLEWARE 列表中靠前），
    确保后续所有中间件和视图都能通过 request.request_id 获取请求 ID。

    用法：
        # 在视图中获取
        request_id = getattr(request, 'request_id', '')

        # 在日志中使用
        logger.info(f'[{request.request_id}] 操作完成')
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 优先使用客户端提供的 X-Request-ID（如 API 网关/负载均衡器注入的）
        # 否则生成新的 UUID v4
        request.request_id = request.META.get(
            'HTTP_X_REQUEST_ID', str(uuid.uuid4())
        )
        response = self.get_response(request)
        # 在响应头中返回，方便客户端关联
        response['X-Request-ID'] = request.request_id
        return response


class PerformanceMonitorMiddleware:
    """
    性能监控中间件。

    配置：
        SLOW_REQUEST_THRESHOLD: 慢请求阈值（秒），超过此值记录 WARNING 日志。
                                默认 2.0 秒，可根据业务需求调整。

    日志格式：
        慢请求 [request_id] METHOD /path 耗时=X.XXXs 用户=username 状态=200

    响应头：
        X-Response-Time: 0.123s  — 每个请求都会添加，不仅限于慢请求
    """
    # 慢请求阈值（秒）— 超过此值记录 WARNING 日志
    SLOW_REQUEST_THRESHOLD = 2.0

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 使用 monotonic 时钟计时，不受 NTP 时间同步影响
        start_time = time.monotonic()
        response = self.get_response(request)
        duration = time.monotonic() - start_time

        # 记录慢请求
        if duration > self.SLOW_REQUEST_THRESHOLD:
            user = getattr(request, 'user', None)
            username = getattr(user, 'username', 'anonymous') if user else 'anonymous'
            request_id = getattr(request, 'request_id', '-')
            logger.warning(
                f'慢请求 [{request_id}] {request.method} {request.path} '
                f'耗时={duration:.3f}s 用户={username} 状态={response.status_code}'
            )

        # 每个请求都添加响应时间头
        response['X-Response-Time'] = f'{duration:.3f}s'
        return response
