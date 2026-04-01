"""
安全扫描 Celery 任务 — 定时自动扫描 + 结果持久化

任务：
    scheduled_security_scan: 每周一凌晨 3:00 自动执行安全扫描
    - 运行依赖漏洞扫描 + Django 配置审计
    - 将结果持久化到 SecurityScanResult 表
    - 发现严重问题时记录 CRITICAL 日志

调度配置（settings.py CELERY_BEAT_SCHEDULE）：
    'scheduled-security-scan': {
        'task': 'common.scheduled_security_scan',
        'schedule': crontab(day_of_week=1, hour=3, minute=0),
    }

手动触发：
    from apps.common.tasks import scheduled_security_scan
    scheduled_security_scan.delay()
"""
import logging
import time

from celery import shared_task

logger = logging.getLogger('apps')


@shared_task(name='common.scheduled_security_scan')
def scheduled_security_scan():
    """
    定时安全扫描任务。

    流程：
        1. 运行 run_full_security_scan()
        2. 解析结果，统计各级别发现数
        3. 持久化到 SecurityScanResult 表
        4. 严重问题记录 CRITICAL 日志

    返回:
        dict: {'overall_status': 'pass/warning/critical', 'total_findings': N}
    """
    from apps.common.models import SecurityScanResult
    from apps.common.security import run_full_security_scan

    start = time.monotonic()
    result = run_full_security_scan()
    duration = time.monotonic() - start

    # 统计各级别发现数
    dep_findings = result.get('dependency_scan', {}).get('findings', [])
    config_findings = result.get('config_audit', {}).get('findings', [])
    all_findings = dep_findings + config_findings

    counts = {'critical': 0, 'high': 0, 'medium': 0, 'low': 0, 'info': 0}
    for f in all_findings:
        sev = f.get('severity', 'info')
        if sev in counts:
            counts[sev] += 1

    overall = result.get('overall_status', 'pass')

    # 持久化
    record = SecurityScanResult.objects.create(
        trigger='scheduled',
        overall_status=overall,
        critical_count=counts['critical'],
        high_count=counts['high'],
        medium_count=counts['medium'],
        low_count=counts['low'],
        info_count=counts['info'],
        total_findings=len(all_findings),
        result_json=result,
        scan_duration=round(duration, 2),
    )

    # 严重问题告警
    if overall == 'critical':
        logger.critical(
            f'安全扫描发现严重问题！'
            f'critical={counts["critical"]} high={counts["high"]} '
            f'scan_id={record.id}'
        )
    elif overall == 'warning':
        logger.warning(
            f'安全扫描发现高危问题 '
            f'high={counts["high"]} medium={counts["medium"]} '
            f'scan_id={record.id}'
        )
    else:
        logger.info(f'安全扫描通过 total_findings={len(all_findings)} scan_id={record.id}')

    return {
        'overall_status': overall,
        'total_findings': len(all_findings),
        'scan_id': record.id,
    }
