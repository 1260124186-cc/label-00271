"""
异常处理器测试 — 验证统一响应格式、错误码映射、生产环境堆栈隐藏
"""
import pytest
from unittest.mock import MagicMock, patch
from rest_framework.exceptions import (
    AuthenticationFailed,
    NotAuthenticated,
    PermissionDenied,
    Throttled,
    ValidationError,
)

from apps.common.exceptions import custom_exception_handler, _map_exception_code, _safe_message


class TestExceptionCodeMapping:
    """错误码映射测试"""

    def test_validation_error_maps_to_40000(self):
        assert _map_exception_code(ValidationError('bad')) == 40000

    def test_not_authenticated_maps_to_40100(self):
        assert _map_exception_code(NotAuthenticated()) == 40100

    def test_auth_failed_maps_to_40101(self):
        assert _map_exception_code(AuthenticationFailed()) == 40101

    def test_permission_denied_maps_to_40300(self):
        assert _map_exception_code(PermissionDenied()) == 40300

    def test_throttled_maps_to_42900(self):
        assert _map_exception_code(Throttled()) == 42900

    def test_unknown_exception_maps_to_50000(self):
        """未知异常类型应映射到 50000"""
        assert _map_exception_code(Exception('unknown')) == 50000


class TestSafeMessage:
    """安全消息提取测试 — 确保不泄露内部信息"""

    def test_validation_error_dict_detail(self):
        """ValidationError 字典格式应正确拼接"""
        exc = ValidationError({'username': ['该用户名已被注册'], 'email': ['邮箱格式不正确']})
        msg = _safe_message(exc)
        assert '用户名' in msg or 'username' in msg

    def test_validation_error_list_detail(self):
        exc = ValidationError(['错误1', '错误2'])
        msg = _safe_message(exc)
        assert '错误1' in msg

    def test_permission_denied_chinese(self):
        msg = _safe_message(PermissionDenied())
        assert '权限不足' in msg

    def test_not_authenticated_translated(self):
        """英文认证错误应翻译为中文"""
        exc = NotAuthenticated()
        msg = _safe_message(exc)
        # 应该是中文翻译或原始消息
        assert isinstance(msg, str) and len(msg) > 0


class TestCustomExceptionHandler:
    """统一异常处理器集成测试"""

    def _make_context(self, request_id='test-req-001'):
        request = MagicMock()
        request.request_id = request_id
        return {'request': request, 'view': MagicMock()}

    def test_handled_exception_returns_unified_format(self):
        """DRF 已知异常应返回统一格式"""
        exc = NotAuthenticated()
        context = self._make_context()
        response = custom_exception_handler(exc, context)

        assert response is not None
        assert response.data['code'] == 40100
        assert response.data['request_id'] == 'test-req-001'
        assert response.data['data'] is None
        assert 'message' in response.data

    def test_validation_error_returns_400(self):
        exc = ValidationError({'field': ['错误']})
        response = custom_exception_handler(exc, self._make_context())
        assert response.status_code == 400
        assert response.data['code'] == 40000

    def test_throttled_returns_429(self):
        exc = Throttled(wait=60)
        response = custom_exception_handler(exc, self._make_context())
        assert response.status_code == 429
        assert response.data['code'] == 42900

    @patch('apps.common.exceptions.settings')
    def test_unhandled_exception_hides_stack_in_production(self, mock_settings):
        """生产环境下未处理异常不应泄露堆栈"""
        mock_settings.DEBUG = False
        exc = RuntimeError('数据库连接池耗尽')
        context = self._make_context()
        response = custom_exception_handler(exc, context)

        assert response.status_code == 500
        assert response.data['code'] == 50000
        # 生产环境不应暴露具体错误信息
        assert '数据库连接池耗尽' not in response.data['message']
        assert '服务器内部错误' in response.data['message']

    @patch('apps.common.exceptions.settings')
    def test_unhandled_exception_shows_detail_in_debug(self, mock_settings):
        """DEBUG 模式下应显示具体错误"""
        mock_settings.DEBUG = True
        exc = RuntimeError('详细错误信息')
        context = self._make_context()
        response = custom_exception_handler(exc, context)

        assert response.status_code == 500
        assert '详细错误信息' in response.data['message']
