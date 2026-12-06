-- Откат миграции 000006: удаление сессий, полей контекста аудита и индексов.

DROP INDEX IF EXISTS idx_matches_match_date;
DROP INDEX IF EXISTS idx_audit_logs_request_id;
DROP INDEX IF EXISTS idx_audit_logs_user_time;
DROP INDEX IF EXISTS idx_audit_logs_timestamp_desc;

ALTER TABLE audit_logs DROP COLUMN IF EXISTS detail;
ALTER TABLE audit_logs DROP COLUMN IF EXISTS request_id;
ALTER TABLE audit_logs DROP COLUMN IF EXISTS user_agent;
ALTER TABLE audit_logs DROP COLUMN IF EXISTS ip;
ALTER TABLE audit_logs DROP COLUMN IF EXISTS success;

DROP INDEX IF EXISTS idx_sessions_expires_at;
DROP INDEX IF EXISTS idx_sessions_user_id;
DROP TABLE IF EXISTS sessions;
