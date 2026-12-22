-- =============================================================================
-- Read-Only PostgreSQL Unused Objects & Zombie Table Audit
-- =============================================================================
-- PURPOSE:
--   Collect aggregated, non-PII catalog metadata on unused indexes and potential
--   zombie tables for weekly technical-debt audits.
--
-- STRICT SAFETY CONTRACT:
--   * Strictly read-only catalog SELECT queries (ZERO DML, ZERO DDL).
--   * ZERO reads from business tables or user rows.
--   * Execute ONLY with a dedicated least-privilege read-only auditor role
--     against a READ REPLICA DSN injected via Vault OIDC (NEVER a superuser,
--     NEVER the primary read/write application credential).
--   * Gate CI execution on `vars.ENABLE_DB_READONLY_AUDIT == 'true'`.
--
-- CAUTION ON REMEDIATION:
--   * Do NOT drop any index automatically.
--   * Verify read-replica vs primary scan counts (`idx_scan` is per-instance!),
--     pg_stat_statements, scheduled batch jobs, and seasonal/monthly queries.
--   * When a human approves removal, always prefer `CONCURRENTLY` outside a
--     transaction block and retain a rollback DDL statement.
-- =============================================================================

-- 1) Database statistics freshness guard (must be >= 30 days to trust idx_scan = 0)
SELECT
    'stats_freshness' AS section,
    current_database() AS database_name,
    pg_stat_database.stats_reset,
    ROUND(EXTRACT(EPOCH FROM (now() - COALESCE(pg_stat_database.stats_reset, now()))) / 86400.0, 1) AS days_since_reset,
    CASE
        WHEN pg_stat_database.stats_reset IS NULL THEN 'unknown_reset_timestamp'
        WHEN now() - pg_stat_database.stats_reset < INTERVAL '30 days' THEN 'window_too_short_lt_30d'
        ELSE 'ok_ge_30d'
    END AS stats_status
FROM pg_stat_database
WHERE pg_stat_database.datname = current_database();

-- 2) Candidate unused non-primary, non-unique indexes (>= 16 MB, idx_scan = 0, stats_reset >= 30d)
SELECT
    'unused_indexes' AS section,
    sui.schemaname AS schema_name,
    sui.relname AS table_name,
    sui.indexrelname AS index_name,
    sui.idx_scan,
    sui.idx_tup_read,
    sui.idx_tup_fetch,
    pg_relation_size(sui.indexrelid) AS index_bytes,
    ROUND(pg_relation_size(sui.indexrelid) / (1024.0 * 1024.0), 2) AS index_mb,
    pg_size_pretty(pg_relation_size(sui.indexrelid)) AS index_size_pretty,
    ROUND(EXTRACT(EPOCH FROM (now() - db.stats_reset)) / 86400.0, 1) AS stats_age_days
FROM pg_stat_user_indexes AS sui
INNER JOIN pg_index AS idx
    ON idx.indexrelid = sui.indexrelid
INNER JOIN pg_stat_database AS db
    ON db.datname = current_database()
WHERE sui.idx_scan = 0
  AND NOT idx.indisprimary
  AND NOT idx.indisunique
  AND idx.indisvalid
  AND pg_relation_size(sui.indexrelid) >= (16 * 1024 * 1024)
  AND db.stats_reset IS NOT NULL
  AND (now() - db.stats_reset) >= INTERVAL '30 days'
ORDER BY pg_relation_size(sui.indexrelid) DESC, sui.schemaname, sui.relname, sui.indexrelname
LIMIT 50;

-- 3) Candidate zombie tables (zero seq/idx scans and zero write activity since stats_reset >= 30d)
SELECT
    'zombie_tables' AS section,
    sut.schemaname AS schema_name,
    sut.relname AS table_name,
    sut.seq_scan,
    sut.idx_scan,
    sut.n_tup_ins,
    sut.n_tup_upd,
    sut.n_tup_del,
    sut.n_tup_hot_upd,
    sut.n_live_tup AS est_live_tuples,
    pg_total_relation_size(sut.relid) AS total_bytes,
    ROUND(pg_total_relation_size(sut.relid) / (1024.0 * 1024.0), 2) AS total_mb,
    pg_size_pretty(pg_total_relation_size(sut.relid)) AS total_size_pretty,
    sut.last_vacuum,
    sut.last_autovacuum,
    sut.last_analyze,
    sut.last_autoanalyze,
    ROUND(EXTRACT(EPOCH FROM (now() - db.stats_reset)) / 86400.0, 1) AS stats_age_days
FROM pg_stat_user_tables AS sut
INNER JOIN pg_stat_database AS db
    ON db.datname = current_database()
WHERE COALESCE(sut.seq_scan, 0) = 0
  AND COALESCE(sut.idx_scan, 0) = 0
  AND COALESCE(sut.n_tup_ins, 0) = 0
  AND COALESCE(sut.n_tup_upd, 0) = 0
  AND COALESCE(sut.n_tup_del, 0) = 0
  AND db.stats_reset IS NOT NULL
  AND (now() - db.stats_reset) >= INTERVAL '30 days'
ORDER BY pg_total_relation_size(sut.relid) DESC, sut.schemaname, sut.relname
LIMIT 50;
