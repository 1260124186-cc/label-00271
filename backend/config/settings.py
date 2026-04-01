"""
Django settings — 安全合规 + 百万级性能优化
所有敏感配置来自环境变量，禁止明文
"""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

# ============================================================
# 基础路径 & 环境变量
# ============================================================
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def env(key, default=None, cast=str):
    """安全读取环境变量"""
    val = os.environ.get(key, default)
    if val is None:
        raise ValueError(f"环境变量 {key} 未设置且无默认值")
    if cast is bool:
        return str(val).lower() in ('true', '1', 'yes')
    return cast(val)


# ============================================================
# 安全核心
#
# 密钥轮换策略：
#   1. DJANGO_SECRET_KEY：更新环境变量后重启服务即可生效。
#      旧 session 会失效（本项目纯 JWT 无 session，影响可忽略）。
#   2. JWT_SECRET_KEY：更新后所有已签发的 Access/Refresh Token 失效，
#      用户需重新登录。建议在低峰期执行，配合前端自动跳转登录页。
#   3. 轮换步骤：
#      a) 生成新密钥：python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
#      b) 更新 .env 中对应变量
#      c) 重启所有 Django / Celery 进程
#      d) 确认服务正常后删除旧密钥记录
#   4. 结构上不阻塞轮换：所有密钥均通过环境变量注入，
#      无硬编码、无数据库存储，更换只需改环境变量 + 重启。
# ============================================================
SECRET_KEY = env('DJANGO_SECRET_KEY')
DEBUG = env('DJANGO_DEBUG', 'False', bool)
ALLOWED_HOSTS = env('DJANGO_ALLOWED_HOSTS', '127.0.0.1,localhost').split(',')

# ============================================================
# Application definition
# ============================================================
INSTALLED_APPS = [
    # Django built-in
    'django.contrib.auth',
    'django.contrib.contenttypes',
    # Third-party
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'django_filters',
    'corsheaders',
    'django_redis',
    'drf_spectacular',
    # Project apps
    'apps.accounts',
    'apps.data',
    'apps.reports',
    'apps.exports',
    'apps.audit',
    'apps.common',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.common.CommonMiddleware',
    # 纯 JWT API 不需要 Session/CSRF
    # 'django.middleware.csrf.CsrfViewMiddleware',
    # 'django.contrib.sessions.middleware.SessionMiddleware',
    # 'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.common.middleware.RequestIDMiddleware',
    'apps.common.middleware.PerformanceMonitorMiddleware',
    'apps.common.monitoring.QueryCountMiddleware',
    'apps.common.security.SecurityHeadersMiddleware',
    'apps.audit.middleware.AuditLogMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# 最小模板配置 — 仅供 drf-spectacular Swagger/ReDoc 页面渲染
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,   # 允许从已安装 app 中加载模板（drf_spectacular 需要）
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
            ],
        },
    },
]

# ============================================================
# 自定义用户模型
# ============================================================
AUTH_USER_MODEL = 'accounts.User'

# ============================================================
# 数据库 — 自测/服务用 SQLite 文件，pytest 用内存，否则 MySQL
# ⚠️ SQLite 仅用于本地开发/自测，生产环境必须设置 RUN_WITH_SQLITE=0 使用 MySQL
# ============================================================
if os.environ.get('RUN_WITH_SQLITE') == '1':
    if not DEBUG:
        import warnings
        warnings.warn(
            'RUN_WITH_SQLITE=1 在非 DEBUG 模式下启用，'
            '生产环境必须使用 MySQL（设置 RUN_WITH_SQLITE=0）',
            RuntimeWarning,
            stacklevel=1,
        )
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': str(BASE_DIR / 'db.sqlite3'),
        }
    }
elif os.environ.get('USE_SQLITE_FOR_TEST') == '1':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': ':memory:',
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': env('DB_NAME'),
            'USER': env('DB_USER'),
            'PASSWORD': env('DB_PASSWORD'),
            'HOST': env('DB_HOST', '127.0.0.1'),
            'PORT': env('DB_PORT', '3306'),
            'CHARSET': env('DB_CHARSET', 'utf8mb4'),
            'OPTIONS': {
                'charset': 'utf8mb4',
                'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
                'connect_timeout': 5,
            },
            'CONN_MAX_AGE': 600,
        }
    }

