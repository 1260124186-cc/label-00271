"""
统一异常处理 — 生产环境不泄露堆栈

设计目标：
    1. 所有 API 响应保持统一格式: {"code": int, "message": str, "data": any, "request_id": str}
    2. DRF 已知异常（ValidationError、AuthenticationFailed 等）映射到业务错误码
    3. 未处理异常在生产环境返回通用错误信息，DEBUG 模式返回详细信息
    4. 英文认证错误消息自动翻译为中文

错误码规范：
    40000 — 参数校验失败（ValidationError）
    40001 — 业务逻辑错误（如无效 token）
    40100 — 未认证（NotAuthenticated）
    40101 — 认证失败（AuthenticationFailed，如密码错误）
    40300 — 权限不足（PermissionDenied）
    42900 — 限流（Throttled）
    50000 — 服务器内部错误（未处理异常）
"""
import logging
import uuid

from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    NotAuthenticated,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.views import exception_handler

logger = logging.getLogger('apps')


def custom_exception_handler(exc, context):
    """
    统一异常处理入口。

    DRF 的默认 exception_handler 只处理 APIException 子类，
    本函数在此基础上：
    1. 将响应体改为统一格式
    2. 对未处理异常（如 RuntimeError、数据库异常）也返回统一格式
    3. 附加 request_id 用于日志追踪

    参数:
        exc: 异常实例
        context: 包含 request、view 等上下文信息的字典

    返回:
        Response 对象（统一格式）
    """
    request = context.get('request')
    request_id = getattr(request, 'request_id', str(uuid.uuid4()))

    # 先让 DRF 默认处理器尝试处理
    response = exception_handler(exc, context)

    if response is not None:
        # DRF 已知异常 — 改写响应体为统一格式
        code = _map_exception_code(exc)
        message = _safe_message(exc)
        response.data = {
            'code': code,
            'message': message,
            'data': None,
            'request_id': request_id,
        }
    else:
        # 未处理异常（RuntimeError、数据库异常等）
        # 记录完整堆栈到日志，但不暴露给客户端
        logger.exception(f'Unhandled exception [request_id={request_id}]')
        from rest_framework.response import Response
        response = Response(
            {
                'code': 50000,
                # 生产环境只返回通用消息，DEBUG 模式返回详细信息
                'message': '服务器内部错误' if not settings.DEBUG else str(exc),
                'data': None,
                'request_id': request_id,
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    return response


def _map_exception_code(exc):
    """
    将 DRF 异常类型映射到业务错误码。

    映射规则：
        ValidationError      → 40000（参数校验失败）
        NotAuthenticated     → 40100（未提供认证信息）
        AuthenticationFailed → 40101（认证失败，如密码错误）
        PermissionDenied     → 40300（权限不足）
        Throttled            → 42900（请求过于频繁）
        其他 APIException    → 50000（服务器错误）
    """
    mapping = {
        ValidationError: 40000,
        NotAuthenticated: 40100,
        AuthenticationFailed: 40101,
        PermissionDenied: 40300,
        Throttled: 42900,
    }
    for cls, code in mapping.items():
        if isinstance(exc, cls):
            return code
    return 50000


def _safe_message(exc):
    """
    从异常中提取安全的用户可读消息。

    处理逻辑：
    1. ValidationError — 将字典/列表格式的 detail 拼接为可读字符串
    2. AuthenticationFailed / NotAuthenticated — 翻译英文消息为中文
    3. PermissionDenied — 返回固定中文消息
    4. 其他 — 返回 detail 的字符串表示

    注意：此函数不应返回任何内部实现细节（如 SQL 语句、文件路径等）。
    """
    detail = getattr(exc, 'detail', None)

    # --- ValidationError: detail 可能是 dict / list / str ---
    if isinstance(exc, ValidationError) and detail:
        if isinstance(detail, dict):
            # {"username": ["该用户名已被注册"], "email": ["邮箱格式不正确"]}
            # → "username: ['该用户名已被注册']; email: ['邮箱格式不正确']"
            msgs = []
            for field, errs in detail.items():
                msgs.append(f'{field}: {errs}')
            return '; '.join(msgs)
        if isinstance(detail, list):
            return '; '.join(str(e) for e in detail)
        return str(detail)

    # --- 认证/权限异常 — 翻译为中文 ---
    if isinstance(exc, (AuthenticationFailed, NotAuthenticated)):
        translated = _translate_auth_detail(exc.detail)
        if translated:
            return translated
    if isinstance(exc, PermissionDenied):
        return '权限不足，禁止访问'

    return str(getattr(exc, 'detail', '请求错误'))


def _translate_auth_detail(detail):
    """
    将 DRF 默认的英文认证错误消息翻译为中文。

    常见英文消息及对应翻译：
        "Authentication credentials were not provided." → "身份认证信息未提供"
        "Given token not valid for any token type"      → "Token 无效或已过期"
        "No active account found with the given credentials" → "用户名或密码错误"
        "Token is invalid or expired"                   → "Token 无效或已过期"
    """
    translations = {
        'Authentication credentials were not provided.': '身份认证信息未提供',
        'Given token not valid for any token type': 'Token 无效或已过期',
        'No active account found with the given credentials': '用户名或密码错误',
        'Token is invalid or expired': 'Token 无效或已过期',
        'Token is blacklisted': 'Token 已失效',
        'User not found': '用户不存在',
        'User is inactive': '用户已被禁用',
    }
    detail_str = str(detail)
    for en, zh in translations.items():
        if en in detail_str:
            return zh
    return None
