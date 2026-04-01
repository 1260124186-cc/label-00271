"""
报表 Celery 任务 — 方案B 完整实现

三个核心任务：

1. sync_anchor_first_seen（每日增量同步首次出现表）
   - 每天凌晨 1:30 由 Celery Beat 触发
   - 扫描昨天 all_history_data 中出现的 video_id
   - 对比 anchor_first_seen 表，将新出现的 video_id 写入
   - 复杂度：O(当日新增 video_id 数量)，不做全表扫描

2. aggregate_daily_summary（每日汇总聚合）
   - 每天凌晨 2:00 由 Celery Beat 触发（在 sync 之后）
   - 直接从 anchor_first_seen 表统计当日新增数据
   - 复杂度：O(1) 索引查询，不再需要全表 MIN()

3. backfill_first_seen（历史数据回填）
   - 手动触发，用于首次部署时回填 anchor_first_seen 表
   - 分批处理，避免内存溢出和长事务
   - 支持断点续传（从上次处理的 video_id 继续）

调度配置（settings.py CELERY_BEAT_SCHEDULE）：
    'sync-anchor-first-seen': {
        'task': 'reports.sync_anchor_first_seen',
        'schedule': crontab(hour=1, minute=30),
    },
    'aggregate-daily-summary': {
        'task': 'reports.aggregate_daily_summary',
        'schedule': crontab(hour=2, minute=0),
    },
"""
import logging
from datetime import timedelta

from celery import shared_task
from django.db.models import Count, Min
from django.utils import timezone

from apps.data.models import AllHistoryData, AnchorFirstSeen, DailyNewAnchorSummary

logger = logging.getLogger('apps')


@shared_task(name='reports.sync_anchor_first_seen')
def sync_anchor_first_seen(date_str=None):
    """
    增量同步首次出现表 — 方案B 核心。

    原理：
        1. 取目标日期 all_history_data 中出现的所有 distinct video_id
        2. 排除 anchor_first_seen 中已存在的 video_id
        3. 对剩余的新 video_id，查询其在 all_history_data 中的首条记录
        4. 批量写入 anchor_first_seen

    性能：
        - 步骤 1: 使用 idx_ahd_collection_time_id 索引，只扫描当日数据
        - 步骤 2: 使用 anchor_first_seen.video_id UNIQUE 索引
        - 步骤 3: 使用 idx_ahd_video_id_collection 索引，每个 video_id O(1)
        - 总复杂度: O(当日新增 video_id 数量)

    参数:
        date_str: 目标日期 'YYYY-MM-DD'，默认昨天

    返回:
        dict: {'date': '...', 'new_count': 45, 'total_scanned': 3000}
    """
    from datetime import date as date_type, datetime

    if date_str:
        target_date = date_type.fromisoformat(date_str)
    else:
        target_date = (timezone.now() - timedelta(days=1)).date()

    day_start = timezone.make_aware(datetime.combine(target_date, datetime.min.time()))
    day_end = day_start + timedelta(days=1)

    # 1. 取当日出现的所有 distinct video_id
    today_video_ids = set(
        AllHistoryData.objects
        .filter(collection_time__gte=day_start, collection_time__lt=day_end)
        .values_list('video_id', flat=True)
        .distinct()
    )

    if not today_video_ids:
        logger.info(f'sync_anchor_first_seen: {target_date} 无数据')
        return {'date': str(target_date), 'new_count': 0, 'total_scanned': 0}

    # 2. 排除已存在的 video_id（分批查询避免 IN 子句过大）
    existing_ids = set()
    video_id_list = list(today_video_ids)
    batch_size = 1000
    for i in range(0, len(video_id_list), batch_size):
        batch = video_id_list[i:i + batch_size]
        existing_ids.update(
            AnchorFirstSeen.objects
            .filter(video_id__in=batch)
            .values_list('video_id', flat=True)
        )

    new_video_ids = today_video_ids - existing_ids

    if not new_video_ids:
        logger.info(
            f'sync_anchor_first_seen: {target_date} '
            f'扫描 {len(today_video_ids)} 个 video_id，无新增'
        )
        return {
            'date': str(target_date),
            'new_count': 0,
            'total_scanned': len(today_video_ids),
        }

    # 3. 查询新 video_id 的全局首次出现记录
    #    注意：这里需要查全局 MIN(collection_time)，但只针对新 video_id
    #    数量通常很少（每天几十到几百个新主播），所以性能可控
    new_id_list = list(new_video_ids)
    records_to_create = []

    for i in range(0, len(new_id_list), batch_size):
        batch = new_id_list[i:i + batch_size]
        # 查询每个 video_id 的首条记录（MIN(collection_time)）
        first_records = (
            AllHistoryData.objects
            .filter(video_id__in=batch)
            .values('video_id')
            .annotate(first_time=Min('collection_time'))
        )
        first_time_map = {r['video_id']: r['first_time'] for r in first_records}

        # 查询首次出现时的 guild_status
        # 对每个 video_id 取 collection_time = first_time 的记录
        for vid, ft in first_time_map.items():
            first_record = (
                AllHistoryData.objects
                .filter(video_id=vid, collection_time=ft)
                .values('guild_status')
                .first()
            )
            gs = first_record['guild_status'] if first_record else ''
            records_to_create.append(AnchorFirstSeen(
                video_id=vid,
                first_seen_date=ft.date(),
                first_seen_time=ft,
                guild_status=gs,
            ))

    # 4. 批量写入（ignore_conflicts 保证幂等）
    if records_to_create:
        AnchorFirstSeen.objects.bulk_create(
            records_to_create,
            batch_size=500,
            ignore_conflicts=True,
        )

    logger.info(
        f'sync_anchor_first_seen: {target_date} '
        f'扫描 {len(today_video_ids)} 个，新增 {len(records_to_create)} 个'
    )
    return {
        'date': str(target_date),
        'new_count': len(records_to_create),
        'total_scanned': len(today_video_ids),
    }


