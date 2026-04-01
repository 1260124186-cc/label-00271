"""
Keyset Pagination（游标分页）— 禁止 offset 深分页
支持 (cursor_field, id) 双字段游标，游标加密签名防篡改
支持自定义排序字段（排序模式下使用 id-only 游标）

原理：
    传统 OFFSET 分页在深页码时性能急剧下降（MySQL 需要扫描并丢弃前 N 行），
    Keyset 分页通过记住上一页最后一条记录的排序字段值和 ID，
    利用 WHERE (cursor_field, id) < (last_value, last_id) 直接定位，
    配合索引可以做到 O(1) 翻页。

两种模式：
    1. 默认模式（无 ordering 参数）：
       按 (cursor_field DESC, id DESC) 排序，使用双字段游标
       → 最优性能，走复合索引

    2. 自定义排序模式（有 ordering 参数）：
       按用户指定字段排序，末尾追加 id 保证稳定排序
       使用 id-only 游标（WHERE id < last_id）
       → 灵活排序，性能略低但避免了 OFFSET

安全：
    游标值使用 JSON + Base64 编码，并附加 HMAC-SHA256 签名。
    客户端无法伪造或篡改游标值，篡改后签名校验失败返回第一页。

使用方式：
    子类继承 KeysetPagination，设置 cursor_field 和 page_size 即可。
    例如：
        class AllHistoryPagination(KeysetPagination):
            cursor_field = 'collection_time'
            page_size = 50
"""
import base64
import hashlib
import hmac
import json

from django.conf import settings
from rest_framework.pagination import BasePagination
from rest_framework.response import Response


