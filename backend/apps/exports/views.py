"""
导出视图 — 同步(<=50k) / 异步(>50k) + 下载鉴权 + CSV/Excel 格式选择
包含 drf-spectacular 文档注解
"""
import logging
import os
import uuid

from django.conf import settings
from django.http import FileResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiExample, OpenApiResponse
from rest_framework import serializers as drf_serializers
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.audit.decorators import audit_log
from apps.common.permissions import CanExport
from apps.common.response import error_response, success_response

from .models import ExportDownloadToken, ExportTask
from .services import count_export_rows, generate_export_sync, generate_export_csv, generate_export_json

logger = logging.getLogger('apps')


class ExportRequestSerializer(drf_serializers.Serializer):
    """导出请求序列化器（用于文档生成）"""
    filters = drf_serializers.DictField(
        required=False, default={},
        help_text='筛选条件，如 {"start_time":"2025-01-01","end_time":"2025-01-08","video_id":"V001"}',
    )
    format = drf_serializers.ChoiceField(
        choices=['xlsx', 'csv', 'json'], default='xlsx', required=False,
        help_text='导出格式：xlsx（默认）、csv 或 json',
    )
    ordering = drf_serializers.CharField(
        required=False, default='', allow_blank=True,
        help_text='排序字段（逗号分隔），如 -heat,collection_time。支持的字段与列表接口一致',
    )


