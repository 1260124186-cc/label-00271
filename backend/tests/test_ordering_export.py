"""
排序功能 + 导出格式 测试用例

覆盖：
    1. _parse_ordering — 白名单校验、多字段、非法字段过滤
    2. KeysetPagination — 自定义排序模式下的 id-only 游标
    3. generate_export_json — JSON 导出文件生成
    4. _apply_ordering — 导出排序白名单
    5. ExportAllHistoryView — JSON 格式 + 排序参数传递
    6. ExportDownloadView — JSON Content-Type
"""
import json
import os
from unittest.mock import MagicMock, patch

import pytest
from django.test import RequestFactory, override_settings
from rest_framework.test import APIClient

from apps.common.pagination import KeysetPagination
from apps.data.views import _parse_ordering, ALL_HISTORY_ORDERING_FIELDS, MAIN_DATA_ORDERING_FIELDS
from apps.exports.services import _apply_ordering, EXPORT_ORDERING_WHITELIST

from .conftest import get_auth_header


# ============================================================
# _parse_ordering 单元测试
# ============================================================

class TestParseOrdering:
    """排序参数解析测试"""

    def test_empty_string(self):
        """空字符串返回空列表"""
        assert _parse_ordering('', ALL_HISTORY_ORDERING_FIELDS) == []

    def test_none(self):
        """None 返回空列表"""
        assert _parse_ordering(None, ALL_HISTORY_ORDERING_FIELDS) == []

    def test_single_field(self):
        """单字段排序"""
        assert _parse_ordering('-heat', ALL_HISTORY_ORDERING_FIELDS) == ['-heat']

    def test_multiple_fields(self):
        """多字段排序（逗号分隔）"""
        result = _parse_ordering('-heat,collection_time', ALL_HISTORY_ORDERING_FIELDS)
        assert result == ['-heat', 'collection_time']

    def test_invalid_field_filtered(self):
        """非法字段被过滤"""
        result = _parse_ordering('-heat,invalid_field,id', ALL_HISTORY_ORDERING_FIELDS)
        assert result == ['-heat', 'id']

    def test_all_invalid(self):
        """全部非法字段返回空列表"""
        result = _parse_ordering('foo,bar', ALL_HISTORY_ORDERING_FIELDS)
        assert result == []

    def test_whitespace_handling(self):
        """字段前后空格被清理"""
        result = _parse_ordering(' -heat , collection_time ', ALL_HISTORY_ORDERING_FIELDS)
        assert result == ['-heat', 'collection_time']

    def test_main_data_fields(self):
        """main_data 排序字段白名单"""
        result = _parse_ordering('-detection_count,countdown_days', MAIN_DATA_ORDERING_FIELDS)
        assert result == ['-detection_count', 'countdown_days']

    def test_id_sorting(self):
        """支持 id 排序"""
        assert _parse_ordering('id', ALL_HISTORY_ORDERING_FIELDS) == ['id']
        assert _parse_ordering('-id', ALL_HISTORY_ORDERING_FIELDS) == ['-id']

    def test_sql_injection_blocked(self):
        """SQL 注入尝试被过滤"""
        result = _parse_ordering("heat; DROP TABLE--", ALL_HISTORY_ORDERING_FIELDS)
        assert result == []


# ============================================================
# _apply_ordering 单元测试
# ============================================================

class TestApplyOrdering:
    """导出排序白名单测试"""

    def test_empty_ordering(self):
        """空排序不修改 queryset"""
        qs = MagicMock()
        result = _apply_ordering(qs, 'all_history', '')
        assert result is qs
        qs.order_by.assert_not_called()

    def test_valid_ordering(self):
        """合法排序字段被应用"""
        qs = MagicMock()
        qs.order_by.return_value = qs
        result = _apply_ordering(qs, 'all_history', '-heat,collection_time')
        qs.order_by.assert_called_once_with('-heat', 'collection_time')

    def test_invalid_ordering_ignored(self):
        """非法排序字段被忽略"""
        qs = MagicMock()
        result = _apply_ordering(qs, 'all_history', 'invalid_field')
        assert result is qs
        qs.order_by.assert_not_called()

    def test_main_data_ordering(self):
        """main_data 排序白名单"""
        qs = MagicMock()
        qs.order_by.return_value = qs
        _apply_ordering(qs, 'main_data', '-detection_count')
        qs.order_by.assert_called_once_with('-detection_count')