@shared_task(name='reports.aggregate_daily_summary')
def aggregate_daily_summary(date_str=None):
    """
    基于首次出现表的每日汇总聚合 — O(1) 索引查询。

    与旧版的区别：
        旧版: GROUP BY video_id + MIN(collection_time) 全表扫描 → O(N) N=总数据量
        新版: 直接查 anchor_first_seen 表的索引 → O(1)

    参数:
        date_str: 目标日期 'YYYY-MM-DD'，默认昨天

    返回:
        dict: {'date': '...', 'total': 5000, 'anchors': 1200, 'new_unknown': 45}
    """
    from datetime import date as date_type, datetime

    if date_str:
        target_date = date_type.fromisoformat(date_str)
    else:
        target_date = (timezone.now() - timedelta(days=1)).date()

    day_start = timezone.make_aware(datetime.combine(target_date, datetime.min.time()))
    day_end = day_start + timedelta(days=1)

    # 1. 当日采集总量 — 使用 collection_time 索引范围扫描
    total_collected = AllHistoryData.objects.filter(
        collection_time__gte=day_start,
        collection_time__lt=day_end,
    ).count()

    # 2. 当日不同主播数 — 使用 collection_time 索引
    distinct_video = AllHistoryData.objects.filter(
        collection_time__gte=day_start,
        collection_time__lt=day_end,
    ).values('video_id').distinct().count()

    # 3. 当日新增未知主播数 — 直接查 anchor_first_seen 表！
    #    使用 idx_afs_date_status 复合索引，O(1)
    new_unknown = AnchorFirstSeen.objects.filter(
        first_seen_date=target_date,
        guild_status='未知',
    ).count()

    # 4. 写入汇总表（幂等）
    DailyNewAnchorSummary.objects.update_or_create(
        date=target_date,
        defaults={
            'total_collected_count': total_collected,
            'distinct_video_count': distinct_video,
            'new_unknown_count': new_unknown,
        },
    )

    logger.info(
        f'每日汇总完成: {target_date} '
        f'total={total_collected} anchors={distinct_video} new_unknown={new_unknown}'
    )
    return {
        'date': str(target_date),
        'total': total_collected,
        'anchors': distinct_video,
        'new_unknown': new_unknown,
    }


