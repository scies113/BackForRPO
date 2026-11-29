package handler

import (
	"BackendFootball/internal/errors"
	"BackendFootball/internal/model"
	"BackendFootball/internal/service"
	"io"
	"net/http"
	"strconv"

	"github.com/gin-gonic/gin"
)

type PredictHandler struct {
	service *service.PredictService
}

func NewPredictHandler() *PredictHandler {
	return &PredictHandler{service: service.NewPredictService()}
}

// predictRequestBody — опциональное тело для POST /api/predict/:id
type predictRequestBody struct {
	Recalculate bool                       `json:"recalculate"`
	Config      *model.MatchAnalysisConfig `json:"config,omitempty"`
}

// GetPrediction godoc
// @Summary Получение или пересчёт прогноза ИИ (ML v3)
// @Description Возвращает прогноз ML v3 (V3-B / V3-C). Аналитик и админ могут передать параметры датасета и флаг recalculate=true для пересчёта.
// @Tags predictions
// @Accept json
// @Produce json
// @Param id path int true "ID матча"
// @Param input body predictRequestBody false "Опциональные параметры пересчёта (admin, analyst)"
// @Success 200 {object} map[string]interface{} "Прогноз матча"
// @Failure 400 {object} map[string]interface{} "Некорректный ID или параметры"
// @Failure 401 {object} map[string]interface{} "Не авторизован"
// @Failure 403 {object} map[string]interface{} "Недостаточно прав"
// @Failure 404 {object} map[string]interface{} "Матч не найден"
// @Security BearerAuth
// @Router /api/predict/{id} [post]
func (h *PredictHandler) GetPrediction(c *gin.Context) {
	idStr := c.Param("id")
	id, err := strconv.ParseUint(idStr, 10, 32)
	if err != nil {
		errors.RespondWithError(c, errors.NewAppError(
			errors.INVALID_INPUT, "Некорректный ID матча", http.StatusBadRequest,
		))
		return
	}

	var reqBody predictRequestBody
	if c.Request.Body != nil {
		if err := c.ShouldBindJSON(&reqBody); err != nil && err != io.EOF {
			errors.RespondWithError(c, errors.NewAppErrorWithDetails(
				errors.INVALID_INPUT, "Некорректные параметры запроса прогноза", http.StatusBadRequest, err.Error(),
			))
			return
		}
	}

	userRole, _ := c.Get("userRole")
	roleStr, _ := userRole.(string)
	// Тонкая аналитическая настройка и пересчёт доступны только analyst и admin
	if (reqBody.Config != nil || reqBody.Recalculate) && roleStr != "admin" && roleStr != "analyst" {
		errors.RespondWithError(c, errors.NewAppError(
			errors.FORBIDDEN,
			"Пересчёт прогноза и настройка параметров датасета доступны только ролям analyst и admin",
			http.StatusForbidden,
		))
		return
	}

	userID, _ := c.Get("userID")
	userName, _ := c.Get("userName")

	prediction, appliedCtx, err := h.service.GetPredictionWithConfig(
		uint(id), reqBody.Config, reqBody.Recalculate, userID.(uint), userName.(string),
	)
	if err != nil {
		errors.RespondWithError(c, err)
		return
	}

	modelVer := prediction.ModelVersion
	if modelVer == "" {
		modelVer = "v3.0"
	}
	modeUsed := prediction.ModeUsed
	if modeUsed == "" {
		modeUsed = "v3_b"
	}

	errors.RespondWithSuccess(c, http.StatusOK, gin.H{
		"match_id": prediction.MatchID,
		"prediction": gin.H{
			"home_win_prob": prediction.HomeWinProb,
			"draw_prob":     prediction.DrawProb,
			"away_win_prob": prediction.AwayWinProb,
		},
		"model_version":   modelVer,
		"mode_used":       modeUsed,
		"applied_context": appliedCtx,
		"generated_at":    prediction.UpdatedAt,
	})
}

