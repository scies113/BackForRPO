-- Миграция 000010: новостной агрегатор АПЛ (RSS-ленты и ручные аналитические заметки).

CREATE TABLE IF NOT EXISTS news (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    url TEXT,
    image_url TEXT NOT NULL DEFAULT '',
    source VARCHAR(100) NOT NULL,
    published_at TIMESTAMPTZ NOT NULL,
    teams JSONB NOT NULL DEFAULT '[]'::jsonb,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
    is_manual BOOLEAN NOT NULL DEFAULT FALSE,
    created_by BIGINT NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uni_news_url UNIQUE (url)
);

CREATE INDEX IF NOT EXISTS idx_news_published_at_desc ON news (published_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_pinned_published_at ON news (is_pinned DESC, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_teams_gin ON news USING GIN (teams);
CREATE INDEX IF NOT EXISTS idx_news_tags_gin ON news USING GIN (tags);