# ============================================================
# 密码哈希 — Argon2 优先
# ============================================================
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
]

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ============================================================
# Redis 缓存
# ============================================================
CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': env('CACHE_REDIS_URL', 'redis://127.0.0.1:6379/1'),
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
        },
        'TIMEOUT': 300,
    }
}

# ============================================================
# DRF 全局配置
# ============================================================
REST_FRAMEWORK = {
    # 默认鉴权：JWT
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    # 默认权限：必须认证
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    # 过滤
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
    ),
    # 分页 — 全局关闭，各接口自行指定 Keyset
    'DEFAULT_PAGINATION_CLASS': None,
    # 限流
    'DEFAULT_THROTTLE_CLASSES': (
        'rest_framework.throttling.ScopedRateThrottle',
    ),
    'DEFAULT_THROTTLE_RATES': {
        'login': env('LOGIN_RATE_LIMIT', '5/min'),
        'password_reset': env('PASSWORD_RESET_RATE_LIMIT', '3/hour'),
        'export': env('EXPORT_RATE_LIMIT', '10/hour'),
        'report': env('REPORT_RATE_LIMIT', '60/min'),
    },
    # 异常处理
    'EXCEPTION_HANDLER': 'apps.common.exceptions.custom_exception_handler',
    # 渲染器 — 仅 JSON
    'DEFAULT_RENDERER_CLASSES': (
        'rest_framework.renderers.JSONRenderer',
    ),
    # API Schema — drf-spectacular
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
}

# ============================================================
# drf-spectacular — API 文档配置
# ============================================================
SPECTACULAR_SETTINGS = {
    'TITLE': '主播/视频公会状态采集与报表系统 API',
    'DESCRIPTION': (
        '## 概述\n'
        '本系统提供主播/视频公会状态数据的采集、报表、导出等功能。\n\n'
        '## 认证方式\n'
        '所有需要认证的接口使用 JWT Bearer Token。\n'
        '在 Swagger UI 中点击 "Authorize" 按钮，输入 `Bearer <access_token>`。\n\n'
        '## 分页\n'
        '列表接口使用 Keyset Pagination（游标分页），通过 `cursor` 和 `page_size` 参数控制。\n'
        '`page_size` 默认 50，最大 200。\n\n'
        '## 统一响应格式\n'
        '```json\n'
        '{"code": 0, "message": "ok", "data": {...}, "request_id": "..."}\n'
        '```\n'
        '- `code=0` 表示成功\n'
        '- `code=40100` 未认证\n'
        '- `code=40300` 权限不足\n'
        '- `code=42900` 限流\n'
        '- `code=50000` 服务器错误\n'
    ),
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'COMPONENT_SPLIT_REQUEST': True,
    'TAGS': [
        {'name': '认证', 'description': '注册、登录、密码重置、Token 刷新'},
        {'name': '用户管理', 'description': '用户列表、详情、角色变更（仅 admin）'},
        {'name': '数据列表', 'description': '历史数据、主数据列表（Keyset 分页）'},
        {'name': '报表', 'description': '卡片指标、图表数据（Redis 缓存）'},
        {'name': '导出', 'description': '数据导出（同步/异步）、下载'},
        {'name': '监控', 'description': '健康检查、性能指标、安全扫描'},
    ],
}

