"""
FilterSet — 白名单过滤，索引友好

设计原则：
    1. 只暴露白名单字段，禁止客户端传入任意字段名（防止 ORM 注入）
    2. 时间范围强制默认值（近 7 天），避免无条件全表扫描
    3. 模糊搜索限制最小长度（≥2 字符），防止 LIKE '%x%' 全表扫描
    4. video_id 允许精确匹配（exact）和前缀匹配（startswith），均索引友好
    5. 数值字段使用范围过滤（gte/lte），配合索引高效查询

索引依赖：
    - all_history_data: idx_ahd_collection_time_id, idx_ahd_video_id_collection
    - main_data: idx_md_recent_detection_id, idx_md_video_id
"""
from datetime import timedelta

import django_filters
from django.utils import timezone

from .models import AllHistoryData, MainData


class AllHistoryDataFilter(django_filters.FilterSet):
    """
    all_history_data 过滤器

    支持的筛选参数：
        start_time:       开始时间（collection_time >= start_time）
        end_time:         结束时间（collection_time < end_time）
        live_views_min:   最小观看数（live_views >= min）
        live_views_max:   最大观看数（live_views <= max）
        heat_min:         最小热度（heat >= min）
        heat_max:         最大热度（heat <= max）
        anchor_nickname:  主播昵称（icontains 模糊匹配，≥2 字符）
        video_id:         视频 ID（exact 精确匹配）
        video_id_startswith: 视频 ID（startswith 前缀匹配）
        guild_status:     公会状态（exact 精确匹配）

    安全机制：
        - 未传时间范围时自动添加近 7 天默认值
        - 昵称搜索 < 2 字符时返回空结果集
    """
    # --- 时间范围过滤 ---
    start_time = django_filters.DateTimeFilter(
        field_name='collection_time', lookup_expr='gte',
        label='开始时间',
    )
    end_time = django_filters.DateTimeFilter(
        field_name='collection_time', lookup_expr='lt',
        label='结束时间',
    )

    # --- 数值范围过滤 ---
    live_views_min = django_filters.NumberFilter(
        field_name='live_views', lookup_expr='gte', label='最小观看数',
    )
    live_views_max = django_filters.NumberFilter(
        field_name='live_views', lookup_expr='lte', label='最大观看数',
    )
    heat_min = django_filters.NumberFilter(
        field_name='heat', lookup_expr='gte', label='最小热度',
    )
    heat_max = django_filters.NumberFilter(
        field_name='heat', lookup_expr='lte', label='最大热度',
    )

    # --- 文本过滤 ---
    # anchor_nickname: icontains 模糊匹配
    # 注意：MySQL 的 LIKE '%xxx%' 无法使用索引前缀，
    # 但配合时间范围过滤可以将扫描范围缩小到可接受的级别
    anchor_nickname = django_filters.CharFilter(
        field_name='anchor_nickname', lookup_expr='icontains', label='主播昵称',
    )
    # video_id: exact 精确匹配（有索引 idx_ahd_video_id_collection）
    video_id = django_filters.CharFilter(
        field_name='video_id', lookup_expr='exact', label='视频ID',
    )
    # video_id_startswith: 前缀匹配（索引友好，走 LIKE 'xxx%'）
    video_id_startswith = django_filters.CharFilter(
        field_name='video_id', lookup_expr='startswith', label='视频ID前缀',
    )
    # guild_status: exact 精确匹配（有索引 idx_ahd_guild_status_collection）
    guild_status = django_filters.CharFilter(
        field_name='guild_status', lookup_expr='exact', label='公会状态',
    )

    class Meta:
        model = AllHistoryData
        # fields=[] 表示只使用上面显式声明的过滤字段（白名单模式）
        fields = []

    @property
    def qs(self):
        """
        重写 qs 属性，添加安全保护：

        1. 如果客户端未传 start_time 和 end_time，自动添加近 7 天默认值
           → 避免无条件查询导致全表扫描
        2. 如果 anchor_nickname 长度 < 2，返回空结果集
           → 避免 LIKE '%x%' 单字符匹配导致全表扫描
        """
        qs = super().qs

        # 安全保护 1：强制时间范围
        if not self.data.get('start_time') and not self.data.get('end_time'):
            default_start = timezone.now() - timedelta(days=7)
            qs = qs.filter(collection_time__gte=default_start)

        # 安全保护 2：昵称最小长度
        nickname = self.data.get('anchor_nickname', '')
        if nickname and len(nickname) < 2:
            return qs.none()

        return qs


class MainDataFilter(django_filters.FilterSet):
    """
    main_data 过滤器

    支持的筛选参数：
        anchor_nickname:      主播昵称（icontains 模糊匹配，≥2 字符）
        video_id:             视频 ID（exact 精确匹配）
        video_id_startswith:  视频 ID（startswith 前缀匹配）
        recent_guild_status:  最近公会状态（exact 精确匹配）

    安全机制：
        - 昵称搜索 < 2 字符时返回空结果集
    """
    anchor_nickname = django_filters.CharFilter(
        field_name='anchor_nickname', lookup_expr='icontains', label='主播昵称',
    )
    video_id = django_filters.CharFilter(
        field_name='video_id', lookup_expr='exact', label='视频ID',
    )
    # video_id_startswith: 前缀匹配（索引友好，走 LIKE 'xxx%'）
    video_id_startswith = django_filters.CharFilter(
        field_name='video_id', lookup_expr='startswith', label='视频ID前缀',
    )
    recent_guild_status = django_filters.CharFilter(
        field_name='recent_guild_status', lookup_expr='exact', label='最近公会状态',
    )

    class Meta:
        model = MainData
        fields = []

    @property
    def qs(self):
        """重写 qs：昵称 < 2 字符返回空结果集"""
        qs = super().qs
        nickname = self.data.get('anchor_nickname', '')
        if nickname and len(nickname) < 2:
            return qs.none()
        return qs
