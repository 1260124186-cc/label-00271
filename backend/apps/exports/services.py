"""
导出服务层 — 生成 Excel / CSV / JSON 文件
字段白名单 + 流式写入 + 输入验证 + 排序支持

设计要点：
    1. 字段白名单：只导出预定义的字段，防止通过参数注入导出敏感字段
    2. 流式写入：使用 openpyxl write_only 模式 + iterator(chunk_size=2000)，
       避免大数据量导出时内存溢出
    3. 输入验证：对筛选参数做正则白名单校验，防止 SQL 注入
    4. CSV 使用 UTF-8 BOM 编码，确保 Excel 打开时中文不乱码
    5. JSON 使用 UTF-8 编码，流式写入避免内存溢出
    6. 排序支持：导出时可指定排序字段，白名单校验
"""
import csv
import json
import os
import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from openpyxl import Workbook

from apps.data.models import AllHistoryData, MainData

# ============================================================
# 字段白名单定义
# 格式：[(数据库字段名, 导出表头中文名), ...]
# 只有在白名单中的字段才会被导出，防止敏感字段泄露
# ============================================================

ALL_HISTORY_FIELDS = [
    ('anchor_nickname', '主播昵称'),
    ('video_id', '视频ID'),
    ('live_views', '直播观看数'),
    ('heat', '热度'),
    ('guild_status', '公会状态'),
    ('last_nickname', '上次昵称'),
    ('collection_time', '采集时间'),
]

MAIN_DATA_FIELDS = [
    ('anchor_nickname', '主播昵称'),
    ('video_id', '视频ID'),
    ('recent_guild_status', '最近公会状态'),
    ('recent_detection_time', '最近检测时间'),
    ('last_guild_status', '上次公会状态'),
    ('last_detection_time', '上次检测时间'),
    ('detection_cycle', '检测周期'),
    ('countdown_days', '倒计时天数'),
    ('detection_count', '检测次数'),
    ('cooling_countdown', '冷静期倒计时'),
    ('status_change_time', '状态变更时间'),
]

# ============================================================
# 输入验证
# ============================================================

# 允许的字符：字母、数字、中文、空格、@._-
# 长度限制 200 字符，超出视为异常输入
_SAFE_STRING_PATTERN = re.compile(r'^[\w\u4e00-\u9fff\s@._-]{0,200}$')


def _validate_filter_value(key, value):
    """
    验证筛选参数值，防止注入攻击。

    规则：
    - None 值直接通过（表示未传该参数）
    - 非字符串类型（如 int）直接通过
    - 字符串类型：长度 ≤ 200，且匹配安全字符白名单
    - 仅对文本类筛选字段做校验（video_id, anchor_nickname, guild_status 等）

    参数:
        key:   筛选参数名
        value: 筛选参数值

    异常:
        ValidationError: 参数不合法时抛出
    """
    if value is None:
        return
    if isinstance(value, str):
        if len(value) > 200:
            raise ValidationError(f'筛选参数 {key} 长度超限')
        if key in ('video_id', 'anchor_nickname', 'guild_status', 'recent_guild_status'):
            if not _SAFE_STRING_PATTERN.match(value):
                raise ValidationError(f'筛选参数 {key} 包含非法字符')


