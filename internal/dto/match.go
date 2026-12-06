// Package dto содержит структуры запросов и ответов HTTP-слоя.
//
// DTO отделены от gorm-моделей намеренно: клиент не должен иметь возможности
// записать в БД поля, которые ему не принадлежат (ID, deleted_at, created_at и т.п.).
// Это устраняет mass-assignment и одновременно даёт декларативную валидацию.
package dto

import (
	"time"

	"BackendFootball/internal/model"
)

// CreateMatchRequest — тело запроса на создание матча.
type CreateMatchRequest struct {
	HomeTeam  string    `json:"home_team" binding:"required,min=2,max=100"`
	AwayTeam  string    `json:"away_team" binding:"required,min=2,max=100"`
	MatchDate time.Time `json:"match_date" binding:"required"`
}

// UpdateMatchRequest — тело запроса на обновление матча.
type UpdateMatchRequest struct {
	HomeTeam  string    `json:"home_team" binding:"required,min=2,max=100"`
	AwayTeam  string    `json:"away_team" binding:"required,min=2,max=100"`
	MatchDate time.Time `json:"match_date" binding:"required"`
}

// MatchFilter — параметры выборки списка матчей.
type MatchFilter struct {
	Page         int
	Limit        int
	Team         string
	DateFrom     *time.Time
	DateTo       *time.Time
	OnlyUpcoming bool
}

// Normalize приводит фильтр к допустимым границам.
func (f *MatchFilter) Normalize() {
	if f.Page <= 0 {
		f.Page = 1
	}
	if f.Limit <= 0 {
		f.Limit = 20
	}
	if f.Limit > 100 {
		f.Limit = 100
	}
}

// Offset возвращает смещение для SQL OFFSET.
func (f MatchFilter) Offset() int { return (f.Page - 1) * f.Limit }

// Pagination — метаданные постраничной выдачи.
type Pagination struct {
	Page       int   `json:"page"`
	Limit      int   `json:"limit"`
	Total      int64 `json:"total"`
	TotalPages int   `json:"total_pages"`
}

// MatchResponse — представление матча в API.
type MatchResponse struct {
	ID         uint                `json:"id"`
	HomeTeam   string              `json:"home_team"`
	AwayTeam   string              `json:"away_team"`
	MatchDate  time.Time           `json:"match_date"`
	CreatedAt  time.Time           `json:"created_at"`
	Prediction *PredictionResponse `json:"prediction,omitempty"`
}

// PredictionResponse — представление прогноза в API.
type PredictionResponse struct {
	MatchID     uint      `json:"match_id"`
	HomeWinProb float32   `json:"home_win_prob"`
	DrawProb    float32   `json:"draw_prob"`
	AwayWinProb float32   `json:"away_win_prob"`
	IsAccurate  bool      `json:"is_accurate"`
	CreatedAt   time.Time `json:"created_at"`
}

// MatchListResponse — страница списка матчей.
type MatchListResponse struct {
	Data       []MatchResponse `json:"data"`
	Pagination Pagination      `json:"pagination"`
}

// NewMatchResponse собирает представление матча из доменной модели.
func NewMatchResponse(m *model.Match) MatchResponse {
	if m == nil {
		return MatchResponse{}
	}
	resp := MatchResponse{
		ID:        m.ID,
		HomeTeam:  m.HomeTeam,
		AwayTeam:  m.AwayTeam,
		MatchDate: m.MatchDate,
		CreatedAt: m.CreatedAt,
	}
	if m.Prediction != nil {
		resp.Prediction = &PredictionResponse{
			MatchID:     m.Prediction.MatchID,
			HomeWinProb: m.Prediction.HomeWinProb,
			DrawProb:    m.Prediction.DrawProb,
			AwayWinProb: m.Prediction.AwayWinProb,
			IsAccurate:  m.Prediction.IsAccurate,
			CreatedAt:   m.Prediction.CreatedAt,
		}
	}
	return resp
}

// NewMatchListResponse собирает страницу матчей.
func NewMatchListResponse(items []model.Match, total int64, f MatchFilter) MatchListResponse {
	data := make([]MatchResponse, 0, len(items))
	for i := range items {
		data = append(data, NewMatchResponse(&items[i]))
	}
	totalPages := 0
	if f.Limit > 0 {
		totalPages = int(total) / f.Limit
		if int(total)%f.Limit != 0 {
			totalPages++
		}
	}
	return MatchListResponse{
		Data: data,
		Pagination: Pagination{
			Page:       f.Page,
			Limit:      f.Limit,
			Total:      total,
			TotalPages: totalPages,
		},
	}
}

// PredictionResultResponse — ответ модуля ИИ.
type PredictionResultResponse struct {
	MatchID      uint               `json:"match_id"`
	Prediction   PredictionResponse `json:"prediction"`
	ModelVersion string             `json:"model_version"`
	GeneratedAt  time.Time          `json:"generated_at"`
}
