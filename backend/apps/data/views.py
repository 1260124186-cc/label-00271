"""
数据列表视图 — Keyset 分页 + 白名单过滤 + .only() 限制字段 + 排序
包含 drf-spectacular 文档注解

排序机制：
    1. 客户端通过 ordering 参数指定排序字段（逗号分隔多字段）
    2. 每个字段必须在白名单中，前缀 - 表示降序
    3. 分页器检测到自定义排序后，自动切换到 id-only 游标模式
    4. 未指定 ordering 时，使用默认排序（collection_time DESC / recent_detection_time DESC）
"""
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiExample, OpenApiResponse
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from apps.common.pagination import AllHistoryPagination, MainDataPagination

from .filters import AllHistoryDataFilter, MainDataFilter
from .models import AllHistoryData, MainData
from .serializers import AllHistoryDataSerializer, MainDataSerializer

# 排序字段白名单（安全：只允许有索引或数据量可控的字段）
ALL_HISTORY_ORDERING_FIELDS = {
    'collection_time', '-collection_time',
    'heat', '-heat',
    'live_views', '-live_views',
    'id', '-id',
    'video_id', '-video_id',
    'guild_status', '-guild_status',
}

MAIN_DATA_ORDERING_FIELDS = {
    'recent_detection_time', '-recent_detection_time',
    'detection_count', '-detection_count',
    'id', '-id',
    'countdown_days', '-countdown_days',
    'cooling_countdown', '-cooling_countdown',
    'status_change_time', '-status_change_time',
}


def _parse_ordering(raw, allowed):
    """
    解析并验证排序参数。

    参数:
        raw:     客户端传入的 ordering 字符串（逗号分隔）
        allowed: 允许的排序字段集合

    返回:
        list: 合法的排序字段列表，空列表表示使用默认排序
    """
    if not raw:
        return []
    fields = [f.strip() for f in raw.split(',') if f.strip()]
    return [f for f in fields if f in allowed]


class AllHistoryDataListView(generics.ListAPIView):
    """
    GET /api/data/all-history/
    Keyset 分页 + 白名单过滤 + 只查必要字段
    """
    serializer_class = AllHistoryDataSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = AllHistoryPagination
    filterset_class = AllHistoryDataFilter

    @extend_schema(
        tags=['数据列表'],
        summary='历史数据列表',
        description=(
            '查询 all_history_data 表，使用 Keyset 分页（游标分页）。\n\n'
            '**分页参数**：`cursor`（游标值）、`page_size`（每页条数，默认50，最大200）\n\n'
            '**筛选参数**：\n'
            '| 参数 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| start_time | datetime | 开始时间（未传默认近7天） |\n'
            '| end_time | datetime | 结束时间 |\n'
            '| live_views_min | int | 最小观看数 |\n'
            '| live_views_max | int | 最大观看数 |\n'
            '| heat_min | int | 最小热度 |\n'
            '| heat_max | int | 最大热度 |\n'
            '| anchor_nickname | string | 主播昵称（模糊匹配，≥2字符） |\n'
            '| video_id | string | 视频ID（精确匹配） |\n'
            '| guild_status | string | 公会状态（精确匹配） |\n\n'
            '**排序参数**：`ordering`\n'
            '| 可选值 | 说明 |\n'
            '|--------|------|\n'
            '| collection_time / -collection_time | 按采集时间升序/降序 |\n'
            '| heat / -heat | 按热度升序/降序 |\n'
            '| live_views / -live_views | 按观看数升序/降序 |\n'
            '| id / -id | 按ID升序/降序 |\n'
            '| video_id / -video_id | 按视频ID升序/降序 |\n'
            '| guild_status / -guild_status | 按公会状态升序/降序 |\n\n'
            '支持多字段排序，逗号分隔，如 `-heat,collection_time`。\n'
            '未指定时默认按 `collection_time DESC` 排序。\n\n'
            '**注意**：使用自定义排序时，分页游标自动切换为 id-only 模式。'
        ),
        parameters=[
            OpenApiParameter(name='cursor', description='游标值（从上一页 next_cursor 获取）', type=str),
            OpenApiParameter(name='page_size', description='每页条数（默认50，最大200）', type=int),
            OpenApiParameter(name='start_time', description='开始时间，如 2025-01-01T00:00:00', type=str),
            OpenApiParameter(name='end_time', description='结束时间，如 2025-01-08T00:00:00', type=str),
            OpenApiParameter(name='live_views_min', description='最小观看数', type=int),
            OpenApiParameter(name='live_views_max', description='最大观看数', type=int),
            OpenApiParameter(name='heat_min', description='最小热度', type=int),
            OpenApiParameter(name='heat_max', description='最大热度', type=int),
            OpenApiParameter(name='anchor_nickname', description='主播昵称（模糊匹配，≥2字符）', type=str),
            OpenApiParameter(name='video_id', description='视频ID（精确匹配）', type=str),
            OpenApiParameter(name='guild_status', description='公会状态（精确匹配）', type=str),
            OpenApiParameter(
                name='ordering',
                description=(
                    '排序字段，支持：collection_time, -collection_time, heat, -heat, '
                    'live_views, -live_views, id, -id, video_id, -video_id, '
                    'guild_status, -guild_status。多字段逗号分隔，如 -heat,collection_time'
                ),
                type=str,
            ),
        ],
        examples=[
            OpenApiExample(
                '按热度降序（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'results': [
                            {
                                'id': 10001, 'anchor_nickname': '主播A',
                                'video_id': 'V001', 'live_views': 15000,
                                'heat': 89500, 'guild_status': '有公会',
                                'last_nickname': '主播A旧名', 'collection_time': '2025-01-07T14:30:00+08:00',
                            },
                            {
                                'id': 10000, 'anchor_nickname': '主播B',
                                'video_id': 'V002', 'live_views': 8200,
                                'heat': 45000, 'guild_status': '未知',
                                'last_nickname': '', 'collection_time': '2025-01-07T14:25:00+08:00',
                            },
                        ],
                        'next_cursor': 'eyJ2IjoiMTAwMDAiLCJpZCI6MTAwMDAsInNpZyI6ImFiYzEyMyJ9',
                        'has_next': True,
                        'page_size': 50,
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='数据列表（Keyset 分页）'),
            401: OpenApiResponse(description='未认证'),
        },
    )
    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)

    def get_queryset(self):
        qs = AllHistoryData.objects.only(
            'id', 'anchor_nickname', 'video_id', 'live_views',
            'heat', 'guild_status', 'last_nickname', 'collection_time',
        )
        # 解析排序参数（白名单校验）
        ordering = _parse_ordering(
            self.request.query_params.get('ordering', ''),
            ALL_HISTORY_ORDERING_FIELDS,
        )
        if ordering:
            qs = qs.order_by(*ordering)
        return qs


