-- Откат 000007: возвращаем ограничение к имени, сгенерированному PostgreSQL.

ALTER TABLE sessions DROP CONSTRAINT IF EXISTS uni_sessions_token_id;
ALTER TABLE sessions ADD CONSTRAINT sessions_token_id_key UNIQUE (token_id);