# ============================================================
# SimpleJWT 配置
#
# 密钥轮换：更新 JWT_SECRET_KEY 环境变量后重启服务，
# 所有已签发 Token 自动失效（BLACKLIST_AFTER_ROTATION 已启用）。
# ROTATE_REFRESH_TOKENS=True 确保每次刷新都签发新 Refresh Token，
# 旧 Token 自动加入黑名单，缩小泄露窗口。
# ============================================================
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(
        minutes=int(env('JWT_ACCESS_TOKEN_LIFETIME_MINUTES', '30'))
    ),
    'REFRESH_TOKEN_LIFETIME': timedelta(
        hours=int(env('JWT_REFRESH_TOKEN_LIFETIME_HOURS', '24'))
    ),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'SIGNING_KEY': env('JWT_SECRET_KEY', SECRET_KEY),
    'ALGORITHM': 'HS256',
    'AUTH_HEADER_TYPES': ('Bearer',),
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'TOKEN_OBTAIN_SERIALIZER': 'apps.accounts.serializers.CustomTokenObtainPairSerializer',
}

# ============================================================
# CORS — 白名单
# ============================================================
CORS_ALLOWED_ORIGINS = env(
    'CORS_ALLOWED_ORIGINS', 'http://localhost:3000'
).split(',')
CORS_ALLOW_CREDENTIALS = True

# ============================================================
# Celery 配置
# ============================================================
CELERY_BROKER_URL = env('CELERY_BROKER_URL', 'redis://127.0.0.1:6379/2')
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'Asia/Shanghai'

# Celery Beat 定时任务调度
# sync_anchor_first_seen: 每天 01:30 增量同步首次出现表
# aggregate_daily_summary: 每天 02:00 聚合每日汇总（依赖 sync 完成）
from celery.schedules import crontab  # noqa: E402

CELERY_BEAT_SCHEDULE = {
    'sync-anchor-first-seen': {
        'task': 'reports.sync_anchor_first_seen',
        'schedule': crontab(hour=1, minute=30),
        'options': {'queue': 'reports'},
    },
    'aggregate-daily-summary': {
        'task': 'reports.aggregate_daily_summary',
        'schedule': crontab(hour=2, minute=0),
        'options': {'queue': 'reports'},
    },
    'scheduled-security-scan': {
        'task': 'common.scheduled_security_scan',
        'schedule': crontab(day_of_week=1, hour=3, minute=0),  # 每周一凌晨 3:00
        'options': {'queue': 'default'},
    },
}

# ============================================================
# 导出配置
# ============================================================
EXPORT_SYNC_MAX_ROWS = int(env('EXPORT_SYNC_MAX_ROWS', '50000'))
EXPORT_FILE_DIR = env('EXPORT_FILE_DIR', str(BASE_DIR / 'exports'))
EXPORT_TOKEN_EXPIRE_SECONDS = int(env('EXPORT_TOKEN_EXPIRE_SECONDS', '3600'))

# ============================================================
# 报表缓存 TTL
# ============================================================
REPORT_CACHE_TTL = int(env('REPORT_CACHE_TTL', '300'))

# ============================================================
# Email (密码找回)
# ============================================================
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = env('EMAIL_HOST', 'smtp.example.com')
EMAIL_PORT = int(env('EMAIL_PORT', '587'))
EMAIL_HOST_USER = env('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = env('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = env('EMAIL_USE_TLS', 'True', bool)

# ============================================================
# 安全 Headers (生产环境)
# ============================================================
if not DEBUG:
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = 'DENY'
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

# ============================================================
# 日志 — 脱敏，禁止记录密码/token/密钥
# ============================================================
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{asctime}] {levelname} {name} {message}',
            'style': '{',
        },
    },
    'filters': {
        'sensitive_filter': {
            '()': 'apps.common.log_filters.SensitiveDataFilter',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
            'filters': ['sensitive_filter'],
        },
        'file': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': str(BASE_DIR / 'logs' / 'app.log'),
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 10,
            'formatter': 'verbose',
            'filters': ['sensitive_filter'],
        },
    },
    'root': {
        'handlers': ['console', 'file'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {'handlers': ['console', 'file'], 'level': 'WARNING', 'propagate': False},
        'apps': {'handlers': ['console', 'file'], 'level': 'INFO', 'propagate': False},
        'audit': {'handlers': ['console', 'file'], 'level': 'INFO', 'propagate': False},
    },
}

# ============================================================
# 国际化
# ============================================================
LANGUAGE_CODE = 'zh-hans'
TIME_ZONE = 'Asia/Shanghai'
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
