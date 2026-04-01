"""
通用工具函数

提供项目中多处复用的安全/网络工具：
    - generate_secure_token: 生成密码学安全的随机 token
    - sign_token / verify_signed_token: HMAC-SHA256 签名与验证
    - get_client_ip: 从请求中提取客户端真实 IP
"""
import hashlib
import hmac
import secrets
import time

from django.conf import settings


def generate_secure_token(length=64):
    """
    生成密码学安全的随机 token。

    使用 secrets.token_urlsafe()，底层基于 os.urandom()，
    生成的 token 是 URL-safe 的 Base64 编码字符串。

    参数:
        length: 随机字节数（注意：Base64 编码后字符串长度约为 length * 4/3）

    返回:
        str: URL-safe 的随机 token

    用途:
        - 密码重置 token
        - 导出下载 token
        - 其他需要不可预测随机值的场景
    """
    return secrets.token_urlsafe(length)


def sign_token(payload: str) -> str:
    """
    对 payload 做 HMAC-SHA256 签名。

    使用 Django SECRET_KEY 的前 32 字节作为签名密钥。
    签名结果为 64 字符的十六进制字符串。

    参数:
        payload: 待签名的字符串

    返回:
        str: HMAC-SHA256 签名（hex 格式）

    用途:
        - Keyset 游标签名（防篡改）
        - 其他需要完整性校验的场景
    """
    key = settings.SECRET_KEY[:32].encode()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def verify_signed_token(payload: str, signature: str) -> bool:
    """
    验证 HMAC-SHA256 签名。

    使用 hmac.compare_digest() 进行常量时间比较，
    防止时序攻击（timing attack）。

    参数:
        payload:   原始字符串
        signature: 待验证的签名

    返回:
        bool: 签名是否匹配
    """
    expected = sign_token(payload)
    return hmac.compare_digest(expected, signature)


def get_client_ip(request) -> str:
    """
    从请求中提取客户端真实 IP。

    优先级：
    1. HTTP_X_FORWARDED_FOR（经过反向代理/负载均衡器时设置）
       取第一个 IP（最左边的是原始客户端 IP）
    2. REMOTE_ADDR（直连时的客户端 IP）
    3. 兜底返回 '0.0.0.0'

    注意：
        X-Forwarded-For 可以被客户端伪造，生产环境应在 Nginx 层
        覆盖此头部（proxy_set_header X-Forwarded-For $remote_addr;）
    """
    x_forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded:
        # X-Forwarded-For 格式: "client, proxy1, proxy2"
        return x_forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '0.0.0.0')
