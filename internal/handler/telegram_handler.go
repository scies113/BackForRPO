package handler

import (
	"io"
	"net/http"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// TelegramHandler — HTTP-слой управления Telegram-интеграцией и приоритетными рассылками АПЛ.
type TelegramHandler struct {
	service TelegramService
}

// NewTelegramHandler создаёт хендлер Telegram-интеграции.
func NewTelegramHandler(service TelegramService) *TelegramHandler {
	return &TelegramHandler{service: service}
}

// Status godoc
// @Summary Статус Telegram-бота и привязки аккаунта
// @Tags telegram
// @Produce json
// @Success 200 {object} dto.TelegramStatusResponse
// @Security BearerAuth
// @Router /api/telegram/status [get]
func (h *TelegramHandler) Status(c *gin.Context) {
	if h.service == nil {
		statusOK(c, dto.TelegramStatusResponse{Enabled: false})
		return
	}
	res, err := h.service.Status(c.Request.Context(), actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, res)
}

// CreateLinkToken godoc
// @Summary Генерация одноразового кода привязки Telegram
// @Tags telegram
// @Produce json
// @Success 201 {object} dto.TelegramLinkTokenResponse
// @Security BearerAuth
// @Router /api/telegram/link-token [post]
func (h *TelegramHandler) CreateLinkToken(c *gin.Context) {
	if h.service == nil {
		apperrors.RespondWithError(c, apperrors.ErrInvalidInput.WithDetails("Telegram-интеграция недоступна"))
		return
	}
	res, err := h.service.CreateLinkToken(c.Request.Context(), actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	apperrors.RespondWithSuccess(c, http.StatusCreated, res)
}

// SendDigest godoc
// @Summary Отправка приоритетного дайджеста АПЛ в Telegram (Level 3 -> 2 -> 1)
// @Tags telegram
// @Accept json
// @Produce json
// @Param input body dto.TelegramDigestRequest false "Параметры рассылки"
// @Success 200 {object} dto.TelegramBroadcastResponse
// @Failure 403 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/telegram/digest [post]
func (h *TelegramHandler) SendDigest(c *gin.Context) {
	if h.service == nil {
		apperrors.RespondWithError(c, apperrors.ErrInvalidInput.WithDetails("Telegram-интеграция недоступна"))
		return
	}
	// По умолчанию ручной запуск из панели отправляет дайджест даже при повторном тесте (force=true).
	req := dto.TelegramDigestRequest{Force: true}
	if c.Request.Body != nil {
		if err := c.ShouldBindJSON(&req); err != nil && err != io.EOF {
			apperrors.RespondWithError(c, apperrors.ErrInvalidInput.WithDetails("некорректный JSON-запрос"))
			return
		}
	}

	res, err := h.service.SendPriorityDigest(c.Request.Context(), req.Force, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, res)
}

// AnnounceMatch godoc
// @Summary Точечный анонс предстоящего матча АПЛ в Telegram
// @Tags telegram
// @Produce json
// @Param id path int true "ID матча"
// @Success 200 {object} dto.TelegramBroadcastResponse
// @Failure 403 {object} apperrors.AppError
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/telegram/announce/{id} [post]
func (h *TelegramHandler) AnnounceMatch(c *gin.Context) {
	if h.service == nil {
		apperrors.RespondWithError(c, apperrors.ErrInvalidInput.WithDetails("Telegram-интеграция недоступна"))
		return
	}
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	res, err := h.service.AnnounceMatch(c.Request.Context(), id, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, res)
}
