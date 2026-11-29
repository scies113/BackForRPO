-- Миграция: добавление аналитической конфигурации матча и метаданных ML v3 в прогнозы
ALTER TABLE matches
    ADD COLUMN IF NOT EXISTS analysis_config TEXT DEFAULT '';

ALTER TABLE predictions
    ADD COLUMN IF NOT EXISTS model_version VARCHAR(32) DEFAULT 'v3.0',
    ADD COLUMN IF NOT EXISTS mode_used VARCHAR(16) DEFAULT 'v3_b',
    ADD COLUMN IF NOT EXISTS applied_context TEXT DEFAULT '';
