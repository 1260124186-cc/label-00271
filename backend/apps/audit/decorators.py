"""
审计日志装饰器 — 用于手动标记需要审计的视图方法

与 AuditLogMiddleware 的区别：
    - 中间件：自动匹配路径模式，适合批量审计
    - 装饰器：手动标记特定视图方法，适合精确控制审计内容

使用方式：
    @audit_log('export_request')
    def post(self, request):
        ...

    # 带详情函数：从请求/响应中提取审计详情
    @audit_log('role_change', detail_func=lambda req, resp: f'目标角色: {req.data.get("role")}')
    def patch(self, request, pk):
        ...

注意：
    - 装饰器在视图方法执行完毕后才写审计日志（后置审计）
    - 审计日志写入失败不会影响业务响应（异常被捕获并记录到 logger）
    - detail_func 执行失败时 detail 为空字符串（不影响审计记录创建）
"""
import functools
import logging

from apps.audit.models import AuditLog
from apps.common.utils import get_client_ip

logger = logging.getLogger('audit')


def audit_log(action, detail_func=None):
    """
    审计日志装饰器。

    参数:
        action:      审计动作名称（如 'export_request', 'role_change'）
        detail_func: 可选的详情提取函数，签名为 (request, response) -> str
                     用于从请求/响应中提取额外的审计信息

    审计记录字段：
        user:          操作用户（未认证时为 None）
        username:      用户名
        action:        动作名称
        result:        'success'（2xx/3xx）或 'failure'（4xx/5xx）
        ip_address:    客户端 IP
        method:        HTTP 方法
        path:          请求路径（截断到 512 字符）
        detail:        详情（截断到 2048 字符）
        response_code: HTTP 响应状态码
        request_id:    请求追踪 ID
    """
    def decorator(view_func):
        @functools.wraps(view_func)
        def wrapper(self_or_request, *args, **kwargs):
            # 兼容两种调用方式：
            # 1. CBV method: self.request（self_or_request 是 view 实例）
            # 2. FBV: request（self_or_request 就是 request）
            request = getattr(self_or_request, 'request', self_or_request)
            if hasattr(self_or_request, 'request'):
                request = self_or_request.request

            # 先执行视图方法
            response = view_func(self_or_request, *args, **kwargs)

            # 后置写入审计日志（不影响业务响应）
            try:
                status_code = getattr(response, 'status_code', 200)
                result = 'success' if 200 <= status_code < 400 else 'failure'

                # 提取详情
                detail = ''
                if detail_func:
                    try:
                        detail = detail_func(request, response)
                    except Exception:
                        detail = ''  # detail_func 失败不影响审计

                user = request.user if hasattr(request, 'user') and request.user.is_authenticated else None
                AuditLog.objects.create(
                    user=user,
                    username=getattr(user, 'username', ''),
                    action=action,
                    result=result,
                    ip_address=get_client_ip(request),
                    method=request.method,
                    path=request.path[:512],
                    detail=str(detail)[:2048],
                    response_code=status_code,
                    request_id=getattr(request, 'request_id', ''),
                )
            except Exception:
                # 审计日志写入失败不应影响业务
                logger.exception('审计日志装饰器写入失败')

            return response
        return wrapper
    return decorator
