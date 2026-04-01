#!/usr/bin/env bash
# ============================================================
# 项目启动脚本
# 支持 MySQL 模式和 SQLite 自测模式（由 .env 中 RUN_WITH_SQLITE 控制）
# ============================================================
set -e

echo "=========================================="
echo " 主播/视频公会状态采集与报表系统 - 启动"
echo "=========================================="

# 1. 检查 .env
if [ ! -f .env ]; then
    echo "[!] .env 文件不存在，正在从 .env.example 复制..."
    cp .env.example .env
    echo "    已创建 .env（默认 SQLite 模式），如需连接 MySQL 请编辑 .env"
fi

# 加载 .env 中的变量（供脚本自身使用）
set -a; source .env 2>/dev/null; set +a

# 2. 安装核心依赖
echo "[1/6] 安装 Python 依赖..."
python3 -m pip install -r requirements.txt

# 3. 如果不是 SQLite 模式，尝试安装 mysqlclient
if [ "${RUN_WITH_SQLITE}" != "1" ]; then
    echo "[1.5/6] 安装 mysqlclient（MySQL 模式需要）..."
    if python3 -m pip install mysqlclient==2.2.4 2>/dev/null; then
        echo "  ✅ mysqlclient 安装成功"
    else
        echo "  ⚠️  mysqlclient 安装失败，自动降级到 SQLite 模式"
        echo "     如需连接 MySQL，请先安装系统依赖："
        echo "       macOS:  brew install mysql pkg-config"
        echo "       Ubuntu: sudo apt-get install -y default-libmysqlclient-dev pkg-config"
        export RUN_WITH_SQLITE=1
    fi
fi

if [ "${RUN_WITH_SQLITE}" = "1" ]; then
    echo "[i] 当前使用 SQLite 数据库（本地开发/自测模式）"
fi

# 4. 创建日志和导出目录
echo "[2/6] 创建必要目录..."
mkdir -p logs exports

# 5. 数据库迁移
echo "[3/6] 执行数据库迁移..."
python3 manage.py makemigrations accounts audit exports data common 2>/dev/null || true
python3 manage.py migrate

# 6. 创建超级管理员
echo "[4/6] 创建初始管理员..."
python3 manage.py shell -c "
from django.contrib.auth import get_user_model
User = get_user_model()
if not User.objects.filter(username='admin').exists():
    User.objects.create_superuser(
        username='admin',
        email='admin@example.com',
        password='Admin@12345678',
        role='admin',
    )
    print('管理员账户已创建: admin / Admin@12345678')
else:
    print('管理员账户已存在，跳过')
"

# 7. 索引提示
echo "[5/6] 索引优化建议请参考 sql_index_optimization.sql"

# 8. 启动 Django 开发服务器
echo "[6/6] 启动 Django 开发服务器..."
echo ""
echo "  Celery Worker (异步导出) 请在另一个终端运行:"
echo "    celery -A config worker -l info"
echo ""
echo "  Celery Beat (定时聚合任务) 请在另一个终端运行:"
echo "    celery -A config beat -l info"
echo ""
echo "  运行测试:"
echo "    USE_SQLITE_FOR_TEST=1 python3 -m pytest tests/ -v"
echo ""
echo "=========================================="
echo " 服务启动中... http://127.0.0.1:8000"
echo " API 文档: http://127.0.0.1:8000/api/docs/"
echo "=========================================="

exec python3 manage.py runserver 0.0.0.0:8000