def _build_queryset(export_type, filters):
    """
    根据导出类型和筛选条件构建 QuerySet。

    流程：
    1. 验证所有筛选参数（防注入）
    2. 根据 export_type 选择模型和字段白名单
    3. 应用筛选条件（只支持白名单中的筛选字段）
    4. 未传时间范围时默认近 7 天（仅 all_history）
    5. 使用 .only() 限制查询字段，减少数据传输

    参数:
        export_type: 'all_history' 或 'main_data'
        filters:     筛选条件字典

    返回:
        (queryset, fields) 元组
        - queryset: 已应用筛选和排序的 QuerySet
        - fields:   字段白名单列表 [(field_name, header_name), ...]

    异常:
        ValueError: 未知导出类型
    """
    # 验证所有筛选参数
    for key, value in filters.items():
        _validate_filter_value(key, value)

    if export_type == 'all_history':
        qs = AllHistoryData.objects.all()
        field_names = [f[0] for f in ALL_HISTORY_FIELDS]

        # 应用筛选条件（白名单模式，只处理已知的筛选字段）
        if filters.get('start_time'):
            qs = qs.filter(collection_time__gte=filters['start_time'])
        if filters.get('end_time'):
            qs = qs.filter(collection_time__lt=filters['end_time'])
        if filters.get('video_id'):
            qs = qs.filter(video_id=filters['video_id'])
        if filters.get('anchor_nickname'):
            qs = qs.filter(anchor_nickname__icontains=filters['anchor_nickname'])
        if filters.get('guild_status'):
            qs = qs.filter(guild_status=filters['guild_status'])
        if filters.get('live_views_min'):
            qs = qs.filter(live_views__gte=int(filters['live_views_min']))
        if filters.get('live_views_max'):
            qs = qs.filter(live_views__lte=int(filters['live_views_max']))
        if filters.get('heat_min'):
            qs = qs.filter(heat__gte=int(filters['heat_min']))
        if filters.get('heat_max'):
            qs = qs.filter(heat__lte=int(filters['heat_max']))

        # 未传时间范围时默认近 7 天，避免导出全量数据
        if not filters.get('start_time') and not filters.get('end_time'):
            qs = qs.filter(
                collection_time__gte=timezone.now() - timedelta(days=7),
            )

        return qs.only(*field_names).order_by('-collection_time', '-id'), ALL_HISTORY_FIELDS

    elif export_type == 'main_data':
        qs = MainData.objects.all()
        field_names = [f[0] for f in MAIN_DATA_FIELDS]

        if filters.get('video_id'):
            qs = qs.filter(video_id=filters['video_id'])
        if filters.get('anchor_nickname'):
            qs = qs.filter(anchor_nickname__icontains=filters['anchor_nickname'])
        if filters.get('recent_guild_status'):
            qs = qs.filter(recent_guild_status=filters['recent_guild_status'])

        return qs.only(*field_names).order_by('-recent_detection_time', '-id'), MAIN_DATA_FIELDS

    raise ValueError(f'未知导出类型: {export_type}')


def count_export_rows(export_type, filters):
    """
    计算导出行数（用于判断同步/异步导出）。

    视图层根据此值决定：
    - ≤ EXPORT_SYNC_MAX_ROWS (默认 50000): 同步生成文件
    - > EXPORT_SYNC_MAX_ROWS: 提交 Celery 异步任务
    """
    qs, _ = _build_queryset(export_type, filters)
    return qs.count()


def generate_export_sync(task):
    """
    同步生成 Excel (.xlsx) 文件。

    使用 openpyxl 的 write_only 模式：
    - 不在内存中保存整个工作簿，逐行写入磁盘
    - 配合 Django ORM 的 iterator(chunk_size=2000) 分批读取
    - 适合 ≤50k 行的数据量

    参数:
        task: ExportTask 模型实例（包含 export_type, task_id, filters）

    返回:
        str: 生成的文件绝对路径
    """
    export_dir = getattr(settings, 'EXPORT_FILE_DIR', '/tmp/exports')
    os.makedirs(export_dir, exist_ok=True)

    qs, fields = _build_queryset(task.export_type, task.filters)
    # 应用排序
    ordering = getattr(task, 'ordering', None) or (task.filters or {}).get('ordering', '')
    qs = _apply_ordering(qs, task.export_type, ordering)

    field_names = [f[0] for f in fields]
    headers = [f[1] for f in fields]

    filename = f'{task.export_type}_{task.task_id}.xlsx'
    file_path = os.path.join(export_dir, filename)

    # write_only=True: 流式写入，不缓存整个工作簿到内存
    wb = Workbook(write_only=True)
    ws = wb.create_sheet('数据')

    # 写表头
    ws.append(headers)

    # 分批写入数据行
    # chunk_size=2000: 每次从数据库读取 2000 行，避免一次性加载全部数据
    batch_size = 2000
    for row in qs.values_list(*field_names).iterator(chunk_size=batch_size):
        ws.append([
            # 日期时间类型格式化为字符串，其他类型保持原样
            v.strftime('%Y-%m-%d %H:%M:%S') if hasattr(v, 'strftime') else v
            for v in row
        ])

    wb.save(file_path)
    return file_path


