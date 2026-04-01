"""
数据模型 — 映射现有数据库表（managed=False，不修改表结构）
核心表：all_history_data, main_data, 四种状态表
"""
from django.db import models


class AllHistoryData(models.Model):
    """全量历史采集数据"""
    id = models.BigAutoField(primary_key=True)
    anchor_nickname = models.CharField('主播昵称', max_length=255, default='')
    video_id = models.CharField('视频/主播ID', max_length=64, default='', db_index=True)
    live_views = models.IntegerField('直播观看数', default=0)
    heat = models.IntegerField('热度', default=0)
    guild_status = models.CharField('公会状态', max_length=32, default='')
    last_nickname = models.CharField('上次昵称', max_length=255, default='')
    collection_time = models.DateTimeField('采集时间', db_index=True)

    class Meta:
        managed = False
        db_table = 'all_history_data'
        verbose_name = '历史采集数据'
        verbose_name_plural = '历史采集数据'
        indexes = [
            # 建议在数据库层面创建的复合索引（managed=False 不会自动创建）
            # CREATE INDEX idx_ahd_collection_time_id ON all_history_data(collection_time, id);
            # CREATE INDEX idx_ahd_video_id_collection ON all_history_data(video_id, collection_time);
        ]

    def __str__(self):
        return f'{self.anchor_nickname}({self.video_id}) @ {self.collection_time}'


class MainData(models.Model):
    """主播主数据"""
    id = models.BigAutoField(primary_key=True)
    anchor_nickname = models.CharField('主播昵称', max_length=255, default='')
    video_id = models.CharField('视频/主播ID', max_length=64, default='', db_index=True)
    recent_guild_status = models.CharField('最近公会状态', max_length=32, default='')
    recent_detection_time = models.DateTimeField('最近检测时间', null=True, blank=True, db_index=True)
    last_guild_status = models.CharField('上次公会状态', max_length=32, default='')
    last_detection_time = models.DateTimeField('上次检测时间', null=True, blank=True)
    detection_cycle = models.IntegerField('检测周期', default=0)
    countdown_days = models.IntegerField('倒计时天数', default=0)
    detection_count = models.IntegerField('检测次数', default=0)
    cooling_countdown = models.IntegerField('冷静期倒计时', default=0)
    status_change_time = models.DateTimeField('状态变更时间', null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'main_data'
        verbose_name = '主播主数据'
        verbose_name_plural = '主播主数据'

    def __str__(self):
        return f'{self.anchor_nickname}({self.video_id})'


class HasGuildStatus(models.Model):
    """有公会状态表"""
    id = models.BigAutoField(primary_key=True)
    video_id = models.CharField('视频/主播ID', max_length=64, default='', db_index=True)
    anchor_nickname = models.CharField('主播昵称', max_length=255, default='')
    guild_status = models.CharField('公会状态', max_length=32, default='')
    collection_time = models.DateTimeField('采集时间', null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'has_guild_status'
        verbose_name = '有公会'


class NoGuildStatus(models.Model):
    """无公会状态表"""
    id = models.BigAutoField(primary_key=True)
    video_id = models.CharField('视频/主播ID', max_length=64, default='', db_index=True)
    anchor_nickname = models.CharField('主播昵称', max_length=255, default='')
    guild_status = models.CharField('公会状态', max_length=32, default='')
    collection_time = models.DateTimeField('采集时间', null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'no_guild_status'
        verbose_name = '无公会'


class CoolingPeriodStatus(models.Model):
    """冷静期状态表"""
    id = models.BigAutoField(primary_key=True)
    video_id = models.CharField('视频/主播ID', max_length=64, default='', db_index=True)
    anchor_nickname = models.CharField('主播昵称', max_length=255, default='')
    guild_status = models.CharField('公会状态', max_length=32, default='')
    collection_time = models.DateTimeField('采集时间', null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'cooling_period_status'
        verbose_name = '冷静期'


class UnknownStatus(models.Model):
    """未知状态表"""
    id = models.BigAutoField(primary_key=True)
    video_id = models.CharField('视频/主播ID', max_length=64, default='', db_index=True)
    anchor_nickname = models.CharField('主播昵称', max_length=255, default='')
    guild_status = models.CharField('公会状态', max_length=32, default='')
    collection_time = models.DateTimeField('采集时间', null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'unknown_status'
        verbose_name = '未知状态'


class DailyNewAnchorSummary(models.Model):
    """
    每日新增主播汇总表（增量维护 — 方案B）
    由 Celery 定时任务写入，加速报表查询

    注意：此表为性能优化扩展表（汇总/缓存层），不属于原有固定表结构。
    符合规范中"可在汇总表/缓存层面扩展"的要求。
    """
    id = models.BigAutoField(primary_key=True)
    date = models.DateField('日期', unique=True, db_index=True)
    new_unknown_count = models.IntegerField('新增未知主播数', default=0)
    total_collected_count = models.IntegerField('当日采集数据量', default=0)
    distinct_video_count = models.IntegerField('当日采集主播数', default=0)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        db_table = 'daily_new_anchor_summary'
        verbose_name = '每日新增主播汇总'
        ordering = ['-date']


class AnchorFirstSeen(models.Model):
    """
    主播首次出现表（方案B 核心 — 增量维护）

    注意：此表为性能优化扩展表（汇总/缓存层），不属于原有固定表结构。
    符合规范中"可在汇总表/缓存层面扩展"的要求。

    设计目的：
        彻底消除报表中对 all_history_data 做
        GROUP BY video_id + MIN(collection_time) 的全表扫描。

    工作原理：
        1. Celery Beat 每天凌晨触发 sync_anchor_first_seen 任务
        2. 任务扫描昨天新增的 video_id，写入本表
        3. 报表查询时直接 JOIN 本表，O(1) 获取首次出现日期

    字段说明：
        video_id:       主播/视频 ID（唯一）
        first_seen_date: 首次出现日期（DATE 类型，方便按日分组）
        first_seen_time: 首次出现精确时间（用于排序/热度排行）
        guild_status:    首次出现时的公会状态（用于判断是否为"未知新增"）

    索引策略：
        - video_id UNIQUE: 保证幂等写入
        - (first_seen_date, guild_status): 覆盖"某日新增未知主播"查询
        - first_seen_date: 覆盖"某日所有新增主播"查询
    """
    id = models.BigAutoField(primary_key=True)
    video_id = models.CharField('视频/主播ID', max_length=64, unique=True)
    first_seen_date = models.DateField('首次出现日期', db_index=True)
    first_seen_time = models.DateTimeField('首次出现时间')
    guild_status = models.CharField('首次出现时公会状态', max_length=32, default='')

    class Meta:
        db_table = 'anchor_first_seen'
        verbose_name = '主播首次出现记录'
        verbose_name_plural = '主播首次出现记录'
        indexes = [
            models.Index(
                fields=['first_seen_date', 'guild_status'],
                name='idx_afs_date_status',
            ),
        ]

    def __str__(self):
        return f'{self.video_id} first_seen={self.first_seen_date}'
