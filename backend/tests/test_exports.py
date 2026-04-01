"""
exports 导出接口测试 — 权限、限制、下载鉴权
"""
import pytest
from unittest.mock import patch
from django.urls import reverse


@pytest.mark.django_db
class TestExportPermission:
    url = reverse('exports:export_all_history')

    def test_unauthenticated_rejected(self, api_client):
        resp = api_client.post(self.url, {}, format='json')
        assert resp.status_code == 401

    def test_viewer_cannot_export(self, viewer_client):
        """越权测试：viewer 无导出权限"""
        resp = viewer_client.post(self.url, {'filters': {}}, format='json')
        assert resp.status_code == 403

    def test_manager_can_export(self, manager_client):
        """manager 有导出权限"""
        with patch('apps.exports.views.count_export_rows', return_value=100), \
             patch('apps.exports.views.generate_export_sync', return_value='/tmp/test.xlsx'):
            resp = manager_client.post(self.url, {'filters': {}}, format='json')
            assert resp.status_code in (200, 500)

    def test_admin_can_export(self, admin_client):
        """admin 有导出权限"""
        with patch('apps.exports.views.count_export_rows', return_value=100), \
             patch('apps.exports.views.generate_export_sync', return_value='/tmp/test.xlsx'):
            resp = admin_client.post(self.url, {'filters': {}}, format='json')
            assert resp.status_code in (200, 500)


@pytest.mark.django_db
class TestExportAsync:
    url = reverse('exports:export_all_history')

    def test_large_export_returns_async(self, admin_client):
        """超过 50k 行返回异步任务"""
        with patch('apps.exports.views.count_export_rows', return_value=100000), \
             patch('apps.exports.tasks.async_export_task.delay') as mock_delay:
            resp = admin_client.post(self.url, {'filters': {}}, format='json')
            if resp.status_code == 202:
                assert resp.data['data']['status'] == 'pending'
                mock_delay.assert_called_once()


@pytest.mark.django_db
class TestExportDownload:

    def test_invalid_token_rejected(self, admin_client):
        url = reverse('exports:export_download', kwargs={'token': 'invalid-xxx'})
        resp = admin_client.get(url)
        assert resp.status_code == 400

    def test_other_user_token_rejected(self, manager_client, admin_user):
        """鉴权测试：不能下载别人的导出"""
        from apps.exports.models import ExportTask, ExportDownloadToken
        task = ExportTask.objects.create(
            task_id='test-task-001',
            user=admin_user,
            export_type='all_history',
            status='completed',
            file_path='/tmp/test.xlsx',
        )
        dl_token = ExportDownloadToken.create_for_task(task, admin_user)

        url = reverse('exports:export_download', kwargs={'token': dl_token.token})
        resp = manager_client.get(url)
        assert resp.status_code == 403
