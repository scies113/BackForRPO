package repository

import (
	"context"

	"BackendFootball/internal/model"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

type predictionRepository struct {
	db *gorm.DB
}

// NewPredictionRepository создаёт репозиторий прогнозов.
func NewPredictionRepository(db *gorm.DB) PredictionRepository {
	return &predictionRepository{db: db}
}

// GetByMatchID находит прогноз по идентификатору матча.
func (r *predictionRepository) GetByMatchID(ctx context.Context, matchID uint) (*model.Prediction, error) {
	var prediction model.Prediction
	if err := Conn(ctx, r.db).Where("match_id = ?", matchID).First(&prediction).Error; err != nil {
		return nil, mapError(err)
	}
	return &prediction, nil
}

// Upsert вставляет прогноз, если его ещё нет.
//
// Раньше проверка «есть ли прогноз» и вставка были раздельными операциями:
// два одновременных запроса проходили проверку и второй падал на уникальном
// индексе с 500. Теперь вставка идемпотентна: конфликт не является ошибкой,
// а сигнализирует, что прогноз уже создан параллельным запросом.
func (r *predictionRepository) Upsert(ctx context.Context, prediction *model.Prediction) error {
	res := Conn(ctx, r.db).
		Clauses(clause.OnConflict{Columns: []clause.Column{{Name: "match_id"}}, DoNothing: true}).
		Create(prediction)
	if res.Error != nil {
		return mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return ErrDuplicate
	}
	return nil
}
