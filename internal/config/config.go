// Package config загружает и валидирует конфигурацию приложения из переменных
// окружения. Принцип: приложение не стартует с невалидным конфигом (fail-fast),
// чтобы ошибка конфигурации не превращалась в небезопасное поведение в рантайме.
package config

import (
	"fmt"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

const (
	// EnvDevelopment — локальная разработка: читаемые логи, AutoMigrate разрешён.
	EnvDevelopment = "development"
	// EnvProduction — боевое окружение: JSON-логи, обязательный HTTPS для cookie.
	EnvProduction = "production"
	// EnvTest — юнит-тесты.
	EnvTest = "test"

	minSecretLen = 32

	// insecureSecret — значение из .env.example, с которым нельзя запускаться.
	insecureSecret = "your-secret-key-change-in-production"
	// insecureAdminPassword — дефолтный пароль сида, недопустимый в production.
	insecureAdminPassword = "admin123"
)

// Config — корневая структура конфигурации.
type Config struct {
	Env      string
	HTTP     HTTPConfig
	DB       DBConfig
	JWT      JWTConfig
	Cookie   CookieConfig
	ML       MLConfig
	Telegram TelegramConfig
	Admin    AdminConfig
	CORS     CORSConfig
	Rate     RateLimitConfig
	Log      LogConfig
	News     NewsConfig
}

// HTTPConfig — параметры HTTP-сервера.
type HTTPConfig struct {
	Port              string
	ReadHeaderTimeout time.Duration
	ReadTimeout       time.Duration
	WriteTimeout      time.Duration
	IdleTimeout       time.Duration
	ShutdownTimeout   time.Duration
	MaxBodyBytes      int64
}

// DBConfig — параметры подключения к PostgreSQL.
type DBConfig struct {
	Host            string
	Port            string
	User            string
	Password        string
	Name            string
	SSLMode         string
	AutoMigrate     bool
	MaxOpenConns    int
	MaxIdleConns    int
	ConnMaxLifetime time.Duration
}

// DSN возвращает строку подключения для gorm/pgx.
func (d DBConfig) DSN() string {
	return fmt.Sprintf(
		"host=%s user=%s password=%s dbname=%s port=%s sslmode=%s",
		d.Host, d.User, d.Password, d.Name, d.Port, d.SSLMode,
	)
}

// URL возвращает DSN в формате postgres:// для golang-migrate.
func (d DBConfig) URL() string {
	return fmt.Sprintf(
		"postgres://%s:%s@%s:%s/%s?sslmode=%s",
		d.User, d.Password, d.Host, d.Port, d.Name, d.SSLMode,
	)
}

// JWTConfig — параметры выпуска токенов.
type JWTConfig struct {
	Secret string
	TTL    time.Duration
	Issuer string
}

// CookieConfig — параметры cookie с токеном доступа.
type CookieConfig struct {
	Secure bool
	Domain string
	TTL    time.Duration
}

// MLConfig — параметры клиента к Python ML-сервису.
type MLConfig struct {
	URL     string
	APIKey  string
	Timeout time.Duration
	Retries int
}

// TelegramConfig — параметры Telegram-бота и приоритетной рассылки АПЛ.
type TelegramConfig struct {
	Enabled              bool
	Token                string
	BotUsername          string
	APIBaseURL           string
	ProxyURL             string
	PublicWebURL         string
	PhotosDir            string
	Timeout              time.Duration
	PollTimeout          time.Duration
	DigestInterval       time.Duration
	KickoffLead          time.Duration
	KickoffCheckInterval time.Duration
}

// AdminConfig — учётные данные администратора, создаваемого при первом старте.
type AdminConfig struct {
	Email    string
	Password string
	Username string
}

// CORSConfig — список origin, которым разрешены cross-origin запросы.
type CORSConfig struct {
	AllowedOrigins []string
}

// RateLimitConfig — параметры ограничителя частоты запросов.
type RateLimitConfig struct {
	Enabled bool
	RPS     float64
	Burst   int
}

// LogConfig — параметры логирования.
type LogConfig struct {
	Level string
}

// NewsConfig — параметры RSS-агрегатора новостей АПЛ.
type NewsConfig struct {
	RSSFeeds     []string
	SyncInterval time.Duration
	FetchTimeout time.Duration
}

// DefaultNewsRSSFeeds — ленты по умолчанию, если NEWS_RSS_FEEDS не задан в окружении.
var DefaultNewsRSSFeeds = []string{
	"https://www.championat.com/rss/news/football/",
	"https://www.sports.ru/rss/rubric.xml?s=208",
	"https://feeds.bbci.co.uk/sport/football/rss.xml",
}

// IsProduction сообщает, запущено ли приложение в боевом окружении.
func (c *Config) IsProduction() bool { return c.Env == EnvProduction }

// IsTest сообщает, запущено ли приложение в режиме тестов.
func (c *Config) IsTest() bool { return c.Env == EnvTest }

// Load читает конфигурацию из окружения и валидирует её.
// Пустой .env не является ошибкой: значения по умолчанию рассчитаны на локальный запуск.
func Load() (*Config, error) {
	cfg := &Config{
		Env: strings.ToLower(getenv("APP_ENV", EnvDevelopment)),
	}

	cfg.HTTP = HTTPConfig{
		Port:              getenv("PORT", "8080"),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
		ShutdownTimeout:   10 * time.Second,
		MaxBodyBytes:      1 << 20, // 1 MiB
	}

	cfg.DB = loadDBConfig(cfg.Env)

	// AutoMigrate по умолчанию выключен: единственный источник правды о схеме —
	// миграции. Включается явно (DB_AUTO_MIGRATE=true) и только для разработки:
	// одновременная работа миграций и AutoMigrate уже приводила к расхождению
	// имён ограничений и падению старта.
	autoMigrate, err := getBool("DB_AUTO_MIGRATE", false)
	if err != nil {
		return nil, err
	}
	if autoMigrate && cfg.Env == EnvProduction {
		return nil, fmt.Errorf("некорректная конфигурация:\n  - DB_AUTO_MIGRATE недопустим в production, используйте миграции")
	}
	cfg.DB.AutoMigrate = autoMigrate

	ttl, err := durationOrHours("JWT_TTL", 24*time.Hour)
	if err != nil {
		return nil, err
	}
	cfg.JWT = JWTConfig{
		Secret: os.Getenv("JWT_SECRET"),
		TTL:    ttl,
		Issuer: getenv("JWT_ISSUER", "football-stats"),
	}

	secure, err := getBool("COOKIE_SECURE", false)
	if err != nil {
		return nil, err
	}
	cfg.Cookie = CookieConfig{
		Secure: secure,
		Domain: os.Getenv("COOKIE_DOMAIN"),
		TTL:    ttl,
	}

	mlTimeout, err := getDuration("ML_TIMEOUT", 8*time.Second)
	if err != nil {
		return nil, err
	}
	mlRetries, err := getInt("ML_RETRIES", 2)
	if err != nil {
		return nil, err
	}
	cfg.ML = MLConfig{
		URL:     getenv("ML_PREDICT_URL", "http://localhost:8000/predict"),
		APIKey:  getenv("ML_API_KEY", "dev-ml-api-key-local"),
		Timeout: mlTimeout,
		Retries: mlRetries,
	}

	tgToken := strings.TrimSpace(os.Getenv("TELEGRAM_BOT_TOKEN"))
	tgEnabled, err := getBool("TELEGRAM_ENABLED", tgToken != "")
	if err != nil {
		return nil, err
	}
	tgTimeout, err := getDuration("TELEGRAM_TIMEOUT", 20*time.Second)
	if err != nil {
		return nil, err
	}
	tgPollTimeout, err := getDuration("TELEGRAM_POLL_TIMEOUT", 25*time.Second)
	if err != nil {
		return nil, err
	}
	tgDigestInterval, err := getDuration("TELEGRAM_DIGEST_INTERVAL", 0)
	if err != nil {
		return nil, err
	}
	tgKickoffLead, err := getDuration("TELEGRAM_KICKOFF_LEAD", 15*time.Minute)
	if err != nil {
		return nil, err
	}
	tgKickoffCheck, err := getDuration("TELEGRAM_KICKOFF_CHECK_INTERVAL", 30*time.Second)
	if err != nil {
		return nil, err
	}
	cfg.Telegram = TelegramConfig{
		Enabled:              tgEnabled,
		Token:                tgToken,
		BotUsername:          strings.TrimPrefix(getenv("TELEGRAM_BOT_USERNAME", "footballstatisticsSPO_bot"), "@"),
		APIBaseURL:           strings.TrimRight(getenv("TELEGRAM_API_BASE_URL", "https://api.telegram.org"), "/"),
		ProxyURL:             strings.TrimSpace(os.Getenv("TELEGRAM_PROXY_URL")),
		PublicWebURL:         strings.TrimRight(getenv("TELEGRAM_PUBLIC_WEB_URL", "http://localhost:8080"), "/"),
		PhotosDir:            getenv("TELEGRAM_PHOTOS_DIR", "./frontend/foto/telegram"),
		Timeout:              tgTimeout,
		PollTimeout:          tgPollTimeout,
		DigestInterval:       tgDigestInterval,
		KickoffLead:          tgKickoffLead,
		KickoffCheckInterval: tgKickoffCheck,
	}

	cfg.Admin = AdminConfig{
		Email:    getenv("ADMIN_EMAIL", "admin@demo.com"),
		Password: getenv("ADMIN_PASSWORD", insecureAdminPassword),
		Username: getenv("ADMIN_USERNAME", "admin"),
	}

	cfg.CORS = CORSConfig{AllowedOrigins: splitAndTrim(os.Getenv("CORS_ALLOWED_ORIGINS"))}

	rateEnabled, err := getBool("RATE_LIMIT_ENABLED", true)
	if err != nil {
		return nil, err
	}
	rps, err := getFloat("RATE_LIMIT_RPS", 20)
	if err != nil {
		return nil, err
	}
	burst, err := getInt("RATE_LIMIT_BURST", 40)
	if err != nil {
		return nil, err
	}
	cfg.Rate = RateLimitConfig{Enabled: rateEnabled, RPS: rps, Burst: burst}

	cfg.Log = LogConfig{Level: getenv("LOG_LEVEL", "info")}

	newsSyncInterval, err := getDuration("NEWS_SYNC_INTERVAL", 15*time.Minute)
	if err != nil {
		return nil, err
	}
	newsFetchTimeout, err := getDuration("NEWS_FETCH_TIMEOUT", 10*time.Second)
	if err != nil {
		return nil, err
	}
	feeds := splitAndTrim(os.Getenv("NEWS_RSS_FEEDS"))
	if len(feeds) == 0 {
		feeds = append([]string(nil), DefaultNewsRSSFeeds...)
	}
	cfg.News = NewsConfig{
		RSSFeeds:     feeds,
		SyncInterval: newsSyncInterval,
		FetchTimeout: newsFetchTimeout,
	}

	if err := cfg.Validate(); err != nil {
		return nil, err
	}
	return cfg, nil
}

// Validate проверяет конфигурацию и возвращает все найденные проблемы сразу,
// а не по одной — так ошибку окружения можно исправить за один проход.
func (c *Config) Validate() error {
	var problems []string

	switch c.Env {
	case EnvDevelopment, EnvProduction, EnvTest:
	default:
		problems = append(problems, fmt.Sprintf(
			"APP_ENV=%q недопустим, ожидается development|production|test", c.Env))
	}

	if len(c.JWT.Secret) < minSecretLen {
		problems = append(problems, fmt.Sprintf(
			"JWT_SECRET обязан быть не короче %d символов (сейчас %d)", minSecretLen, len(c.JWT.Secret)))
	}
	if c.JWT.Secret == insecureSecret {
		problems = append(problems, "JWT_SECRET содержит значение из .env.example, задайте собственный секрет")
	}
	if c.JWT.TTL <= 0 {
		problems = append(problems, "JWT_TTL должен быть положительным")
	}

	if c.DB.Host == "" || c.DB.User == "" || c.DB.Name == "" {
		problems = append(problems, "DB_HOST, DB_USER и DB_NAME обязательны")
	}
	if c.DB.Port == "" {
		problems = append(problems, "DB_PORT обязателен")
	}

	if c.Env == EnvProduction {
		if !c.Cookie.Secure {
			problems = append(problems, "в production требуется COOKIE_SECURE=true (cookie только по HTTPS)")
		}
		if len(c.Admin.Password) < 8 || c.Admin.Password == insecureAdminPassword {
			problems = append(problems, "в production требуется собственный ADMIN_PASSWORD не короче 8 символов")
		}
		for _, o := range c.CORS.AllowedOrigins {
			if o == "*" {
				problems = append(problems, "в production CORS_ALLOWED_ORIGINS не может содержать '*' вместе с credentials")
			}
		}
	}

	if _, err := url.ParseRequestURI(c.ML.URL); err != nil {
		problems = append(problems, fmt.Sprintf("ML_PREDICT_URL невалиден: %v", err))
	}
	if c.ML.Timeout <= 0 {
		problems = append(problems, "ML_TIMEOUT должен быть положительным")
	}
	if c.ML.Retries < 0 {
		problems = append(problems, "ML_RETRIES не может быть отрицательным")
	}

	if c.Telegram.Enabled {
		if c.Telegram.Token == "" {
			problems = append(problems, "TELEGRAM_BOT_TOKEN обязателен при TELEGRAM_ENABLED=true")
		}
		if _, err := url.ParseRequestURI(c.Telegram.APIBaseURL); err != nil {
			problems = append(problems, fmt.Sprintf("TELEGRAM_API_BASE_URL невалиден: %v", err))
		}
		if c.Telegram.ProxyURL != "" {
			if _, err := url.ParseRequestURI(c.Telegram.ProxyURL); err != nil {
				problems = append(problems, fmt.Sprintf("TELEGRAM_PROXY_URL невалиден: %v", err))
			}
		}
		if c.Telegram.Timeout <= 0 {
			problems = append(problems, "TELEGRAM_TIMEOUT должен быть положительным")
		}
		if c.Telegram.PollTimeout <= 0 {
			problems = append(problems, "TELEGRAM_POLL_TIMEOUT должен быть положительным")
		}
	}

	if c.Rate.Enabled {
		if c.Rate.RPS <= 0 {
			problems = append(problems, "RATE_LIMIT_RPS должен быть положительным")
		}
		if c.Rate.Burst < 1 {
			problems = append(problems, "RATE_LIMIT_BURST должен быть не меньше 1")
		}
	}

	if c.News.SyncInterval <= 0 {
		problems = append(problems, "NEWS_SYNC_INTERVAL должен быть положительным")
	}
	if c.News.FetchTimeout <= 0 {
		problems = append(problems, "NEWS_FETCH_TIMEOUT должен быть положительным")
	}
	for _, feedURL := range c.News.RSSFeeds {
		u, err := url.ParseRequestURI(feedURL)
		if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
			problems = append(problems, fmt.Sprintf("NEWS_RSS_FEEDS содержит невалидный URL %q", feedURL))
		}
	}

	if len(problems) > 0 {
		var b strings.Builder
		b.WriteString("некорректная конфигурация:")
		for _, p := range problems {
			b.WriteString("\n  - ")
			b.WriteString(p)
		}
		return fmt.Errorf("%s", b.String())
	}
	return nil
}

