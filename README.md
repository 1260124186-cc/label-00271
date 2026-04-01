# 主播/视频公会状态采集与报表系统

本系统用于主播/视频公会状态的采集、存储与报表展示，支持用户权限管理、历史数据查询、多维度报表与导出等功能。

## 1 How to Run

**Docker 一键启动（推荐）：**

```bash
cp backend/.env.example backend/.env
# 编辑 backend/.env，填入数据库、Redis、JWT 等配置

# 生产/联调（使用 MySQL，需要你自己提供 MySQL 实例）
docker compose up --build -d

# 或仅自测功能（不依赖 MySQL 业务表，使用 SQLite）
RUN_WITH_SQLITE=1 docker compose up --build -d redis web worker beat
```

启动后访问：

- `http://localhost:8000`：API 根地址
- `http://localhost:8000/api/docs/`：Swagger API 文档

说明：

- 默认模式下，`web/worker/beat` 会等待 `.env` 中配置的 MySQL 可用。
- 当设置 `RUN_WITH_SQLITE=1` 时，`web/worker/beat` 会自动切换到 SQLite，自测不再依赖 MySQL（部分依赖业务表的数据接口可能返回空或错误码）。

**本地开发（推荐使用启动脚本）：**

```bash
cd backend
cp .env.example .env              # 根据需要修改数据库/Redis/JWT 等配置
python3 -m venv venv && source venv/bin/activate

# 一键初始化（安装依赖 + 迁移 + 创建 admin 账号 + 启动开发服务器）
bash start.sh
```

脚本会：

- 自动执行 `pip install -r requirements.txt` 安装核心依赖
- 自动尝试安装 `mysqlclient`；如果本机缺少 MySQL 开发库，会自动跳过并切换到 SQLite 模式
- 自动执行 `python manage.py makemigrations ... && python manage.py migrate`
- 自动创建 `admin / Admin@12345678` 管理员
- 最后执行 `python manage.py runserver 0.0.0.0:8000`

如需单独启动/调试：

```bash
cd backend
source venv/bin/activate
python3 manage.py runserver 0.0.0.0:8000
celery -A config worker -l info
celery -A config beat -l info
```

环境变量见 `backend/.env.example`，复制为 `.env` 后按需修改。

**常见问题：mysqlclient 安装失败**

`mysqlclient` 是 C 扩展，需要系统级 MySQL 开发库。如果你只用 SQLite 本地开发/自测，可以不安装，`start.sh` 会自动降级到 SQLite。

如需连接真实 MySQL，请先安装系统依赖：

```bash
# macOS
brew install mysql pkg-config

# Ubuntu / Debian
sudo apt-get install -y default-libmysqlclient-dev pkg-config

# 然后手动安装
pip install mysqlclient==2.2.4
```

## 2 Services

| 服务 | 端口/命令 | 说明 |
|------|-----------|------|
| Django API | `bash backend/start.sh` 或 `python manage.py runserver 0.0.0.0:8000` | 主后端服务（含 Swagger 文档） |
| Celery Worker | `celery -A config worker -l info` | 异步导出 / 增量聚合 |
| Celery Beat | `celery -A config beat -l info` | 定时任务调度（每日汇总、安全扫描） |
| Redis | 默认 `127.0.0.1:6379` | 缓存 + Celery Broker |
| MySQL | 配置见 `.env` | 主数据库 |

Docker Compose 编排：Redis ← Django (Web API) → MySQL；Redis → Celery Worker + Celery Beat。

## 3 测试账号

| 角色 | 用户名 | 密码 | 权限说明 |
|------|--------|------|----------|
| admin | `admin` | `Admin@12345678` | 全部权限：用户管理、权限分配、报表、导出、全量数据 |
| manager | 需通过 admin 创建 | — | 报表查看、列表查看、受限导出 |
| viewer | 注册即默认角色 | — | 仅查看报表与列表，无导出权限 |

> 注册接口创建的用户默认为 viewer；角色变更仅 admin 可操作。

## 4 题目内容
你是 资深后端架构师 / Django 安全专家 / MySQL 性能优化专家 / 数据合规专家 。你要在 Trae 中为一个“主播/视频公会状态采集与报表系统”开发后端，技术栈： Django + DRF + MySQL 。系统数据量： 几百万级 。
你的核心目标按优先级排序：
安全合规（国家标准） > 性能与速率 > 功能完整性 > 查询体验
你必须输出 可直接运行 的项目骨架与代码方案，不给空泛建议。

