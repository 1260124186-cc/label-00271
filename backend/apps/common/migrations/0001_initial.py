# Generated manually — 创建 SecurityScanResult 模型

from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name='SecurityScanResult',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('trigger', models.CharField(choices=[('manual', '手动触发'), ('scheduled', '定时任务'), ('ci', 'CI/CD')], max_length=16, verbose_name='触发方式')),
                ('overall_status', models.CharField(choices=[('pass', '通过'), ('warning', '警告'), ('critical', '严重')], max_length=16, verbose_name='总体状态')),
                ('critical_count', models.IntegerField(default=0, verbose_name='严重问题数')),
                ('high_count', models.IntegerField(default=0, verbose_name='高危问题数')),
                ('medium_count', models.IntegerField(default=0, verbose_name='中危问题数')),
                ('low_count', models.IntegerField(default=0, verbose_name='低危问题数')),
                ('info_count', models.IntegerField(default=0, verbose_name='信息项数')),
                ('total_findings', models.IntegerField(default=0, verbose_name='总发现数')),
                ('result_json', models.JSONField(default=dict, verbose_name='扫描结果详情')),
                ('scan_duration', models.FloatField(default=0.0, verbose_name='扫描耗时(秒)')),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='扫描时间')),
            ],
            options={
                'verbose_name': '安全扫描结果',
                'verbose_name_plural': '安全扫描结果',
                'db_table': 'security_scan_result',
                'ordering': ['-created_at'],
            },
        ),
    ]
