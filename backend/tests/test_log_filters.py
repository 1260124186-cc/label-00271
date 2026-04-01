"""
日志脱敏过滤器测试 — 验证敏感信息不会出现在日志中
"""
import logging

from apps.common.log_filters import SensitiveDataFilter


class TestSensitiveDataFilter:
    """日志脱敏过滤器单元测试"""

    def setup_method(self):
        self.filter = SensitiveDataFilter()

    def _make_record(self, msg, args=None):
        """构造一个 LogRecord"""
        record = logging.LogRecord(
            name='test', level=logging.INFO, pathname='', lineno=0,
            msg=msg, args=args, exc_info=None,
        )
        return record

    def test_password_in_msg_is_masked(self):
        """日志消息中的 password 应被替换"""
        record = self._make_record('user login password=Secret@123')
        self.filter.filter(record)
        assert 'Secret@123' not in record.msg
        assert '***' in record.msg

    def test_token_in_msg_is_masked(self):
        record = self._make_record('token=eyJhbGciOiJIUzI1NiJ9.xxx')
        self.filter.filter(record)
        assert 'eyJhbGciOiJIUzI1NiJ9' not in record.msg
        assert '***' in record.msg

    def test_bearer_token_is_masked(self):
        record = self._make_record('Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.xxx.yyy')
        self.filter.filter(record)
        assert 'eyJhbGciOiJIUzI1NiJ9' not in record.msg
        assert 'Bearer ***' in record.msg

    def test_db_password_is_masked(self):
        record = self._make_record('DB_PASSWORD=my_secret_db_pass')
        self.filter.filter(record)
        assert 'my_secret_db_pass' not in record.msg
        assert '***' in record.msg

    def test_email_host_password_is_masked(self):
        record = self._make_record('EMAIL_HOST_PASSWORD=smtp_secret')
        self.filter.filter(record)
        assert 'smtp_secret' not in record.msg

    def test_normal_msg_unchanged(self):
        """不含敏感信息的日志应保持不变"""
        record = self._make_record('用户 admin 查询了报表数据')
        self.filter.filter(record)
        assert record.msg == '用户 admin 查询了报表数据'

    def test_password_in_args_is_masked(self):
        """日志参数中的密码也应被替换"""
        record = self._make_record('login attempt: %s', ('password=MySecret123',))
        self.filter.filter(record)
        assert 'MySecret123' not in str(record.args)

    def test_filter_always_returns_true(self):
        """过滤器不应丢弃任何日志记录，只做替换"""
        record = self._make_record('password=secret')
        result = self.filter.filter(record)
        assert result is True

    def test_multiple_sensitive_fields_in_one_msg(self):
        """一条日志中包含多个敏感字段"""
        record = self._make_record('password=abc token=xyz jwt=123')
        self.filter.filter(record)
        assert 'abc' not in record.msg
        assert 'xyz' not in record.msg
        assert '123' not in record.msg

    def test_case_insensitive_matching(self):
        """大小写不敏感"""
        record = self._make_record('PASSWORD=Secret123 Token=abc123')
        self.filter.filter(record)
        assert 'Secret123' not in record.msg
        assert 'abc123' not in record.msg
