-- Порядок индекса совпадает с ORDER BY, включая id при одинаковых датах.
-- Частичный индекс не хранит мягко удалённые строки.
CREATE INDEX IF NOT EXISTS idx_matches_active_date_id
    ON matches(match_date, id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_audit_active_user_time_id
    ON audit_logs(user_id, timestamp DESC, id DESC) WHERE deleted_at IS NULL;