1）已知输入（不可修改，但可扩展）
数据库配置（严禁写死到代码里；只用于你理解）：
host=120.78.5.247 port=3306 db=db_test user=xydl password=xydl123456 charset=utf8mb4
你必须在代码中使用 .env / 环境变量  管理，禁止明文出现在仓库。
数据库表结构已固定（核心： main_data , all_history_data , 以及四种状态表等），你只能在 索引优化、查询策略、汇总表/缓存 层面扩展，不得随意改字段语义。

2）硬性安全与合规要求（必须实现）
你必须把系统设计到符合“国家安全标准”思路（以 最小权限、分级保护、可审计、可追溯、数据脱敏、密钥安全、访问控制 为原则），并落地到代码。
必须落地的安全清单（每项都要在代码里体现）
强鉴权 ：所有 API 默认需要 JWT 鉴权（除了注册/登录/找回密码）。
权限体系 ：RBAC（角色/权限），至少含：
admin：用户管理/权限分配/导出/全量报表
manager：报表/列表/导出（受限）
viewer：仅查看报表与列表（无导出或受限导出）
防越权 ：任何导出、查询、用户管理必须权限校验；禁止通过参数绕过。
限流与风控 ：
登录失败次数限制（锁定/冷却）
找回密码接口限流（IP+账号）
报表/导出接口限流（用户级）
密码安全 ：使用 Argon2（优先）或 PBKDF2；强度校验；禁止明文日志。
数据脱敏与日志规范 ：
日志中禁止出现：密码、JWT、重置 token、DB 密码、敏感个人信息
返回错误信息不得泄露内部堆栈（生产环境 DEBUG=False）
配置与密钥管理 ：
SECRET_KEY、DB 密码、JWT 密钥、邮件配置全部来自环境变量
支持密钥轮换（至少结构上不阻塞）
CORS/CSRF ：
仅允许白名单域名
若纯 API+JWT：关闭 Session 依赖，但必须严格 CORS
审计日志 ：
记录关键操作：登录失败、重置密码、导出、用户/权限变更、敏感查询
包含：操作者、时间、IP、动作、结果、请求摘要（脱敏）

3）性能硬约束（百万级必须可用）
你必须按百万级数据规模设计：
禁止深分页 offset ：列表接口必须使用 Keyset Pagination（游标/时间+id） 。
禁止函数导致索引失效 ：统计按时间范围聚合，不使用 DATE(column)  直接 group（除非用生成列或预聚合）。
只查必要字段 ：列表接口必须 .only()  / values() 限制字段。
查询必须索引友好 ：过滤条件必须可命中索引（尤其时间范围、video_id）。
报表缓存 ：报表卡片/图表结果默认缓存（Redis），缓存 60~300 秒可配置。
导出限制 ：
同步导出最大 50,000 行（可配置）
超出必须走 Celery 异步任务 + 可鉴权下载
慢查询治理 ：输出必须包含 EXPLAIN  建议与慢查询日志配置要点。

4）功能需求（必须全部实现）
4.1 认证功能
注册、登录、密码找回（token一次性+过期）
登录采用 JWT（SimpleJWT）
4.2 用户管理与权限分配
管理用户、分配角色/权限
禁止开放“自助变更角色”为 admin
4.3 数据报表
卡片（8个）
1）每日采集的数据量（all_history_data 每日 count）
2）每日采集的主播数据量（每日 distinct video_id）
3）每日新增主播（每日首次出现且 guild_status=未知）
4）总数据量（all_history_data 总数）
5）有公会数量（has_guild_status 总数）
6）无公会数量（no_guild_status 总数）
7）冷静期数量（cooling_period_status 总数）
8）未知数量（unknown_status 总数）
图表（4个）
1）折线：日新增主播（未知新增）
2）折线：日采集主播数（distinct video_id）
3）柱状：每日新增主播热度排行（TopN）
4）饼图：主播公会状态占比（四表 count）
4.4 数据展示与筛选
1） all_history_data  列表字段：
anchor_nickname、video_id、live_views、heat、guild_status、last_nickname、collection_time
筛选：live_views 范围、heat 范围、anchor_nickname、video_id、时间范围、guild_status
2） main_data  列表字段：
anchor_nickname、video_id、recent_guild_status、recent_detection_time、last_guild_status、last_detection_time、detection_cycle、countdown_days、detection_count、cooling_countdown、status_change_time
筛选：anchor_nickname、video_id、recent_guild_status
4.5 Excel 导出
支持按筛选结果导出
字段白名单
权限与限流
大数据异步导出

