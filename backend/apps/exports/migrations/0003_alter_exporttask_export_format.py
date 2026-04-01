# Generated manually — 更新 export_format 字段支持 JSON 格式

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('exports', '0002_exporttask_export_format'),
    ]

    operations = [
        migrations.AlterField(
            model_name='exporttask',
            name='export_format',
            field=models.CharField(
                choices=[('xlsx', 'Excel'), ('csv', 'CSV'), ('json', 'JSON')],
                default='xlsx',
                max_length=8,
                verbose_name='导出格式',
            ),
        ),
    ]
