-- Приоритетные уровни матчей АПЛ и таблицы Telegram-бота (КТ4 — Модернизация).
-- Номер 000011: версия 000010 зарезервирована под ветку новостного агрегатора.

ALTER TABLE matches
    ADD COLUMN IF NOT EXISTS importance_level SMALLINT NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS event_label VARCHAR(150) NOT NULL DEFAULT '';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_matches_importance_level'
    ) THEN
        ALTER TABLE matches
            ADD CONSTRAINT chk_matches_importance_level
            CHECK (importance_level BETWEEN 1 AND 3);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_matches_importance_date
    ON matches (importance_level DESC, match_date ASC)
    WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS telegram_subscribers (
    id BIGSERIAL PRIMARY KEY,
    chat_id BIGINT NOT NULL UNIQUE,
    username VARCHAR(100) NOT NULL DEFAULT '',
    first_name VARCHAR(100) NOT NULL DEFAULT '',
    user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    min_level SMALLINT NOT NULL DEFAULT 1 CHECK (min_level BETWEEN 1 AND 3),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_telegram_subscribers_user_id
    ON telegram_subscribers (user_id);

CREATE INDEX IF NOT EXISTS idx_telegram_subscribers_active_level
    ON telegram_subscribers (is_active, min_level);

CREATE TABLE IF NOT EXISTS telegram_link_tokens (
    id BIGSERIAL PRIMARY KEY,
    token VARCHAR(32) NOT NULL UNIQUE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_telegram_link_tokens_user_id
    ON telegram_link_tokens (user_id);

CREATE TABLE IF NOT EXISTS notification_logs (
    id BIGSERIAL PRIMARY KEY,
    match_id BIGINT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    chat_id BIGINT NOT NULL,
    event_type VARCHAR(40) NOT NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    success BOOLEAN NOT NULL DEFAULT TRUE,
    error_text VARCHAR(255) NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_notification_logs_match_event
    ON notification_logs (match_id, chat_id, event_type);

CREATE INDEX IF NOT EXISTS idx_notification_logs_sent_at
    ON notification_logs (sent_at DESC);
