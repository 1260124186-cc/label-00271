"""
报表视图 — 卡片(8个) + 图表(4个) + Redis 缓存
所有报表口径严格按需求文档实现
包含 drf-spectacular 文档注解

性能优化策略（方案B）：
    1. 所有"新增主播"相关查询优先从 anchor_first_seen 表读取
       → 使用 idx_afs_date_status 复合索引，O(1) 查询
    2. 汇总数据优先从 daily_new_anchor_summary 表读取
       → 使用 date UNIQUE 索引，O(1) 查询
    3. 缺失数据回退到 anchor_first_seen 表查询（而非全表 MIN 扫描）
    4. 所有结果缓存到 Redis，TTL 可配置
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Max, Min
from django.utils import timezone
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiExample, OpenApiResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.common.response import success_response
from apps.data.models import (
    AllHistoryData,
    AnchorFirstSeen,
    CoolingPeriodStatus,
    DailyNewAnchorSummary,
    HasGuildStatus,
    NoGuildStatus,
    UnknownStatus,
)

logger = logging.getLogger('apps')
CACHE_TTL = getattr(settings, 'REPORT_CACHE_TTL', 300)


class ReportCardsView(APIView):
    """
    GET /api/reports/cards/
    返回 8 个卡片数据，全部走 Redis 缓存
    """
    permission_classes = [IsAuthenticated]
    throttle_scope = 'report'

    @extend_schema(
        tags=['报表'],
        summary='报表卡片（8个指标）',
        description=(
            '返回 8 个核心指标卡片数据，结果缓存于 Redis（TTL 可配置）。\n\n'
            '**指标说明**：\n'
            '1. `daily_total` — 每日采集数据量\n'
            '2. `daily_anchors` — 每日采集主播数（distinct video_id）\n'
            '3. `daily_new_unknown` — 每日新增主播（首次出现且 guild_status=未知）\n'
            '4. `total_count` — 总数据量\n'
            '5. `has_guild_count` — 有公会数量\n'
            '6. `no_guild_count` — 无公会数量\n'
            '7. `cooling_count` — 冷静期数量\n'
            '8. `unknown_count` — 未知数量'
        ),
        examples=[
            OpenApiExample(
                '响应示例',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'daily_total': 12580,
                        'daily_anchors': 3420,
                        'daily_new_unknown': 156,
                        'total_count': 5230000,
                        'has_guild_count': 89000,
                        'no_guild_count': 120000,
                        'cooling_count': 15000,
                        'unknown_count': 230000,
                    },
                },
                response_only=True,
            ),
        ],
    )
    def get(self, request):
        request_id = getattr(request, 'request_id', '')
        cache_key = 'report:cards:all'
        cached = cache.get(cache_key)
        if cached:
            return success_response(data=cached, request_id=request_id)

        today = timezone.now().date()
        today_start = timezone.make_aware(
            timezone.datetime.combine(today, timezone.datetime.min.time())
        )
        tomorrow_start = today_start + timedelta(days=1)

        # 1) 每日采集数据量 — collection_time 索引范围扫描
        daily_total = AllHistoryData.objects.filter(
            collection_time__gte=today_start,
            collection_time__lt=tomorrow_start,
        ).count()

        # 2) 每日采集主播数 — distinct video_id
        daily_anchors = AllHistoryData.objects.filter(
            collection_time__gte=today_start,
            collection_time__lt=tomorrow_start,
        ).values('video_id').distinct().count()

        # 3) 每日新增主播（未知）— 三级回退策略
        daily_new_unknown = self._get_daily_new_unknown(today)

        # 4) 总数据量
        total_count = AllHistoryData.objects.count()

        # 5-8) 四种状态表 count
        has_guild_count = HasGuildStatus.objects.count()
        no_guild_count = NoGuildStatus.objects.count()
        cooling_count = CoolingPeriodStatus.objects.count()
        unknown_count = UnknownStatus.objects.count()

        data = {
            'daily_total': daily_total,
            'daily_anchors': daily_anchors,
            'daily_new_unknown': daily_new_unknown,
            'total_count': total_count,
            'has_guild_count': has_guild_count,
            'no_guild_count': no_guild_count,
            'cooling_count': cooling_count,
            'unknown_count': unknown_count,
        }

        cache.set(cache_key, data, CACHE_TTL)
        return success_response(data=data, request_id=request_id)

    @staticmethod
    def _get_daily_new_unknown(target_date):
        """
        获取某日新增未知主播数 — 三级回退策略：

        1. 优先从 daily_new_anchor_summary 汇总表读取（O(1)）
        2. 回退到 anchor_first_seen 首次出现表查询（O(1) 索引）
        3. 最终回退到 all_history_data 全表查询（仅在两张表都为空时）
        """
        # Level 1: 汇总表
        try:
            summary = DailyNewAnchorSummary.objects.filter(date=target_date).first()
            if summary:
                return summary.new_unknown_count
        except Exception:
            pass

        # Level 2: 首次出现表（使用 idx_afs_date_status 索引）
        first_seen_count = AnchorFirstSeen.objects.filter(
            first_seen_date=target_date,
            guild_status='未知',
        ).count()
        if first_seen_count > 0 or AnchorFirstSeen.objects.exists():
            return first_seen_count

        # Level 3: 全表回退（仅首次部署、首次出现表尚未回填时）
        from datetime import datetime
        day_start = timezone.make_aware(datetime.combine(target_date, datetime.min.time()))
        day_end = day_start + timedelta(days=1)

        first_seen_today = (
            AllHistoryData.objects
            .values('video_id')
            .annotate(first_time=Min('collection_time'))
            .filter(first_time__gte=day_start, first_time__lt=day_end)
            .values_list('video_id', flat=True)
        )

        return AllHistoryData.objects.filter(
            video_id__in=list(first_seen_today),
            guild_status='未知',
            collection_time__gte=day_start,
            collection_time__lt=day_end,
        ).values('video_id').distinct().count()


class DailyNewAnchorsChartView(APIView):
    """
    GET /api/reports/charts/daily-new-anchors/?days=30
    折线图：日新增主播（未知新增）

    性能优化：
        旧版: 对缺失日期做全表 GROUP BY video_id + MIN(collection_time) → O(N)
        新版: 优先汇总表 → 回退到 anchor_first_seen 索引查询 → O(1)
    """
    permission_classes = [IsAuthenticated]
    throttle_scope = 'report'

    @extend_schema(
        tags=['报表'],
        summary='日新增主播折线图',
        description=(
            '返回指定天数内每日新增主播数（首次出现且 guild_status=未知）。\n\n'
            '优先从增量汇总表读取（方案B），缺失日期从首次出现表补充。\n\n'
            '**参数**：`days` 查询天数（默认30，最大90）'
        ),
        parameters=[
            OpenApiParameter(name='days', description='查询天数（默认30，最大90）', type=int),
        ],
        examples=[
            OpenApiExample(
                '响应示例',
                value={
                    'code': 0, 'message': 'ok',
                    'data': [
                        {'date': '2025-01-01', 'count': 45},
                        {'date': '2025-01-02', 'count': 62},
                    ],
                },
                response_only=True,
            ),
        ],
    )
    def get(self, request):
        request_id = getattr(request, 'request_id', '')
        days = min(int(request.query_params.get('days', 30)), 90)
        cache_key = f'report:chart:daily_new_anchors:{days}'
        cached = cache.get(cache_key)
        if cached:
            return success_response(data=cached, request_id=request_id)

        end = timezone.now().date() + timedelta(days=1)
        start = end - timedelta(days=days)

        # Level 1: 从汇总表批量读取
        summaries = {
            s.date: s.new_unknown_count
            for s in DailyNewAnchorSummary.objects.filter(date__gte=start, date__lt=end)
        }

        # 找出缺失日期
        missing_dates = []
        current = start
        while current < end:
            if current not in summaries:
                missing_dates.append(current)
            current += timedelta(days=1)

        # Level 2: 从 anchor_first_seen 表补充缺失日期
        if missing_dates:
            fallback = self._first_seen_fallback(missing_dates)
            summaries.update(fallback)

        # 构建完整日期序列
        result = []
        current = start
        while current < end:
            result.append({
                'date': current.isoformat(),
                'count': summaries.get(current, 0),
            })
            current += timedelta(days=1)

        cache.set(cache_key, result, CACHE_TTL)
        return success_response(data=result, request_id=request_id)

    @staticmethod
    def _first_seen_fallback(dates):
        """
        从 anchor_first_seen 表批量查询缺失日期的新增未知主播数。

        使用 idx_afs_date_status 复合索引：
            SELECT first_seen_date, COUNT(*)
            FROM anchor_first_seen
            WHERE first_seen_date IN (...) AND guild_status = '未知'
            GROUP BY first_seen_date

        复杂度: O(日期数量)，每个日期走索引
        """
        if not dates:
            return {}

        min_date = min(dates)
        max_date = max(dates)

        # 单次查询获取所有缺失日期的计数
        rows = (
            AnchorFirstSeen.objects
            .filter(
                first_seen_date__gte=min_date,
                first_seen_date__lte=max_date,
                guild_status='未知',
            )
            .values('first_seen_date')
            .annotate(count=Count('id'))
        )

        result = {row['first_seen_date']: row['count'] for row in rows}

        # 确保所有缺失日期都有值（没有数据的日期为 0）
        date_set = set(dates)
        for d in date_set:
            if d not in result:
                result[d] = 0

        return result


class DailyCollectedAnchorsChartView(APIView):
    """
    GET /api/reports/charts/daily-collected-anchors/?days=30
    折线图：日采集主播数（distinct video_id）
    """
    permission_classes = [IsAuthenticated]
    throttle_scope = 'report'

    @extend_schema(
        tags=['报表'],
        summary='日采集主播数折线图',
        description=(
            '返回指定天数内每日采集的不同主播数（distinct video_id）。\n\n'
            '**参数**：\n'
            '| 参数 | 类型 | 默认值 | 说明 |\n'
            '|------|------|--------|------|\n'
            '| days | int | 30 | 查询天数（最大90） |\n\n'
            '**缓存**：结果缓存于 Redis，TTL 由 REPORT_CACHE_TTL 配置（默认 300 秒）。'
        ),
        parameters=[
            OpenApiParameter(name='days', description='查询天数（默认30，最大90）', type=int),
        ],
        examples=[
            OpenApiExample(
                '响应示例（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': [
                        {'date': '2025-01-01', 'count': 3420},
                        {'date': '2025-01-02', 'count': 3580},
                    ],
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='日采集主播数折线图数据'),
            401: OpenApiResponse(description='未认证'),
            429: OpenApiResponse(description='限流'),
        },
    )
    def get(self, request):
        request_id = getattr(request, 'request_id', '')
        days = min(int(request.query_params.get('days', 30)), 90)
        cache_key = f'report:chart:daily_collected:{days}'
        cached = cache.get(cache_key)
        if cached:
            return success_response(data=cached, request_id=request_id)

        end = timezone.now().date() + timedelta(days=1)
        start = end - timedelta(days=days)
        start_dt = timezone.make_aware(
            timezone.datetime.combine(start, timezone.datetime.min.time())
        )
        end_dt = timezone.make_aware(
            timezone.datetime.combine(end, timezone.datetime.min.time())
        )

        # 优先从汇总表读取
        summaries = {
            s.date: s.distinct_video_count
            for s in DailyNewAnchorSummary.objects.filter(date__gte=start, date__lt=end)
        }

        # 汇总表缺失的日期用 ORM 查询补充
        missing_dates = set()
        current = start
        while current < end:
            if current not in summaries:
                missing_dates.add(current)
            current += timedelta(days=1)

        if missing_dates:
            for d in missing_dates:
                day_start = timezone.make_aware(
                    timezone.datetime.combine(d, timezone.datetime.min.time())
                )
                day_end = day_start + timedelta(days=1)
                count = (
                    AllHistoryData.objects
                    .filter(collection_time__gte=day_start, collection_time__lt=day_end)
                    .values('video_id')
                    .distinct()
                    .count()
                )
                summaries[d] = count

        result = []
        current = start
        while current < end:
            result.append({
                'date': current.isoformat(),
                'count': summaries.get(current, 0),
            })
            current += timedelta(days=1)

        cache.set(cache_key, result, CACHE_TTL)
        return success_response(data=result, request_id=request_id)


class DailyHeatRankChartView(APIView):
    """
    GET /api/reports/charts/daily-heat-rank/?date=2025-01-01&top_n=20
    柱状图：某日新增主播热度排行 TopN

    性能优化：
        旧版: 全表 GROUP BY video_id + MIN(collection_time) 找首次出现 → O(N)
        新版: 从 anchor_first_seen 表取当日新增 video_id → O(1) 索引查询
    """
    permission_classes = [IsAuthenticated]
    throttle_scope = 'report'

    @extend_schema(
        tags=['报表'],
        summary='每日新增主播热度排行',
        description=(
            '返回指定日期新增主播的热度排行 TopN。\n'
            '口径：取该日新增主播集合（首次出现且 guild_status=未知），按 heat DESC 排序。'
        ),
        parameters=[
            OpenApiParameter(name='date', description='日期，如 2025-01-01（默认今天）', type=str),
            OpenApiParameter(name='top_n', description='TopN 数量（默认20，最大100）', type=int),
        ],
        examples=[
            OpenApiExample(
                '响应示例',
                value={
                    'code': 0, 'message': 'ok',
                    'data': [
                        {'video_id': 'V001', 'anchor_nickname': '主播A', 'heat': 98500},
                        {'video_id': 'V002', 'anchor_nickname': '主播B', 'heat': 87200},
                    ],
                },
                response_only=True,
            ),
        ],
    )
    def get(self, request):
        request_id = getattr(request, 'request_id', '')
        date_str = request.query_params.get('date', timezone.now().date().isoformat())
        top_n = min(int(request.query_params.get('top_n', 20)), 100)
        cache_key = f'report:chart:heat_rank:{date_str}:{top_n}'
        cached = cache.get(cache_key)
        if cached:
            return success_response(data=cached, request_id=request_id)

        from datetime import date as date_type, datetime

        target_date = date_type.fromisoformat(date_str)
        day_start = timezone.make_aware(datetime.combine(target_date, datetime.min.time()))
        day_end = day_start + timedelta(days=1)

        # 从 anchor_first_seen 表获取当日新增的未知主播 video_id
        # 使用 idx_afs_date_status 索引，O(1)
        first_ids = list(
            AnchorFirstSeen.objects
            .filter(first_seen_date=target_date, guild_status='未知')
            .values_list('video_id', flat=True)
        )

        # 如果首次出现表为空（尚未回填），回退到旧逻辑
        if not first_ids and not AnchorFirstSeen.objects.exists():
            first_ids = list(
                AllHistoryData.objects
                .values('video_id')
                .annotate(first_time=Min('collection_time'))
                .filter(first_time__gte=day_start, first_time__lt=day_end)
                .values_list('video_id', flat=True)
            )

        result = []
        if first_ids:
            # 取这些 video_id 当日最大热度记录
            heat_data = (
                AllHistoryData.objects
                .filter(
                    video_id__in=first_ids,
                    collection_time__gte=day_start,
                    collection_time__lt=day_end,
                )
                .values('video_id', 'anchor_nickname')
                .annotate(max_heat=Max('heat'))
                .order_by('-max_heat')[:top_n]
            )

            result = [
                {
                    'video_id': row['video_id'],
                    'anchor_nickname': row['anchor_nickname'],
                    'heat': row['max_heat'],
                }
                for row in heat_data
            ]

        cache.set(cache_key, result, CACHE_TTL)
        return success_response(data=result, request_id=request_id)


class StatusDistributionChartView(APIView):
    """
    GET /api/reports/charts/status-distribution/
    饼图：主播公会状态占比（四表 count）
    """
    permission_classes = [IsAuthenticated]
    throttle_scope = 'report'

    @extend_schema(
        tags=['报表'],
        summary='状态占比饼图',
        description='返回四种公会状态的数量和占比（有公会、无公会、冷静期、未知）。',
        examples=[
            OpenApiExample(
                '响应示例',
                value={
                    'code': 0, 'message': 'ok',
                    'data': [
                        {'status': '有公会', 'count': 89000, 'percentage': 19.61},
                        {'status': '无公会', 'count': 120000, 'percentage': 26.43},
                        {'status': '冷静期', 'count': 15000, 'percentage': 3.31},
                        {'status': '未知', 'count': 230000, 'percentage': 50.66},
                    ],
                },
                response_only=True,
            ),
        ],
    )
    def get(self, request):
        request_id = getattr(request, 'request_id', '')
        cache_key = 'report:chart:status_dist'
        cached = cache.get(cache_key)
        if cached:
            return success_response(data=cached, request_id=request_id)

        data = [
            {'status': '有公会', 'count': HasGuildStatus.objects.count()},
            {'status': '无公会', 'count': NoGuildStatus.objects.count()},
            {'status': '冷静期', 'count': CoolingPeriodStatus.objects.count()},
            {'status': '未知', 'count': UnknownStatus.objects.count()},
        ]

        total = sum(item['count'] for item in data)
        for item in data:
            item['percentage'] = round(item['count'] / total * 100, 2) if total > 0 else 0

        cache.set(cache_key, data, CACHE_TTL)
        return success_response(data=data, request_id=request_id)