class ExportAllHistoryView(APIView):
    """
    POST /api/exports/all-history/
    根据筛选条件创建导出
    <=50k: 同步生成并返回下载 token
    >50k: 异步任务(Celery)，返回 task_id
    """
    permission_classes = [IsAuthenticated, CanExport]
    throttle_scope = 'export'

    @extend_schema(
        tags=['导出'],
        summary='导出历史数据',
        description=(
            '根据筛选条件导出 all_history_data 数据。\n\n'
            '- 数据量 ≤50k 行：同步生成文件，直接返回下载 token\n'
            '- 数据量 >50k 行：提交 Celery 异步任务，返回 task_id（通过状态接口轮询）\n\n'
            '**权限**：admin / manager（viewer 返回 403）\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| filters | object | 否 | 筛选条件（为空则导出近7天全量） |\n'
            '| filters.start_time | string | 否 | 开始时间，如 2025-01-01 |\n'
            '| filters.end_time | string | 否 | 结束时间，如 2025-01-08 |\n'
            '| filters.video_id | string | 否 | 视频ID（精确匹配） |\n'
            '| filters.anchor_nickname | string | 否 | 主播昵称（模糊匹配） |\n'
            '| filters.guild_status | string | 否 | 公会状态 |\n'
            '| filters.live_views_min | int | 否 | 最小观看数 |\n'
            '| filters.live_views_max | int | 否 | 最大观看数 |\n'
            '| filters.heat_min | int | 否 | 最小热度 |\n'
            '| filters.heat_max | int | 否 | 最大热度 |\n'
            '| format | string | 否 | 导出格式：xlsx（默认）、csv 或 json |\n'
            '| ordering | string | 否 | 排序字段（逗号分隔），如 -heat,collection_time |\n\n'
            '**排序字段白名单**：collection_time, -collection_time, heat, -heat, '
            'live_views, -live_views, video_id, -video_id, guild_status, -guild_status\n\n'
            '**限流**：10 次/小时'
        ),
        request=ExportRequestSerializer,
        examples=[
            OpenApiExample(
                '导出请求（带筛选 + CSV 格式）',
                value={'filters': {'start_time': '2025-01-01', 'end_time': '2025-01-08', 'guild_status': '有公会'}, 'format': 'csv'},
                request_only=True,
            ),
            OpenApiExample(
                '导出请求（JSON 格式 + 排序）',
                value={'filters': {'heat_min': 1000}, 'format': 'json', 'ordering': '-heat,collection_time'},
                request_only=True,
            ),
            OpenApiExample(
                '导出请求（默认 xlsx）',
                value={'filters': {'start_time': '2025-01-01', 'end_time': '2025-01-08'}},
                request_only=True,
            ),
            OpenApiExample(
                '同步导出成功（200）',
                value={
                    'code': 0, 'message': '导出完成',
                    'data': {
                        'task_id': 'a1b2c3d4-...',
                        'status': 'completed',
                        'download_token': 'eyJ0b2tlbi...',
                        'total_rows': 12580,
                        'format': 'xlsx',
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '异步导出已提交（202）',
                value={
                    'code': 0, 'message': '已提交异步导出任务',
                    'data': {
                        'task_id': 'a1b2c3d4-...',
                        'status': 'pending',
                        'total_rows': 120000,
                        'message': '数据量 120000 行，已提交异步导出',
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['202'],
            ),
            OpenApiExample(
                'viewer 无权导出（403）',
                value={
                    'code': 40300, 'message': '权限不足，禁止访问',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['403'],
            ),
            OpenApiExample(
                '导出失败（500）',
                value={
                    'code': 50001, 'message': '导出失败',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['500'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='同步导出完成，返回 download_token'),
            202: OpenApiResponse(description='异步导出任务已提交，返回 task_id'),
            401: OpenApiResponse(description='未认证'),
            403: OpenApiResponse(description='权限不足（viewer 角色）'),
            429: OpenApiResponse(description='限流（10次/小时）'),
            500: OpenApiResponse(description='导出失败'),
        },
    )
    @audit_log('export_request', detail_func=lambda req, resp: f'all_history filters={req.data}')
    def post(self, request):
        request_id = getattr(request, 'request_id', '')
        filters = request.data.get('filters', {})
        export_format = request.data.get('format', 'xlsx')
        ordering = request.data.get('ordering', '')
        max_rows = getattr(settings, 'EXPORT_SYNC_MAX_ROWS', 50000)

        # 验证格式
        if export_format not in ('xlsx', 'csv', 'json'):
            export_format = 'xlsx'

        row_count = count_export_rows('all_history', filters)

        task_id = str(uuid.uuid4())
        # 将排序参数存入 filters 以便异步任务读取
        task_filters = dict(filters)
        if ordering:
            task_filters['ordering'] = ordering
        task = ExportTask.objects.create(
            task_id=task_id,
            user=request.user,
            export_type='all_history',
            filters=task_filters,
            total_rows=row_count,
            export_format=export_format,
        )

        if row_count <= max_rows:
            try:
                if export_format == 'csv':
                    file_path = generate_export_csv(task)
                elif export_format == 'json':
                    file_path = generate_export_json('all_history', filters, task=task, ordering=ordering)
                else:
                    file_path = generate_export_sync(task)
                task.status = 'completed'
                task.file_path = file_path
                task.completed_at = timezone.now()
                task.save(update_fields=['status', 'file_path', 'completed_at'])

                dl_token = ExportDownloadToken.create_for_task(task, request.user)
                return success_response(
                    data={
                        'task_id': task_id,
                        'status': 'completed',
                        'download_token': dl_token.token,
                        'total_rows': row_count,
                        'format': export_format,
                    },
                    message='导出完成',
                    request_id=request_id,
                )
            except Exception as e:
                task.status = 'failed'
                task.error_message = str(e)[:500]
                task.save(update_fields=['status', 'error_message'])
                logger.exception(f'同步导出失败 task_id={task_id}')
                return error_response(
                    message='导出失败', code=50001,
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    request_id=request_id,
                )
        else:
            from .tasks import async_export_task
            async_export_task.delay(task_id)
            return success_response(
                data={
                    'task_id': task_id,
                    'status': 'pending',
                    'total_rows': row_count,
                    'message': f'数据量 {row_count} 行，已提交异步导出',
                },
                message='已提交异步导出任务',
                status_code=status.HTTP_202_ACCEPTED,
                request_id=request_id,
            )


class ExportMainDataView(APIView):
    """
    POST /api/exports/main-data/

    注意：此接口为扩展功能，原始规范（第11条导出策略）仅要求 all_history_data 导出。
    本接口为 main_data 提供同等导出能力，便于运营人员导出主播汇总数据。
    """
    permission_classes = [IsAuthenticated, CanExport]
    throttle_scope = 'export'

    @extend_schema(
        tags=['导出'],
        summary='导出主数据',
        description=(
            '根据筛选条件导出 main_data 数据。\n\n'
            '**权限**：admin / manager（viewer 返回 403）\n\n'
            '**请求参数**：\n'
            '| 字段 | 类型 | 必填 | 说明 |\n'
            '|------|------|------|------|\n'
            '| filters | object | 否 | 筛选条件 |\n'
            '| filters.video_id | string | 否 | 视频ID（精确匹配） |\n'
            '| filters.anchor_nickname | string | 否 | 主播昵称（模糊匹配） |\n'
            '| filters.recent_guild_status | string | 否 | 最近公会状态 |\n'
            '| format | string | 否 | 导出格式：xlsx（默认）、csv 或 json |\n'
            '| ordering | string | 否 | 排序字段（逗号分隔），如 -detection_count |\n\n'
            '**排序字段白名单**：recent_detection_time, -recent_detection_time, '
            'detection_count, -detection_count, countdown_days, -countdown_days, '
            'cooling_countdown, -cooling_countdown, status_change_time, -status_change_time\n\n'
            '**限流**：10 次/小时'
        ),
        request=ExportRequestSerializer,
        examples=[
            OpenApiExample(
                '导出请求',
                value={'filters': {'recent_guild_status': '有公会'}, 'format': 'csv'},
                request_only=True,
            ),
            OpenApiExample(
                '同步导出成功（200）',
                value={
                    'code': 0, 'message': '导出完成',
                    'data': {
                        'task_id': 'b2c3d4e5-...', 'status': 'completed',
                        'download_token': 'xyz789...', 'total_rows': 5600, 'format': 'csv',
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '异步导出已提交（202）',
                value={
                    'code': 0, 'message': '已提交异步导出任务',
                    'data': {
                        'task_id': 'b2c3d4e5-...', 'status': 'pending', 'total_rows': 120000,
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['202'],
            ),
            OpenApiExample(
                'viewer 无权导出（403）',
                value={
                    'code': 40300, 'message': '权限不足，禁止访问',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['403'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='同步导出完成'),
            202: OpenApiResponse(description='异步导出任务已提交'),
            403: OpenApiResponse(description='权限不足'),
            429: OpenApiResponse(description='限流'),
            500: OpenApiResponse(description='导出失败'),
        },
    )
    @audit_log('export_request', detail_func=lambda req, resp: f'main_data filters={req.data}')
    def post(self, request):
        request_id = getattr(request, 'request_id', '')
        filters = request.data.get('filters', {})
        export_format = request.data.get('format', 'xlsx')
        ordering = request.data.get('ordering', '')
        max_rows = getattr(settings, 'EXPORT_SYNC_MAX_ROWS', 50000)

        if export_format not in ('xlsx', 'csv', 'json'):
            export_format = 'xlsx'

        row_count = count_export_rows('main_data', filters)

        task_id = str(uuid.uuid4())
        task_filters = dict(filters)
        if ordering:
            task_filters['ordering'] = ordering
        task = ExportTask.objects.create(
            task_id=task_id,
            user=request.user,
            export_type='main_data',
            filters=task_filters,
            total_rows=row_count,
            export_format=export_format,
        )

        if row_count <= max_rows:
            try:
                if export_format == 'csv':
                    file_path = generate_export_csv(task)
                elif export_format == 'json':
                    file_path = generate_export_json('main_data', filters, task=task, ordering=ordering)
                else:
                    file_path = generate_export_sync(task)
                task.status = 'completed'
                task.file_path = file_path
                task.completed_at = timezone.now()
                task.save(update_fields=['status', 'file_path', 'completed_at'])

                dl_token = ExportDownloadToken.create_for_task(task, request.user)
                return success_response(
                    data={
                        'task_id': task_id,
                        'status': 'completed',
                        'download_token': dl_token.token,
                        'total_rows': row_count,
                        'format': export_format,
                    },
                    message='导出完成',
                    request_id=request_id,
                )
            except Exception as e:
                task.status = 'failed'
                task.error_message = str(e)[:500]
                task.save(update_fields=['status', 'error_message'])
                logger.exception(f'同步导出失败 task_id={task_id}')
                return error_response(
                    message='导出失败', code=50001,
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    request_id=request_id,
                )
        else:
            from .tasks import async_export_task
            async_export_task.delay(task_id)
            return success_response(
                data={
                    'task_id': task_id,
                    'status': 'pending',
                    'total_rows': row_count,
                },
                message='已提交异步导出任务',
                status_code=status.HTTP_202_ACCEPTED,
                request_id=request_id,
            )


class ExportStatusView(APIView):
    """
    GET /api/exports/<task_id>/status/
    查询导出任务状态
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['导出'],
        summary='查询导出状态',
        description=(
            '查询指定导出任务的状态。任务完成后会返回 download_token。\n\n'
            '**路径参数**：\n'
            '| 参数 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| task_id | string | 导出任务 ID（创建导出时返回） |\n\n'
            '**响应字段**（data 内）：\n'
            '| 字段 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| task_id | string | 任务 ID |\n'
            '| status | string | 状态：pending / processing / completed / failed |\n'
            '| total_rows | int | 总行数 |\n'
            '| created_at | datetime | 创建时间 |\n'
            '| completed_at | datetime/null | 完成时间 |\n'
            '| download_token | string | 下载 token（仅 completed 状态返回） |\n\n'
            '**注意**：只能查询自己创建的导出任务。'
        ),
        examples=[
            OpenApiExample(
                '任务处理中（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'task_id': 'a1b2c3d4-...', 'status': 'processing',
                        'total_rows': 120000,
                        'created_at': '2025-01-01T10:00:00+08:00',
                        'completed_at': None,
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '任务完成（200）',
                value={
                    'code': 0, 'message': 'ok',
                    'data': {
                        'task_id': 'a1b2c3d4-...', 'status': 'completed',
                        'total_rows': 120000,
                        'download_token': 'eyJ0b2tlbi...',
                        'created_at': '2025-01-01T10:00:00+08:00',
                        'completed_at': '2025-01-01T10:02:30+08:00',
                    },
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['200'],
            ),
            OpenApiExample(
                '任务不存在（404）',
                value={
                    'code': 40400, 'message': '任务不存在',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['404'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='任务状态'),
            401: OpenApiResponse(description='未认证'),
            404: OpenApiResponse(description='任务不存在或非本人任务'),
        },
    )
    def get(self, request, task_id):
        request_id = getattr(request, 'request_id', '')
        try:
            task = ExportTask.objects.get(task_id=task_id, user=request.user)
        except ExportTask.DoesNotExist:
            return error_response(message='任务不存在', code=40400, status_code=404,
                                  request_id=request_id)

        data = {
            'task_id': task.task_id,
            'status': task.status,
            'total_rows': task.total_rows,
            'created_at': task.created_at.isoformat() if task.created_at else None,
            'completed_at': task.completed_at.isoformat() if task.completed_at else None,
        }

        if task.status == 'completed':
            dl_token = ExportDownloadToken.create_for_task(task, request.user)
            data['download_token'] = dl_token.token

        return success_response(data=data, request_id=request_id)


class ExportDownloadView(APIView):
    """
    GET /api/exports/download/<token>/
    鉴权 + token 过期 + 一次性使用
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['导出'],
        summary='下载导出文件',
        description=(
            '使用下载 token 下载导出文件。\n\n'
            '**路径参数**：\n'
            '| 参数 | 类型 | 说明 |\n'
            '|------|------|------|\n'
            '| token | string | 下载 token（从导出状态接口获取） |\n\n'
            '**安全机制**：\n'
            '- Token 一次性使用（第二次下载返回 400）\n'
            '- Token 有过期时间（默认 1 小时，可通过 EXPORT_TOKEN_EXPIRE_SECONDS 配置）\n'
            '- 只能下载自己的导出文件（跨用户下载返回 403）\n\n'
            '**响应**：\n'
            '- 成功：返回文件流（Content-Type 根据格式自动设置）\n'
            '- xlsx: `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`\n'
            '- csv: `text/csv; charset=utf-8-sig`'
        ),
        examples=[
            OpenApiExample(
                '无效下载链接（400）',
                value={
                    'code': 40001, 'message': '无效的下载链接',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
            OpenApiExample(
                '下载链接已过期或已使用（400）',
                value={
                    'code': 40002, 'message': '下载链接已过期或已使用',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['400'],
            ),
            OpenApiExample(
                '无权下载（403）',
                value={
                    'code': 40300, 'message': '无权下载',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['403'],
            ),
            OpenApiExample(
                '文件不存在（404）',
                value={
                    'code': 40400, 'message': '文件不存在',
                    'data': None,
                    'request_id': 'a1b2c3d4-...',
                },
                response_only=True, status_codes=['404'],
            ),
        ],
        responses={
            200: OpenApiResponse(description='文件下载流'),
            400: OpenApiResponse(description='token 无效或已过期/已使用'),
            403: OpenApiResponse(description='无权下载（跨用户）'),
            404: OpenApiResponse(description='文件不存在'),
        },
    )
    @audit_log('export_download')
    def get(self, request, token):
        request_id = getattr(request, 'request_id', '')
        try:
            dl_token = ExportDownloadToken.objects.select_related('task').get(token=token)
        except ExportDownloadToken.DoesNotExist:
            return error_response(message='无效的下载链接', code=40001, status_code=400,
                                  request_id=request_id)

        if dl_token.user_id != request.user.id:
            return error_response(message='无权下载', code=40300, status_code=403,
                                  request_id=request_id)

        if not dl_token.is_valid():
            return error_response(message='下载链接已过期或已使用', code=40002, status_code=400,
                                  request_id=request_id)

        file_path = dl_token.task.file_path
        if not os.path.exists(file_path):
            return error_response(message='文件不存在', code=40400, status_code=404,
                                  request_id=request_id)

        dl_token.is_used = True
        dl_token.save(update_fields=['is_used'])

        filename = os.path.basename(file_path)
        if filename.endswith('.csv'):
            content_type = 'text/csv; charset=utf-8-sig'
        elif filename.endswith('.json'):
            content_type = 'application/json; charset=utf-8'
        else:
            content_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

        response = FileResponse(
            open(file_path, 'rb'),
            content_type=content_type,
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
