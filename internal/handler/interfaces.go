package handler

import (
	"context"

	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
)

// AuthService — контракт сервиса аутентификации, необходимый HTTP-слою.
//
// Интерфейсы объявлены на стороне потребителя (handler), а не производителя:
// так HTTP-слой зависит только от того, что реально использует, и в тестах
// подменяется простой заглушкой без БД и JWT.
type AuthService interface {
	Register(ctx context.Context, req dto.RegisterRequest, actor dto.Actor) (*dto.AuthResponse, error)
	CreateUser(ctx context.Context, req dto.AdminRegisterRequest, actor dto.Actor) (*dto.UserResponse, error)
	Login(ctx context.Context, req dto.LoginRequest, actor dto.Actor) (*dto.AuthResponse, error)
	Logout(ctx context.Context, tokenID string, actor dto.Actor) error
	Me(ctx context.Context, userID uint) (*dto.UserResponse, error)
}

// MatchService — контракт сервиса матчей.
type MatchService interface {
	Create(ctx context.Context, req dto.CreateMatchRequest, actor dto.Actor) (*model.Match, error)
	Get(ctx context.Context, id uint) (*model.Match, error)
	List(ctx context.Context, f dto.MatchFilter) (dto.MatchListResponse, error)
	Update(ctx context.Context, id uint, req dto.UpdateMatchRequest, actor dto.Actor) (*model.Match, error)
	Delete(ctx context.Context, id uint, actor dto.Actor) error
}

// PredictService — контракт сервиса прогнозов.
type PredictService interface {
	Get(ctx context.Context, matchID uint, actor dto.Actor) (*model.Prediction, error)
}

type PredictionAnalysisService interface {
	Lineups(ctx context.Context, matchID uint, actor dto.Actor) (dto.AnalysisLineups, error)
	Compare(ctx context.Context, matchID uint, req dto.AnalysisRequest, actor dto.Actor) (dto.AnalysisComparison, error)
}

// AuditService — контракт сервиса журнала аудита.
type AuditService interface {
	List(ctx context.Context, f dto.AuditFilter) (dto.AuditListResponse, error)
}

// TelegramService — контракт сервиса Telegram-бота и приоритетных уведомлений АПЛ.
type TelegramService interface {
	Status(ctx context.Context, actor dto.Actor) (dto.TelegramStatusResponse, error)
	CreateLinkToken(ctx context.Context, actor dto.Actor) (dto.TelegramLinkTokenResponse, error)
	SendPriorityDigest(ctx context.Context, force bool, actor dto.Actor) (dto.TelegramBroadcastResponse, error)
	AnnounceMatch(ctx context.Context, matchID uint, actor dto.Actor) (dto.TelegramBroadcastResponse, error)
}

// NewsService — контракт сервиса новостного агрегатора АПЛ.
type NewsService interface {
	List(ctx context.Context, f dto.NewsFilter) (dto.NewsListResponse, error)
	Get(ctx context.Context, id uint) (*model.News, error)
	ListForMatch(ctx context.Context, matchID uint, limit int) ([]model.News, error)
	CreateManual(ctx context.Context, req dto.CreateNewsRequest, actor dto.Actor) (*model.News, error)
	SetPin(ctx context.Context, id uint, pinned *bool, actor dto.Actor) (*model.News, error)
	Delete(ctx context.Context, id uint, actor dto.Actor) error
	SyncNow(ctx context.Context, actor dto.Actor) (dto.NewsSyncResponse, []model.News, error)
}