// LoadDB загружает только параметры БД. Нужен утилите миграций: ей не требуется
// JWT-секрет и прочие настройки приложения.
func LoadDB() (DBConfig, error) {
	cfg := loadDBConfig(getenv("APP_ENV", EnvDevelopment))
	if cfg.Host == "" || cfg.User == "" || cfg.Name == "" {
		return DBConfig{}, fmt.Errorf("некорректная конфигурация БД: DB_HOST, DB_USER и DB_NAME обязательны")
	}
	return cfg, nil
}

func loadDBConfig(env string) DBConfig {
	return DBConfig{
		Host:            getenv("DB_HOST", "localhost"),
		Port:            getenv("DB_PORT", "5433"),
		User:            getenv("DB_USER", "postgres"),
		Password:        os.Getenv("DB_PASSWORD"),
		Name:            getenv("DB_NAME", "football_stats"),
		SSLMode:         getenv("DB_SSLMODE", "disable"),
		MaxOpenConns:    25,
		MaxIdleConns:    10,
		ConnMaxLifetime: 30 * time.Minute,
	}
}

func getenv(key, def string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return def
}

func getBool(key string, def bool) (bool, error) {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return def, nil
	}
	v, err := strconv.ParseBool(raw)
	if err != nil {
		return false, fmt.Errorf("%s=%q не является булевым значением", key, raw)
	}
	return v, nil
}

