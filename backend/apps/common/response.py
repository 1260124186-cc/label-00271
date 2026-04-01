"""
统一响应格式工具

所有 API 接口使用统一的响应格式：
    {
        "code": 0,           // 业务状态码，0 表示成功
        "message": "ok",     // 人类可读的消息
        "data": {...},       // 业务数据（成功时）或错误详情（失败时）
        "request_id": "..."  // 请求追踪 ID（可选，有值时才返回）
    }

使用方式：
    from apps.common.response import success_response, error_response

    # 成功响应
    return success_response(data={'id': 1}, message='创建成功', status_code=201)

    # 错误响应
    return error_response(message='用户不存在', code=40400, status_code=404)
"""
from rest_framework.response import Response


def success_response(data=None, message='ok', code=0, status_code=200, request_id=None):
    """
    构造成功响应。

    参数:
        data:        业务数据（任意可序列化类型）
        message:     成功消息（默认 'ok'）
        code:        业务状态码（默认 0，表示成功）
        status_code: HTTP 状态码（默认 200）
        request_id:  请求追踪 ID（有值时才包含在响应中）

    返回:
        Response: DRF Response 对象
    """
    payload = {
        'code': code,
        'message': message,
        'data': data,
    }
    if request_id:
        payload['request_id'] = request_id
    return Response(payload, status=status_code)


def error_response(message='请求错误', code=40000, data=None, status_code=400, request_id=None):
    """
    构造错误响应。

    参数:
        message:     错误消息
        code:        业务错误码（默认 40000，参数校验失败）
        data:        错误详情（如字段级别的校验错误）
        status_code: HTTP 状态码（默认 400）
        request_id:  请求追踪 ID

    返回:
        Response: DRF Response 对象

    常用错误码：
        40000 — 参数校验失败
        40001 — 业务逻辑错误（如无效 token）
        40002 — 资源已过期（如下载链接过期）
        40100 — 未认证
        40101 — 认证失败
        40300 — 权限不足
        40301 — 特定操作被禁止（如不能修改自己的角色）
        40400 — 资源不存在
        42900 — 限流
        50000 — 服务器内部错误
        50001 — 导出失败
    """
    payload = {
        'code': code,
        'message': message,
        'data': data,
    }
    if request_id:
        payload['request_id'] = request_id
    return Response(payload, status=status_code)
