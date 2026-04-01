"""
中间件测试 — RequestID 分配 + 性能监控
"""
import pytest
from unittest.mock import MagicMock, patch
from django.test import RequestFactory

from apps.common.middleware import RequestIDMiddleware, PerformanceMonitorMiddleware


class TestRequestIDMiddleware:
    """RequestID 中间件测试"""

    def setup_method(self):
        self.factory = RequestFactory()

    def test_auto_generates_request_id(self):
        """未提供 X-Request-ID 时应自动生成 UUID"""
        request = self.factory.get('/api/test/')
        response = MagicMock(status_code=200)
        response.__setitem__ = MagicMock()

        middleware = RequestIDMiddleware(lambda r: response)
        result = middleware(request)

        # 应该设置了 request_id
        assert hasattr(request, 'request_id')
        assert len(request.request_id) > 0
        # 应该在响应头中设置
        response.__setitem__.assert_called_with('X-Request-ID', request.request_id)

    def test_preserves_provided_request_id(self):
        """客户端提供 X-Request-ID 时应保留"""
        request = self.factory.get('/api/test/', HTTP_X_REQUEST_ID='custom-id-12345')
        response = MagicMock(status_code=200)
        response.__setitem__ = MagicMock()

        middleware = RequestIDMiddleware(lambda r: response)
        middleware(request)

        assert request.request_id == 'custom-id-12345'


class TestPerformanceMonitorMiddleware:
    """性能监控中间件测试"""

    def setup_method(self):
        self.factory = RequestFactory()

    def test_adds_response_time_header(self):
        """应在响应头中添加 X-Response-Time"""
        request = self.factory.get('/api/test/')
        request.request_id = 'test-123'
        request.user = MagicMock(username='testuser')

        headers = {}
        response = MagicMock(status_code=200)
        response.__setitem__ = lambda self, k, v: headers.__setitem__(k, v)

        middleware = PerformanceMonitorMiddleware(lambda r: response)
        middleware(request)

        assert 'X-Response-Time' in headers
        assert headers['X-Response-Time'].endswith('s')

    @patch('apps.common.middleware.logger')
    def test_slow_request_logged(self, mock_logger):
        """慢请求应记录警告日志"""
        import time

        request = self.factory.get('/api/slow/')
        request.request_id = 'slow-req-001'
        request.user = MagicMock(username='slowuser')

        headers = {}
        response = MagicMock(status_code=200)
        response.__setitem__ = lambda self, k, v: headers.__setitem__(k, v)

        # 模拟慢响应
        def slow_response(r):
            time.sleep(0.01)  # 10ms
            return response

        middleware = PerformanceMonitorMiddleware(slow_response)
        # 临时降低阈值以触发慢请求日志
        original_threshold = middleware.SLOW_REQUEST_THRESHOLD
        middleware.SLOW_REQUEST_THRESHOLD = 0.001  # 1ms
        try:
            middleware(request)
            mock_logger.warning.assert_called_once()
            log_msg = mock_logger.warning.call_args[0][0]
            assert '慢请求' in log_msg
            assert 'slow-req-001' in log_msg
            assert 'slowuser' in log_msg
        finally:
            middleware.SLOW_REQUEST_THRESHOLD = original_threshold

    @patch('apps.common.middleware.logger')
    def test_fast_request_not_logged(self, mock_logger):
        """正常速度请求不应记录警告"""
        request = self.factory.get('/api/fast/')
        request.request_id = 'fast-req-001'
        request.user = MagicMock(username='fastuser')

        headers = {}
        response = MagicMock(status_code=200)
        response.__setitem__ = lambda self, k, v: headers.__setitem__(k, v)

        middleware = PerformanceMonitorMiddleware(lambda r: response)
        middleware(request)

        mock_logger.warning.assert_not_called()
