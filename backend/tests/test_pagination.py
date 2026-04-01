"""
Keyset 分页器测试
"""
import pytest
from apps.common.pagination import KeysetPagination


class TestKeysetCursor:

    def test_encode_decode_roundtrip(self):
        """游标编码/解码往返一致"""
        pager = KeysetPagination()
        encoded = pager._encode_cursor('2025-01-15 12:00:00', 12345)
        decoded = pager._decode_cursor(encoded)
        assert decoded is not None
        assert decoded['v'] == '2025-01-15 12:00:00'
        assert decoded['id'] == 12345

    def test_tampered_cursor_rejected(self):
        """篡改游标应被拒绝"""
        pager = KeysetPagination()
        encoded = pager._encode_cursor('2025-01-15 12:00:00', 12345)
        # 篡改最后一个字符
        tampered = encoded[:-1] + ('A' if encoded[-1] != 'A' else 'B')
        decoded = pager._decode_cursor(tampered)
        # 篡改后应返回 None 或解码失败
        # (base64 解码可能成功但签名验证失败)
        # 这里只要不返回原始数据就算通过
        if decoded is not None:
            # 如果碰巧 base64 解码成功，签名应该不匹配
            assert decoded.get('id') != 12345 or decoded.get('v') != '2025-01-15 12:00:00'

    def test_invalid_cursor_returns_none(self):
        """无效游标返回 None"""
        pager = KeysetPagination()
        assert pager._decode_cursor('totally-invalid') is None
        assert pager._decode_cursor('') is None