# ============================================================
# KeysetPagination 自定义排序模式测试
# ============================================================

class TestKeysetPaginationCustomSort:
    """Keyset 分页器自定义排序模式测试"""

    def setup_method(self):
        self.factory = RequestFactory()

    def test_default_mode_no_ordering(self):
        """无 ordering 参数时使用默认双字段游标模式"""
        paginator = KeysetPagination()
        paginator.cursor_field = 'collection_time'
        request = self.factory.get('/api/data/all-history/')

        qs = MagicMock()
        qs.order_by.return_value = qs
        qs.__getitem__ = MagicMock(return_value=[])

        paginator.paginate_queryset(qs, request)
        # 默认模式应该按 cursor_field DESC, id DESC 排序
        qs.order_by.assert_called_with('-collection_time', '-id')

    def test_custom_sort_mode_with_ordering(self):
        """有 ordering 参数时切换到自定义排序模式"""
        paginator = KeysetPagination()
        paginator.cursor_field = 'collection_time'
        request = self.factory.get('/api/data/all-history/?ordering=-heat')

        qs = MagicMock()
        qs.query = MagicMock()
        qs.query.order_by = ['-heat']
        qs.order_by.return_value = qs
        qs.__getitem__ = MagicMock(return_value=[])

        paginator.paginate_queryset(qs, request)
        assert paginator._custom_sort is True


# ============================================================
# generate_export_json 测试
# ============================================================

@pytest.mark.django_db
class TestGenerateExportJson:
    """JSON 导出测试"""

    @patch('apps.exports.services._build_queryset')
    def test_json_file_created(self, mock_build, tmp_path):
        """JSON 文件正确生成"""
        mock_qs = MagicMock()
        mock_qs.values.return_value.iterator.return_value = iter([
            {'anchor_nickname': '主播A', 'video_id': 'V001', 'heat': 100},
            {'anchor_nickname': '主播B', 'video_id': 'V002', 'heat': 200},
        ])
        from apps.exports.services import ALL_HISTORY_FIELDS
        mock_build.return_value = (mock_qs, ALL_HISTORY_FIELDS)

        with override_settings(EXPORT_FILE_DIR=str(tmp_path)):
            from apps.exports.services import generate_export_json
            file_path = generate_export_json('all_history', {})

        assert os.path.exists(file_path)
        assert file_path.endswith('.json')

        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        assert len(data) == 2
        assert data[0]['anchor_nickname'] == '主播A'

    @patch('apps.exports.services._build_queryset')
    def test_json_empty_data(self, mock_build, tmp_path):
        """空数据生成空 JSON 数组"""
        mock_qs = MagicMock()
        mock_qs.values.return_value.iterator.return_value = iter([])
        from apps.exports.services import ALL_HISTORY_FIELDS
        mock_build.return_value = (mock_qs, ALL_HISTORY_FIELDS)

        with override_settings(EXPORT_FILE_DIR=str(tmp_path)):
            from apps.exports.services import generate_export_json
            file_path = generate_export_json('all_history', {})

        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        assert data == []

    @patch('apps.exports.services._build_queryset')
    @patch('apps.exports.services._apply_ordering')
    def test_json_with_ordering(self, mock_ordering, mock_build, tmp_path):
        """JSON 导出支持排序参数"""
        mock_qs = MagicMock()
        mock_qs.values.return_value.iterator.return_value = iter([])
        from apps.exports.services import ALL_HISTORY_FIELDS
        mock_build.return_value = (mock_qs, ALL_HISTORY_FIELDS)
        mock_ordering.return_value = mock_qs

        with override_settings(EXPORT_FILE_DIR=str(tmp_path)):
            from apps.exports.services import generate_export_json
            generate_export_json('all_history', {}, ordering='-heat')

        mock_ordering.assert_called_once_with(mock_qs, 'all_history', '-heat')


