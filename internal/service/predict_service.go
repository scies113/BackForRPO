package service

import (
	"context"
	stderrors "errors"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/logger"
	"BackendFootball/internal/ml"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

// PredictService — получение прогнозов через модуль ИИ с кэшированием в БД.
type PredictService struct {
	matches     repository.MatchRepository
	predictions repository.PredictionRepository
	audit       *AuditService
	tx          repository.TxManager
	client      ml.Client
	notifier    MatchEventNotifier
}

// NewPredictService создаёт сервис прогнозов.
func NewPredictService(
	matches repository.MatchRepository,
	predictions repository.PredictionRepository,
	audit *AuditService,
	tx repository.TxManager,
	client ml.Client,
) *PredictService {
	return &PredictService{
		matches:     matches,
		predictions: predictions,
		audit:       audit,
		tx:          tx,
		client:      client,
	}
}

// SetNotifier подключает обработчик событий готовности прогноза (Telegram).
func (s *PredictService) SetNotifier(n MatchEventNotifier) {
	s.notifier = n
}

// Get возвращает прогноз для матча.
//
// Логика: сначала кэш в БД, при промахе — запрос в ML-сервис и идемпотентная
// запись результата. Если прогноз успел создать параллельный запрос, ошибки
// клиенту не будет: будет возвращён уже сохранённый прогноз.
func (s *PredictService) Get(ctx context.Context, matchID uint, actor dto.Actor) (*model.Prediction, error) {
	cached, err := s.predictions.GetByMatchID(ctx, matchID)
	switch {
	case err == nil:
		return cached, nil
	case stderrors.Is(err, repository.ErrNotFound):
		// ожидаемая ситуация: прогноза ещё нет
	default:
		return nil, err
	}

	match, err := s.matches.GetByID(ctx, matchID)
	if err != nil {
		return nil, mapMatchError(err)
	}

	probs, err := s.client.Predict(ctx, match.HomeTeam, match.AwayTeam)
	if err != nil {
		logger.Error("модуль ИИ не вернул прогноз",
			"error", err, "home_team", match.HomeTeam, "away_team", match.AwayTeam)

		if stderrors.Is(err, ml.ErrTeamUnknown) {
			return nil, apperrors.ErrInvalidInput.WithDetails(
				"Модель не знает одну из команд. Выберите команду из списка поддерживаемых.")
		}
		return nil, apperrors.ErrPredictionFailed.WithDetails(
			"Сервис прогнозирования временно недоступен, попробуйте позже.")
	}

	// Приводим доли к процентам — в таком виде их показывает интерфейс.
	prediction := &model.Prediction{
		MatchID:      matchID,
		HomeWinProb:  float32(probs.HomeWin * 100),
		DrawProb:     float32(probs.Draw * 100),
		AwayWinProb:  float32(probs.AwayWin * 100),
		IsAccurate:   false,
		ModelVersion: probs.ModelVersion,
	}

	createdNew := true
	err = s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.predictions.Upsert(ctx, prediction); err != nil {
			if stderrors.Is(err, repository.ErrDuplicate) {
				existing, getErr := s.predictions.GetByMatchID(ctx, matchID)
				if getErr != nil {
					return getErr
				}
				prediction = existing
				createdNew = false
				return nil
			}
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionPredict,
			Entity:   EntityPrediction,
			EntityID: prediction.ID,
			Success:  true,
		})
	})
	if err != nil {
		return nil, err
	}

	if createdNew && s.notifier != nil {
		s.notifier.OnPredictionReady(match, prediction)
	}

	return prediction, nil
}
