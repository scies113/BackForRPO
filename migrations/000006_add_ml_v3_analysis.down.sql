-- Откат миграции ML v3
ALTER TABLE matches
    DROP COLUMN IF EXISTS analysis_config;

ALTER TABLE predictions
    DROP COLUMN IF EXISTS model_version,
    DROP COLUMN IF EXISTS mode_used,
    DROP COLUMN IF EXISTS applied_context;
