"""
RBAC 权限类 — 基于角色的访问控制

角色层级：
    admin   — 最高权限，可管理用户、分配角色、查看所有数据、导出
    manager — 中间权限，可查看数据、导出（受限）
    viewer  — 最低权限，仅可查看报表和列表，不能导出

使用方式：
    class MyView(APIView):
        permission_classes = [IsAuthenticated, IsAdmin]  # 仅 admin

    class ExportView(APIView):
        permission_classes = [IsAuthenticated, CanExport]  # admin + manager

权限检查顺序：
    1. DRF 先检查 IsAuthenticated（未认证返回 401）
    2. 再检查自定义权限类（权限不足返回 403）
"""
from rest_framework.permissions import BasePermission


class IsAdmin(BasePermission):
    """
    仅 admin 角色可访问。

    适用场景：用户管理、角色分配等管理功能。
    """
    message = '仅管理员可执行此操作'

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role == 'admin'
        )


class IsManagerOrAbove(BasePermission):
    """
    admin 或 manager 角色可访问。

    适用场景：需要一定权限但不限于管理员的功能。
    """
    message = '需要 manager 或更高权限'

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role in ('admin', 'manager')
        )


class IsViewer(BasePermission):
    """
    任何已认证用户（含 viewer）可访问。

    等价于 IsAuthenticated，但语义更明确。
    适用场景：报表查看、列表浏览等所有角色都能使用的功能。
    """
    message = '需要登录'

    def has_permission(self, request, view):
        return request.user and request.user.is_authenticated


class CanExport(BasePermission):
    """
    导出权限：admin 和 manager 可导出，viewer 禁止。

    权限矩阵：
        admin   → 允许（全量导出）
        manager → 允许（受限导出）
        viewer  → 禁止（返回 403）

    适用场景：数据导出接口。
    """
    message = '您没有导出权限，请联系管理员'

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        return request.user.role in ('admin', 'manager')
