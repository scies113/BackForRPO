package config

import (
	"strings"
	"testing"
)

// setValidEnv заполняет минимально необходимое окружение.
func setValidEnv(t *testing.T) {
	t.Helper()
	t.Setenv("APP_ENV", EnvDevelopment)
	t.Setenv("DB_HOST", "localhost")
	t.Setenv("DB_PORT", "5433")
	t.Setenv("DB_USER", "postgres")
	t.Setenv("DB_NAME", "football_stats")
	t.Setenv("JWT_SECRET", "a-very-long-test-secret-value-123456")
	t.Setenv("COOKIE_SECURE", "false")
	t.Setenv("RATE_LIMIT_ENABLED", "true")
	t.Setenv("RATE_LIMIT_RPS", "20")
	t.Setenv("RATE_LIMIT_BURST", "40")
}

func TestLoad_Defaults(t *testing.T) {
	setValidEnv(t)

	cfg, err := Load()
	if err != nil {
		t.Fatalf("Load вернул ошибку: %v", err)
	}

	if cfg.HTTP.Port != "8080" {
		t.Errorf("порт по умолчанию 8080, получено %q", cfg.HTTP.Port)
	}
	if cfg.JWT.TTL.Hours() != 24 {
		t.Errorf("TTL по умолчанию 24h, получено %v", cfg.JWT.TTL)
	}
	if cfg.DB.AutoMigrate {
		t.Error("AutoMigrate по умолчанию должен быть выключен: схема меняется миграциями")
	}
	if cfg.Rate.Enabled != true {
		t.Error("ограничитель частоты должен быть включён по умолчанию")
	}
	if cfg.ML.URL == "" {
		t.Error("URL ML-сервиса должен иметь значение по умолчанию")
	}
	if len(cfg.News.RSSFeeds) == 0 {
		t.Error("список RSS-лент новостей должен иметь значения по умолчанию")
	}
	if cfg.News.SyncInterval.Minutes() != 15 {
		t.Errorf("интервал синхронизации новостей по умолчанию 15m, получено %v", cfg.News.SyncInterval)
	}
}

func TestValidate_RejectsUnsafeConfig(t *testing.T) {
	cases := []struct {
		name      string
		mutate    func(t *testing.T)
		wantInErr string
	}{
		{
			name:      "пустой JWT_SECRET",
			mutate:    func(t *testing.T) { t.Setenv("JWT_SECRET", "") },
			wantInErr: "JWT_SECRET",
		},
		{
			name:      "короткий JWT_SECRET",
			mutate:    func(t *testing.T) { t.Setenv("JWT_SECRET", "short") },
			wantInErr: "не короче 32",
		},
		{
			name:      "секрет из примера",
			mutate:    func(t *testing.T) { t.Setenv("JWT_SECRET", insecureSecret) },
			wantInErr: ".env.example",
		},
		{
			name: "production без HTTPS-cookie",
			mutate: func(t *testing.T) {
				t.Setenv("APP_ENV", EnvProduction)
				t.Setenv("COOKIE_SECURE", "false")
				t.Setenv("ADMIN_PASSWORD", "a-strong-production-password")
			},
			wantInErr: "COOKIE_SECURE",
		},
		{
			name: "production с дефолтным паролем администратора",
			mutate: func(t *testing.T) {
				t.Setenv("APP_ENV", EnvProduction)
				t.Setenv("COOKIE_SECURE", "true")
				t.Setenv("ADMIN_PASSWORD", insecureAdminPassword)
			},
			wantInErr: "ADMIN_PASSWORD",
		},
		{
			name: "production с CORS '*'",
			mutate: func(t *testing.T) {
				t.Setenv("APP_ENV", EnvProduction)
				t.Setenv("COOKIE_SECURE", "true")
				t.Setenv("ADMIN_PASSWORD", "a-strong-production-password")
				t.Setenv("CORS_ALLOWED_ORIGINS", "*")
			},
			wantInErr: "CORS_ALLOWED_ORIGINS",
		},
		{
			name:      "некорректный булев флаг",
			mutate:    func(t *testing.T) { t.Setenv("COOKIE_SECURE", "sometimes") },
			wantInErr: "булевым",
		},
		{
			name:      "некорректная длительность",
			mutate:    func(t *testing.T) { t.Setenv("JWT_TTL", "eternity") },
			wantInErr: "длительностью",
		},
		{
			name:      "некорректный RPS",
			mutate:    func(t *testing.T) { t.Setenv("RATE_LIMIT_RPS", "fast") },
			wantInErr: "числом",
		},
		{
			name:      "неизвестное окружение",
			mutate:    func(t *testing.T) { t.Setenv("APP_ENV", "staging") },
			wantInErr: "APP_ENV",
		},
		{
			name:      "невалидный URL в NEWS_RSS_FEEDS",
			mutate:    func(t *testing.T) { t.Setenv("NEWS_RSS_FEEDS", "not-a-valid-url") },
			wantInErr: "NEWS_RSS_FEEDS",
		},
		{
			name:      "неположительный NEWS_SYNC_INTERVAL",
			mutate:    func(t *testing.T) { t.Setenv("NEWS_SYNC_INTERVAL", "-5m") },
			wantInErr: "NEWS_SYNC_INTERVAL",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			setValidEnv(t)
			tc.mutate(t)

			_, err := Load()
			if err == nil {
				t.Fatalf("ожидалась ошибка конфигурации для сценария %q", tc.name)
			}
			if !strings.Contains(err.Error(), tc.wantInErr) {
				t.Errorf("ожидалось упоминание %q в ошибке, получено: %v", tc.wantInErr, err)
			}
		})
	}
}