func getInt(key string, def int) (int, error) {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return def, nil
	}
	v, err := strconv.Atoi(raw)
	if err != nil {
		return 0, fmt.Errorf("%s=%q не является целым числом", key, raw)
	}
	return v, nil
}

func getFloat(key string, def float64) (float64, error) {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return def, nil
	}
	v, err := strconv.ParseFloat(raw, 64)
	if err != nil {
		return 0, fmt.Errorf("%s=%q не является числом", key, raw)
	}
	return v, nil
}

func getDuration(key string, def time.Duration) (time.Duration, error) {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return def, nil
	}
	v, err := time.ParseDuration(raw)
	if err != nil {
		return 0, fmt.Errorf("%s=%q не является длительностью (пример: 8s, 2m)", key, raw)
	}
	return v, nil
}

// durationOrHours принимает либо duration-строку ("12h"), либо число часов ("24").
func durationOrHours(key string, def time.Duration) (time.Duration, error) {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return def, nil
	}
	if hours, err := strconv.Atoi(raw); err == nil {
		return time.Duration(hours) * time.Hour, nil
	}
	return getDuration(key, def)
}

func splitAndTrim(raw string) []string {
	if strings.TrimSpace(raw) == "" {
		return nil
	}
	parts := strings.Split(raw, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}