// SimulatePrediction godoc
// @Summary Сценарная симуляция прогноза «что если» (ML v3)
// @Description Позволяет аналитику смоделировать матч с произвольными составами, Elo, травмами, погодой и FPL без записи в БД. Доступно: admin, analyst.
// @Tags predictions
// @Accept json
// @Produce json
// @Param input body model.MatchAnalysisConfig true "Параметры моделируемого матча"
// @Success 200 {object} map[string]interface{} "Результат симуляции"
// @Failure 400 {object} map[string]interface{} "Ошибка валидации"
// @Failure 401 {object} map[string]interface{} "Не авторизован"
// @Failure 403 {object} map[string]interface{} "Недостаточно прав"
// @Security BearerAuth
// @Router /api/predict/simulate [post]
func (h *PredictHandler) SimulatePrediction(c *gin.Context) {
	var cfg model.MatchAnalysisConfig
	if err := c.ShouldBindJSON(&cfg); err != nil {
		errors.RespondWithError(c, errors.NewAppErrorWithDetails(
			errors.INVALID_INPUT, "Некорректные параметры симуляции", http.StatusBadRequest, err.Error(),
		))
		return
	}

	userID, _ := c.Get("userID")
	userName, _ := c.Get("userName")

	res, err := h.service.SimulatePrediction(&cfg, userID.(uint), userName.(string))
	if err != nil {
		errors.RespondWithError(c, err)
		return
	}

	errors.RespondWithSuccess(c, http.StatusOK, gin.H{
		"simulation": true,
		"prediction": gin.H{
			"home_win_prob": res.HomeWinProb * 100,
			"draw_prob":     res.DrawProb * 100,
			"away_win_prob": res.AwayWinProb * 100,
		},
		"model_version":   res.ModelVersion,
		"mode_used":       res.ModeUsed,
		"applied_context": res.AppliedContext,
	})
}

// GetMLTeams godoc
// @Summary Справочник команд датасета ML v3
// @Description Возвращает список всех команд OpenPlay/FPL с актуальными рейтингами Elo, xG-Elo, схемами и стоимостью состава.
// @Tags ml
// @Produce json
// @Success 200 {object} map[string]interface{} "Справочник команд"
// @Failure 401 {object} map[string]interface{} "Не авторизован"
// @Security BearerAuth
// @Router /api/ml/teams [get]
func (h *PredictHandler) GetMLTeams(c *gin.Context) {
	data, err := h.service.FetchMLTeams()
	if err != nil {
		errors.RespondWithError(c, err)
		return
	}
	errors.RespondWithSuccess(c, http.StatusOK, data)
}

// GetMLTeamProfile godoc
// @Summary Полный профиль и заявка команды из датасета ML v3
// @Description Возвращает Elo/xG-Elo, форму, FPL-метрики, стартовый XI по умолчанию и полную заявку игроков. Доступно: admin, analyst.
// @Tags ml
// @Produce json
// @Param name path string true "Название команды (напр. Arsenal)"
// @Success 200 {object} map[string]interface{} "Профиль команды"
// @Failure 401 {object} map[string]interface{} "Не авторизован"
// @Failure 403 {object} map[string]interface{} "Недостаточно прав"
// @Failure 404 {object} map[string]interface{} "Команда не найдена"
// @Security BearerAuth
// @Router /api/ml/teams/{name}/profile [get]
func (h *PredictHandler) GetMLTeamProfile(c *gin.Context) {
	teamName := c.Param("name")
	if teamName == "" {
		errors.RespondWithError(c, errors.NewAppError(errors.INVALID_INPUT, "Не указано название команды", http.StatusBadRequest))
		return
	}
	data, err := h.service.FetchMLTeamProfile(teamName)
	if err != nil {
		errors.RespondWithError(c, err)
		return
	}
	errors.RespondWithSuccess(c, http.StatusOK, data)
}
