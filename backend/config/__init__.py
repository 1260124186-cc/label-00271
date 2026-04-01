"""config 包初始化 — 确保 Celery app 被加载"""
from .celery import app as celery_app

__all__ = ('celery_app',)
