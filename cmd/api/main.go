// @title Football Stats API
// @version 3.0
// @description REST API сервиса статистики и прогнозирования футбольных матчей.
// @description Аутентификация: JWT в заголовке Authorization либо в HttpOnly cookie token.
// @host localhost:8080
// @BasePath /
// @securityDefinitions.apikey BearerAuth
// @in header
// @name Authorization
package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/database"
	"BackendFootball/internal/logger"
	"BackendFootball/internal/ml"
	"BackendFootball/internal/repository"
	"BackendFootball/internal/router"
	"BackendFootball/internal/service"
	"BackendFootball/internal/telegram"
	"BackendFootball/internal/token"

	_ "BackendFootball/docs"

	"github.com/joho/godotenv"
)

func main() {
	if err := run(); err != nil {
		slog.Error("сервер остановлен с ошибкой", "error", err)
		os.Exit(1)
	}
}

func run() error {
	// .env читается только если файл существует; в контейнере переменные
	// приходят из окружения, и отсутствие .env не является ошибкой.
	if dir, err := os.Getwd(); err == nil {
		_ = godotenv.Load(filepath.Join(dir, ".env"))
	}

	cfg, err := config.Load()
	if err != nil {
		return fmt.Errorf("конфигурация: %w", err)
	}

	logger.Init(cfg.Log.Level, cfg.Env)
	slog.Info("запуск сервиса",
		"env", cfg.Env,
		"port", cfg.HTTP.Port,
		"rate_limit", cfg.Rate.Enabled,
	)

	db, err := database.Connect(cfg)
	if err != nil {
		return err
	}
	defer func() {
		if err := database.Close(db); err != nil {
			slog.Error("закрытие пула БД", "error", err)
		}
	}()

	if err := database.SeedAdmin(db, cfg); err != nil {
		return err
	}

	// Сборка зависимостей (composition root).
	matchesRepo := repository.NewMatchRepository(db)
	usersRepo := repository.NewUserRepository(db)
	predictionsRepo := repository.NewPredictionRepository(db)
	auditRepo := repository.NewAuditRepository(db)
	sessionsRepo := repository.NewSessionRepository(db)
	newsRepo := repository.NewNewsRepository(db)
	telegramRepo := repository.NewTelegramRepository(db)
	txManager := repository.NewTxManager(db)

	auditService := service.NewAuditService(auditRepo)
	issuer := token.NewIssuer(cfg.JWT)
	authService := service.NewAuthService(usersRepo, sessionsRepo, auditService, txManager, issuer)
	matchService := service.NewMatchService(matchesRepo, auditService, txManager)
	mlClient := ml.NewHTTPClient(cfg.ML)
	predictService := service.NewPredictService(matchesRepo, predictionsRepo, auditService, txManager, mlClient)
	newsWorker := service.NewNewsWorker(cfg.News, newsRepo)
	newsService := service.NewNewsService(newsRepo, matchesRepo, auditService, txManager, newsWorker)

	var tgClient telegram.Client
	if cfg.Telegram.Enabled {
		c, err := telegram.NewHTTPClient(cfg.Telegram)
		if err != nil {
			return fmt.Errorf("инициализация Telegram-клиента: %w", err)
		}
		tgClient = c
	}
	telegramService := service.NewTelegramService(cfg.Telegram, tgClient, telegramRepo, matchesRepo, auditService)
	telegramService.SetNewsRepository(newsRepo)
	matchService.SetNotifier(telegramService)
	predictService.SetNotifier(telegramService)
	// Единая точка стыковки двух модернизаций КТ №4:
	// новые публикации RSS-воркера и закреплённые заметки редакции доставляются в Telegram.
	newsWorker.SetOnNewNews(telegramService.OnNewNews)

	engine := router.New(router.Deps{
		Config:        cfg,
		Auth:          authService,
		Matches:       matchService,
		Predict:       predictService,
		Analysis:      service.NewPredictionAnalysis(matchesRepo, mlClient),
		Audit:         auditService,
		News:          newsService,
		Telegram:      telegramService,
		Authenticator: authService,
		Denier:        auditService,
		Ready: func() error {
			ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
			defer cancel()
			sqlDB, err := db.DB()
			if err != nil {
				return err
			}
			return sqlDB.PingContext(ctx)
		},
	})

	// Фоновые подсистемы (RSS-агрегатор + Telegram Long Polling / планировщики):
	// стартуют немедленно без блокировки HTTP и останавливаются при graceful shutdown.
	bgCtx, cancelBg := context.WithCancel(context.Background())
	defer cancelBg()
	newsWorker.Start(bgCtx)
	go telegramService.StartPolling(bgCtx)

	srv := &http.Server{
		Addr:              ":" + cfg.HTTP.Port,
		Handler:           engine,
		ReadHeaderTimeout: cfg.HTTP.ReadHeaderTimeout,
		ReadTimeout:       cfg.HTTP.ReadTimeout,
		WriteTimeout:      cfg.HTTP.WriteTimeout,
		IdleTimeout:       cfg.HTTP.IdleTimeout,
	}

	serverErr := make(chan error, 1)
	go func() {
		slog.Info("HTTP-сервер слушает", "addr", srv.Addr)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			serverErr <- err
			return
		}
		serverErr <- nil
	}()

	// Graceful shutdown: по SIGTERM/SIGINT сервер перестаёт принимать новые
	// соединения и ждёт завершения активных запросов, останавливает бота и закрывает БД.
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGINT, syscall.SIGTERM)

	select {
	case err := <-serverErr:
		cancelBg()
		telegramService.Wait()
		return err
	case sig := <-stop:
		slog.Info("получен сигнал завершения", "signal", sig.String())
	}

	cancelBg()

	ctx, cancel := context.WithTimeout(context.Background(), cfg.HTTP.ShutdownTimeout)
	defer cancel()

	if err := srv.Shutdown(ctx); err != nil {
		telegramService.Wait()
		return fmt.Errorf("graceful shutdown: %w", err)
	}
	telegramService.Wait()
	slog.Info("сервер остановлен корректно")
	return nil
}
