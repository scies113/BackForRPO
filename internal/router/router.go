// Package router собирает HTTP-маршрутизацию приложения.
//
// Роутер вынесен из main: его можно создать в тесте с подставными сервисами
// и проверить всю цепочку middleware (request id, авторизация, RBAC, лимиты)
// без запуска сервера и БД.
package router

import (
	"log/slog"
	"net/http"

	"BackendFootball/internal/config"
	"BackendFootball/internal/handler"
	"BackendFootball/internal/middleware"

	"github.com/gin-gonic/gin"
	swaggerFiles "github.com/swaggo/files"
	ginSwagger "github.com/swaggo/gin-swagger"
)

// Deps — зависимости HTTP-слоя.
type Deps struct {
	Config        *config.Config
	Auth          handler.AuthService
	Matches       handler.MatchService
	Predict       handler.PredictService
	Analysis      handler.PredictionAnalysisService
	Audit         handler.AuditService
	News          handler.NewsService
	Telegram      handler.TelegramService
	Authenticator middleware.Authenticator
	Denier        middleware.DenialRecorder
	Ready         func() error
}

// New создаёт сконфигурированный gin-движок.
func New(d Deps) *gin.Engine {
	switch {
	case d.Config.Env == config.EnvProduction:
		gin.SetMode(gin.ReleaseMode)
	case d.Config.Env == config.EnvTest:
		gin.SetMode(gin.TestMode)
	}

	// gin.New вместо gin.Default: собственные Recovery и AccessLog на slog,
	// чтобы в stdout был один формат логов, а не два параллельных.
	engine := gin.New()
	// Прямое подключение: заголовки X-Forwarded-For от клиента не доверенные.
	// При добавлении reverse proxy нужен явный список его доверенных адресов.
	_ = engine.SetTrustedProxies(nil)
	engine.Use(
		middleware.RequestID(),
		middleware.Recovery(),
		middleware.AccessLog(),
		middleware.SecurityHeaders(),
		middleware.CORS(d.Config.CORS.AllowedOrigins),
		middleware.BodyLimit(d.Config.HTTP.MaxBodyBytes),
	)

	authHandler := handler.NewAuthHandler(d.Auth, d.Config.Cookie)
	matchHandler := handler.NewMatchHandler(d.Matches)
	predictHandler := handler.NewPredictHandler(d.Predict)
	analysisHandler := handler.NewPredictionAnalysisHandler(d.Analysis)
	auditHandler := handler.NewAuditHandler(d.Audit)
	newsHandler := handler.NewNewsHandler(d.News)
	telegramHandler := handler.NewTelegramHandler(d.Telegram)

	// Пробы для оркестратора.
	engine.GET("/healthz", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{"status": "ok"})
	})
	engine.GET("/readyz", func(c *gin.Context) {
		if d.Ready != nil {
			if err := d.Ready(); err != nil {
				slog.Error("проверка готовности БД", "error", err, "request_id", middleware.RequestIDFrom(c))
				c.JSON(http.StatusServiceUnavailable, gin.H{"status": "not ready"})
				return
			}
		}
		c.JSON(http.StatusOK, gin.H{"status": "ready"})
	})

	api := engine.Group("/api")
	api.Use(middleware.NoCache())

	if d.Config.Rate.Enabled {
		limiter := middleware.NewRateLimiter(d.Config.Rate.RPS, d.Config.Rate.Burst)
		api.Use(limiter.Middleware())
	}

	// Публичные эндпоинты.
	api.POST("/register", authHandler.Register)
	api.POST("/login", authHandler.Login)

	// Защищённые эндпоинты.
	secure := api.Group("")
	secure.Use(middleware.Auth(d.Authenticator))
	{
		secure.GET("/me", authHandler.Me)
		secure.POST("/logout", authHandler.Logout)

		secure.GET("/matches", matchHandler.List)
		secure.GET("/matches/:id", matchHandler.Get)
		secure.GET("/matches/:id/news", newsHandler.ListForMatch)

		// Новости АПЛ: чтение для всех авторизованных, заметки/закрепление —
		// admin/operator/analyst, удаление и принудительный RSS-синк — admin/operator.
		secure.GET("/news", newsHandler.List)
		secure.GET("/news/:id", newsHandler.Get)

		// Запись матчей и ручных заметок — только доверенные роли.
		writers := middleware.RequireRoles(d.Denier, "admin", "operator", "analyst")
		secure.POST("/matches", writers, matchHandler.Create)
		secure.PUT("/matches/:id", writers, matchHandler.Update)
		secure.DELETE("/matches/:id", writers, matchHandler.Delete)
		secure.POST("/news", writers, newsHandler.Create)
		secure.PATCH("/news/:id/pin", writers, newsHandler.Pin)

		newsManagers := middleware.RequireRoles(d.Denier, "admin", "operator")
		secure.DELETE("/news/:id", newsManagers, newsHandler.Delete)
		secure.POST("/news/sync", newsManagers, newsHandler.Sync)

		predictors := middleware.RequireRoles(d.Denier, "admin", "analyst")
		secure.POST("/predict/:id", predictors, predictHandler.GetPrediction)
		secure.GET("/matches/:id/analysis", predictors, analysisHandler.Lineups)
		secure.POST("/matches/:id/analysis", predictors, analysisHandler.Compare)

		// Telegram-бот и приоритетная рассылка уведомлений АПЛ.
		secure.GET("/telegram/status", telegramHandler.Status)
		secure.POST("/telegram/link-token", telegramHandler.CreateLinkToken)
		tgOperators := middleware.RequireRoles(d.Denier, "admin", "operator")
		secure.POST("/telegram/digest", tgOperators, telegramHandler.SendDigest)
		secure.POST("/telegram/announce/:id", tgOperators, telegramHandler.AnnounceMatch)

		admin := secure.Group("")
		admin.Use(middleware.RequireRoles(d.Denier, "admin"))
		{
			admin.POST("/admin/users", authHandler.CreateUser)
			admin.GET("/audit", auditHandler.GetAuditLogs)
		}
	}

	// Swagger UI доступен только администратору: документирует внутренний API.
	swagger := engine.Group("/swagger")
	swagger.Use(
		middleware.Auth(d.Authenticator),
		middleware.RequireRoles(d.Denier, "admin"),
	)
	{
		swagger.GET("/*any", ginSwagger.WrapHandler(swaggerFiles.Handler))
	}

	// Статический интерфейс.
	engine.Static("/static", "./frontend")
	engine.StaticFile("/", "./frontend/index.html")
	engine.StaticFile("/login", "./frontend/login.html")
	engine.StaticFile("/dashboard", "./frontend/dashboard.html")
	engine.StaticFile("/matches", "./frontend/matches.html")
	engine.StaticFile("/predict", "./frontend/predict.html")
	engine.StaticFile("/news", "./frontend/news.html")
	engine.StaticFile("/audit", "./frontend/audit.html")

	engine.NoRoute(func(c *gin.Context) {
		c.JSON(http.StatusNotFound, gin.H{
			"code":    "NOT_FOUND",
			"message": "Ресурс не найден",
			"status":  http.StatusNotFound,
		})
	})

	return engine
}
