package middleware

import (
	"log/slog"
	"time"

	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// AccessLog пишет структурированную запись о каждом HTTP-запросе.
//
// Запись содержит идентификатор запроса и пользователя, что позволяет связать
// access-лог, журнал аудита и ошибку приложения по одному идентификатору.
// Ранее использовался gin.Logger (текстовый формат) параллельно с zap,
// из-за чего в stdout попадали два несовместимых формата.
func AccessLog() gin.HandlerFunc {
	return func(c *gin.Context) {
		start := time.Now()
		c.Next()

		attrs := []any{
			"method", c.Request.Method,
			"path", c.Request.URL.Path,
			"status", c.Writer.Status(),
			"duration_ms", float64(time.Since(start).Microseconds()) / 1000.0,
			"bytes", c.Writer.Size(),
			"ip", c.ClientIP(),
			"request_id", RequestIDFrom(c),
		}
		if actor, ok := ActorFrom(c); ok {
			attrs = append(attrs, "user_id", actor.ID, "role", actor.Role)
		}
		if len(c.Errors) > 0 {
			attrs = append(attrs, "gin_errors", c.Errors.String())
		}

		switch {
		case c.Writer.Status() >= 500:
			slog.Error("http request", attrs...)
		case c.Writer.Status() >= 400:
			slog.Warn("http request", attrs...)
		default:
			slog.Info("http request", attrs...)
		}
	}
}

// Recovery перехватывает панику в обработчике, логирует её и возвращает 500
// в едином формате ошибки, не раскрывая стек клиенту.
func Recovery() gin.HandlerFunc {
	return gin.CustomRecoveryWithWriter(nil, func(c *gin.Context, recovered any) {
		slog.Error("паника в обработчике",
			"panic", recovered,
			"path", c.Request.URL.Path,
			"request_id", RequestIDFrom(c),
		)
		if !c.Writer.Written() {
			c.AbortWithStatusJSON(500, gin.H{
				"code":    "INTERNAL_ERROR",
				"message": "Внутренняя ошибка сервера",
				"status":  500,
			})
			return
		}
		c.Abort()
	})
}

// ActorFrom возвращает актора из контекста запроса.
func ActorFrom(c *gin.Context) (dto.Actor, bool) {
	v, exists := c.Get(ctxActor)
	if !exists {
		return dto.Actor{}, false
	}
	actor, ok := v.(dto.Actor)
	return actor, ok
}
