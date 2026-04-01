"""
日志脱敏过滤器 — 禁止记录密码/JWT/token/DB密码/敏感信息

设计目标：
    确保应用日志中不包含任何敏感信息，即使开发者在代码中不小心
    将敏感数据写入日志，过滤器也会自动替换为 '***'。

工作原理：
    作为 Python logging.Filter 的子类，在日志记录被写入 handler 之前
    对 record.msg 和 record.args 做正则替换。

覆盖的敏感信息类型：
    1. password/passwd/pwd=xxx     → password=***
    2. token/jwt/secret/api_key=xxx → token=***
    3. Bearer eyJxxx...            → Bearer ***
    4. DB_PASSWORD/EMAIL_HOST_PASSWORD=xxx → DB_PASSWORD=***

配置方式（settings.py LOGGING）：
    'filters': {
        'sensitive': {
            '()': 'apps.common.log_filters.SensitiveDataFilter',
        },
    },
    'handlers': {
        'file': {
            'filters': ['sensitive'],
            ...
        },
    },
"""
import logging
import re


class SensitiveDataFilter(logging.Filter):
    """
    日志脱敏过滤器。

    对日志消息（msg）和参数（args）中的敏感信息做正则替换。
    过滤器不会丢弃任何日志记录（filter() 始终返回 True），
    只做内容替换。

    正则模式说明：
        - 大小写不敏感（re.IGNORECASE）
        - 匹配 key=value 或 key: value 格式
        - value 部分匹配到下一个空白字符为止（\\S+）
    """

    # 脱敏正则模式列表：(编译后的正则, 替换字符串)
    PATTERNS = [
        # 密码类：password=xxx, passwd=xxx, pwd=xxx
        (re.compile(r'(password|passwd|pwd)\s*[=:]\s*\S+', re.IGNORECASE), r'\1=***'),
        # Token 类：token=xxx, jwt=xxx, secret=xxx, api_key=xxx
        (re.compile(r'(token|jwt|secret|api_key|apikey)\s*[=:]\s*\S+', re.IGNORECASE), r'\1=***'),
        # Bearer Token：Authorization: Bearer eyJxxx...
        (re.compile(r'Bearer\s+\S+', re.IGNORECASE), 'Bearer ***'),
        # 环境变量中的敏感配置
        (re.compile(r'(DB_PASSWORD|EMAIL_HOST_PASSWORD)\s*=\s*\S+', re.IGNORECASE), r'\1=***'),
    ]

    def filter(self, record):
        """
        对日志记录做脱敏处理。

        处理两个位置：
        1. record.msg — 日志消息字符串
        2. record.args — 日志参数（用于 % 格式化的参数元组）

        返回:
            True — 始终返回 True，不丢弃任何日志记录
        """
        # --- 处理消息字符串 ---
        if record.msg and isinstance(record.msg, str):
            for pattern, replacement in self.PATTERNS:
                record.msg = pattern.sub(replacement, record.msg)

        # --- 处理参数 ---
        # logging 的 args 可能是 tuple、单个值或 None
        if record.args:
            new_args = []
            for arg in (record.args if isinstance(record.args, tuple) else (record.args,)):
                if isinstance(arg, str):
                    for pattern, replacement in self.PATTERNS:
                        arg = pattern.sub(replacement, arg)
                new_args.append(arg)
            record.args = tuple(new_args) if len(new_args) > 1 else new_args[0]

        return True