func TestLoad_ProductionAcceptsSafeConfig(t *testing.T) {
	setValidEnv(t)
	t.Setenv("APP_ENV", EnvProduction)
	t.Setenv("COOKIE_SECURE", "true")
	t.Setenv("ADMIN_PASSWORD", "a-strong-production-password")
	t.Setenv("CORS_ALLOWED_ORIGINS", "https://football.example.com")

	cfg, err := Load()
	if err != nil {
		t.Fatalf("корректная production-конфигурация отклонена: %v", err)
	}
	if cfg.DB.AutoMigrate {
		t.Error("в production AutoMigrate должен быть выключен")
	}
	if !cfg.IsProduction() {
		t.Error("IsProduction должен возвращать true")
	}
	if len(cfg.CORS.AllowedOrigins) != 1 {
		t.Errorf("ожидался один разрешённый origin, получено %d", len(cfg.CORS.AllowedOrigins))
	}
}

func TestLoad_DBAutoMigrate(t *testing.T) {
	setValidEnv(t)
	t.Setenv("DB_AUTO_MIGRATE", "true")

	cfg, err := Load()
	if err != nil {
		t.Fatalf("Load вернул ошибку: %v", err)
	}
	if !cfg.DB.AutoMigrate {
		t.Error("DB_AUTO_MIGRATE=true должен включать AutoMigrate")
	}

	// В production автоматическая миграция схемы запрещена.
	t.Setenv("APP_ENV", EnvProduction)
	t.Setenv("COOKIE_SECURE", "true")
	t.Setenv("ADMIN_PASSWORD", "a-strong-production-password")

	if _, err := Load(); err == nil {
		t.Error("в production DB_AUTO_MIGRATE должен отвергаться")
	}
}

func TestLoadDB(t *testing.T) {
	setValidEnv(t)

	db, err := LoadDB()
	if err != nil {
		t.Fatalf("LoadDB вернул ошибку: %v", err)
	}
	if !strings.Contains(db.DSN(), "dbname=football_stats") {
		t.Errorf("DSN не содержит имя БД: %s", db.DSN())
	}
	if !strings.HasPrefix(db.URL(), "postgres://") {
		t.Errorf("URL должен быть в формате postgres://, получено %s", db.URL())
	}

	// Пустые переменные подменяются значениями по умолчанию (удобно для dev).
	t.Setenv("DB_NAME", "")
	if fallback, err := LoadDB(); err != nil {
		t.Fatalf("LoadDB вернул ошибку: %v", err)
	} else if fallback.Name != "football_stats" {
		t.Errorf("ожидалось значение по умолчанию football_stats, получено %q", fallback.Name)
	}
}

func TestDurationOrHours(t *testing.T) {
	t.Setenv("JWT_TTL", "12")
	if d, err := durationOrHours("JWT_TTL", 0); err != nil || d.Hours() != 12 {
		t.Errorf("число должно трактоваться как часы, получено %v (%v)", d, err)
	}

	t.Setenv("JWT_TTL", "90m")
	if d, err := durationOrHours("JWT_TTL", 0); err != nil || d.Minutes() != 90 {
		t.Errorf("ожидалось 90m, получено %v (%v)", d, err)
	}
}
