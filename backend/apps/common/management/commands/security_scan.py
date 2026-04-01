"""
安全扫描管理命令

用法:
    # 完整扫描（依赖 + 配置）
    python manage.py security_scan

    # 仅扫描依赖漏洞
    python manage.py security_scan --dependencies

    # 仅审计 Django 配置
    python manage.py security_scan --config

    # JSON 输出（适合 CI/CD 集成）
    python manage.py security_scan --format=json

    # CI 模式：发现 HIGH 及以上漏洞时返回非零退出码
    python manage.py security_scan --ci

示例 CI/CD 集成（GitHub Actions）:
    - name: Security Scan
      run: python manage.py security_scan --ci --format=json
"""
import json
import sys

from django.core.management.base import BaseCommand

from apps.common.security import (
    DependencyScanner,
    DjangoConfigAuditor,
    Severity,
    run_full_security_scan,
)


class Command(BaseCommand):
    help = '执行安全扫描：依赖漏洞检测 + Django 安全配置审计'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dependencies', action='store_true',
            help='仅扫描依赖漏洞',
        )
        parser.add_argument(
            '--config', action='store_true',
            help='仅审计 Django 安全配置',
        )
        parser.add_argument(
            '--format', choices=['text', 'json'], default='text',
            help='输出格式（默认 text）',
        )
        parser.add_argument(
            '--ci', action='store_true',
            help='CI 模式：发现 HIGH 及以上问题时退出码为 1',
        )

    def handle(self, *args, **options):
        only_deps = options['dependencies']
        only_config = options['config']
        output_format = options['format']
        ci_mode = options['ci']

        if only_deps:
            report = DependencyScanner().scan()
            result = {'dependency_scan': report.to_dict()}
        elif only_config:
            report = DjangoConfigAuditor().audit()
            result = {'config_audit': report.to_dict()}
        else:
            result = run_full_security_scan()

        if output_format == 'json':
            self.stdout.write(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            self._print_text(result)

        # CI 模式：检查是否有严重问题
        if ci_mode:
            has_critical = False
            for key in ('dependency_scan', 'config_audit'):
                scan = result.get(key, {})
                summary = scan.get('summary', {})
                if summary.get('critical', 0) > 0 or summary.get('high', 0) > 0:
                    has_critical = True
                    break
            if has_critical:
                self.stderr.write(self.style.ERROR('安全扫描发现严重问题，CI 失败'))
                sys.exit(1)

    def _print_text(self, result):
        """文本格式输出"""
        overall = result.get('overall_status', '')
        if overall:
            color = self.style.SUCCESS if overall == 'pass' else self.style.ERROR
            self.stdout.write(color(f'\n总体状态: {overall.upper()}'))

        for scan_key, scan_name in [
            ('dependency_scan', '依赖漏洞扫描'),
            ('config_audit', 'Django 配置审计'),
        ]:
            scan = result.get(scan_key)
            if not scan:
                continue

            self.stdout.write(self.style.MIGRATE_HEADING(f'\n{"=" * 60}'))
            self.stdout.write(self.style.MIGRATE_HEADING(f' {scan_name} (耗时 {scan.get("scan_time", 0)}s)'))
            self.stdout.write(self.style.MIGRATE_HEADING(f'{"=" * 60}'))

            summary = scan.get('summary', {})
            self.stdout.write(
                f'  总计: {summary.get("total", 0)} | '
                f'严重: {summary.get("critical", 0)} | '
                f'高危: {summary.get("high", 0)} | '
                f'中危: {summary.get("medium", 0)} | '
                f'低危: {summary.get("low", 0)} | '
                f'信息: {summary.get("info", 0)}'
            )

            for finding in scan.get('findings', []):
                sev = finding['severity']
                if sev == 'critical':
                    style = self.style.ERROR
                    icon = '🔴'
                elif sev == 'high':
                    style = self.style.ERROR
                    icon = '🟠'
                elif sev == 'medium':
                    style = self.style.WARNING
                    icon = '🟡'
                else:
                    style = self.style.NOTICE if hasattr(self.style, 'NOTICE') else self.style.HTTP_INFO
                    icon = '🔵'

                self.stdout.write(style(f'\n  {icon} [{sev.upper()}] {finding["title"]}'))
                self.stdout.write(f'     {finding["description"]}')
                if finding.get('remediation'):
                    self.stdout.write(self.style.SUCCESS(f'     修复: {finding["remediation"]}'))

        self.stdout.write('')
