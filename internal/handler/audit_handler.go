package handler

import (
	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// AuditHandler — HTTP-слой журнала аудита.
type AuditHandler struct {
	service AuditService
}

// NewAuditHandler создаёт хендлер аудита.
func NewAuditHandler(service AuditService) *AuditHandler {
	return &AuditHandler{service: service}
}

// GetAuditLogs godoc
// @Summary Журнал аудита
// @Description Постраничный журнал действий с фильтрацией. Доступно только admin.
// @Tags audit
// @Produce json
// @Param user_id query int false "Фильтр по ID пользователя"
// @Param action query string false "Фильтр по действию (CREATE, UPDATE, DELETE, LOGIN, PREDICT, ...)"
// @Param date_from query string false "Дата с (YYYY-MM-DD)"
// @Param date_to query string false "Дата по (YYYY-MM-DD)"
// @Param page query int false "Номер страницы" default(1)
// @Param limit query int false "Размер страницы (1..200)" default(50)
// @Success 200 {object} dto.AuditListResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 403 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/audit [get]
func (h *AuditHandler) GetAuditLogs(c *gin.Context) {
	dateFrom, err := parseDate(c.Query("date_from"))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	dateTo, err := parseDate(c.Query("date_to"))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	filter := dto.AuditFilter{
		UserID:   uint(intQuery(c, "user_id", 0)),
		Action:   c.Query("action"),
		DateFrom: dateFrom,
		DateTo:   dateTo,
		Page:     intQuery(c, "page", 1),
		Limit:    intQuery(c, "limit", 50),
	}

	result, err := h.service.List(c.Request.Context(), filter)
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, result)
}
