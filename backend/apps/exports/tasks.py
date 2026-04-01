"""
导出 Celery 异步任务
"""
import logging

from celery import shared_task
from django.utils import timezone

from .models import ExportTask
from .services import generate_export_sync, generate_export_csv, generate_export_json

logger = logging.getLogger('apps')


@shared_task(name='exports.async_export_task', bind=True, max_retries=2)
def async_export_task(self, task_id):
    """
    异步导出任务 — 超过 50k 行时由 Celery worker 执行
    支持 xlsx、csv 和 json 格式
    """
    try:
        task = ExportTask.objects.get(task_id=task_id)
    except ExportTask.DoesNotExist:
        logger.error(f'导出任务不存在: {task_id}')
        return

    task.status = 'processing'
    task.save(update_fields=['status'])

    try:
        export_format = getattr(task, 'export_format', 'xlsx') or 'xlsx'
        if export_format == 'csv':
            file_path = generate_export_csv(task)
        elif export_format == 'json':
            filters = task.filters or {}
            ordering = filters.pop('ordering', '')
            file_path = generate_export_json(task.export_type, filters, task=task, ordering=ordering)
        else:
            file_path = generate_export_sync(task)

        task.status = 'completed'
        task.file_path = file_path
        task.completed_at = timezone.now()
        task.save(update_fields=['status', 'file_path', 'completed_at'])
        logger.info(f'异步导出完成: {task_id} format={export_format}')
    except Exception as exc:
        task.status = 'failed'
        task.error_message = str(exc)[:500]
        task.save(update_fields=['status', 'error_message'])
        logger.exception(f'异步导出失败: {task_id}')
        raise self.retry(exc=exc, countdown=60)
