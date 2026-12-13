package service

import (
	"context"
	stderrors "errors"
	"strings"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

// MatchService — бизнес-логика работы с матчами.
type MatchService struct {
	matches  repository.MatchRepository
	audit    *AuditService
	tx       repository.TxManager
	notifier MatchEventNotifier
	now      func() time.Time
}

// NewMatchService создаёт сервис матчей.
func NewMatchService(matches repository.MatchRepository, audit *AuditService, tx repository.TxManager) *MatchService {
	return &MatchService{matches: matches, audit: audit, tx: tx, now: time.Now}
}

// SetNotifier подключает обработчик событий (например, Telegram-уведомления).
func (s *MatchService) SetNotifier(n MatchEventNotifier) {
	s.notifier = n
}

// Create создаёт матч и фиксирует событие в журнале в одной транзакции.
func (s *MatchService) Create(ctx context.Context, req dto.CreateMatchRequest, actor dto.Actor) (*model.Match, error) {
	home := strings.TrimSpace(req.HomeTeam)
	away := strings.TrimSpace(req.AwayTeam)
	level := model.NormalizeMatchLevel(req.ImportanceLevel)
	eventLabel := strings.TrimSpace(req.EventLabel)

	if err := validateMatch(home, away, req.MatchDate, s.now(), false); err != nil {
		return nil, err
	}
	if err := validateMatchMeta(level, eventLabel); err != nil {
		return nil, err
	}

	match := &model.Match{
		HomeTeam:        home,
		AwayTeam:        away,
		MatchDate:       req.MatchDate,
		ImportanceLevel: level,
		EventLabel:      eventLabel,
	}

	err := s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.matches.Create(ctx, match); err != nil {
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionCreate,
			Entity:   EntityMatch,
			EntityID: match.ID,
			Success:  true,
		})
	})
	if err != nil {
		return nil, mapMatchError(err)
	}
	if s.notifier != nil {
		s.notifier.OnMatchCreated(match)
	}
	return match, nil
}

// Get возвращает матч по идентификатору.
func (s *MatchService) Get(ctx context.Context, id uint) (*model.Match, error) {
	match, err := s.matches.GetByID(ctx, id)
	if err != nil {
		return nil, mapMatchError(err)
	}
	return match, nil
}

// List возвращает страницу матчей.
func (s *MatchService) List(ctx context.Context, f dto.MatchFilter) (dto.MatchListResponse, error) {
	f.Normalize()

	items, total, err := s.matches.List(ctx, repository.MatchQuery{
		ListOptions:     repository.ListOptions{Limit: f.Limit, Offset: f.Offset()},
		Team:            strings.TrimSpace(f.Team),
		DateFrom:        f.DateFrom,
		DateTo:          f.DateTo,
		OnlyUpcoming:    f.OnlyUpcoming,
		OnlyFinished:    f.OnlyFinished,
		ImportanceLevel: f.ImportanceLevel,
	})
	if err != nil {
		return dto.MatchListResponse{}, err
	}
	return dto.NewMatchListResponse(items, total, f), nil
}

// Update изменяет матч и фиксирует событие в журнале.
func (s *MatchService) Update(ctx context.Context, id uint, req dto.UpdateMatchRequest, actor dto.Actor) (*model.Match, error) {
	home := strings.TrimSpace(req.HomeTeam)
	away := strings.TrimSpace(req.AwayTeam)
	eventLabel := strings.TrimSpace(req.EventLabel)

	var updated *model.Match
	err := s.tx.WithTx(ctx, func(ctx context.Context) error {
		existing, err := s.matches.GetByID(ctx, id)
		if err != nil {
			return err
		}

		// Корректировать уже прошедший матч (опечатка в названии) разрешено,
		// а переносить матч в прошлое — нет.
		allowPast := existing.MatchDate.Before(s.now())
		if err := validateMatch(home, away, req.MatchDate, s.now(), allowPast); err != nil {
			return err
		}

		level := req.ImportanceLevel
		if level == 0 {
			level = model.NormalizeMatchLevel(existing.ImportanceLevel)
		}
		if err := validateMatchMeta(level, eventLabel); err != nil {
			return err
		}

		existing.HomeTeam = home
		existing.AwayTeam = away
		existing.MatchDate = req.MatchDate
		existing.ImportanceLevel = level
		existing.EventLabel = eventLabel

		if err := s.matches.Update(ctx, existing); err != nil {
			return err
		}
		updated = existing

		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionUpdate,
			Entity:   EntityMatch,
			EntityID: existing.ID,
			Success:  true,
		})
	})
	if err != nil {
		return nil, mapMatchError(err)
	}
	return updated, nil
}

// Delete удаляет матч и фиксирует событие в журнале.
func (s *MatchService) Delete(ctx context.Context, id uint, actor dto.Actor) error {
	err := s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.matches.Delete(ctx, id); err != nil {
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionDelete,
			Entity:   EntityMatch,
			EntityID: id,
			Success:  true,
		})
	})
	if err != nil {
		return mapMatchError(err)
	}
	if s.notifier != nil {
		s.notifier.OnMatchDeleted(id)
	}
	return nil
}

func validateMatchMeta(level int, eventLabel string) error {
	if !model.IsValidMatchLevel(level) {
		return apperrors.ErrInvalidInput.WithDetails("уровень важности матча АПЛ должен быть от 1 до 3")
	}
	if len([]rune(eventLabel)) > 150 {
		return apperrors.ErrInvalidInput.WithDetails("пометка события не должна превышать 150 символов")
	}
	return nil
}

// validateMatch проверяет бизнес-правила матча.
func validateMatch(home, away string, date time.Time, now time.Time, allowPast bool) error {
	if home == "" || away == "" {
		return apperrors.ErrInvalidInput.WithDetails("домашняя и гостевая команды обязательны")
	}
	if len([]rune(home)) > 100 || len([]rune(away)) > 100 {
		return apperrors.ErrInvalidInput.WithDetails("название команды не должно превышать 100 символов")
	}
	if strings.EqualFold(home, away) {
		return apperrors.ErrSameTeams
	}
	if date.IsZero() {
		return apperrors.ErrInvalidInput.WithDetails("дата матча обязательна")
	}
	if !allowPast && date.Before(now) {
		return apperrors.ErrInvalidDate
	}
	return nil
}

// mapMatchError переводит ошибки хранилища в прикладные ошибки.
func mapMatchError(err error) error {
	switch {
	case err == nil:
		return nil
	case stderrors.Is(err, repository.ErrNotFound):
		return apperrors.ErrMatchNotFound
	default:
		return err
	}
}
