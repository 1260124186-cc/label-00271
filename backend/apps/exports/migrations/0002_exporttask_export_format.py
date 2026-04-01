"""
添加 export_format 字段到 ExportTask
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('exports', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='exporttask',
            name='export_format',
            field=models.CharField(
                choices=[('xlsx', 'Excel'), ('csv', 'CSV')],
                default='xlsx',
                max_length=8,
                verbose_name='导出格式',
            ),
        ),
    ]
