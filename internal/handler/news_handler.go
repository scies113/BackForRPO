package handler

import (
	"io"
	"net/http"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// NewsHandler — HTTP-слой новостного агрегатора АПЛ.
type NewsHandler struct {
	service NewsService
}

// NewNewsHandler создаёт хендлер новостей.
func NewNewsHandler(service NewsService) *NewsHandler {
	return &NewsHandler{service: service}
}

// List godoc
// @Summary Список новостей АПЛ
// @Description Постраничный список новостей с фильтрами по команде, тегу и текстовому поиску. Закреплённые новости выводятся первыми.
// @Tags news
// @Produce json
// @Param page query int false "Номер страницы" default(1)
// @Param limit query int false "Размер страницы (1..100)" default(20)
// @Param team query string false "Название команды АПЛ (например, Arsenal)"
// @Param tag query string false "Тег (injury, suspension, transfer, match, general)"
// @Param search query string false "Поиск по заголовку и описанию"
// @Success 200 {object} dto.NewsListResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 401 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/news [get]
func (h *NewsHandler) List(c *gin.Context) {
	filter := dto.NewsFilter{
		Page:   intQuery(c, "page", 1),
		Limit:  intQuery(c, "limit", 20),
		Team:   c.Query("team"),
		Tag:    c.Query("tag"),
		Search: c.Query("search"),
	}

	result, err := h.service.List(c.Request.Context(), filter)
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, result)
}

// Get godoc
// @Summary Новость по идентификатору
// @Description Возвращает одну новость АПЛ по её ID.
// @Tags news
// @Produce json
// @Param id path int true "ID новости"
// @Success 200 {object} dto.NewsResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/news/{id} [get]
func (h *NewsHandler) Get(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	item, err := h.service.Get(c.Request.Context(), id)
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, dto.NewNewsResponse(item))
}

// ListForMatch godoc
// @Summary Новости по командам матча
// @Description Возвращает последние 5–10 новостей, в командах которых упоминаются хозяева или гости указанного матча.
// @Tags news
// @Produce json
// @Param id path int true "ID матча"
// @Param limit query int false "Количество новостей (1..20)" default(8)
// @Success 200 {array} dto.NewsResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/matches/{id}/news [get]
func (h *NewsHandler) ListForMatch(c *gin.Context) {
	matchID, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	limit := intQuery(c, "limit", 8)

	items, err := h.service.ListForMatch(c.Request.Context(), matchID, limit)
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	resp := make([]dto.NewsResponse, 0, len(items))
	for i := range items {
		resp = append(resp, dto.NewNewsResponse(&items[i]))
	}
	statusOK(c, resp)
}

// Create godoc
// @Summary Создание аналитической заметки
// @Description Ручное добавление аналитической заметки. Доступно ролям admin, operator, analyst.
// @Tags news
// @Accept json
// @Produce json
// @Param input body dto.CreateNewsRequest true "Данные заметки"
// @Success 201 {object} dto.NewsResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 403 {object} apperrors.AppError
// @Failure 409 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/news [post]
func (h *NewsHandler) Create(c *gin.Context) {
	var req dto.CreateNewsRequest
	if err := bindJSON(c, &req); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	item, err := h.service.CreateManual(c.Request.Context(), req, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	apperrors.RespondWithSuccess(c, http.StatusCreated, dto.NewNewsResponse(item))
}

// Pin godoc
// @Summary Закрепить или открепить новость
// @Description Изменяет статус закрепления новости (при пустом теле переключает текущее значение). Доступно ролям admin, operator, analyst.
// @Tags news
// @Accept json
// @Produce json
// @Param id path int true "ID новости"
// @Param input body dto.PinNewsRequest false "Явный флаг закрепления"
// @Success 200 {object} dto.NewsResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 403 {object} apperrors.AppError
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/news/{id}/pin [patch]
func (h *NewsHandler) Pin(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	var req dto.PinNewsRequest
	if c.Request.Body != nil {
		if err := c.ShouldBindJSON(&req); err != nil && err != io.EOF {
			apperrors.RespondWithError(c, apperrors.ErrInvalidInput.WithDetails(validationDetails(err)))
			return
		}
	}

	item, err := h.service.SetPin(c.Request.Context(), id, req.IsPinned, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, dto.NewNewsResponse(item))
}

// Delete godoc
// @Summary Удаление новости
// @Description Удаляет новость по ID. Доступно ролям admin, operator.
// @Tags news
// @Produce json
// @Param id path int true "ID новости"
// @Success 200 {object} map[string]interface{}
// @Failure 400 {object} apperrors.AppError
// @Failure 403 {object} apperrors.AppError
// @Failure 404 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/news/{id} [delete]
func (h *NewsHandler) Delete(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	if err := h.service.Delete(c.Request.Context(), id, actor(c)); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, gin.H{"message": "Новость удалена", "id": id})
}

// Sync godoc
// @Summary Принудительная синхронизация RSS
// @Description Запускает немедленный опрос настроенных RSS-лент АПЛ и возвращает число добавленных и проверенных записей. Доступно ролям admin, operator.
// @Tags news
// @Produce json
// @Success 200 {object} dto.NewsSyncResponse
// @Failure 403 {object} apperrors.AppError
// @Failure 500 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/news/sync [post]
func (h *NewsHandler) Sync(c *gin.Context) {
	res, _, err := h.service.SyncNow(c.Request.Context(), actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, res)
}