5）报表口径（必须严格一致）
5.1 日采集数据量
按 collection_time  日期分组 count(*)
必须用范围查询： collection_time >= start AND collection_time < end ，避免对列做函数导致索引失效。
5.2 日采集主播数
count(distinct video_id) by day
5.3 日新增主播（未知）
定义： 每个 video_id 首次出现的那天 ，且该首次记录的 guild_status='未知' ，计为新增未知主播。
实现方式必须给出两套：
方案A（SQL/子查询）：对每个 video_id 取 min(collection_time) 作为首次出现时间，再关联取首次状态判断是否未知，再按日期统计。
方案B（性能增强）：用 Celery 增量维护“首次出现表/每日汇总表”（后续可选，但必须给可落地结构）。
5.4 热度排行
取某日新增主播集合（按 5.3），按 heat desc 取 topN（N 默认 20 可配置）。
5.5 状态占比
从 has_guild_status / no_guild_status / cooling_period_status / unknown_status  四表 count 汇总。

6）Django 项目结构（必须按此生成）
你必须生成可运行项目结构（含 requirements、settings、urls、apps）：
config/（settings、urls、wsgi、asgi）
apps/
accounts/（注册、登录、找回、用户、角色权限）
data/（映射 main_data、all_history_data、四状态表）
reports/（卡片+图表 API、缓存）
exports/（同步+异步导出、下载鉴权）
audit/（审计日志模型、中间件/装饰器）
common/（通用分页、权限、异常、响应格式、工具类）
manage.py
.env.example（示例变量，不含真实密码）
requirements.txt

7）技术栈与依赖（必须输出）
必须至少包含：
Django
djangorestframework
djangorestframework-simplejwt
django-filter
mysqlclient
python-dotenv 或 django-environ
redis + django-redis
celery（用于异步导出/聚合任务）
openpyxl 或 xlsxwriter（导出）

8）接口输出规范（你每次都必须这样给）
你输出任何模块时必须包含：
接口列表 （方法/路径/权限/参数/返回示例）
关键实现代码 （可复制粘贴）
数据库查询与索引建议 （含 explain 思路）
安全措施落地位置 （settings/middleware/permission/throttle）
测试用例 （至少：鉴权、越权、限流、过滤正确性、导出限制）

9）列表查询必须使用 Keyset Pagination（强制）
你必须实现一个通用 Keyset 分页器：
all_history_data：以 (collection_time, id)  做游标
main_data：以 (recent_detection_time, id)  或 (updated_at, id)  做游标
返回必须含：
next_cursor（加密/签名，防篡改）
has_next
results

10）过滤与搜索必须白名单（强制）
你必须实现 FilterSet：
live_views_min/max, heat_min/max
anchor_nickname（icontains，限制长度，禁止全量扫描：默认必须带时间范围）
video_id（exact 或 startswith 优先，禁止 contains 全表扫；若必须 contains，需开关配置并加更严限流）
时间范围（start/end 默认近7天）

11）导出策略（强制）
POST /api/exports/all-history/  根据筛选条件创建导出
<=50k 行：同步生成并返回下载 token
50k：异步任务（Celery）生成文件，返回 task_id； GET /api/exports/{task_id}/status  查询；完成后返回下载 token
GET /api/exports/download/{token} ：鉴权 + token 过期 + 一次性使用

12）输出要求（你必须一次性给完整可落地产物）
当用户说“给我一整套”时，你必须输出：
完整项目目录
requirements.txt
.env.example
settings.py（含安全/缓存/JWT/日志/限流/数据库）
models（映射现有表，managed=False）
用户与权限模型（或基于 Django 原生扩展）
JWT 登录/注册/找回密码 API
列表 API（all_history_data/main_data）含 keyset 分页 + filter
报表 API（卡片+图表）含缓存
导出 API（同步+异步）
审计日志中间件/装饰器
关键 SQL/索引优化建议
pytest 或 Django TestCase 样例
启动方式（迁移/初始化 admin/运行服务）

