package model

import (
	"database/sql/driver"
	"encoding/json"
	"fmt"
	"time"
)

// StringSlice хранит строковый массив в колонке PostgreSQL JSONB.
// Пустой или nil-срез всегда сериализуется в JSON-массив `[]`, а не в `null`.
type StringSlice []string

// Value реализует driver.Valuer для записи в PostgreSQL JSONB.
func (s StringSlice) Value() (driver.Value, error) {
	if len(s) == 0 {
		return "[]", nil
	}
	b, err := json.Marshal([]string(s))
	if err != nil {
		return nil, err
	}
	return string(b), nil
}

// Scan реализует sql.Scanner для чтения из PostgreSQL JSONB.
func (s *StringSlice) Scan(src any) error {
	if src == nil {
		*s = StringSlice{}
		return nil
	}
	var raw []byte
	switch v := src.(type) {
	case []byte:
		raw = v
	case string:
		raw = []byte(v)
	default:
		return fmt.Errorf("StringSlice.Scan: неподдерживаемый тип %T", src)
	}
	if len(raw) == 0 {
		*s = StringSlice{}
		return nil
	}
	var out []string
	if err := json.Unmarshal(raw, &out); err != nil {
		return err
	}
	if out == nil {
		out = []string{}
	}
	*s = StringSlice(out)
	return nil
}

// News — новость или аналитическая заметка об АПЛ.
type News struct {
	ID          uint        `gorm:"primaryKey" json:"id"`
	Title       string      `gorm:"type:text;not null" json:"title"`
	Summary     string      `gorm:"type:text;not null" json:"summary"`
	URL         *string     `gorm:"type:text;uniqueIndex:uni_news_url" json:"url,omitempty"`
	ImageURL    string      `gorm:"type:text;not null;default:''" json:"image_url"`
	Source      string      `gorm:"size:100;not null" json:"source"`
	PublishedAt time.Time   `gorm:"not null" json:"published_at"`
	Teams       StringSlice `gorm:"type:jsonb;not null;default:'[]'" json:"teams"`
	Tags        StringSlice `gorm:"type:jsonb;not null;default:'[]'" json:"tags"`
	// Внимание: без тега default на bool — GORM пропускает нулевые значения при
	// наличии default, из-за чего открепление (is_pinned=false) могло бы игнорироваться.
	IsPinned  bool      `gorm:"not null" json:"is_pinned"`
	IsManual  bool      `gorm:"not null" json:"is_manual"`
	CreatedBy *uint     `gorm:"index" json:"created_by,omitempty"`
	CreatedAt time.Time `gorm:"autoCreateTime" json:"created_at"`
}

// TableName задаёт имя таблицы в PostgreSQL.
func (News) TableName() string { return "news" }
