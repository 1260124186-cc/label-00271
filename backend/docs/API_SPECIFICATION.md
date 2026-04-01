# API 接口规范文档

> 本文档为项目所有 API 接口的统一规范说明，涵盖接口列表、关键实现、数据库查询与索引、安全措施、测试用例五大部分。
> 自动生成的 Swagger 文档地址：`/api/docs/`（开发环境）

---

## 一、接口列表

### 1.1 认证模块 (`/api/accounts/`)

| URL | 方法 | 视图类 | 权限 | 限流 | 说明 |
|-----|------|--------|------|------|------|
| `/api/accounts/register/` | POST | `RegisterView` | AllowAny | — | 用户注册 |
| `/api/accounts/login/` | POST | `LoginView` | AllowAny | 5/min | 登录获取 JWT |
| `/api/accounts/token/refresh/` | POST | `TokenRefreshAPIView` | AllowAny | — | 刷新 Access Token |
| `/api/accounts/password-reset/request/` | POST | `PasswordResetRequestView` | AllowAny | 3/hour | 发送密码重置邮件 |
| `/api/accounts/password-reset/confirm/` | POST | `PasswordResetConfirmView` | AllowAny | 3/hour | 确认密码重置 |
| `/api/accounts/me/` | GET | `MeView` | IsAuthenticated | — | 获取当前用户信息 |
| `/api/accounts/users/` | GET | `UserListView` | IsAdmin | — | 用户列表（管理员） |
| `/api/accounts/users/<id>/` | GET/PATCH | `UserDetailView` | IsAdmin | — | 用户详情/编辑 |
| `/api/accounts/users/<id>/role/` | PATCH | `UserRoleUpdateView` | IsAdmin | — | 修改用户角色 |

### 1.2 数据查询模块 (`/api/data/`)

| URL | 方法 | 视图类 | 权限 | 限流 | 说明 |
|-----|------|--------|------|------|------|
| `/api/data/all-history/` | GET | `AllHistoryDataListView` | IsAuthenticated | — | 历史数据列表（Keyset 分页） |
| `/api/data/main/` | GET | `MainDataListView` | IsAuthenticated | — | 主数据列表（Keyset 分页） |

**筛选参数（all-history）**：`start_time`, `end_time`, `video_id`, `video_id_startswith`, `anchor_nickname`, `guild_status`, `live_views_min`, `live_views_max`, `heat_min`, `heat_max`

**筛选参数（main）**：`video_id`, `video_id_startswith`, `anchor_nickname`, `recent_guild_status`

### 1.3 报表模块 (`/api/reports/`)

| URL | 方法 | 视图类 | 权限 | 限流 | 说明 |
|-----|------|--------|------|------|------|
| `/api/reports/cards/` | GET | `ReportCardsView` | IsAuthenticated | 60/min | 报表卡片（汇总数据） |
| `/api/reports/charts/daily-new-anchors/` | GET | `DailyNewAnchorsChartView` | IsAuthenticated | 60/min | 每日新增主播趋势 |
| `/api/reports/charts/daily-collected-anchors/` | GET | `DailyCollectedAnchorsChartView` | IsAuthenticated | 60/min | 每日采集主播数趋势 |
| `/api/reports/charts/daily-heat-rank/` | GET | `DailyHeatRankChartView` | IsAuthenticated | 60/min | 每日热度排行 TopN |
| `/api/reports/charts/status-distribution/` | GET | `StatusDistributionChartView` | IsAuthenticated | 60/min | 公会状态占比分布 |

### 1.4 导出模块 (`/api/exports/`)

| URL | 方法 | 视图类 | 权限 | 限流 | 说明 |
|-----|------|--------|------|------|------|
| `/api/exports/all-history/` | POST | `ExportAllHistoryView` | CanExport | 10/hour | 导出历史数据（规范要求） |
| `/api/exports/main-data/` | POST | `ExportMainDataView` | CanExport | 10/hour | 导出主数据（扩展功能） |
| `/api/exports/<task_id>/status/` | GET | `ExportStatusView` | IsAuthenticated | — | 查询导出任务状态 |
| `/api/exports/download/<token>/` | GET | `ExportDownloadView` | IsAuthenticated | — | 下载导出文件 |

