-- =============================================================================
-- Read-Only PostgreSQL Unused Objects & Zombie Table Audit (JSON Contract)
-- =============================================================================
-- PURPOSE:
--   Emit a single aggregated, non-PII JSON object from PostgreSQL catalog views
--   matching `static-analysis/scripts/render_weekly_report.py --db-readonly`.
--
-- STRICT SAFETY CONTRACT:
--   * Single strictly read-only catalog CTE SELECT query (ZERO DML, ZERO DDL).
--   * ZERO reads from business tables or user rows.
--   * Execute ONLY with a dedicated least-privilege read-only auditor role
--     against a READ REPLICA DSN injected via Vault OIDC (NEVER a superuser,
--     NEVER the primary read/write application credential).
--   * Gate CI execution on `vars.ENABLE_DB_READONLY_AUDIT == 'true'`.
--
-- CAUTION ON REMEDIATION:
--   * NEVER remove any index automatically.
--   * Verify read-replica vs primary scan counts (`idx_scan` is per-instance!),
--     pg_stat_statements, scheduled batch jobs, and seasonal/monthly queries.
--   * When a human approves removal, always use CONCURRENTLY outside a
--     transaction block and retain a rollback DDL statement.
-- =============================================================================

WITH db_stats AS (
    SELECT
        current_database() AS database_name,
        pg_stat_database.stats_reset,
        CASE
            WHEN pg_stat_database.stats_reset IS NULL THEN NULL
            ELSE to_char(
                pg_stat_database.stats_reset AT TIME ZONE 'UTC',
                'YYYY-MM-DD"T"HH24:MI:SS"Z"'
            )
        END AS stats_reset_at,
        CASE
            WHEN pg_stat_database.stats_reset IS NULL THEN NULL
            ELSE ROUND(
                EXTRACT(EPOCH FROM (now() - pg_stat_database.stats_reset)) / 86400.0,
                1
            )
        END AS stats_reset_days,
        CASE
            WHEN pg_stat_database.stats_reset IS NULL THEN 'unknown_reset_timestamp'
            WHEN (now() - pg_stat_database.stats_reset) < INTERVAL '30 days' THEN 'window_too_short_lt_30d'
            ELSE 'ok_ge_30d'
        END AS stats_status
    FROM pg_stat_database
    WHERE pg_stat_database.datname = current_database()
),
unused_indexes AS (
    SELECT
        sui.schemaname AS schema_name,
        sui.relname AS table_name,
        sui.indexrelname AS index_name,
        pg_relation_size(sui.indexrelid) AS size_bytes,
        ROUND(pg_relation_size(sui.indexrelid) / (1024.0 * 1024.0), 2) AS size_mb,
        sui.idx_scan,
        idx.indisprimary AS is_primary,
        idx.indisunique AS is_unique,
        db.stats_reset_days
    FROM pg_stat_user_indexes AS sui
    INNER JOIN pg_index AS idx
        ON idx.indexrelid = sui.indexrelid
    CROSS JOIN db_stats AS db
    WHERE sui.idx_scan = 0
      AND NOT idx.indisprimary
      AND NOT idx.indisunique
      AND idx.indisvalid
      AND pg_relation_size(sui.indexrelid) >= (16 * 1024 * 1024)
      AND db.stats_reset IS NOT NULL
      AND (now() - db.stats_reset) >= INTERVAL '30 days'
    ORDER BY pg_relation_size(sui.indexrelid) DESC, sui.schemaname, sui.relname, sui.indexrelname
    LIMIT 50
),
zombie_tables AS (
    SELECT
        sut.schemaname AS schema_name,
        sut.relname AS table_name,
        COALESCE(sut.seq_scan, 0) AS seq_scan,
        COALESCE(sut.idx_scan, 0) AS idx_scan,
        COALESCE(sut.n_tup_ins, 0) AS n_tup_ins,
        COALESCE(sut.n_tup_upd, 0) AS n_tup_upd,
        COALESCE(sut.n_tup_del, 0) AS n_tup_del,
        COALESCE(sut.n_live_tup, 0) AS n_live_tup,
        pg_total_relation_size(sut.relid) AS size_bytes,
        ROUND(pg_total_relation_size(sut.relid) / (1024.0 * 1024.0), 2) AS size_mb,
        db.stats_reset_days
    FROM pg_stat_user_tables AS sut
    CROSS JOIN db_stats AS db
    WHERE COALESCE(sut.seq_scan, 0) = 0
      AND COALESCE(sut.idx_scan, 0) = 0
      AND COALESCE(sut.n_tup_ins, 0) = 0
      AND COALESCE(sut.n_tup_upd, 0) = 0
      AND COALESCE(sut.n_tup_del, 0) = 0
      AND db.stats_reset IS NOT NULL
      AND (now() - db.stats_reset) >= INTERVAL '30 days'
    ORDER BY pg_total_relation_size(sut.relid) DESC, sut.schemaname, sut.relname
    LIMIT 50
)
SELECT json_build_object(
    'stats_reset_at', db.stats_reset_at,
    'stats_reset_days', db.stats_reset_days,
    'stats_status', db.stats_status,
    'database', db.database_name,
    'unused_indexes', COALESCE(
        (
            SELECT json_agg(
                json_build_object(
                    'schema', ui.schema_name,
                    'table', ui.table_name,
                    'index', ui.index_name,
                    'size_mb', ui.size_mb,
                    'idx_scan', ui.idx_scan,
                    'is_primary', ui.is_primary,
                    'is_unique', ui.is_unique,
                    'stats_reset_days', ui.stats_reset_days
                )
                ORDER BY ui.size_bytes DESC, ui.schema_name, ui.table_name, ui.index_name
            )
            FROM unused_indexes AS ui
        ),
        '[]'::json
    ),
    'zombie_tables', COALESCE(
        (
            SELECT json_agg(
                json_build_object(
                    'schema', zt.schema_name,
                    'table', zt.table_name,
                    'seq_scan', zt.seq_scan,
                    'idx_scan', zt.idx_scan,
                    'n_tup_ins', zt.n_tup_ins,
                    'n_tup_upd', zt.n_tup_upd,
                    'n_tup_del', zt.n_tup_del,
                    'n_live_tup', zt.n_live_tup,
                    'size_mb', zt.size_mb,
                    'stats_reset_days', zt.stats_reset_days
                )
                ORDER BY zt.size_bytes DESC, zt.schema_name, zt.table_name
            )
            FROM zombie_tables AS zt
        ),
        '[]'::json
    )
)
FROM db_stats AS db;
