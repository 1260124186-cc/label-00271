#!/usr/bin/env bash
# ============================================================
# Docker 容器入口脚本
# 根据 CMD 参数决定启动哪个服务
# ============================================================
set -e

# 等待 MySQL 就绪（支持远程数据库）
wait_for_db() {
    echo "[entrypoint] 等待 MySQL 就绪 (${DB_HOST}:${DB_PORT:-3306})..."
    for i in $(seq 1 30); do
        python -c "
import MySQLdb, os
MySQLdb.connect(
    host=os.environ.get('DB_HOST','127.0.0.1'),
    port=int(os.environ.get('DB_PORT','3306')),
    user=os.environ.get('DB_USER','root'),
    passwd=os.environ.get('DB_PASSWORD',''),
    db=os.environ.get('DB_NAME','db_test'),
    charset='utf8mb4',
)
print('[entrypoint] MySQL 连接成功')
" 2>/dev/null && return 0
        echo "[entrypoint] MySQL 未就绪，重试 ($i/30)..."
        sleep 2
    done
    echo "[entrypoint] MySQL 连接超时，退出"
    exit 1
}

case "$1" in
    server)
        if [ "${RUN_WITH_SQLITE}" = "1" ]; then
            echo "[entrypoint] 自测模式：使用 SQLite，跳过 MySQL 等待"
        else
            wait_for_db
        fi
        echo "[entrypoint] 执行数据库迁移..."
        python manage.py makemigrations accounts audit data exports --noinput 2>/dev/null || true
        python manage.py migrate --noinput

        echo "[entrypoint] 创建初始管理员..."
        python manage.py shell -c "
from django.contrib.auth import get_user_model
User = get_user_model()
if not User.objects.filter(username='admin').exists():
    User.objects.create_superuser(
        username='admin',
        email='admin@example.com',
        password='Admin@12345678',
        role='admin',
    )
    print('管理员已创建: admin')
else:
    print('管理员已存在，跳过')
"
        echo "[entrypoint] 启动 Django 服务..."
        exec python manage.py runserver 0.0.0.0:8000
        ;;

    worker)
        if [ "${RUN_WITH_SQLITE}" = "1" ]; then
            echo "[entrypoint] 自测模式：使用 SQLite，跳过 MySQL 等待"
        else
            wait_for_db
        fi
        echo "[entrypoint] 启动 Celery Worker..."
        exec celery -A config worker -l info
        ;;

    beat)
        if [ "${RUN_WITH_SQLITE}" = "1" ]; then
            echo "[entrypoint] 自测模式：使用 SQLite，跳过 MySQL 等待"
        else
            wait_for_db
        fi
        echo "[entrypoint] 启动 Celery Beat..."
        exec celery -A config beat -l info
        ;;

    test)
        export USE_SQLITE_FOR_TEST=1
        echo "[entrypoint] 运行测试（SQLite，无需 MySQL）..."
        exec pytest tests/ -v
        ;;

    *)
        exec "$@"
        ;;
esac
