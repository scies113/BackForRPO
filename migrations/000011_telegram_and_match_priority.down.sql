DROP TABLE IF EXISTS notification_logs;
DROP TABLE IF EXISTS telegram_link_tokens;
DROP TABLE IF EXISTS telegram_subscribers;

DROP INDEX IF EXISTS idx_matches_importance_date;

ALTER TABLE matches
    DROP CONSTRAINT IF EXISTS chk_matches_importance_level,
    DROP COLUMN IF EXISTS event_label,
    DROP COLUMN IF EXISTS importance_level;