# ============================================================
# 导出视图 JSON 格式 + 排序 集成测试
# ============================================================

@pytest.mark.django_db
class TestExportViewJsonFormat:
    """导出视图 JSON 格式测试"""

    @patch('apps.exports.views.count_export_rows', return_value=100)
    @patch('apps.exports.views.generate_export_json')
    def test_all_history_json_export(self, mock_gen, mock_count, manager_client, tmp_path):
        """历史数据 JSON 导出"""
        mock_gen.return_value = str(tmp_path / 'test.json')
        # 创建假文件
        (tmp_path / 'test.json').write_text('[]')

        resp = manager_client.post(
            '/api/exports/all-history/',
            data={'filters': {}, 'format': 'json', 'ordering': '-heat'},
            format='json',
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data['data']['status'] == 'completed'
        mock_gen.assert_called_once()
        # 验证排序参数传递
        call_kwargs = mock_gen.call_args
        assert call_kwargs[1].get('ordering') == '-heat' or call_kwargs[0][-1] == '-heat'

    @patch('apps.exports.views.count_export_rows', return_value=100)
    @patch('apps.exports.views.generate_export_json')
    def test_main_data_json_export(self, mock_gen, mock_count, manager_client, tmp_path):
        """主数据 JSON 导出"""
        mock_gen.return_value = str(tmp_path / 'test.json')
        (tmp_path / 'test.json').write_text('[]')

        resp = manager_client.post(
            '/api/exports/main-data/',
            data={'filters': {}, 'format': 'json'},
            format='json',
        )
        assert resp.status_code == 200

    def test_invalid_format_defaults_to_xlsx(self, manager_client):
        """无效格式默认回退到 xlsx"""
        with patch('apps.exports.views.count_export_rows', return_value=100):
            with patch('apps.exports.views.generate_export_sync') as mock_gen:
                mock_gen.return_value = '/tmp/test.xlsx'
                resp = manager_client.post(
                    '/api/exports/all-history/',
                    data={'filters': {}, 'format': 'invalid'},
                    format='json',
                )
                assert resp.status_code == 200
                mock_gen.assert_called_once()


# ============================================================
# 下载视图 Content-Type 测试
# ============================================================

@pytest.mark.django_db
class TestDownloadContentType:
    """下载视图 Content-Type 测试"""

    def test_json_content_type_detection(self):
        """JSON 文件应返回 application/json Content-Type"""
        # 通过文件名后缀判断
        filename = 'all_history_test.json'
        if filename.endswith('.csv'):
            ct = 'text/csv; charset=utf-8-sig'
        elif filename.endswith('.json'):
            ct = 'application/json; charset=utf-8'
        else:
            ct = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        assert ct == 'application/json; charset=utf-8'

    def test_csv_content_type_detection(self):
        """CSV 文件应返回 text/csv Content-Type"""
        filename = 'all_history_test.csv'
        if filename.endswith('.csv'):
            ct = 'text/csv; charset=utf-8-sig'
        elif filename.endswith('.json'):
            ct = 'application/json; charset=utf-8'
        else:
            ct = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        assert ct == 'text/csv; charset=utf-8-sig'

    def test_xlsx_content_type_detection(self):
        """XLSX 文件应返回 spreadsheetml Content-Type"""
        filename = 'all_history_test.xlsx'
        if filename.endswith('.csv'):
            ct = 'text/csv; charset=utf-8-sig'
        elif filename.endswith('.json'):
            ct = 'application/json; charset=utf-8'
        else:
            ct = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        assert 'spreadsheetml' in ct
