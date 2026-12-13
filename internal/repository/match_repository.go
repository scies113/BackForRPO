package repository

import (
	"context"
	"time"

	"BackendFootball/internal/model"

	"gorm.io/gorm"
)

type matchRepository struct {
	db *gorm.DB
}

// NewMatchRepository создаёт репозиторий матчей.
func NewMatchRepository(db *gorm.DB) MatchRepository {
	return &matchRepository{db: db}
}

// Create сохраняет матч.
func (r *matchRepository) Create(ctx context.Context, match *model.Match) error {
	return mapError(Conn(ctx, r.db).Create(match).Error)
}

// GetByID возвращает матч вместе с прогнозом.
func (r *matchRepository) GetByID(ctx context.Context, id uint) (*model.Match, error) {
	var match model.Match
	if err := Conn(ctx, r.db).Preload("Prediction").First(&match, id).Error; err != nil {
		return nil, mapError(err)
	}
	return &match, nil
}

// List возвращает страницу матчей и общее количество подходящих записей.
func (r *matchRepository) List(ctx context.Context, q MatchQuery) ([]model.Match, int64, error) {
	now := time.Now()
	build := func() *gorm.DB {
		db := Conn(ctx, r.db).Model(&model.Match{})
		if q.Team != "" {
			db = db.Where("home_team = ? OR away_team = ?", q.Team, q.Team)
		}
		if q.DateFrom != nil {
			db = db.Where("match_date >= ?", *q.DateFrom)
		}
		if q.DateTo != nil {
			db = db.Where("match_date <= ?", *q.DateTo)
		}
		if q.OnlyUpcoming {
			db = db.Where("match_date >= ?", now)
		}
		if q.OnlyFinished {
			db = db.Where("match_date < ?", now)
		}
		if q.ImportanceLevel > 0 {
			db = db.Where("importance_level = ?", q.ImportanceLevel)
		}
		return db
	}

	var total int64
	if err := build().Count(&total).Error; err != nil {
		return nil, 0, mapError(err)
	}

	orderExpr := "match_date ASC, id ASC"
	switch {
	case q.SortByPriority && q.OnlyFinished:
		orderExpr = "match_date DESC, importance_level DESC, id DESC"
	case q.SortByPriority:
		orderExpr = "importance_level DESC, match_date ASC, id ASC"
	case q.OnlyFinished:
		orderExpr = "match_date DESC, id DESC"
	}

	var items []model.Match
	err := build().
		Preload("Prediction").
		Order(orderExpr).
		Limit(q.Limit).
		Offset(q.Offset).
		Find(&items).Error
	if err != nil {
		return nil, 0, mapError(err)
	}
	return items, total, nil
}

// Update сохраняет изменения матча.
func (r *matchRepository) Update(ctx context.Context, match *model.Match) error {
	return mapError(Conn(ctx, r.db).Save(match).Error)
}

// Delete выполняет мягкое удаление матча.
func (r *matchRepository) Delete(ctx context.Context, id uint) error {
	res := Conn(ctx, r.db).Delete(&model.Match{}, id)
	if res.Error != nil {
		return mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return ErrNotFound
	}
	return nil
}
