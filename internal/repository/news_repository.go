package repository

import (
	"context"
	"encoding/json"
	"strings"

	"BackendFootball/internal/model"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

type newsRepository struct {
	db *gorm.DB
}

// NewNewsRepository создаёт репозиторий новостей.
func NewNewsRepository(db *gorm.DB) NewsRepository {
	return &newsRepository{db: db}
}

// Create сохраняет одну новость.
func (r *newsRepository) Create(ctx context.Context, item *model.News) error {
	return mapError(Conn(ctx, r.db).Create(item).Error)
}

// CreateBatchIgnoreConflict вставляет пачку новостей с ON CONFLICT (url) DO NOTHING
// и возвращает только фактически вставленные записи.
func (r *newsRepository) CreateBatchIgnoreConflict(ctx context.Context, items []model.News) ([]model.News, error) {
	if len(items) == 0 {
		return nil, nil
	}

	inserted := make([]model.News, 0, len(items))
	db := Conn(ctx, r.db)
	for i := range items {
		item := items[i]
		res := db.
			Clauses(clause.OnConflict{
				Columns:   []clause.Column{{Name: "url"}},
				DoNothing: true,
			}).
			Create(&item)
		if res.Error != nil {
			return nil, mapError(res.Error)
		}
		if res.RowsAffected > 0 {
			inserted = append(inserted, item)
		}
	}
	return inserted, nil
}

// GetByID возвращает новость по идентификатору.
func (r *newsRepository) GetByID(ctx context.Context, id uint) (*model.News, error) {
	var item model.News
	if err := Conn(ctx, r.db).First(&item, id).Error; err != nil {
		return nil, mapError(err)
	}
	return &item, nil
}

// List возвращает страницу новостей и общее количество подходящих записей.
// Закреплённые новости всегда идут первыми, далее — по дате публикации (свежие сверху).
func (r *newsRepository) List(ctx context.Context, q NewsQuery) ([]model.News, int64, error) {
	build := func() (*gorm.DB, error) {
		db := Conn(ctx, r.db).Model(&model.News{})
		if q.Team != "" {
			raw, err := jsonArraySingle(q.Team)
			if err != nil {
				return nil, err
			}
			db = db.Where("teams @> ?::jsonb", raw)
		}
		if q.Tag != "" {
			raw, err := jsonArraySingle(q.Tag)
			if err != nil {
				return nil, err
			}
			db = db.Where("tags @> ?::jsonb", raw)
		}
		if q.Search != "" {
			pattern := "%" + escapeLikePattern(q.Search) + "%"
			db = db.Where("(title ILIKE ? ESCAPE '\\' OR summary ILIKE ? ESCAPE '\\')", pattern, pattern)
		}
		return db, nil
	}

	countQuery, err := build()
	if err != nil {
		return nil, 0, err
	}
	var total int64
	if err := countQuery.Count(&total).Error; err != nil {
		return nil, 0, mapError(err)
	}

	listQuery, err := build()
	if err != nil {
		return nil, 0, err
	}
	var items []model.News
	err = listQuery.
		Order("is_pinned DESC, published_at DESC, id DESC").
		Limit(q.Limit).
		Offset(q.Offset).
		Find(&items).Error
	if err != nil {
		return nil, 0, mapError(err)
	}
	return items, total, nil
}

// ListByTeams возвращает последние новости, в которых упоминается хотя бы одна из переданных команд.
func (r *newsRepository) ListByTeams(ctx context.Context, teams []string, limit int) ([]model.News, error) {
	seen := make(map[string]struct{}, len(teams))
	conds := make([]string, 0, len(teams))
	args := make([]any, 0, len(teams))

	for _, t := range teams {
		t = strings.TrimSpace(t)
		if t == "" {
			continue
		}
		if _, dup := seen[t]; dup {
			continue
		}
		seen[t] = struct{}{}
		raw, err := jsonArraySingle(t)
		if err != nil {
			return nil, err
		}
		conds = append(conds, "teams @> ?::jsonb")
		args = append(args, raw)
	}
	if len(conds) == 0 {
		return []model.News{}, nil
	}
	if limit <= 0 {
		limit = 8
	}

	var items []model.News
	err := Conn(ctx, r.db).
		Model(&model.News{}).
		Where("("+strings.Join(conds, " OR ")+")", args...).
		Order("is_pinned DESC, published_at DESC, id DESC").
		Limit(limit).
		Find(&items).Error
	if err != nil {
		return nil, mapError(err)
	}
	return items, nil
}

// SetPinned обновляет флаг закрепления новости и возвращает обновлённую запись.
func (r *newsRepository) SetPinned(ctx context.Context, id uint, pinned bool) (*model.News, error) {
	res := Conn(ctx, r.db).
		Model(&model.News{}).
		Where("id = ?", id).
		Update("is_pinned", pinned)
	if res.Error != nil {
		return nil, mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return nil, ErrNotFound
	}
	return r.GetByID(ctx, id)
}

// Delete удаляет новость по идентификатору.
func (r *newsRepository) Delete(ctx context.Context, id uint) error {
	res := Conn(ctx, r.db).Delete(&model.News{}, id)
	if res.Error != nil {
		return mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return ErrNotFound
	}
	return nil
}

// Count возвращает общее количество новостей в таблице.
func (r *newsRepository) Count(ctx context.Context) (int64, error) {
	var total int64
	if err := Conn(ctx, r.db).Model(&model.News{}).Count(&total).Error; err != nil {
		return 0, mapError(err)
	}
	return total, nil
}

func jsonArraySingle(v string) (string, error) {
	b, err := json.Marshal([]string{v})
	if err != nil {
		return "", err
	}
	return string(b), nil
}

func escapeLikePattern(s string) string {
	r := strings.NewReplacer(
		`\`, `\\`,
		`%`, `\%`,
		`_`, `\_`,
	)
	return r.Replace(s)
}
