"""
用户模型 — 扩展 AbstractUser，增加 RBAC 角色字段
密码重置 Token 模型 — 一次性 + 过期
"""
import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    """自定义用户模型 — RBAC 角色"""
    ROLE_CHOICES = [
        ('admin', '管理员'),
        ('manager', '管理者'),
        ('viewer', '查看者'),
    ]

    role = models.CharField(
        '角色', max_length=16, choices=ROLE_CHOICES, default='viewer', db_index=True,
    )
    phone = models.CharField('手机号', max_length=20, blank=True, default='')
    is_locked = models.BooleanField('是否锁定', default=False)
    login_fail_count = models.IntegerField('连续登录失败次数', default=0)
    locked_until = models.DateTimeField('锁定截止时间', null=True, blank=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        db_table = 'sys_user'
        verbose_name = '用户'
        verbose_name_plural = '用户'

    def is_account_locked(self):
        """检查账户是否处于锁定状态"""
        if not self.is_locked:
            return False
        if self.locked_until and timezone.now() > self.locked_until:
            # 锁定已过期，自动解锁
            self.is_locked = False
            self.login_fail_count = 0
            self.locked_until = None
            self.save(update_fields=['is_locked', 'login_fail_count', 'locked_until'])
            return False
        return True

    def record_login_failure(self, max_attempts=5, lockout_minutes=30):
        """记录登录失败，达到阈值则锁定"""
        self.login_fail_count += 1
        if self.login_fail_count >= max_attempts:
            self.is_locked = True
            self.locked_until = timezone.now() + timezone.timedelta(minutes=lockout_minutes)
        self.save(update_fields=['login_fail_count', 'is_locked', 'locked_until'])

    def reset_login_failures(self):
        """登录成功后重置失败计数"""
        if self.login_fail_count > 0:
            self.login_fail_count = 0
            self.is_locked = False
            self.locked_until = None
            self.save(update_fields=['login_fail_count', 'is_locked', 'locked_until'])


class PasswordResetToken(models.Model):
    """密码重置 Token — 一次性 + 过期"""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='password_reset_tokens',
    )
    token = models.CharField('Token', max_length=128, unique=True, db_index=True)
    is_used = models.BooleanField('是否已使用', default=False)
    expires_at = models.DateTimeField('过期时间')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        db_table = 'sys_password_reset_token'
        verbose_name = '密码重置Token'

    def is_valid(self):
        return not self.is_used and timezone.now() < self.expires_at

    @classmethod
    def create_for_user(cls, user, expire_minutes=30):
        import secrets
        token = secrets.token_urlsafe(48)
        return cls.objects.create(
            user=user,
            token=token,
            expires_at=timezone.now() + timezone.timedelta(minutes=expire_minutes),
        )
