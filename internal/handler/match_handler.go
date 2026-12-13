package handler

import (
	"net/http"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// MatchHandler — HTTP-слой работы с матчами.
type MatchHandler struct {
	service MatchService
}

// NewMatchHandler создаёт хендлер матчей.
func NewMatchHandler(service MatchService) *MatchHandler {
	return &MatchHandler{service: service}
}

// Create godoc
// @Summary Создание матча
// @Description Создаёт матч. Доступно ролям admin, operator, analyst.
// @Tags matches
// @Accept json
// @Produce json
// @Param input body dto.CreateMatchRequest true "Данные матча"
// @Success 201 {object} dto.MatchResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 403 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/matches [post]
func (h *MatchHandler) Create(c *gin.Context) {
	var req dto.CreateMatchRequest
	if err := bindJSON(c, &req); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	match, err := h.service.Create(c.Request.Context(), req, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	apperrors.RespondWithSuccess(c, http.StatusCreated, dto.NewMatchResponse(match))
}

// List godoc
// @Summary Список матчей
// @Description Постраничный список матчей с фильтрацией по команде, датам и признаку «предстоящие»
// @Tags matches
// @Produce json
// @Param page query int false "Номер страницы" default(1)
// @Param limit query int false "Размер страницы (1..100)" default(20)
// @Param team query string false "Название команды (дома или в гостях)"
// @Param date_from query string false "Дата с (YYYY-MM-DD)"
// @Param date_to query string false "Дата по (YYYY-MM-DD)"
// @Param upcoming query bool false "Только предстоящие матчи"
// @Success 200 {object} dto.MatchListResponse
// @Failure 400 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/matches [get]
func (h *MatchHandler) List(c *gin.Context) {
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

	filter := dto.MatchFilter{
		Page:            intQuery(c, "page", 1),
		Limit:           intQuery(c, "limit", 20),
		Team:            c.Query("team"),
		DateFrom:        dateFrom,
		DateTo:          dateTo,
		OnlyUpcoming:    boolQuery(c, "upcoming"),
		OnlyFinished:    boolQuery(c, "finished"),
		ImportanceLevel: intQuery(c, "level", 0),
	}

	result, err := h.service.List(c.Request.Context(), filter)
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, result)
}

// Get godoc
// @Summary Матч по идентификатору
// @Tags matches
// @Produce json
// @Param id path int true "ID матча"
// @Success 200 {object} dto.MatchResponse
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/matches/{id} [get]
func (h *MatchHandler) Get(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	match, err := h.service.Get(c.Request.Context(), id)
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, dto.NewMatchResponse(match))
}

// Update godoc
// @Summary Обновление матча
// @Description Изменяет матч. Доступно ролям admin, operator, analyst.
// @Tags matches
// @Accept json
// @Produce json
// @Param id path int true "ID матча"
// @Param input body dto.UpdateMatchRequest true "Новые данные матча"
// @Success 200 {object} dto.MatchResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/matches/{id} [put]
func (h *MatchHandler) Update(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	var req dto.UpdateMatchRequest
	if err := bindJSON(c, &req); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	match, err := h.service.Update(c.Request.Context(), id, req, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, dto.NewMatchResponse(match))
}

// Delete godoc
// @Summary Удаление матча
// @Tags matches
// @Produce json
// @Param id path int true "ID матча"
// @Success 200 {object} map[string]string
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/matches/{id} [delete]
func (h *MatchHandler) Delete(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	if err := h.service.Delete(c.Request.Context(), id, actor(c)); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, gin.H{"message": "Матч удалён", "id": id})
}