class MainDataListView(generics.ListAPIView):
    """
    GET /api/data/main/
    Keyset 分页 + 白名单过滤 + 只查必要字段
    """
    serializer_class = MainDataSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = MainDataPagination
    filterset_class = MainDataFilter

    @extend_schema(
        tags=['数据列表'],
        summary='主数据列表',
        description=(
            '查询 main_data 表，使用 Keyset 分页（游标分页）。\n\n'
            '**分页参数**：`cursor`（游标值）、`page_size`（每页条数，默认50，最大200）\n\n'
            '**筛选参数**：\n'
            '| 参数 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| anchor_nickname | string | 主播昵称（模糊匹配，≥2字符） |\n'
            '| video_id | string | 视频ID（精确匹配） |\n'
            '| recent_guild_status | string | 最近公会状态（精确匹配） |\n\n'
            '**排序参数**：`ordering`\n'
            '| 可选值 | 说明 |\n'
            '|--------|------|\n'
            '| recent_detection_time / -recent_detection_time | 按检测时间升序/降序 |\n'
            '| detection_count / -detection_count | 按检测次数升序/降序 |\n'
            '| countdown_days / -countdown_days | 按倒计时天数升序/降序 |\n'
            '| cooling_countdown / -cooling_countdown | 按冷静期倒计时升序/降序 |\n'
            '| status_change_time / -status_change_time | 按状态变更时间升序/降序 |\n'
            '| id / -id | 按ID升序/降序 |\n\n'
            '支持多字段排序，逗号分隔，如 `-detection_count,recent_detection_time`。\n'
            '未指定时默认按 `recent_detection_time DESC` 排序。'
        ),
        parameters=[
            OpenApiParameter(name='cursor', description='游标值', type=str),
            OpenApiParameter(name='page_size', description='每页条数（默认50，最大200）', type=int),
            OpenApiParameter(name='anchor_nickname', description='主播昵称（模糊匹配，≥2字符）', type=str),
            OpenApiParameter(name='video_id', description='视频ID（精确匹配）', type=str),
            OpenApiParameter(name='recent_guild_status', description='最近公会状态', type=str),
            OpenApiParameter(
                name='ordering',
                description=(
                    '排序字段，支持：recent_detection_time, -recent_detection_time, '
                    'detection_count, -detection_count, countdown_days, -countdown_days, '
                    'cooling_countdown, -cooling_countdown, status_change_time, '
                    '-status_change_time, id, -id。多字段逗号分隔'
                ),
                type=str,
            ),
        ],
        examples=[
            OpenApiExample(
                '按检测次数降序（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'results': [
                            {
                                'id': 5001, 'anchor_nickname': '主播C',
                                'video_id': 'V003', 'recent_guild_status': '有公会',
                                'recent_detection_time': '2025-01-07T14:00:00+08:00',
                                'last_guild_status': '未知',
                                'last_detection_time': '2025-01-06T14:00:00+08:00',
                                'detection_cycle': 7, 'countdown_days': 3,
                                'detection_count': 15, 'cooling_countdown': 0,
                                'status_change_time': '2025-01-05T10:00:00+08:00',
                            },
                        ],
                        'next_cursor': 'eyJ2IjoiNTAwMSIsImlkIjo1MDAxfQ==',
                        'has_next': True,
                        'page_size': 50,
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='数据列表（Keyset 分页）'),
            401: OpenApiResponse(description='未认证'),
        },
    )
    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)

    def get_queryset(self):
        qs = MainData.objects.only(
            'id', 'anchor_nickname', 'video_id', 'recent_guild_status',
            'recent_detection_time', 'last_guild_status', 'last_detection_time',
            'detection_cycle', 'countdown_days', 'detection_count',
            'cooling_countdown', 'status_change_time',
        )
        ordering = _parse_ordering(
            self.request.query_params.get('ordering', ''),
            MAIN_DATA_ORDERING_FIELDS,
        )
        if ordering:
            qs = qs.order_by(*ordering)
        return qs