@shared_task(name='reports.backfill_first_seen')
def backfill_first_seen(batch_size=5000, max_batches=None):
    """
    历史数据回填 — 首次部署时使用。

    将 all_history_data 中所有 video_id 的首次出现记录
    批量写入 anchor_first_seen 表。

    策略：
        1. 从 all_history_data 按 video_id 分组，取 MIN(collection_time)
        2. 分批处理，每批 batch_size 个 video_id
        3. 使用 ignore_conflicts 保证幂等（可重复执行）

    参数:
        batch_size:   每批处理的 video_id 数量（默认 5000）
        max_batches:  最大批次数（None=不限制，用于测试）

    返回:
        dict: {'total_processed': 50000, 'new_inserted': 48000, 'batches': 10}

    用法:
        # 完整回填
        from apps.reports.tasks import backfill_first_seen
        backfill_first_seen.delay()

        # 测试：只处理前 2 批
        backfill_first_seen.delay(batch_size=1000, max_batches=2)
    """
    logger.info(f'开始回填 anchor_first_seen (batch_size={batch_size})')

    total_processed = 0
    total_inserted = 0
    batch_count = 0

    # 分批获取所有 distinct video_id 及其首次出现时间
    # 使用 iterator() 避免一次性加载到内存
    all_first = (
        AllHistoryData.objects
        .values('video_id')
        .annotate(first_time=Min('collection_time'))
        .order_by('video_id')
        .iterator(chunk_size=batch_size)
    )

    batch = []
    for row in all_first:
        batch.append(row)
        if len(batch) >= batch_size:
            inserted = _process_backfill_batch(batch)
            total_processed += len(batch)
            total_inserted += inserted
            batch_count += 1
            batch = []

            logger.info(
                f'回填进度: 已处理 {total_processed} 个 video_id, '
                f'新增 {total_inserted} 条'
            )

            if max_batches and batch_count >= max_batches:
                break

    # 处理最后一批
    if batch and (not max_batches or batch_count < max_batches):
        inserted = _process_backfill_batch(batch)
        total_processed += len(batch)
        total_inserted += inserted
        batch_count += 1

    logger.info(
        f'回填完成: 共处理 {total_processed} 个 video_id, '
        f'新增 {total_inserted} 条, {batch_count} 批'
    )
    return {
        'total_processed': total_processed,
        'new_inserted': total_inserted,
        'batches': batch_count,
    }


def _process_backfill_batch(batch_rows):
    """
    处理一批回填数据。

    参数:
        batch_rows: [{'video_id': 'V001', 'first_time': datetime}, ...]

    返回:
        int: 实际新增的记录数
    """
    if not batch_rows:
        return 0

    video_ids = [r['video_id'] for r in batch_rows]

    # 排除已存在的
    existing = set(
        AnchorFirstSeen.objects
        .filter(video_id__in=video_ids)
        .values_list('video_id', flat=True)
    )

    new_rows = [r for r in batch_rows if r['video_id'] not in existing]
    if not new_rows:
        return 0

    # 批量查询首次出现时的 guild_status
    # 构建 video_id -> first_time 映射
    ft_map = {r['video_id']: r['first_time'] for r in new_rows}

    # 分小批查询 guild_status
    records = []
    vid_list = list(ft_map.keys())
    for i in range(0, len(vid_list), 500):
        sub_batch = vid_list[i:i + 500]
        for vid in sub_batch:
            ft = ft_map[vid]
            first_rec = (
                AllHistoryData.objects
                .filter(video_id=vid, collection_time=ft)
                .values('guild_status')
                .first()
            )
            gs = first_rec['guild_status'] if first_rec else ''
            records.append(AnchorFirstSeen(
                video_id=vid,
                first_seen_date=ft.date(),
                first_seen_time=ft,
                guild_status=gs,
            ))

    if records:
        AnchorFirstSeen.objects.bulk_create(
            records, batch_size=500, ignore_conflicts=True,
        )

    return len(records)
