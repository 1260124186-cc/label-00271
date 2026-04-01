"""
Keyset Pagination（游标分页）— 禁止 offset 深分页
支持 (cursor_field, id) 双字段游标，游标加密签名防篡改
"""
import base64
import hashlib
import hmac
import json
import time

from django.conf import settings
from rest_framework.pagination import BasePagination
from rest_framework.response import Response


class KeysetPagination(BasePagination):
    """
    通用 Keyset 分页器
    子类需设置:
        cursor_field = 'collection_time'  # 游标排序字段
        page_size = 50
    """
    cursor_field = 'id'
    page_size = 50
    max_page_size = 200
    cursor_param = 'cursor'
    page_size_param = 'page_size'

    def paginate_queryset(self, queryset, request, view=None):
        self.request = request

        # 动态 page_size
        try:
            ps = int(request.query_params.get(self.page_size_param, self.page_size))
            self.page_size = min(ps, self.max_page_size)
        except (ValueError, TypeError):
            pass

        cursor_str = request.query_params.get(self.cursor_param)
        if cursor_str:
            cursor_data = self._decode_cursor(cursor_str)
            if cursor_data:
                cursor_value = cursor_data['v']
                cursor_id = cursor_data['id']
                # Keyset 条件: (cursor_field, id) > (cursor_value, cursor_id)
                queryset = queryset.filter(
                    **{f'{self.cursor_field}__lte': cursor_value}
                ).exclude(
                    **{
                        f'{self.cursor_field}': cursor_value,
                        'id__gte': cursor_id,
                    }
                )

        # 排序: cursor_field DESC, id DESC
        queryset = queryset.order_by(f'-{self.cursor_field}', '-id')

        # 多取一条判断 has_next
        results = list(queryset[:self.page_size + 1])
        self.has_next = len(results) > self.page_size
        results = results[:self.page_size]

        if results:
            last = results[-1]
            self.next_cursor = self._encode_cursor(
                getattr(last, self.cursor_field),
                last.id,
            )
        else:
            self.next_cursor = None

        return results

    def get_paginated_response(self, data):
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

    def get_paginated_response_schema(self, schema):
        return {
            'type': 'object',
            'properties': {
                'code': {'type': 'integer'},
                'message': {'type': 'string'},
                'data': {
                    'type': 'object',
                    'properties': {
                        'results': schema,
                        'next_cursor': {'type': 'string', 'nullable': True},
                        'has_next': {'type': 'boolean'},
                        'page_size': {'type': 'integer'},
                    },
                },
            },
        }

    # ---- 游标加密/签名 ----
    @staticmethod
    def _get_sign_key():
        return settings.SECRET_KEY[:32].encode()

    def _encode_cursor(self, value, pk):
        """将游标值编码为签名 token"""
        payload = json.dumps({'v': str(value), 'id': pk, 't': int(time.time())})
        sig = hmac.new(self._get_sign_key(), payload.encode(), hashlib.sha256).hexdigest()[:16]
        raw = f'{payload}|{sig}'
        return base64.urlsafe_b64encode(raw.encode()).decode()

    def _decode_cursor(self, token):
        """解码并验证游标签名"""
        try:
            raw = base64.urlsafe_b64decode(token.encode()).decode()
            payload_str, sig = raw.rsplit('|', 1)
            expected = hmac.new(
                self._get_sign_key(), payload_str.encode(), hashlib.sha256
            ).hexdigest()[:16]
            if not hmac.compare_digest(sig, expected):
                return None
            data = json.loads(payload_str)
            return data
        except Exception:
            return None


class AllHistoryPagination(KeysetPagination):
    """all_history_data 专用: 按 (collection_time, id) 游标"""
    cursor_field = 'collection_time'
    page_size = 50


class MainDataPagination(KeysetPagination):
    """main_data 专用: 按 (recent_detection_time, id) 游标"""
    cursor_field = 'recent_detection_time'
    page_size = 50
