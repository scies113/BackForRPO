-- КР1: ядро 2.0 — серверные сессии, контекст аудита и индексы под реальные запросы.
--
-- 1) sessions: позволяет отзывать конкретный JWT при выходе из системы.
-- 2) audit_logs: IP, User-Agent, request_id, detail и признак успеха —
--    чтобы журнал годился для расследования инцидентов, а не только для отчёта.
-- 3) индексы: под фильтрацию аудита и сортировку матчей по дате.

CREATE TABLE IF NOT EXISTS sessions (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_id VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    revoked_at TIMESTAMP WITH TIME ZONE,
    ip VARCHAR(64) DEFAULT '',
    user_agent VARCHAR(255) DEFAULT '',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);

-- Контекст запроса в журнале аудита
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS success BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS ip VARCHAR(64) DEFAULT '';
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS user_agent VARCHAR(255) DEFAULT '';
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS request_id VARCHAR(64) DEFAULT '';
ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS detail VARCHAR(255) DEFAULT '';

-- Составные индексы под фактические запросы:
--   журнал: сортировка/фильтр по времени, фильтр по пользователю + времени
--   матчи:  сортировка по дате и выборка предстоящих
CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp_desc ON audit_logs(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_user_time ON audit_logs(user_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_request_id ON audit_logs(request_id);
CREATE INDEX IF NOT EXISTS idx_matches_match_date ON matches(match_date);