**导出策略**：≤50k 行同步生成，>50k 行提交 Celery 异步任务。支持 xlsx/csv/json 三种格式。

### 1.5 审计日志 (`/api/audit-logs/`)

| URL | 方法 | 视图类 | 权限 | 限流 | 说明 |
|-----|------|--------|------|------|------|
| `/api/audit-logs/` | GET | `AuditLogListView` | IsAdmin | — | 审计日志列表 |
| `/api/audit-logs/stats/` | GET | `AuditLogStatsView` | IsAdmin | — | 审计日志统计 |

### 1.6 系统监控

| URL | 方法 | 视图类 | 权限 | 限流 | 说明 |
|-----|------|--------|------|------|------|
| `/api/health/` | GET | `HealthCheckView` | AllowAny | — | 健康检查 |
| `/api/metrics/` | GET | `MetricsView` | IsAdmin | — | 系统指标 |
| `/api/security-scan/` | POST | `SecurityScanView` | IsAdmin | — | 安全扫描 |
| `/api/security-scan/history/` | GET | `SecurityScanHistoryView` | IsAdmin | — | 扫描历史 |

### 1.7 API 文档

| URL | 说明 |
|-----|------|
| `/api/schema/` | OpenAPI 3.0 Schema（JSON/YAML） |
| `/api/docs/` | Swagger UI |
| `/api/redoc/` | ReDoc |

---

## 二、关键实现说明

### 2.1 统一响应格式

所有接口返回统一 JSON 结构：

```json
{
  "code": 0,
  "message": "ok",
  "data": { ... },
  "request_id": "uuid"
}
```

错误码规则：`40100`（未认证）、`40300`（权限不足）、`40400`（不存在）、`50001`（服务端错误）。

### 2.2 分页策略

采用 Keyset Pagination（游标分页），禁止 OFFSET 深分页：
- `all-history`：按 `(collection_time DESC, id DESC)` 游标
- `main`：按 `(recent_detection_time DESC, id DESC)` 游标
- 每页默认 50 条，最大 200 条

### 2.3 报表缓存

报表接口使用 Redis 缓存，TTL 由 `REPORT_CACHE_TTL` 配置（默认 300 秒）。优先从汇总表 `daily_new_anchor_summary` / `anchor_first_seen` 读取预聚合数据。

### 2.4 导出流程

1. 客户端 POST 导出请求 → 服务端计算行数
2. ≤50k：同步生成文件，返回 `download_token`
3. \>50k：创建 Celery 异步任务，返回 `task_id`
4. 客户端轮询 `/api/exports/<task_id>/status/` 获取进度
5. 完成后使用 `download_token` 下载（一次性 token，默认 1 小时过期）

---

## 三、数据库查询与索引建议

### 3.1 核心索引

| 表 | 索引名 | 字段 | 覆盖场景 |
|----|--------|------|----------|
| `all_history_data` | `idx_ahd_collection_time_id` | `(collection_time, id)` | Keyset 分页、时间范围查询、导出 |
| `all_history_data` | `idx_ahd_video_id_collection` | `(video_id, collection_time)` | video_id 精确/前缀查询 |
| `all_history_data` | `idx_ahd_guild_status_collection` | `(guild_status, collection_time)` | 状态过滤 |
| `all_history_data` | `idx_ahd_heat_desc` | `(heat DESC, collection_time)` | 热度排行 |
| `main_data` | `idx_md_recent_detection_id` | `(recent_detection_time, id)` | Keyset 分页 |
| `main_data` | `idx_md_video_id` | `(video_id)` | video_id 查询 |
| `anchor_first_seen` | `idx_afs_date_status` | `(first_seen_date, guild_status)` | 新增主播统计 |

### 3.2 查询规范

- 时间过滤使用范围查询（`>=` / `<`），禁止 `TruncDate` 等函数导致索引失效
- `video_id` 仅允许 `exact` 和 `startswith`（索引友好）
- `anchor_nickname` 模糊搜索必须 ≥2 字符，且配合时间范围缩小扫描范围
- 未传时间范围时自动添加近 7 天默认值，防止全表扫描

