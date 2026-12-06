package service

import (
	"context"
	"errors"
	"log/slog"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/ml"
	"BackendFootball/internal/repository"
)

type predictionAnalysisClient interface {
	Lineups(ctx context.Context, home, away string) (dto.AnalysisLineups, error)
	Compare(ctx context.Context, home, away string, req dto.AnalysisRequest) (dto.AnalysisComparison, error)
}

type PredictionAnalysis struct {
	matches repository.MatchRepository
	client  predictionAnalysisClient
}

func NewPredictionAnalysis(matches repository.MatchRepository, client predictionAnalysisClient) *PredictionAnalysis {
	return &PredictionAnalysis{matches: matches, client: client}
}

func (s *PredictionAnalysis) Lineups(ctx context.Context, matchID uint, actor dto.Actor) (dto.AnalysisLineups, error) {
	match, err := s.matches.GetByID(ctx, matchID)
	if err != nil {
		return dto.AnalysisLineups{}, mapMatchError(err)
	}
	lineups, err := s.client.Lineups(ctx, match.HomeTeam, match.AwayTeam)
	return lineups, analysisError(ctx, actor, matchID, err, "Одна из команд отсутствует в датасете модели.")
}

func (s *PredictionAnalysis) Compare(ctx context.Context, matchID uint, req dto.AnalysisRequest, actor dto.Actor) (dto.AnalysisComparison, error) {
	match, err := s.matches.GetByID(ctx, matchID)
	if err != nil {
		return dto.AnalysisComparison{}, mapMatchError(err)
	}
	result, err := s.client.Compare(ctx, match.HomeTeam, match.AwayTeam, req)
	return result, analysisError(ctx, actor, matchID, err, "Проверьте заявки команд и исключите травмированных из стартовых составов.")
}

func analysisError(ctx context.Context, actor dto.Actor, matchID uint, err error, details string) error {
	if err == nil {
		return nil
	}
	if errors.Is(err, ml.ErrAnalysisInput) {
		return apperrors.ErrInvalidInput.WithDetails(details)
	}
	slog.ErrorContext(ctx, "ошибка ML при анализе матча", "request_id", actor.RequestID, "match_id", matchID, "error", err)
	return apperrors.ErrPredictionFailed.WithDetails("Сервис анализа временно недоступен, попробуйте позже.")
}
