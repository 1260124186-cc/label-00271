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
        4. 自定义排序模式：完整排序字段游标 + id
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

        # --- 解析游标 ---
        cursor_str = request.query_params.get(self.cursor_param)
        cursor_data = self._decode_cursor(cursor_str) if cursor_str else None

        if self._custom_sort:
            order_fields = self._parse_ordering(custom_ordering)
            if not any(f.lstrip('-') == 'id' for f in order_fields):
                order_fields.append('-id')
            queryset = queryset.order_by(*order_fields)

            if cursor_data:
                if 'order_values' in cursor_data:
                    queryset = self._apply_custom_sort_cursor_filter(
                        queryset, order_fields, cursor_data['order_values']
                    )
                elif 'id' in cursor_data:
                    queryset = queryset.filter(id__lt=cursor_data['id'])
        else:
            order_fields = [f'-{self.cursor_field}', '-id']
            queryset = queryset.order_by(*order_fields)

            if cursor_data:
                cursor_value = cursor_data['v']
                cursor_id = cursor_data['id']
                queryset = queryset.filter(
                    **{f'{self.cursor_field}__lte': cursor_value}
                ).exclude(
                    **{
                        f'{self.cursor_field}': cursor_value,
                        'id__gte': cursor_id,
                    }
                )

        self._order_fields = order_fields

        # --- 多取一条判断 has_next ---
        results = list(queryset[:self.page_size + 1])
        self.has_next = len(results) > self.page_size
        if self.has_next:
            results = results[:self.page_size]

        # --- 生成下一页游标 ---
        if self.has_next and results:
            last = results[-1]
            if self._custom_sort:
                order_values = self._get_order_values(last, order_fields)
                self.next_cursor = self._encode_cursor_custom(order_values, last.id)
            else:
                cursor_val = getattr(last, self.cursor_field)
                if hasattr(cursor_val, 'isoformat'):
                    cursor_val = cursor_val.isoformat()
                self.next_cursor = self._encode_cursor(str(cursor_val), last.id)
        else:
            self.next_cursor = None

        return results

    def _parse_ordering(self, ordering_str):
        """解析 ordering 参数为排序字段列表"""
        return [f.strip() for f in ordering_str.split(',') if f.strip()]

    def _get_order_values(self, obj, order_fields):
        """获取对象的排序字段值"""
        values = {}
        for field in order_fields:
            field_name = field.lstrip('-')
            val = getattr(obj, field_name)
            if hasattr(val, 'isoformat'):
                val = val.isoformat()
            values[field_name] = val
        return values

    def _apply_custom_sort_cursor_filter(self, queryset, order_fields, order_values):
        """
        对自定义排序应用正确的游标过滤
        使用行值比较逻辑：(a, b, id) < (val_a, val_b, val_id) 保证排序连续性

        对于 ORDER BY a DESC, b ASC, id DESC:
        WHERE (a < a_val)
           OR (a = a_val AND b > b_val)
           OR (a = a_val AND b = b_val AND id < id_val)

        每个字段的比较运算符与排序方向匹配：
          - DESC  → __lt
          - ASC   → __gt
        """
        from django.db.models import Q

        if not order_fields:
            return queryset

        conditions = Q()
        prev_fields_eq = None

        for i, field in enumerate(order_fields):
            field_name = field.lstrip('-')
            is_desc = field.startswith('-')
            val = order_values.get(field_name)

            if val is None:
                continue

            if is_desc:
                current_lt = Q(**{f'{field_name}__lt': val})
                current_eq = Q(**{f'{field_name}': val})
            else:
                current_lt = Q(**{f'{field_name}__gt': val})
                current_eq = Q(**{f'{field_name}': val})

            if prev_fields_eq is None:
                conditions |= current_lt
                prev_fields_eq = current_eq
            else:
                conditions |= prev_fields_eq & current_lt
                prev_fields_eq &= current_eq

        if conditions:
            queryset = queryset.filter(conditions)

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

    def _encode_cursor(self, value, record_id):
        """编码默认模式游标：JSON → Base64 + HMAC 签名"""
        payload = {'v': value, 'id': record_id}
        return self._encode_cursor_payload(payload)

    def _encode_cursor_custom(self, order_values, record_id):
        """编码自定义排序模式游标：存储所有排序字段值"""
        payload = {
            'order_values': order_values,
            'id': record_id,
            'type': 'custom'
        }
        return self._encode_cursor_payload(payload)

    def _encode_cursor_payload(self, payload):
        """统一游标编码逻辑"""
        payload_str = json.dumps(payload, separators=(',', ':'))
        sig = self._sign(payload_str)
        full = {**payload, 'sig': sig}
        full_str = json.dumps(full, separators=(',', ':'))
        return base64.urlsafe_b64encode(full_str.encode()).decode()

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
