"""
审计日志视图 — 查询 + 统计（仅 admin）

提供两个端点：
    GET /api/audit-logs/       — 审计日志列表（分页 + 筛选）
    GET /api/audit-logs/stats/ — 审计日志统计（按动作/用户/日期聚合）
"""
from django.db.models import Count
from django.db.models.functions import TruncDate
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiExample
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.audit.decorators import audit_log
from apps.audit.models import AuditLog
from apps.common.permissions import IsAdmin
from apps.common.response import success_response


class AuditLogSerializer(serializers.ModelSerializer):
    """审计日志序列化器"""
    class Meta:
        model = AuditLog
        fields = [
            'id', 'username', 'ip_address', 'action', 'result',
            'detail', 'response_code', 'request_id', 'created_at',
        ]


class AuditLogListView(APIView):
    """
    GET /api/audit-logs/
    审计日志查询 — 仅 admin 可访问

    支持筛选：action, username, result, start_time, end_time, ip_address
    支持分页：page, page_size
    """
    permission_classes = [IsAuthenticated, IsAdmin]

    @extend_schema(
        tags=['审计'],
        summary='审计日志列表',
        description=(
            '查询审计日志，支持多维度筛选和分页。\n\n'
            '**权限**：仅 admin\n\n'
            '**筛选参数**：\n'
            '| 参数 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| action | string | 动作类型（如 login_success, export_request） |\n'
            '| username | string | 操作者用户名（模糊匹配） |\n'
            '| result | string | 结果：success / failure / denied |\n'
            '| start_time | datetime | 开始时间 |\n'
            '| end_time | datetime | 结束时间 |\n'
            '| ip_address | string | IP 地址（精确匹配） |\n\n'
            '**分页参数**：\n'
            '| 参数 | 类型 | 默认值 | 说明 |\n'
            '|------|------|--------|------|\n'
            '| page | int | 1 | 页码 |\n'
            '| page_size | int | 50 | 每页条数（最大200） |'
        ),
        parameters=[
            OpenApiParameter(name='action', description='动作类型', type=str),
            OpenApiParameter(name='username', description='用户名（模糊匹配）', type=str),
            OpenApiParameter(name='result', description='结果：success/failure/denied', type=str),
            OpenApiParameter(name='start_time', description='开始时间', type=str),
            OpenApiParameter(name='end_time', description='结束时间', type=str),
            OpenApiParameter(name='ip_address', description='IP 地址', type=str),
            OpenApiParameter(name='page', description='页码（默认1）', type=int),
            OpenApiParameter(name='page_size', description='每页条数（默认50，最大200）', type=int),
        ],
        examples=[
            OpenApiExample(
                '响应示例',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'total': 1250,
                        'page': 1,
                        'page_size': 50,
                        'results': [
                            {
                                'id': 100,
                                'username': 'admin',
                                'ip_address': '192.168.1.100',
                                'action': 'login_success',
                                'result': 'success',
                                'detail': 'user=admin',
                                'response_code': 200,
                                'request_id': 'a1b2c3d4-...',
                                'created_at': '2025-01-07T14:30:00+08:00',
                            },
                        ],
                    },
                },
                response_only=True,
            ),
        ],
    )
    @audit_log('audit_query')
    def get(self, request):
        request_id = getattr(request, 'request_id', '')
        qs = AuditLog.objects.all()

        # 筛选
        action = request.query_params.get('action')
        if action:
            qs = qs.filter(action=action)

        username = request.query_params.get('username')
        if username:
            qs = qs.filter(username__icontains=username)

        result = request.query_params.get('result')
        if result and result in ('success', 'failure', 'denied'):
            qs = qs.filter(result=result)

        start_time = request.query_params.get('start_time')
        if start_time:
            qs = qs.filter(created_at__gte=start_time)

        end_time = request.query_params.get('end_time')
        if end_time:
            qs = qs.filter(created_at__lte=end_time)

        ip_address = request.query_params.get('ip_address')
        if ip_address:
            qs = qs.filter(ip_address=ip_address)

        # 排序（最新在前）
        qs = qs.order_by('-created_at')

        # 分页
        total = qs.count()
        try:
            page = max(int(request.query_params.get('page', 1)), 1)
            page_size = min(max(int(request.query_params.get('page_size', 50)), 1), 200)
        except (ValueError, TypeError):
            page = 1
            page_size = 50

        offset = (page - 1) * page_size
        results = qs[offset:offset + page_size]

        serializer = AuditLogSerializer(results, many=True)
        return success_response(
            data={
                'total': total,
                'page': page,
                'page_size': page_size,
                'results': serializer.data,
            },
            request_id=request_id,
        )


class AuditLogStatsView(APIView):
    """
    GET /api/audit-logs/stats/
    审计日志统计 — 仅 admin 可访问
    """
    permission_classes = [IsAuthenticated, IsAdmin]

    @extend_schema(
        tags=['审计'],
        summary='审计日志统计',
        description=(
            '返回审计日志的聚合统计数据。\n\n'
            '**权限**：仅 admin\n\n'
            '**统计维度**：\n'
            '- 按动作类型分组计数\n'
            '- 按结果分组计数\n'
            '- 最近 7 天每日操作量趋势\n'
            '- 最活跃用户 Top10'
        ),
        parameters=[
            OpenApiParameter(name='days', description='统计天数（默认7，最大90）', type=int),
        ],
        examples=[
            OpenApiExample(
                '统计响应',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'by_action': [
                            {'action': 'login_success', 'count': 520},
                            {'action': 'export_request', 'count': 85},
                        ],
                        'by_result': [
                            {'result': 'success', 'count': 1100},
                            {'result': 'failure', 'count': 150},
                        ],
                        'daily_trend': [
                            {'date': '2025-01-01', 'count': 180},
                            {'date': '2025-01-02', 'count': 210},
                        ],
                        'top_users': [
                            {'username': 'admin', 'count': 350},
                            {'username': 'manager1', 'count': 120},
                        ],
                    },
                },
                response_only=True,
            ),
        ],
    )
    def get(self, request):
        request_id = getattr(request, 'request_id', '')
        days = min(int(request.query_params.get('days', 7)), 90)

        from django.utils import timezone
        from datetime import timedelta
        since = timezone.now() - timedelta(days=days)

        qs = AuditLog.objects.filter(created_at__gte=since)

        # 按动作分组
        by_action = list(
            qs.values('action')
            .annotate(count=Count('id'))
            .order_by('-count')
        )

        # 按结果分组
        by_result = list(
            qs.values('result')
            .annotate(count=Count('id'))
            .order_by('-count')
        )

        # 每日趋势
        daily_trend = list(
            qs.annotate(date=TruncDate('created_at'))
            .values('date')
            .annotate(count=Count('id'))
            .order_by('date')
        )
        for item in daily_trend:
            item['date'] = item['date'].isoformat()

        # 最活跃用户 Top10
        top_users = list(
            qs.exclude(username='')
            .values('username')
            .annotate(count=Count('id'))
            .order_by('-count')[:10]
        )

        return success_response(
            data={
                'by_action': by_action,
                'by_result': by_result,
                'daily_trend': daily_trend,
                'top_users': top_users,
            },
            request_id=request_id,
        )
