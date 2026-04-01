"""
导出模型 — 导出任务记录 + 下载 Token
"""
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone


class ExportTask(models.Model):
    """导出任务"""
    STATUS_CHOICES = [
        ('pending', '等待中'),
        ('processing', '处理中'),
        ('completed', '已完成'),
        ('failed', '失败'),
    ]

    TYPE_CHOICES = [
        ('all_history', '历史数据'),
        ('main_data', '主数据'),
    ]

    task_id = models.CharField('任务ID', max_length=64, unique=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='export_tasks',
    )
    export_type = models.CharField('导出类型', max_length=32, choices=TYPE_CHOICES)
    export_format = models.CharField('导出格式', max_length=8, default='xlsx', choices=[('xlsx', 'Excel'), ('csv', 'CSV'), ('json', 'JSON')])
    status = models.CharField('状态', max_length=16, choices=STATUS_CHOICES, default='pending')
    filters = models.JSONField('筛选条件', default=dict)
    total_rows = models.IntegerField('总行数', default=0)
    file_path = models.CharField('文件路径', max_length=512, default='')
    error_message = models.TextField('错误信息', default='')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    completed_at = models.DateTimeField('完成时间', null=True, blank=True)

    class Meta:
        db_table = 'export_task'
        ordering = ['-created_at']
        verbose_name = '导出任务'

    def __str__(self):
        return f'{self.task_id} ({self.status})'


class ExportDownloadToken(models.Model):
    """导出下载 Token — 一次性 + 过期 + 鉴权"""
    token = models.CharField('Token', max_length=128, unique=True, db_index=True)
    task = models.ForeignKey(ExportTask, on_delete=models.CASCADE, related_name='download_tokens')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
    )
    is_used = models.BooleanField('是否已使用', default=False)
    expires_at = models.DateTimeField('过期时间')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        db_table = 'export_download_token'
        verbose_name = '下载Token'

    def is_valid(self):
        return not self.is_used and timezone.now() < self.expires_at

    @classmethod
    def create_for_task(cls, task, user):
        expire_seconds = getattr(settings, 'EXPORT_TOKEN_EXPIRE_SECONDS', 3600)
        return cls.objects.create(
            token=secrets.token_urlsafe(48),
            task=task,
            user=user,
            expires_at=timezone.now() + timezone.timedelta(seconds=expire_seconds),
        )
