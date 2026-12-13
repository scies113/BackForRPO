package service

import (
	"context"
	"time"

	"BackendFootball/internal/dto"
	"BackendFootball/internal/logger"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

// Действия, фиксируемые в журнале аудита.
const (
	ActionCreate       = "CREATE"
	ActionUpdate       = "UPDATE"
	ActionDelete       = "DELETE"
	ActionLogin        = "LOGIN"
	ActionLoginFailed  = "LOGIN_FAILED"
	ActionLogout       = "LOGOUT"
	ActionPredict      = "PREDICT"
	ActionAccessDenied = "ACCESS_DENIED"
	ActionSync         = "SYNC"
)

// Сущности, над которыми выполняются действия.
const (
	EntityMatch      = "Match"
	EntityUser       = "User"
	EntityPrediction = "Prediction"
	EntityNews       = "News"
)

// AuditEntry — описание события для журнала.
type AuditEntry struct {
	Actor    dto.Actor
	Action   string
	Entity   string
	EntityID uint
	Detail   string
	Success  bool
}

// AuditService отвечает за запись и чтение журнала действий.
type AuditService struct {
	repo repository.AuditRepository
	now  func() time.Time
}

// NewAuditService создаёт сервис аудита.
func NewAuditService(repo repository.AuditRepository) *AuditService {
	return &AuditService{repo: repo, now: time.Now}
}

// Log записывает событие.
//
// Ошибка записи возвращается вызывающему: аудит вызывается внутри транзакции
// бизнес-операции, и если журнал недоступен, операция не должна считаться
// успешной (fail-closed). Иначе журнал перестаёт быть доказательством.
func (s *AuditService) Log(ctx context.Context, e AuditEntry) error {
	entry := &model.AuditLog{
		UserID:    e.Actor.ID,
		UserName:  e.Actor.Username,
		Action:    e.Action,
		Entity:    e.Entity,
		EntityID:  e.EntityID,
		Detail:    truncate(e.Detail, 255),
		Success:   e.Success,
		IP:        truncate(e.Actor.IP, 64),
		UserAgent: truncate(e.Actor.UserAgent, 255),
		RequestID: truncate(e.Actor.RequestID, 64),
		Timestamp: s.now(),
	}
	if err := s.repo.Create(ctx, entry); err != nil {
		logger.Error("не удалось записать запись аудита",
			"error", err,
			"action", e.Action,
			"entity", e.Entity,
			"entity_id", e.EntityID,
		)
		return err
	}
	return nil
}

// LogSafe записывает событие, не прерывая основной сценарий при ошибке.
// Используется там, где журналирование не должно мешать ответу клиенту
// (например, фиксация неудачного входа).
func (s *AuditService) LogSafe(ctx context.Context, e AuditEntry) {
	if err := s.Log(ctx, e); err != nil {
		logger.Warn("запись аудита пропущена", "action", e.Action, "error", err)
	}
}

// RecordAccessDenied фиксирует отказ в доступе к эндпоинту.
// Реализует интерфейс middleware.DenialRecorder.
func (s *AuditService) RecordAccessDenied(ctx context.Context, actor dto.Actor, path string) {
	s.LogSafe(ctx, AuditEntry{
		Actor:   actor,
		Action:  ActionAccessDenied,
		Entity:  "Endpoint",
		Detail:  path,
		Success: false,
	})
}

// List возвращает страницу журнала с фильтрацией.
func (s *AuditService) List(ctx context.Context, f dto.AuditFilter) (dto.AuditListResponse, error) {
	f.Normalize()

	items, total, err := s.repo.List(ctx, repository.AuditQuery{
		ListOptions: repository.ListOptions{Limit: f.Limit, Offset: f.Offset()},
		UserID:      f.UserID,
		Action:      f.Action,
		DateFrom:    f.DateFrom,
		DateTo:      f.DateTo,
	})
	if err != nil {
		return dto.AuditListResponse{}, err
	}

	data := make([]dto.AuditLogResponse, 0, len(items))
	for _, item := range items {
		data = append(data, dto.AuditLogResponse{
			ID:        item.ID,
			UserID:    item.UserID,
			UserName:  item.UserName,
			Action:    item.Action,
			Entity:    item.Entity,
			EntityID:  item.EntityID,
			Detail:    item.Detail,
			Success:   item.Success,
			IP:        item.IP,
			UserAgent: item.UserAgent,
			RequestID: item.RequestID,
			Timestamp: item.Timestamp,
		})
	}

	totalPages := 0
	if f.Limit > 0 {
		totalPages = int(total) / f.Limit
		if int(total)%f.Limit != 0 {
			totalPages++
		}
	}

	return dto.AuditListResponse{
		Data: data,
		Pagination: dto.Pagination{
			Page:       f.Page,
			Limit:      f.Limit,
			Total:      total,
			TotalPages: totalPages,
		},
	}, nil
}

// truncate обрезает строку до maxRunes символов (защита от переполнения колонок).
func truncate(s string, maxRunes int) string {
	runes := []rune(s)
	if len(runes) <= maxRunes {
		return s
	}
	return string(runes[:maxRunes])
}
