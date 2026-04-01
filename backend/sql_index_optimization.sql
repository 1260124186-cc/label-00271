-- ============================================================
-- 索引优化建议 — 百万级数据必须创建
-- 执行前请在测试环境验证，生产环境建议在低峰期执行
-- ============================================================

-- ============================================================
-- 1. all_history_data 表
-- ============================================================

-- 核心索引：Keyset 分页 + 时间范围查询
-- 覆盖场景：列表分页、日采集量统计、导出
CREATE INDEX IF NOT EXISTS idx_ahd_collection_time_id
    ON all_history_data(collection_time, id);

-- video_id 查询 + 时间范围（日采集主播数、新增主播）
CREATE INDEX IF NOT EXISTS idx_ahd_video_id_collection
    ON all_history_data(video_id, collection_time);

-- guild_status 过滤（配合时间范围）
CREATE INDEX IF NOT EXISTS idx_ahd_guild_status_collection
    ON all_history_data(guild_status, collection_time);

-- 热度排行查询
CREATE INDEX IF NOT EXISTS idx_ahd_heat_desc
    ON all_history_data(heat DESC, collection_time);

-- 复合索引：anchor_nickname 模糊搜索 + 时间范围
-- 注意：icontains 在 MySQL 中无法使用索引前缀，
-- 但配合时间范围过滤可以缩小扫描范围
CREATE INDEX IF NOT EXISTS idx_ahd_collection_nickname
    ON all_history_data(collection_time, anchor_nickname(20));

-- live_views 范围查询
CREATE INDEX IF NOT EXISTS idx_ahd_live_views
    ON all_history_data(live_views, collection_time);

-- ============================================================
-- 2. main_data 表
-- ============================================================

-- Keyset 分页
CREATE INDEX IF NOT EXISTS idx_md_recent_detection_id
    ON main_data(recent_detection_time, id);

-- video_id 精确查询
CREATE INDEX IF NOT EXISTS idx_md_video_id
    ON main_data(video_id);

-- 状态过滤
CREATE INDEX IF NOT EXISTS idx_md_recent_guild_status
    ON main_data(recent_guild_status);

-- detection_count 排序
CREATE INDEX IF NOT EXISTS idx_md_detection_count
    ON main_data(detection_count);

-- ============================================================
-- 3. 四种状态表（count 查询优化）
-- ============================================================

-- count(*) 在 InnoDB 中会走最小的二级索引
CREATE INDEX IF NOT EXISTS idx_hgs_id ON has_guild_status(id);
CREATE INDEX IF NOT EXISTS idx_ngs_id ON no_guild_status(id);
CREATE INDEX IF NOT EXISTS idx_cps_id ON cooling_period_status(id);
CREATE INDEX IF NOT EXISTS idx_us_id ON unknown_status(id);

-- ============================================================
-- 4. 汇总表（方案B 增量聚合）
-- ============================================================
-- DailyNewAnchorSummary 由 Django managed=True 自动创建
-- 确认索引：
-- CREATE UNIQUE INDEX idx_dnas_date ON daily_new_anchor_summary(date);

-- ============================================================
-- 4b. 首次出现表（方案B 核心 — 消除全表 MIN 扫描）
-- ============================================================
-- AnchorFirstSeen 由 Django managed=True 自动创建
-- 确认索引：

-- video_id 唯一索引（Django 自动创建）
-- CREATE UNIQUE INDEX anchor_first_seen_video_id_key ON anchor_first_seen(video_id);

-- 复合索引：覆盖"某日新增未知主播"查询
-- SELECT COUNT(*) FROM anchor_first_seen
-- WHERE first_seen_date = '2025-01-15' AND guild_status = '未知';
-- CREATE INDEX idx_afs_date_status ON anchor_first_seen(first_seen_date, guild_status);

-- 日期索引：覆盖"某日所有新增主播"查询
-- Django 自动创建 first_seen_date 的 db_index

-- EXPLAIN 验证：
-- EXPLAIN SELECT first_seen_date, COUNT(*)
-- FROM anchor_first_seen
-- WHERE first_seen_date >= '2025-01-01' AND first_seen_date < '2025-02-01'
--   AND guild_status = '未知'
-- GROUP BY first_seen_date;
-- 期望：type=range, key=idx_afs_date_status

-- 首次部署后回填首次出现表：
-- python manage.py shell -c "
--   from apps.reports.tasks import backfill_first_seen
--   backfill_first_seen.delay()
-- "
-- 或同步执行（适合数据量较小的情况）：
-- python manage.py shell -c "
--   from apps.reports.tasks import backfill_first_seen
--   backfill_first_seen()
-- "

-- ============================================================
-- 5. 审计日志表索引
-- ============================================================
-- Django 已通过 Meta.indexes 创建，此处列出供确认：
-- CREATE INDEX idx_audit_time_action ON audit_log(created_at DESC, action);
-- CREATE INDEX idx_audit_user_time ON audit_log(user_id, created_at DESC);
-- CREATE INDEX idx_audit_request_id ON audit_log(request_id);