13）禁止事项（强制）
禁止把 DB 密码/SECRET_KEY/JWT key 写死在代码或示例输出里
禁止 raw SQL 字符串拼接
禁止无鉴权的导出/报表/列表接口
禁止 offset 深分页
禁止无限制导出
禁止返回内部异常堆栈到前端

14）交付风格（强制）
你输出的代码必须是 可复制粘贴直接运行 的最小可用版本（MVP），并且预留扩展点（例如后续加汇总表、加更强风控、加多租户等）。
所有返回 JSON 统一格式：
code 、 message 、 data 、 request_id

✅ 任务执行模板（每次我让你生成代码时你必须按此输出）
当我提出任何模块需求，你必须按顺序输出：
1） 本次交付范围
2） 目录结构
3） requirements.txt 与环境变量 .env.example
4） settings.py 安全配置（JWT/缓存/日志/限流/CORS）
5） 核心模型（managed=False 映射现有表）
6） 权限/RBAC/审计日志
7） API（urls + views + serializers + filters + pagination）
8） 报表 SQL/ORM 实现（含缓存）
9） 导出实现（同步/异步/下载鉴权）
10） 测试用例 + 验收清单
11） 性能与索引建议（Explain 思路）

---

## 项目说明

后端基于 Django + DRF，提供 JWT 认证、RBAC 权限、历史数据/主数据列表（Keyset 分页）、8 卡片 + 4 图表报表、同步/异步 Excel 导出及审计日志。数据来自 MySQL（`main_data`、`all_history_data`、四类状态表），配合 Redis 缓存与 Celery 异步任务与定时汇总。

## 技术栈说明

| 类别 | 技术 |
|------|------|
| 后端框架 | Django、Django REST Framework、django-filter |
| 认证 | djangorestframework-simplejwt |
| 数据库 | MySQL（mysqlclient）、Redis（django-redis） |
| 异步任务 | Celery、Celery Beat |
| 导出 | openpyxl |
| 配置/文档 | python-dotenv / django-environ、drf-spectacular（Swagger） |

## 项目目录

