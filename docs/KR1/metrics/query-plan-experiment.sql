-- Изолированный эксперимент: только TEMP-таблицы, без изменения данных проекта.
-- Запуск: psql -X -v ON_ERROR_STOP=1 -f query-plan-experiment.sql
BEGIN;
CREATE TEMP TABLE kr1_matches AS SELECT * FROM matches WITH NO DATA;
INSERT INTO kr1_matches (id, home_team, away_team, match_date, deleted_at)
SELECT g, 'Arsenal', 'Chelsea', timestamp with time zone '2030-01-01' + (g / 1000) * interval '1 day',
       CASE WHEN g % 5 = 0 THEN now() ELSE NULL END
FROM generate_series(1, 100000) g;
CREATE INDEX kr1_matches_before ON kr1_matches(match_date);
ANALYZE kr1_matches;
SELECT 'MATCHES BEFORE 100000 rows 20 percent soft deleted';
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_matches WHERE deleted_at IS NULL ORDER BY match_date, id LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_matches WHERE deleted_at IS NULL ORDER BY match_date, id LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_matches WHERE deleted_at IS NULL ORDER BY match_date, id LIMIT 50;
CREATE INDEX kr1_matches_after ON kr1_matches(match_date, id) WHERE deleted_at IS NULL;
ANALYZE kr1_matches;
SELECT 'MATCHES AFTER same data and query';
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_matches WHERE deleted_at IS NULL ORDER BY match_date, id LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_matches WHERE deleted_at IS NULL ORDER BY match_date, id LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_matches WHERE deleted_at IS NULL ORDER BY match_date, id LIMIT 50;

CREATE TEMP TABLE kr1_audit AS SELECT * FROM audit_logs WITH NO DATA;
INSERT INTO kr1_audit (id, user_id, action, timestamp, deleted_at)
SELECT g, 1 + g % 100, 'LOGIN', timestamp with time zone '2030-01-01' + (g / 1000) * interval '1 minute',
       CASE WHEN g % 5 = 0 THEN now() ELSE NULL END
FROM generate_series(1, 100000) g;
CREATE INDEX kr1_audit_before ON kr1_audit(user_id, timestamp DESC);
ANALYZE kr1_audit;
SELECT 'AUDIT BEFORE user 42 100000 rows';
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_audit WHERE deleted_at IS NULL AND user_id = 42 ORDER BY timestamp DESC, id DESC LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_audit WHERE deleted_at IS NULL AND user_id = 42 ORDER BY timestamp DESC, id DESC LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_audit WHERE deleted_at IS NULL AND user_id = 42 ORDER BY timestamp DESC, id DESC LIMIT 50;
CREATE INDEX kr1_audit_after ON kr1_audit(user_id, timestamp DESC, id DESC) WHERE deleted_at IS NULL;
ANALYZE kr1_audit;
SELECT 'AUDIT AFTER same data and query';
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_audit WHERE deleted_at IS NULL AND user_id = 42 ORDER BY timestamp DESC, id DESC LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_audit WHERE deleted_at IS NULL AND user_id = 42 ORDER BY timestamp DESC, id DESC LIMIT 50;
EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM kr1_audit WHERE deleted_at IS NULL AND user_id = 42 ORDER BY timestamp DESC, id DESC LIMIT 50;
ROLLBACK;
