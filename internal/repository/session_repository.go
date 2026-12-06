package repository

import (
	"context"
	"time"

	"BackendFootball/internal/model"

	"gorm.io/gorm"
)

type sessionRepository struct {
	db *gorm.DB
}

// NewSessionRepository создаёт репозиторий серверных сессий.
func NewSessionRepository(db *gorm.DB) SessionRepository {
	return &sessionRepository{db: db}
}

// Create сохраняет сессию.
func (r *sessionRepository) Create(ctx context.Context, session *model.Session) error {
	return mapError(Conn(ctx, r.db).Create(session).Error)
}

// GetByTokenID находит сессию по идентификатору токена (claim jti).
func (r *sessionRepository) GetByTokenID(ctx context.Context, tokenID string) (*model.Session, error) {
	var session model.Session
	if err := Conn(ctx, r.db).Where("token_id = ?", tokenID).First(&session).Error; err != nil {
		return nil, mapError(err)
	}
	return &session, nil
}

// Revoke помечает сессию отозванной.
func (r *sessionRepository) Revoke(ctx context.Context, tokenID string, at time.Time) error {
	res := Conn(ctx, r.db).
		Model(&model.Session{}).
		Where("token_id = ? AND revoked_at IS NULL", tokenID).
		Update("revoked_at", at)
	if res.Error != nil {
		return mapError(res.Error)
	}
	return nil
}

// RevokeAllForUser отзывает все активные сессии пользователя
// (используется при смене пароля и принудительном разлогине).
func (r *sessionRepository) RevokeAllForUser(ctx context.Context, userID uint, at time.Time) error {
	err := Conn(ctx, r.db).
		Model(&model.Session{}).
		Where("user_id = ? AND revoked_at IS NULL", userID).
		Update("revoked_at", at).Error
	return mapError(err)
}
