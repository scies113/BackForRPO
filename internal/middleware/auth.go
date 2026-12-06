package middleware

import (
	"context"
	"strings"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// Authenticator проверяет токен и возвращает актора вместе с идентификатором сессии.
type Authenticator interface {
	Authenticate(ctx context.Context, rawToken string) (dto.AuthResult, error)
}

// DenialRecorder фиксирует отказы в доступе (проверка ролей).
type DenialRecorder interface {
	RecordAccessDenied(ctx context.Context, actor dto.Actor, path string)
}

// Auth проверяет токен и кладёт актора в контекст запроса.
//
// Токен принимается из заголовка Authorization: Bearer <token> либо из
// HttpOnly cookie "token". Проверка подписи, срока действия и состояния
// серверной сессии выполняется в Authenticator.
func Auth(authenticator Authenticator) gin.HandlerFunc {
	return func(c *gin.Context) {
		raw := extractToken(c)
		if raw == "" {
			apperrors.RespondWithError(c, apperrors.ErrTokenRequired)
			c.Abort()
			return
		}

		result, err := authenticator.Authenticate(c.Request.Context(), raw)
		if err != nil {
			apperrors.RespondWithError(c, err)
			c.Abort()
			return
		}

		actor := result.Actor
		actor.IP = c.ClientIP()
		actor.UserAgent = c.Request.UserAgent()
		actor.RequestID = RequestIDFrom(c)

		c.Set(ctxActor, actor)
		c.Set(ctxTokenID, result.TokenID)
		c.Next()
	}
}

// RequireRoles пропускает только пользователей с одной из разрешённых ролей.
// Отказы фиксируются в журнале аудита (если передан denier).
func RequireRoles(denier DenialRecorder, roles ...string) gin.HandlerFunc {
	allowed := make(map[string]struct{}, len(roles))
	for _, r := range roles {
		allowed[strings.ToLower(r)] = struct{}{}
	}

	return func(c *gin.Context) {
		actor, ok := ActorFrom(c)
		if !ok {
			apperrors.RespondWithError(c, apperrors.ErrForbidden)
			c.Abort()
			return
		}

		if _, ok := allowed[strings.ToLower(actor.Role)]; !ok {
			if denier != nil {
				denier.RecordAccessDenied(c.Request.Context(), actor, c.Request.Method+" "+c.Request.URL.Path)
			}
			apperrors.RespondWithError(c, apperrors.ErrForbidden)
			c.Abort()
			return
		}
		c.Next()
	}
}

// TokenIDFrom возвращает идентификатор текущей сессии (claim jti).
func TokenIDFrom(c *gin.Context) string {
	if v, ok := c.Get(ctxTokenID); ok {
		if s, ok := v.(string); ok {
			return s
		}
	}
	return ""
}

// extractToken достаёт токен из заголовка Authorization или из cookie.
func extractToken(c *gin.Context) string {
	if header := c.GetHeader("Authorization"); header != "" {
		parts := strings.SplitN(header, " ", 2)
		if len(parts) == 2 && strings.EqualFold(parts[0], "Bearer") {
			return strings.TrimSpace(parts[1])
		}
	}
	if cookie, err := c.Request.Cookie("token"); err == nil && cookie.Value != "" {
		return cookie.Value
	}
	return ""
}
