"""
数据列表序列化器 — 只返回必要字段
"""
from rest_framework import serializers

from .models import AllHistoryData, MainData


class AllHistoryDataSerializer(serializers.ModelSerializer):
    """all_history_data 列表字段"""
    class Meta:
        model = AllHistoryData
        fields = [
            'id', 'anchor_nickname', 'video_id', 'live_views',
            'heat', 'guild_status', 'last_nickname', 'collection_time',
        ]


class MainDataSerializer(serializers.ModelSerializer):
    """main_data 列表字段"""
    class Meta:
        model = MainData
        fields = [
            'id', 'anchor_nickname', 'video_id', 'recent_guild_status',
            'recent_detection_time', 'last_guild_status', 'last_detection_time',
            'detection_cycle', 'countdown_days', 'detection_count',
            'cooling_countdown', 'status_change_time',
        ]
