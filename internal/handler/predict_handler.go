package handler

import (
	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

// PredictHandler — HTTP-слой модуля ИИ.
type PredictHandler struct {
	service PredictService
}

// NewPredictHandler создаёт хендлер прогнозов.
func NewPredictHandler(service PredictService) *PredictHandler {
	return &PredictHandler{service: service}
}

// GetPrediction godoc
// @Summary Прогноз исхода матча
// @Description Возвращает вероятности исходов. Результат кэшируется в БД.
// @Tags predictions
// @Produce json
// @Param id path int true "ID матча"
// @Success 200 {object} dto.PredictionResultResponse
// @Failure 400 {object} apperrors.AppError
// @Failure 404 {object} apperrors.AppError
// @Failure 502 {object} apperrors.AppError
// @Security BearerAuth
// @Router /api/predict/{id} [post]
func (h *PredictHandler) GetPrediction(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	prediction, err := h.service.Get(c.Request.Context(), id, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}

	statusOK(c, dto.PredictionResultResponse{
		MatchID: prediction.MatchID,
		Prediction: dto.PredictionResponse{
			MatchID:     prediction.MatchID,
			HomeWinProb: prediction.HomeWinProb,
			DrawProb:    prediction.DrawProb,
			AwayWinProb: prediction.AwayWinProb,
			IsAccurate:  prediction.IsAccurate,
			CreatedAt:   prediction.CreatedAt,
		},
		ModelVersion: prediction.ModelVersion,
		GeneratedAt:  prediction.CreatedAt,
	})
}
