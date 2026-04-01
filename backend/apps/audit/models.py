"""
审计日志模型 — 记录关键操作：登录失败、重置密码、导出、用户/权限变更、敏感查询
字段：操作者、时间、IP、动作、结果、请求摘要（脱敏）
"""
from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    ACTION_CHOICES = [
        # 认证
        ('login_success', '登录成功'),
        ('login_failed', '登录失败'),
        ('logout', '登出'),
        ('register', '注册'),
        ('token_refresh', 'Token 刷新'),
        # 密码
        ('password_reset_request', '密码重置请求'),
        ('password_reset_done', '密码重置完成'),
        # 用户管理
        ('user_create', '创建用户'),
        ('user_update', '更新用户'),
        ('user_delete', '删除用户'),
        ('role_change', '角色变更'),
        ('profile_view', '查看个人信息'),
        # 数据
        ('sensitive_query', '敏感查询'),
        ('report_view', '查看报表'),
        # 导出
        ('export_request', '导出请求'),
        ('export_download', '导出下载'),
        # 监控 & 安全
        ('security_scan', '安全扫描'),
        ('metrics_view', '查看性能指标'),
        ('audit_query', '审计日志查询'),
    ]

    RESULT_CHOICES = [
        ('success', '成功'),
        ('failure', '失败'),
        ('denied', '拒绝'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name='操作者',
        db_index=True,
    )
    username = models.CharField('操作者用户名', max_length=150, default='')
    action = models.CharField('动作', max_length=32, choices=ACTION_CHOICES, db_index=True)
    result = models.CharField('结果', max_length=16, choices=RESULT_CHOICES, default='success')
    ip_address = models.GenericIPAddressField('IP 地址', null=True, blank=True)
    method = models.CharField('HTTP 方法', max_length=10, default='')
    path = models.CharField('请求路径', max_length=512, default='')
    request_summary = models.TextField('请求摘要（脱敏）', default='')
    response_code = models.IntegerField('响应状态码', null=True, blank=True)
    detail = models.TextField('详情', default='')
    request_id = models.CharField('请求ID', max_length=64, default='', db_index=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'audit_log'
        ordering = ['-created_at']
        verbose_name = '审计日志'
        verbose_name_plural = '审计日志'
        indexes = [
            models.Index(fields=['-created_at', 'action'], name='idx_audit_time_action'),
            models.Index(fields=['user', '-created_at'], name='idx_audit_user_time'),
        ]

    def __str__(self):
        return f'[{self.created_at}] {self.username} {self.action} {self.result}'