def generate_export_csv(task):
    """
    同步生成 CSV 文件。

    编码：UTF-8 BOM (utf-8-sig)
    - BOM 标记确保 Windows Excel 打开时自动识别为 UTF-8，中文不乱码
    - macOS / Linux 下的工具会自动忽略 BOM

    参数:
        task: ExportTask 模型实例

    返回:
        str: 生成的文件绝对路径
    """
    export_dir = getattr(settings, 'EXPORT_FILE_DIR', '/tmp/exports')
    os.makedirs(export_dir, exist_ok=True)

    qs, fields = _build_queryset(task.export_type, task.filters)
    # 应用排序
    ordering = getattr(task, 'ordering', None) or (task.filters or {}).get('ordering', '')
    qs = _apply_ordering(qs, task.export_type, ordering)

    field_names = [f[0] for f in fields]
    headers = [f[1] for f in fields]

    filename = f'{task.export_type}_{task.task_id}.csv'
    file_path = os.path.join(export_dir, filename)

    with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(headers)

        batch_size = 2000
        for row in qs.values_list(*field_names).iterator(chunk_size=batch_size):
            writer.writerow([
                v.strftime('%Y-%m-%d %H:%M:%S') if hasattr(v, 'strftime') else v
                for v in row
            ])

    return file_path


# ============================================================
# 导出排序白名单
# ============================================================

EXPORT_ORDERING_WHITELIST = {
    'all_history': {
        'collection_time', '-collection_time',
        'heat', '-heat',
        'live_views', '-live_views',
        'video_id', '-video_id',
        'guild_status', '-guild_status',
    },
    'main_data': {
        'recent_detection_time', '-recent_detection_time',
        'detection_count', '-detection_count',
        'countdown_days', '-countdown_days',
        'cooling_countdown', '-cooling_countdown',
        'status_change_time', '-status_change_time',
    },
}


def _apply_ordering(qs, export_type, ordering_str):
    """
    对导出 queryset 应用排序。

    参数:
        qs:           QuerySet
        export_type:  'all_history' 或 'main_data'
        ordering_str: 排序字段字符串（逗号分隔）

    返回:
        QuerySet: 排序后的 queryset
    """
    if not ordering_str:
        return qs
    allowed = EXPORT_ORDERING_WHITELIST.get(export_type, set())
    fields = [f.strip() for f in ordering_str.split(',') if f.strip() in allowed]
    if fields:
        return qs.order_by(*fields)
    return qs


def generate_export_json(export_type, filters, task=None, ordering=None):
    """
    生成 JSON 导出文件。

    使用流式写入，逐行序列化，避免大数据量时内存溢出。
    日期时间字段自动格式化为 ISO 8601 字符串。

    参数:
        export_type: 'all_history' 或 'main_data'
        filters:     筛选条件字典
        task:        ExportTask 实例（异步导出时传入）
        ordering:    排序字段字符串（逗号分隔）

    返回:
        str: 生成的文件路径
    """
    fields = ALL_HISTORY_FIELDS if export_type == 'all_history' else MAIN_DATA_FIELDS
    field_names = [f[0] for f in fields]

    qs, _ = _build_queryset(export_type, filters)
    qs = _apply_ordering(qs, export_type, ordering)

    export_dir = settings.EXPORT_FILE_DIR
    os.makedirs(export_dir, exist_ok=True)

    task_id = task.task_id if task else 'sync'
    filename = f'{export_type}_{task_id}.json'
    file_path = os.path.join(export_dir, filename)

    batch_size = 2000
    with open(file_path, 'w', encoding='utf-8') as f:
        f.write('[\n')
        first = True
        for row in qs.values(*field_names).iterator(chunk_size=batch_size):
            for key, val in row.items():
                if hasattr(val, 'isoformat'):
                    row[key] = val.isoformat()
            if not first:
                f.write(',\n')
            json.dump(row, f, ensure_ascii=False)
            first = False
        f.write('\n]\n')

    return file_path
