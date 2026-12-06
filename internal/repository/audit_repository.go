package repository

import (
	"context"

	"BackendFootball/internal/model"

	"gorm.io/gorm"
)

type auditRepository struct {
	db *gorm.DB
}

// NewAuditRepository создаёт репозиторий журнала аудита.
func NewAuditRepository(db *gorm.DB) AuditRepository {
	return &auditRepository{db: db}
}

// Create сохраняет запись журнала.
func (r *auditRepository) Create(ctx context.Context, entry *model.AuditLog) error {
	return mapError(Conn(ctx, r.db).Create(entry).Error)
}

// List возвращает страницу записей журнала и общее количество.
func (r *auditRepository) List(ctx context.Context, q AuditQuery) ([]model.AuditLog, int64, error) {
	build := func() *gorm.DB {
		db := Conn(ctx, r.db).Model(&model.AuditLog{})
		if q.UserID > 0 {
			db = db.Where("user_id = ?", q.UserID)
		}
		if q.Action != "" {
			db = db.Where("action = ?", q.Action)
		}
		if q.DateFrom != nil {
			db = db.Where("timestamp >= ?", *q.DateFrom)
		}
		if q.DateTo != nil {
			db = db.Where("timestamp < ?", q.DateTo.AddDate(0, 0, 1))
		}
		return db
	}

	var total int64
	if err := build().Count(&total).Error; err != nil {
		return nil, 0, mapError(err)
	}

	var items []model.AuditLog
	err := build().
		Order("timestamp DESC, id DESC").
		Limit(q.Limit).
		Offset(q.Offset).
		Find(&items).Error
	if err != nil {
		return nil, 0, mapError(err)
	}
	return items, total, nil
}
