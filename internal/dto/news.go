package dto

import (
	"time"

	"BackendFootball/internal/model"
)

// CreateNewsRequest — тело запроса на ручное добавление аналитической заметки.
type CreateNewsRequest struct {
	Title       string     `json:"title" binding:"required,min=3,max=300"`
	Summary     string     `json:"summary" binding:"required,min=3,max=4000"`
	URL         string     `json:"url" binding:"omitempty,max=1000"`
	ImageURL    string     `json:"image_url" binding:"omitempty,max=1000"`
	Source      string     `json:"source" binding:"omitempty,max=100"`
	PublishedAt *time.Time `json:"published_at"`
	Teams       []string   `json:"teams"`
	Tags        []string   `json:"tags"`
	IsPinned    bool       `json:"is_pinned"`
}

// PinNewsRequest — необязательное тело PATCH /api/news/:id/pin.
// Если is_pinned не передан, сервер переключает текущее состояние закрепления.
type PinNewsRequest struct {
	IsPinned *bool `json:"is_pinned"`
}

// NewsFilter — параметры выборки списка новостей.
type NewsFilter struct {
	Page   int
	Limit  int
	Team   string
	Tag    string
	Search string
}

// Normalize приводит фильтр к допустимым границам.
func (f *NewsFilter) Normalize() {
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
func (f NewsFilter) Offset() int { return (f.Page - 1) * f.Limit }

// NewsResponse — представление новости в API.
type NewsResponse struct {
	ID          uint      `json:"id"`
	Title       string    `json:"title"`
	Summary     string    `json:"summary"`
	URL         string    `json:"url,omitempty"`
	ImageURL    string    `json:"image_url,omitempty"`
	Source      string    `json:"source"`
	PublishedAt time.Time `json:"published_at"`
	Teams       []string  `json:"teams"`
	Tags        []string  `json:"tags"`
	IsPinned    bool      `json:"is_pinned"`
	IsManual    bool      `json:"is_manual"`
	CreatedBy   *uint     `json:"created_by,omitempty"`
	CreatedAt   time.Time `json:"created_at"`
}

// NewsListResponse — страница списка новостей.
type NewsListResponse struct {
	Data       []NewsResponse `json:"data"`
	Pagination Pagination     `json:"pagination"`
}

// NewsSyncResponse — результат ручной RSS-синхронизации.
type NewsSyncResponse struct {
	Added   int `json:"added"`
	Checked int `json:"checked"`
}

// NewNewsResponse собирает DTO новости из доменной модели.
func NewNewsResponse(n *model.News) NewsResponse {
	if n == nil {
		return NewsResponse{}
	}
	var link string
	if n.URL != nil {
		link = *n.URL
	}
	teams := make([]string, len(n.Teams))
	copy(teams, n.Teams)
	tags := make([]string, len(n.Tags))
	copy(tags, n.Tags)

	return NewsResponse{
		ID:          n.ID,
		Title:       n.Title,
		Summary:     n.Summary,
		URL:         link,
		ImageURL:    n.ImageURL,
		Source:      n.Source,
		PublishedAt: n.PublishedAt,
		Teams:       teams,
		Tags:        tags,
		IsPinned:    n.IsPinned,
		IsManual:    n.IsManual,
		CreatedBy:   n.CreatedBy,
		CreatedAt:   n.CreatedAt,
	}
}

// NewNewsListResponse собирает страницу новостей.
func NewNewsListResponse(items []model.News, total int64, f NewsFilter) NewsListResponse {
	data := make([]NewsResponse, 0, len(items))
	for i := range items {
		data = append(data, NewNewsResponse(&items[i]))
	}
	totalPages := 0
	if f.Limit > 0 {
		totalPages = int(total) / f.Limit
		if int(total)%f.Limit != 0 {
			totalPages++
		}
	}
	return NewsListResponse{
		Data: data,
		Pagination: Pagination{
			Page:       f.Page,
			Limit:      f.Limit,
			Total:      total,
			TotalPages: totalPages,
		},
	}
}
