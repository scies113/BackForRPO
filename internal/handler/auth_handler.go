package handler

import (
	"net/http"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/config"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// AuthHandler — HTTP-слой аутентификации.
type AuthHandler struct {
	service AuthService
	cookie  config.CookieConfig
}

// NewAuthHandler создаёт хендлер аутентификации.
func NewAuthHandler(service AuthService, cookie config.CookieConfig) *AuthHandler {
	return &AuthHandler{service: service, cookie: cookie}
}

// setTokenCookie устанавливает HttpOnly cookie с токеном.
//
// HttpOnly не даёт JavaScript прочитать токен (защита от XSS-кражи сессии),
// SameSite=Lax не отправляет cookie при cross-site POST (защита от CSRF),
// Secure включается в production и требует HTTPS.
func (h *AuthHandler) setTokenCookie(c *gin.Context, token string, expiresAt time.Time) {
	maxAge := int(time.Until(expiresAt).Seconds())
	if maxAge <= 0 {
		maxAge = 1
	}
	http.SetCookie(c.Writer, &http.Cookie{
		Name:     "token",
		Value:    token,
		Path:     "/",
		Domain:   h.cookie.Domain,
		Expires:  expiresAt,
		MaxAge:   maxAge,
		HttpOnly: true,
		Secure:   h.cookie.Secure,
		SameSite: http.SameSiteLaxMode,
	})
}

// clearTokenCookie удаляет cookie с токеном (в том числе устаревшую на /api).
func (h *AuthHandler) clearTokenCookie(c *gin.Context) {
	for _, path := range []string{"/", "/api"} {
		http.SetCookie(c.Writer, &http.Cookie{
			Name:     "token",
			Value:    "",
			Path:     path,
			Domain:   h.cookie.Domain,
			MaxAge:   -1,
			HttpOnly: true,
			Secure:   h.cookie.Secure,
			SameSite: http.SameSiteLaxMode,
		})
	}
}

// Register godoc
// @Summary Регистрация пользователя
// @Description Создаёт пользователя с ролью user и выдаёт токен
// @Tags auth
// @Accept json
// @Produce json
// @Param input body dto.RegisterRequest true "Данные пользователя"
// @Success 201 {object} dto.AuthResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 409 {object} apperrors.AppError
// @Router /api/register [post]
func (h *AuthHandler) Register(c *gin.Context) {
	var req dto.RegisterRequest
	if err := bindJSON(c, &req); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	response, err := h.service.Register(c.Request.Context(), req, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	h.setTokenCookie(c, response.Token, response.ExpiresAt)
	apperrors.RespondWithSuccess(c, http.StatusCreated, response)
}

// CreateUser godoc
// @Summary Создание пользователя с ролью
// @Description Создаёт учётную запись с указанной ролью. Доступно только admin.
// @Description Токен и cookie не выдаются: администратор создаёт пользователя, а не входит под ним.
// @Tags admin
// @Accept json
// @Produce json
// @Param input body dto.AdminRegisterRequest true "Данные пользователя с ролью"
// @Success 201 {object} dto.UserResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 403 {object} apperrors.AppError
// @Failure 409 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/admin/users [post]
func (h *AuthHandler) CreateUser(c *gin.Context) {
	var req dto.AdminRegisterRequest
	if err := bindJSON(c, &req); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	user, err := h.service.CreateUser(c.Request.Context(), req, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	apperrors.RespondWithSuccess(c, http.StatusCreated, user)
}

// Login godoc
// @Summary Вход в систему
// @Description Проверяет учётные данные, выдаёт токен и устанавливает HttpOnly cookie
// @Tags auth
// @Accept json
// @Produce json
// @Param input body dto.LoginRequest true "Данные для входа"
// @Success 200 {object} dto.AuthResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 401 {object} apperrors.AppError
// @Failure 429 {object} apperrors.AppError
// @Router /api/login [post]
func (h *AuthHandler) Login(c *gin.Context) {
	var req dto.LoginRequest
	if err := bindJSON(c, &req); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	response, err := h.service.Login(c.Request.Context(), req, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	h.setTokenCookie(c, response.Token, response.ExpiresAt)
	apperrors.RespondWithSuccess(c, http.StatusOK, response)
}

// Logout godoc
// @Summary Выход из системы
// @Description Отзывает текущую сессию на сервере и удаляет cookie
// @Tags auth
// @Produce json
// @Success 200 {object} map[string]string
// @Security BearerAuth
// @Router /api/logout [post]
func (h *AuthHandler) Logout(c *gin.Context) {
	if err := h.service.Logout(c.Request.Context(), tokenID(c), actor(c)); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	h.clearTokenCookie(c)
	apperrors.RespondWithSuccess(c, http.StatusOK, gin.H{"message": "Выход выполнен"})
}

// Me godoc
// @Summary Профиль текущего пользователя
// @Description Возвращает данные пользователя по идентификатору из токена
// @Tags auth
// @Produce json
// @Success 200 {object} dto.UserResponse
// @Failure 401 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/me [get]
func (h *AuthHandler) Me(c *gin.Context) {
	current := actor(c)
	user, err := h.service.Me(c.Request.Context(), current.ID)
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	apperrors.RespondWithSuccess(c, http.StatusOK, user)
}
