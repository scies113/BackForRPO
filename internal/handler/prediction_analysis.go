package handler

import (
	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

type PredictionAnalysisHandler struct {
	service PredictionAnalysisService
}

func NewPredictionAnalysisHandler(service PredictionAnalysisService) *PredictionAnalysisHandler {
	return &PredictionAnalysisHandler{service: service}
}

func (h *PredictionAnalysisHandler) Lineups(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	lineups, err := h.service.Lineups(c.Request.Context(), id, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, lineups)
}

func (h *PredictionAnalysisHandler) Compare(c *gin.Context) {
	id, err := parseID(c, "id")
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	var req dto.AnalysisRequest
	if err := bindJSON(c, &req); err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	comparison, err := h.service.Compare(c.Request.Context(), id, req, actor(c))
	if err != nil {
		apperrors.RespondWithError(c, err)
		return
	}
	statusOK(c, comparison)
}
