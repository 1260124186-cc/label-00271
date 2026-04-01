# Generated manually — 创建 AnchorFirstSeen 首次出现表

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='AnchorFirstSeen',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('video_id', models.CharField(max_length=64, unique=True, verbose_name='视频/主播ID')),
                ('first_seen_date', models.DateField(db_index=True, verbose_name='首次出现日期')),
                ('first_seen_time', models.DateTimeField(verbose_name='首次出现时间')),
                ('guild_status', models.CharField(default='', max_length=32, verbose_name='首次出现时公会状态')),
            ],
            options={
                'verbose_name': '主播首次出现记录',
                'verbose_name_plural': '主播首次出现记录',
                'db_table': 'anchor_first_seen',
            },
        ),
        migrations.AddIndex(
            model_name='anchorfirstseen',
            index=models.Index(
                fields=['first_seen_date', 'guild_status'],
                name='idx_afs_date_status',
            ),
        ),
    ]