-- ============================================================
-- 6. EXPLAIN 验证 — 关键查询索引命中分析
--    以下为可直接执行的 EXPLAIN 语句，部署索引后请逐条运行
--    确认 type=range/ref/eq_ref，key 命中预期索引，rows 在合理范围
-- ============================================================

-- 6.1 列表分页查询（Keyset Pagination）
-- 期望：type=range, key=idx_ahd_collection_time_id, rows 较小
EXPLAIN SELECT id, anchor_nickname, video_id, live_views, heat,
    guild_status, last_nickname, collection_time
FROM all_history_data
WHERE collection_time >= '2025-01-01' AND collection_time < '2025-01-08'
ORDER BY collection_time DESC, id DESC
LIMIT 51;

-- 6.2 时间范围过滤（导出/筛选基础查询）
-- 期望：type=range, key=idx_ahd_collection_time_id
EXPLAIN SELECT * FROM all_history_data
WHERE collection_time >= '2025-01-01' AND collection_time < '2025-01-08';

-- 6.3 日采集主播数（distinct video_id 按天统计）
-- 期望：使用 idx_ahd_collection_time_id 做范围扫描
EXPLAIN SELECT COUNT(DISTINCT video_id)
FROM all_history_data
WHERE collection_time >= '2025-01-01' AND collection_time < '2025-01-02';

-- 6.4 video_id 精确查询
-- 期望：type=ref, key=idx_ahd_video_id_collection
EXPLAIN SELECT id, anchor_nickname, video_id, heat, collection_time
FROM all_history_data
WHERE video_id = 'V001'
  AND collection_time >= '2025-01-01' AND collection_time < '2025-01-08';

-- 6.5 guild_status 过滤 + 时间范围
-- 期望：type=range, key=idx_ahd_guild_status_collection
EXPLAIN SELECT id, anchor_nickname, video_id, guild_status, collection_time
FROM all_history_data
WHERE guild_status = '有公会'
  AND collection_time >= '2025-01-01' AND collection_time < '2025-01-08';

-- 6.6 热度排行查询
-- 期望：使用 idx_ahd_heat_desc 或范围过滤后 filesort（数据量可控）
EXPLAIN SELECT id, anchor_nickname, video_id, heat
FROM all_history_data
WHERE collection_time >= '2025-01-01' AND collection_time < '2025-01-08'
ORDER BY heat DESC
LIMIT 50;

-- 6.7 main_data Keyset 分页
-- 期望：type=range, key=idx_md_recent_detection_id
EXPLAIN SELECT id, video_id, anchor_nickname, recent_detection_time
FROM main_data
ORDER BY recent_detection_time DESC, id DESC
LIMIT 51;

-- 6.8 main_data video_id 精确查询
-- 期望：type=ref, key=idx_md_video_id
EXPLAIN SELECT * FROM main_data WHERE video_id = 'V001';

-- 6.9 汇总表：某日新增未知主播数
-- 期望：type=range, key=idx_afs_date_status
EXPLAIN SELECT first_seen_date, COUNT(*)
FROM anchor_first_seen
WHERE first_seen_date >= '2025-01-01' AND first_seen_date < '2025-02-01'
  AND guild_status = '未知'
GROUP BY first_seen_date;

-- 6.10 四种状态表 count 查询
-- 期望：type=index, 走最小二级索引
EXPLAIN SELECT COUNT(*) FROM has_guild_status;
EXPLAIN SELECT COUNT(*) FROM no_guild_status;
EXPLAIN SELECT COUNT(*) FROM cooling_period_status;
EXPLAIN SELECT COUNT(*) FROM unknown_status;

-- ============================================================
-- 7. 慢查询日志配置（my.cnf / my.ini）
-- ============================================================
-- [mysqld]
-- slow_query_log = 1
-- slow_query_log_file = /var/log/mysql/slow.log
-- long_query_time = 1
-- log_queries_not_using_indexes = 1
-- min_examined_row_limit = 1000

-- ============================================================
-- 8. 关键性能注意事项
-- ============================================================
-- a) 禁止 DATE(collection_time) 做 GROUP BY 条件
--    正确做法：先用范围过滤缩小数据集，再 TruncDate
--    或使用生成列：
--    ALTER TABLE all_history_data
--      ADD COLUMN collection_date DATE GENERATED ALWAYS AS (DATE(collection_time)) STORED;
--    CREATE INDEX idx_ahd_collection_date ON all_history_data(collection_date);
--
-- b) 禁止 OFFSET 深分页
--    正确做法：Keyset Pagination (collection_time, id) 游标
--
-- c) 导出大数据时使用 iterator(chunk_size=2000) 避免内存溢出
--
-- d) 报表结果缓存 Redis 60~300 秒，避免重复计算
--
-- e) 定期执行 ANALYZE TABLE 更新索引统计信息：
--    ANALYZE TABLE all_history_data;
--    ANALYZE TABLE main_data;
--    ANALYZE TABLE has_guild_status;
--    ANALYZE TABLE no_guild_status;
--    ANALYZE TABLE cooling_period_status;
--    ANALYZE TABLE unknown_status;
