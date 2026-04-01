"""
安全扫描模型 — 持久化扫描结果

用于：
    1. 记录每次安全扫描的结果（手动触发 / 定时任务）
    2. 追踪安全状态变化趋势
    3. 审计安全扫描历史
"""
from django.db import models


class SecurityScanResult(models.Model):
    """安全扫描结果记录"""
    TRIGGER_CHOICES = [
        ('manual', '手动触发'),
        ('scheduled', '定时任务'),
        ('ci', 'CI/CD'),
    ]

    STATUS_CHOICES = [
        ('pass', '通过'),
        ('warning', '警告'),
        ('critical', '严重'),
    ]

    id = models.BigAutoField(primary_key=True)
    trigger = models.CharField('触发方式', max_length=16, choices=TRIGGER_CHOICES)
    overall_status = models.CharField('总体状态', max_length=16, choices=STATUS_CHOICES)
    critical_count = models.IntegerField('严重问题数', default=0)
    high_count = models.IntegerField('高危问题数', default=0)
    medium_count = models.IntegerField('中危问题数', default=0)
    low_count = models.IntegerField('低危问题数', default=0)
    info_count = models.IntegerField('信息项数', default=0)
    total_findings = models.IntegerField('总发现数', default=0)
    # 完整扫描结果 JSON（包含所有 findings 详情）
    result_json = models.JSONField('扫描结果详情', default=dict)
    scan_duration = models.FloatField('扫描耗时(秒)', default=0.0)
    created_at = models.DateTimeField('扫描时间', auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'security_scan_result'
        verbose_name = '安全扫描结果'
        verbose_name_plural = '安全扫描结果'
        ordering = ['-created_at']

    def __str__(self):
        return f'[{self.created_at}] {self.overall_status} ({self.total_findings} findings)'