### 3.3 EXPLAIN 验证

详见 `backend/sql_index_optimization.sql` 第 6 节，包含 10 条可直接执行的 EXPLAIN 语句。

---

## 四、安全措施落地位置

| 安全措施 | 实现位置 | 说明 |
|----------|----------|------|
| JWT 认证 | `config/settings.py` → `SIMPLE_JWT` | Access 30min / Refresh 24h |
| 密码哈希 | `config/settings.py` → `PASSWORD_HASHERS` | Argon2 优先 |
| CORS 白名单 | `config/settings.py` → `CORS_ALLOWED_ORIGINS` | 环境变量配置 |
| RBAC 权限 | `apps/common/permissions.py` | admin / manager / viewer 三级 |
| 接口限流 | `config/settings.py` → `DEFAULT_THROTTLE_RATES` | ScopedRateThrottle |
| 审计日志 | `apps/audit/decorators.py` → `@audit_log` | 关键操作自动记录 |
| 请求 ID 追踪 | `apps/common/middleware.py` → `RequestIDMiddleware` | 全链路 request_id |
| 敏感数据过滤 | `apps/common/log_filters.py` → `SensitiveDataFilter` | 日志脱敏 |
| 安全响应头 | `apps/monitoring/middleware.py` → `SecurityHeadersMiddleware` | X-Content-Type-Options 等 |
| 导出鉴权 | `apps/exports/models.py` → `ExportDownloadToken` | 一次性 token + 过期时间 |
| 依赖扫描 | `apps/monitoring/security.py` → `DependencyScanner` | pip-audit 集成 |
| 过滤白名单 | `apps/data/filters.py` | 禁止客户端传入任意字段（防 ORM 注入） |

---

## 五、测试用例

### 5.1 测试文件清单

| 测试文件 | 覆盖模块 | 关键测试类 |
|----------|----------|------------|
| `test_accounts.py` | 认证/用户管理 | `TestRegister`, `TestLogin`, `TestPasswordReset`, `TestUserManagement`, `TestRoleChange`, `TestMeEndpoint` |
| `test_data.py` | 数据查询 | `TestAllHistoryDataList`, `TestMainDataList` |
| `test_reports.py` | 报表 | `TestReportCards`, `TestStatusDistribution` |
| `test_exports.py` | 导出 | `TestExportPermission`, `TestExportAsync`, `TestExportDownload` |
| `test_audit.py` | 审计日志 | `TestAuditLog` |
| `test_audit_security.py` | 审计安全 | `TestAuditLogActionChoices`, `TestAuditPatterns`, `TestAuditLogListView` |
| `test_pagination.py` | 分页 | `TestKeysetCursor` |
| `test_business_logic.py` | 业务逻辑 | `TestAllHistoryDataFilterEdgeCases`, `TestExportServiceValidation`, `TestAggregateDailySummary`, `TestSyncAnchorFirstSeen`, `TestPermissionClasses` 等 |
| `test_middleware.py` | 中间件 | `TestRequestIDMiddleware`, `TestPerformanceMonitorMiddleware` |
| `test_exceptions.py` | 异常处理 | `TestExceptionCodeMapping`, `TestCustomExceptionHandler` |
| `test_monitoring_security.py` | 监控/安全 | `TestMetricsCollector`, `TestSecurityHeadersMiddleware`, `TestDependencyScanner`, `TestHealthCheckView` 等 |
| `test_log_filters.py` | 日志过滤 | `TestSensitiveDataFilter` |
| `test_ordering_export.py` | 排序/导出 | 排序与导出集成测试 |
| `test_integration.py` | 集成测试 | `TestFullWorkflow`, `TestAuditLogIntegration`, `TestRequestIDPropagation`, `TestEdgeCases` |

### 5.2 运行测试

```bash
cd backend
# 全量测试
pytest --tb=short -q

# 单模块测试
pytest tests/test_accounts.py -v
pytest tests/test_exports.py -v
```
