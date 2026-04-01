"""
Celery 配置 — 异步导出 / 增量聚合任务
"""
import os
from pathlib import Path

from celery import Celery
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / '.env')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

app = Celery('guild_system')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks(['apps.exports', 'apps.reports'])
