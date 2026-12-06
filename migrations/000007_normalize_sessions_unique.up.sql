-- КР1: приведение имени уникального ограничения sessions к тому, которое
-- ожидает GORM (uni_sessions_token_id).
--
-- Причина: миграция 000006 создала ограничение через `token_id ... UNIQUE`,
-- и PostgreSQL назвал его sessions_token_id_key. AutoMigrate видит в модели
-- тег uniqueIndex и пытается удалить ограничение с ожидаемым именем,
-- не находит его и падает с SQLSTATE 42704 — приложение не стартует.
--
-- Правило на будущее: имена ограничений задаются явно, чтобы миграции и
-- AutoMigrate не расходились.

ALTER TABLE sessions DROP CONSTRAINT IF EXISTS sessions_token_id_key;
ALTER TABLE sessions DROP CONSTRAINT IF EXISTS uni_sessions_token_id;
ALTER TABLE sessions ADD CONSTRAINT uni_sessions_token_id UNIQUE (token_id);
