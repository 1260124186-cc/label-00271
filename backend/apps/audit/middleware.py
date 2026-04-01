"""
审计日志中间件 — 自动记录关键路径的操作

工作原理：
    1. 请求进入时缓存 request body（因为 DRF 消费后无法再次读取）
    2. 请求处理完毕后，检查路径是否匹配审计模式
    3. 匹配则写入 AuditLog 记录

与 @audit_log 装饰器的配合：
    - 中间件负责自动审计（基于路径模式匹配）
    - 装饰器负责精确审计（手动标记特定方法）
    - 两者可以共存，但建议避免重复审计同一操作

路径匹配规则（AUDIT_PATTERNS）：
    - 按顺序匹配，第一个匹配的模式决定 action 名称
    - 更具体的模式应放在前面（如 /users/<id>/role 在 /users 之前）

请求体脱敏（_sanitize_body）：
    - 只处理 JSON 格式的请求体
    - 将 SENSITIVE_FIELDS 中的字段值替换为 '***'
    - 截断到 1024 字符，防止超大请求体占用过多存储
"""
import json
import logging
import re

from apps.common.utils import get_client_ip

logger = logging.getLogger('audit')

# ============================================================
# 审计路径模式
# 按匹配优先级排列（更具体的模式在前）
# ============================================================
AUDIT_PATTERNS = [
    # 认证相关
    (re.compile(r'/api/accounts/login'), 'login_success'),
    (re.compile(r'/api/accounts/register'), 'register'),
    (re.compile(r'/api/accounts/password-reset/request'), 'password_reset_request'),
    (re.compile(r'/api/accounts/password-reset/confirm'), 'password_reset_done'),
    (re.compile(r'/api/accounts/token/refresh'), 'token_refresh'),
    # 用户管理（角色变更模式在用户更新之前，因为更具体）
    (re.compile(r'/api/accounts/users/\d+/role'), 'role_change'),
    (re.compile(r'/api/accounts/users'), 'user_update'),
    # 导出（下载模式在导出请求之前，因为更具体）
    (re.compile(r'/api/exports/download'), 'export_download'),
    (re.compile(r'/api/exports/'), 'export_request'),
    # 报表
    (re.compile(r'/api/reports/'), 'report_view'),
    # 数据查询（敏感操作审计）
    (re.compile(r'/api/data/'), 'sensitive_query'),
    # 监控 & 安全
    (re.compile(r'/api/security-scan'), 'security_scan'),
    (re.compile(r'/api/metrics'), 'metrics_view'),
    # 审计日志查询
    (re.compile(r'/api/audit-logs'), 'audit_query'),
]

# ============================================================
# 脱敏字段列表
# 请求体中这些字段的值会被替换为 '***'
# ============================================================
SENSITIVE_FIELDS = {
    'password', 'password_confirm', 'new_password',
    'new_password_confirm', 'old_password',
    'token', 'refresh', 'access',
}


def _sanitize_body(body_bytes, content_type=''):
    """
    脱敏请求体。

    处理逻辑：
    1. 空 body → 返回空字符串
    2. 非 JSON → 返回 '[non-json body]'（不记录原始内容）
    3. JSON dict → 将 SENSITIVE_FIELDS 中的字段值替换为 '***'
    4. 其他 JSON 类型 → 转为字符串并截断

    参数:
        body_bytes:   原始请求体字节
        content_type: Content-Type 头部值

    返回:
        str: 脱敏后的请求体摘要（最长 1024 字符）
    """
    if not body_bytes:
        return ''
    if 'json' not in content_type:
        return '[non-json body]'
    try:
        data = json.loads(body_bytes)
        if isinstance(data, dict):
            return json.dumps(
                {k: '***' if k.lower() in SENSITIVE_FIELDS else v for k, v in data.items()},
                ensure_ascii=False,
            )[:1024]
        return str(data)[:1024]
    except Exception:
        return '[parse error]'


class AuditLogMiddleware:
    """
    审计日志中间件。

    在 MIDDLEWARE 列表中应放在 RequestIDMiddleware 之后，
    确保 request.request_id 已经设置。

    对于 GET 请求，只审计 sensitive_query 模式（数据查询）。
    对于写操作（POST/PUT/PATCH/DELETE），审计所有匹配的模式。

    审计记录包含：
        - 操作者信息（用户名、IP）
        - 请求信息（方法、路径、脱敏后的请求体）
        - 响应信息（状态码、成功/失败）
        - 追踪信息（request_id）
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 在 DRF 消费 request.data 之前缓存 body
        # 因为 DRF 的 request.data 会消费 request.body，之后无法再次读取
        try:
            request._audit_body = request.body
        except Exception:
            request._audit_body = b''

        response = self.get_response(request)

        # 匹配审计模式
        path = request.path
        action = None
        for pattern, act in AUDIT_PATTERNS:
            if pattern.search(path):
                action = act
                break

        if action:
            self._write_audit_log(request, response, path, action)

        return response

    def _write_audit_log(self, request, response, path, action):
        """
        写入审计日志记录。

        对于登录接口，根据响应状态码区分 login_success / login_failed。
        审计日志写入失败不会影响业务响应。
        """
        try:
            from apps.audit.models import AuditLog

            # 登录接口：根据响应状态码区分成功/失败
            if action == 'login_success' and response.status_code != 200:
                action = 'login_failed'

            # 提取用户信息
            user = None
            username = ''
            if hasattr(request, 'user') and request.user and request.user.is_authenticated:
                user = request.user
                username = user.username
            else:
                # 未认证时尝试从请求体中提取用户名（如登录请求）
                try:
                    body = json.loads(request._audit_body)
                    username = body.get('username', '')
                except Exception:
                    pass

            AuditLog.objects.create(
                user=user,
                username=username,
                action=action,
                result='success' if 200 <= response.status_code < 400 else 'failure',
                ip_address=get_client_ip(request),
                method=request.method,
                path=path[:512],
                request_summary=_sanitize_body(
                    getattr(request, '_audit_body', b''), request.content_type
                ),
                response_code=response.status_code,
                request_id=getattr(request, 'request_id', ''),
            )
        except Exception:
            # 审计日志写入失败不应影响业务
            logger.exception('审计日志写入失败')
