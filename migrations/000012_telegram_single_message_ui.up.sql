-- Хранение ID активного меню-сообщения Telegram-бота для режима Single-Message UI.

ALTER TABLE telegram_subscribers
    ADD COLUMN IF NOT EXISTS menu_message_id BIGINT NOT NULL DEFAULT 0;