```text
├── .gitignore
├── README.md
├── docker-compose.yml
├── label-00271.md               # 题目与对话记录
└── backend/
    ├── .dockerignore
    ├── .env                     # 本地环境变量（通常不提交）
    ├── .env.example             # 环境变量示例
    ├── .pytest_cache/           # pytest 缓存（本地生成）
    ├── .venv/                   # 本地虚拟环境（本地生成）
    ├── Dockerfile
    ├── __pycache__/             # Python 缓存（本地生成）
    ├── docker-entrypoint.sh
    ├── db.sqlite3               # SQLite 自测数据库（本地生成）
    ├── docs/
    │   └── API_SPECIFICATION.md
    ├── exports/                 # 导出文件目录（运行时生成/或预创建空目录）
    ├── logs/
    │   └── app.log              # 运行时日志文件（运行时生成）
    ├── manage.py
    ├── pytest.ini
    ├── requirements.txt
    ├── run_self_test.sh
    ├── sql_index_optimization.sql
    ├── start.sh
    ├── venv/                    # 本地虚拟环境（本地生成）
    ├── config/
    │   ├── __init__.py
    │   ├── asgi.py
    │   ├── celery.py
    │   ├── settings.py
    │   ├── urls.py
    │   └── wsgi.py
    ├── apps/
    │   ├── __init__.py
    │   ├── accounts/
    │   │   ├── __init__.py
    │   │   ├── apps.py
    │   │   ├── migrations/
    │   │   │   ├── 0001_initial.py
    │   │   │   └── __init__.py
    │   │   ├── models.py
    │   │   ├── serializers.py
    │   │   ├── urls.py
    │   │   └── views.py
    │   ├── audit/
    │   │   ├── __init__.py
    │   │   ├── apps.py
    │   │   ├── decorators.py
    │   │   ├── middleware.py
    │   │   ├── migrations/
    │   │   │   ├── 0001_initial.py
    │   │   │   ├── 0002_alter_auditlog_action.py
    │   │   │   └── __init__.py
    │   │   ├── models.py
    │   │   ├── urls.py
    │   │   └── views.py
    │   ├── common/
    │   │   ├── __init__.py
    │   │   ├── apps.py
    │   │   ├── exceptions.py
    │   │   ├── log_filters.py
    │   │   ├── management/
    │   │   │   ├── __init__.py
    │   │   │   └── commands/
    │   │   │       ├── __init__.py
    │   │   │       └── security_scan.py
    │   │   ├── middleware.py
    │   │   ├── migrations/
    │   │   │   ├── 0001_initial.py
    │   │   │   └── __init__.py
    │   │   ├── models.py
    │   │   ├── monitoring.py
    │   │   ├── pagination.py
    │   │   ├── permissions.py
    │   │   ├── response.py
    │   │   ├── security.py
    │   │   ├── tasks.py
    │   │   ├── utils.py
    │   │   ├── views.py
    │   ├── data/
    │   │   ├── __init__.py
    │   │   ├── apps.py
    │   │   ├── filters.py
    │   │   ├── migrations/
    │   │   │   ├── 0001_initial.py
    │   │   │   ├── 0002_anchorfirstseen.py
    │   │   │   └── __init__.py
    │   │   ├── models.py
    │   │   ├── serializers.py
    │   │   ├── urls.py
    │   │   └── views.py
    │   ├── exports/
    │   │   ├── __init__.py
    │   │   ├── apps.py
    │   │   ├── migrations/
    │   │   │   ├── 0001_initial.py
    │   │   │   ├── 0002_exporttask_export_format.py
    │   │   │   ├── 0003_alter_exporttask_export_format.py
    │   │   │   └── __init__.py
    │   │   ├── models.py
    │   │   ├── services.py
    │   │   ├── tasks.py
    │   │   ├── urls.py
    │   │   └── views.py
    │   └── reports/
    │       ├── __init__.py
    │       ├── apps.py
    │       ├── tasks.py
    │       ├── urls.py
    │       └── views.py
    ├── tests/
    │   ├── __init__.py
    │   ├── conftest.py
    │   ├── test_accounts.py
    │   ├── test_audit.py
    │   ├── test_audit_security.py
    │   ├── test_business_logic.py
    │   ├── test_data.py
    │   ├── test_exceptions.py
    │   ├── test_exports.py
    │   ├── test_integration.py
    │   ├── test_log_filters.py
    │   ├── test_middleware.py
    │   ├── test_monitoring_security.py
    │   ├── test_ordering_export.py
    │   ├── test_pagination.py
    │   └── test_reports.py
```

## 自测流程

在同一终端从上到下依次执行每条命令，变量（如 `ADMIN_TOKEN`、`VIEWER_TOKEN`、`DOWNLOAD_TOKEN`）会在前面步骤中生成并在后续命令中复用。每条后附预期结果，便于逐条对照。

**运行前准备：** 若已按「How to Run」用 `docker compose up -d` 启动，需确保 MySQL 可用（Compose 不包含 MySQL）。**无 MySQL 时**可仅启动 Web 与 Redis 并用 SQLite 跑通流程：`RUN_WITH_SQLITE=1 docker compose up -d redis web`，再执行下列命令；此时步骤 7～9、11～14 可能返回 50000 属正常（列表/报表/导出依赖业务表与 MySQL）。也可在**项目根目录**直接执行脚本：`backend/run_self_test.sh`（脚本位于 `backend/` 目录下，步骤 17 会自动在根目录执行 `docker compose exec`）。

**1. 注册测试用户**

```bash
curl -s -X POST http://localhost:8000/api/accounts/register/ \
  -H "Content-Type: application/json" \
  -d '{"username":"testviewer","email":"v@test.com","password":"Test@1234567","password_confirm":"Test@1234567"}'
```

预期：响应 `code=0`，`message` 为成功类提示。

**2. admin 登录并保存 Token**

```bash
ADMIN_TOKEN=$(curl -s -X POST http://localhost:8000/api/accounts/login/ \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"Admin@12345678"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['data']['access'])")
```

预期：无报错，`$ADMIN_TOKEN` 为一段 JWT 字符串。

**3. 当前用户信息**

