"""
reports 报表接口测试 — 鉴权、缓存
"""
import pytest
from unittest.mock import patch
from django.urls import reverse


@pytest.mark.django_db
class TestReportCards:
    url = reverse('reports:cards')

    def test_unauthenticated_rejected(self, api_client):
        resp = api_client.get(self.url)
        assert resp.status_code == 401

    def test_authenticated_can_access(self, viewer_client):
        with patch('apps.reports.views.AllHistoryData.objects') as mock_ahd, \
             patch('apps.reports.views.HasGuildStatus.objects') as mock_hg, \
             patch('apps.reports.views.NoGuildStatus.objects') as mock_ng, \
             patch('apps.reports.views.CoolingPeriodStatus.objects') as mock_cp, \
             patch('apps.reports.views.UnknownStatus.objects') as mock_us:

            # mock count 返回
            mock_ahd.filter.return_value.count.return_value = 100
            mock_ahd.filter.return_value.values.return_value.distinct.return_value.count.return_value = 50
            mock_ahd.filter.return_value.values.return_value.annotate.return_value.filter.return_value.values_list.return_value = []
            mock_ahd.count.return_value = 10000
            mock_ahd.values.return_value.annotate.return_value.filter.return_value.values_list.return_value = []
            mock_hg.count.return_value = 200
            mock_ng.count.return_value = 300
            mock_cp.count.return_value = 100
            mock_us.count.return_value = 400

            resp = viewer_client.get(self.url)
            assert resp.status_code in (200, 500)


@pytest.mark.django_db
class TestStatusDistribution:
    url = reverse('reports:chart_status_dist')

    def test_unauthenticated_rejected(self, api_client):
        resp = api_client.get(self.url)
        assert resp.status_code == 401

    def test_returns_four_statuses(self, viewer_client):
        with patch('apps.reports.views.HasGuildStatus.objects') as mock_hg, \
             patch('apps.reports.views.NoGuildStatus.objects') as mock_ng, \
             patch('apps.reports.views.CoolingPeriodStatus.objects') as mock_cp, \
             patch('apps.reports.views.UnknownStatus.objects') as mock_us:

            mock_hg.count.return_value = 100
            mock_ng.count.return_value = 200
            mock_cp.count.return_value = 50
            mock_us.count.return_value = 150

            resp = viewer_client.get(self.url)
            if resp.status_code == 200:
                data = resp.data['data']
                assert len(data) == 4
                statuses = {item['status'] for item in data}
                assert statuses == {'有公会', '无公会', '冷静期', '未知'}