class KeysetPagination(BasePagination):
    """
    通用 Keyset 分页器

    配置项（子类覆盖）：
        cursor_field: str  — 游标排序字段名（必须有索引）
        page_size: int     — 默认每页条数
        max_page_size: int — 允许的最大每页条数（防止客户端请求过大）

    查询参数：
        cursor:    上一页返回的 next_cursor 值
        page_size: 客户端请求的每页条数（会被 max_page_size 截断）

    排序规则：
        默认按 (cursor_field DESC, id DESC) 排序，保证稳定排序。
        当视图层设置了自定义排序时，使用自定义排序 + id 兜底。
    """
    cursor_field = 'id'
    page_size = 50
    max_page_size = 200
    cursor_param = 'cursor'
    page_size_param = 'page_size'

    def paginate_queryset(self, queryset, request, view=None):
        """
        对 queryset 应用游标分页。

        流程：
        1. 解析 page_size
        2. 检测是否有自定义排序（queryset 已被视图层 order_by）
        3. 默认模式：双字段游标 (cursor_field, id)
        4. 自定义排序模式：多字段游标，基于实际排序字段
        5. 多取一条判断 has_next
        """
        self.request = request

        # --- 动态 page_size ---
        try:
            ps = int(request.query_params.get(self.page_size_param, self.page_size))
            self.page_size = min(max(ps, 1), self.max_page_size)
        except (ValueError, TypeError):
            pass

        # --- 检测自定义排序 ---
        custom_ordering = request.query_params.get('ordering', '').strip()
        self._custom_sort = bool(custom_ordering)

        # --- 解析排序字段 ---
        if self._custom_sort:
            # 自定义排序模式：解析排序字段
            ordering_fields = [f.strip() for f in custom_ordering.split(',') if f.strip()]
            self._ordering = []
            for field in ordering_fields:
                if field.startswith('-'):
                    self._ordering.append((field[1:], 'desc'))
                else:
                    self._ordering.append((field, 'asc'))
            # 追加 id 保证稳定排序（如果还没有 id 排序）
            has_id_order = any(f[0] == 'id' for f in self._ordering)
            if not has_id_order:
                self._ordering.append(('id', 'desc'))
                ordering_fields.append('-id')
            # 应用排序
            queryset = queryset.order_by(*ordering_fields)
        else:
            # 默认模式：双字段游标
            self._ordering = [(self.cursor_field, 'desc'), ('id', 'desc')]
            queryset = queryset.order_by(f'-{self.cursor_field}', '-id')

        # --- 解析游标 ---
        cursor_str = request.query_params.get(self.cursor_param)

        if cursor_str:
            cursor_data = self._decode_cursor(cursor_str)
            if cursor_data and 'values' in cursor_data:
                # 基于排序字段构建过滤条件
                queryset = self._apply_cursor_filter(queryset, cursor_data['values'])

        # --- 多取一条判断 has_next ---
        results = list(queryset[:self.page_size + 1])
        self.has_next = len(results) > self.page_size
        if self.has_next:
            results = results[:self.page_size]

        # --- 生成下一页游标 ---
        if self.has_next and results:
            last = results[-1]
            # 收集所有排序字段的值
            cursor_values = []
            for field_name, _ in self._ordering:
                val = getattr(last, field_name)
                if hasattr(val, 'isoformat'):
                    val = val.isoformat()
                cursor_values.append(val)
            self.next_cursor = self._encode_cursor(cursor_values)
        else:
            self.next_cursor = None

        return results

    def _apply_cursor_filter(self, queryset, cursor_values):
        """基于多列排序构建游标过滤条件"""
        # 构建 OR 条件：(a < v) OR (a == v AND b < w) OR ...
        q_filters = None
        current_eq_filters = None

        for i, (field_name, direction) in enumerate(self._ordering):
            if i >= len(cursor_values):
                break

            val = cursor_values[i]
            # 构建当前字段的比较条件
            if direction == 'desc':
                lt_filter = {f'{field_name}__lt': val}
                eq_filter = {field_name: val}
            else:
                lt_filter = {f'{field_name}__gt': val}
                eq_filter = {field_name: val}

            if i == 0:
                # 第一个字段：直接使用 lt 条件
                from django.db.models import Q
                q_filters = Q(**lt_filter)
                current_eq_filters = Q(**eq_filter)
            else:
                # 后续字段：(前面都 eq) AND 当前 lt
                from django.db.models import Q
                q_filters = q_filters | (current_eq_filters & Q(**lt_filter))
                current_eq_filters = current_eq_filters & Q(**eq_filter)

        if q_filters is not None:
            queryset = queryset.filter(q_filters)

        return queryset

    def get_paginated_response(self, data):
        """构造分页响应"""
        return Response({
            'code': 0,
            'message': 'ok',
            'data': {
                'results': data,
                'next_cursor': self.next_cursor,
                'has_next': self.has_next,
                'page_size': self.page_size,
            },
        })

    def _encode_cursor(self, values):
        """编码游标：JSON → Base64 + HMAC 签名"""
        payload = json.dumps({'values': values}, separators=(',', ':'))
        sig = self._sign(payload)
        full = json.dumps({'values': values, 'sig': sig}, separators=(',', ':'))
        return base64.urlsafe_b64encode(full.encode()).decode()

    def _decode_cursor(self, cursor_str):
        """解码并验证游标签名"""
        try:
            raw = base64.urlsafe_b64decode(cursor_str.encode())
            data = json.loads(raw)
            sig = data.pop('sig', '')
            payload_str = json.dumps(data, separators=(',', ':'))
            expected_sig = self._sign(payload_str)
            if not hmac.compare_digest(sig, expected_sig):
                return None
            return data
        except Exception:
            return None

    @staticmethod
    def _sign(payload):
        """HMAC-SHA256 签名"""
        key = settings.SECRET_KEY[:32].encode()
        return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


class AllHistoryPagination(KeysetPagination):
    """
    all_history_data 专用分页器

    默认按 (collection_time DESC, id DESC) 排序。
    自定义排序时按用户指定字段 + id DESC。
    需要索引：idx_ahd_collection_time_id ON all_history_data(collection_time, id)
    """
    cursor_field = 'collection_time'
    page_size = 50


class MainDataPagination(KeysetPagination):
    """
    main_data 专用分页器

    默认按 (recent_detection_time DESC, id DESC) 排序。
    自定义排序时按用户指定字段 + id DESC。
    需要索引：idx_md_recent_detection_id ON main_data(recent_detection_time, id)
    """
    cursor_field = 'recent_detection_time'
    page_size = 50
