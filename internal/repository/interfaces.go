package repository

import (
	"context"
	"time"

	"BackendFootball/internal/model"
)

// ListOptions — параметры постраничной выборки сущностей.
type ListOptions struct {
	Limit  int
	Offset int
}

// MatchQuery — фильтр выборки матчей.
type MatchQuery struct {
	ListOptions
	Team         string
	DateFrom     *time.Time
	DateTo       *time.Time
	OnlyUpcoming bool
}

// AuditQuery — фильтр выборки журнала аудита.
type AuditQuery struct {
	ListOptions
	UserID   uint
	Action   string
	DateFrom *time.Time
	DateTo   *time.Time
}

// NewsQuery — фильтр выборки новостей АПЛ.
type NewsQuery struct {
	ListOptions
	Team   string
	Tag    string
	Search string
}

// MatchRepository — хранилище матчей.
type MatchRepository interface {
	Create(ctx context.Context, match *model.Match) error
	GetByID(ctx context.Context, id uint) (*model.Match, error)
	List(ctx context.Context, q MatchQuery) ([]model.Match, int64, error)
	Update(ctx context.Context, match *model.Match) error
	Delete(ctx context.Context, id uint) error
}

// UserRepository — хранилище пользователей и ролей.
type UserRepository interface {
	Create(ctx context.Context, user *model.User) error
	GetByEmail(ctx context.Context, email string) (*model.User, error)
	GetByID(ctx context.Context, id uint) (*model.User, error)
	RoleByName(ctx context.Context, name string) (*model.Role, error)
}

// PredictionRepository — хранилище прогнозов.
type PredictionRepository interface {
	GetByMatchID(ctx context.Context, matchID uint) (*model.Prediction, error)
	// Upsert вставляет прогноз или возвращает ошибку ErrDuplicate,
	// если прогноз для матча уже создан параллельным запросом.
	Upsert(ctx context.Context, prediction *model.Prediction) error
}

// AuditRepository — хранилище журнала аудита.
type AuditRepository interface {
	Create(ctx context.Context, entry *model.AuditLog) error
	List(ctx context.Context, q AuditQuery) ([]model.AuditLog, int64, error)
}

// SessionRepository — хранилище серверных сессий.
type SessionRepository interface {
	Create(ctx context.Context, session *model.Session) error
	GetByTokenID(ctx context.Context, tokenID string) (*model.Session, error)
	Revoke(ctx context.Context, tokenID string, at time.Time) error
	RevokeAllForUser(ctx context.Context, userID uint, at time.Time) error
}

// NewsRepository — хранилище новостей АПЛ.
type NewsRepository interface {
	Create(ctx context.Context, item *model.News) error
	// CreateBatchIgnoreConflict вставляет новости с ON CONFLICT (url) DO NOTHING
	// и возвращает только фактически вставленные записи.
	CreateBatchIgnoreConflict(ctx context.Context, items []model.News) ([]model.News, error)
	GetByID(ctx context.Context, id uint) (*model.News, error)
	List(ctx context.Context, q NewsQuery) ([]model.News, int64, error)
	ListByTeams(ctx context.Context, teams []string, limit int) ([]model.News, error)
	SetPinned(ctx context.Context, id uint, pinned bool) (*model.News, error)
	Delete(ctx context.Context, id uint) error
	Count(ctx context.Context) (int64, error)
}