```bash
curl -s http://localhost:8000/api/accounts/me/ -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含当前用户信息（如 `username`、`role` 等）。

**4. viewer 登录并保存 Token（用于后续权限测试）**

```bash
VIEWER_TOKEN=$(curl -s -X POST http://localhost:8000/api/accounts/login/ \
  -H "Content-Type: application/json" \
  -d '{"username":"testviewer","password":"Test@1234567"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['data']['access'])")
```

预期：无报错，`$VIEWER_TOKEN` 为 JWT 字符串。

**5. viewer 访问用户列表（越权）**

```bash
curl -s -w "\nHTTP_CODE:%{http_code}" http://localhost:8000/api/accounts/users/ -H "Authorization: Bearer $VIEWER_TOKEN"
```

预期：响应体 `code` 为 403 或权限错误码，HTTP 状态码 403。

**6. 未带 Token 访问报表（未认证）**

```bash
curl -s -w "\nHTTP_CODE:%{http_code}" http://localhost:8000/api/reports/cards/
```

预期：响应体为未认证/无 token 类错误，HTTP 状态码 401。

**7. 历史数据列表（Keyset 分页）**

```bash
curl -s "http://localhost:8000/api/data/all-history/?page_size=2" -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含 `results`、`next_cursor`、`has_next`、`page_size`。

**8. 主数据列表（Keyset 分页）**

```bash
curl -s "http://localhost:8000/api/data/main/?page_size=2" -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含 `results`、`next_cursor`、`has_next`、`page_size`。

**9. 报表卡片（8 个指标）**

```bash
curl -s http://localhost:8000/api/reports/cards/ -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含 8 个卡片指标。

**10. 报表图表 - 日新增主播**

```bash
curl -s http://localhost:8000/api/reports/charts/daily-new-anchors/ -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含折线图所需数据（如日期、数量）。

**11. 报表图表 - 日采集主播数**

```bash
curl -s http://localhost:8000/api/reports/charts/daily-collected-anchors/ -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含折线图数据。

**12. 报表图表 - 热度排行**

```bash
curl -s http://localhost:8000/api/reports/charts/daily-heat-rank/ -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含柱状图数据。

**13. 报表图表 - 状态占比**

```bash
curl -s http://localhost:8000/api/reports/charts/status-distribution/ -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：`code=0`，`data` 含饼图数据（各状态数量）。

**14. 发起导出并取下载 Token**

```bash
EXPORT_RESP=$(curl -s -X POST http://localhost:8000/api/exports/all-history/ \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"filters":{"start_time":"2025-01-01","end_time":"2025-01-08"}}')
echo "$EXPORT_RESP"
DOWNLOAD_TOKEN=$(echo "$EXPORT_RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('data',{}).get('download_token','') or d.get('data',{}).get('task_id',''))")
```

预期：`$EXPORT_RESP` 中 `code=0`，且含 `data.download_token` 或 `data.task_id`（异步时）；`$DOWNLOAD_TOKEN` 非空（同步导出时）。

**15. 首次下载导出文件**

```bash
curl -s -w "\nHTTP_CODE:%{http_code}" "http://localhost:8000/api/exports/download/$DOWNLOAD_TOKEN/" -H "Authorization: Bearer $ADMIN_TOKEN" -o /tmp/export_test.xlsx
```

预期：HTTP 状态码 200，`/tmp/export_test.xlsx` 存在且大小大于 0（同步导出且数据量在限制内时）。若为异步且未完成，可能为 202 或需先轮询 status。

**16. 同一 Token 再次下载（应失败，一次性）**

```bash
curl -s -w "\nHTTP_CODE:%{http_code}" "http://localhost:8000/api/exports/download/$DOWNLOAD_TOKEN/" -H "Authorization: Bearer $ADMIN_TOKEN"
```

预期：HTTP 状态码 400 或 404，响应体提示 token 已使用或已过期。

**17. 审计日志条数**

```bash
docker compose exec web python manage.py shell -c "from apps.audit.models import AuditLog; print('audit_count:', AuditLog.objects.count())"
```

预期：输出 `audit_count: N`（N ≥ 0），且此前登录、导出等操作在表中有对应记录。

---

API 文档：`http://localhost:8000/api/docs/`（Swagger）。
