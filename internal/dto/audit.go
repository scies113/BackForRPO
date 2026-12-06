package dto

import "time"

// AuditFilter — параметры выборки журнала аудита.
type AuditFilter struct {
	UserID   uint
	Action   string
	DateFrom *time.Time
	DateTo   *time.Time
	Page     int
	Limit    int
}

// Normalize приводит фильтр к допустимым границам.
func (f *AuditFilter) Normalize() {
	if f.Page <= 0 {
		f.Page = 1
	}
	if f.Limit <= 0 {
		f.Limit = 50
	}
	if f.Limit > 200 {
		f.Limit = 200
	}
}

// Offset возвращает смещение для SQL OFFSET.
func (f AuditFilter) Offset() int { return (f.Page - 1) * f.Limit }

// AuditLogResponse — запись журнала аудита в API.
type AuditLogResponse struct {
	ID        uint      `json:"id"`
	UserID    uint      `json:"user_id"`
	UserName  string    `json:"user_name"`
	Action    string    `json:"action"`
	Entity    string    `json:"entity_type"`
	EntityID  uint      `json:"entity_id"`
	Detail    string    `json:"detail"`
	Success   bool      `json:"success"`
	IP        string    `json:"ip"`
	UserAgent string    `json:"user_agent"`
	RequestID string    `json:"request_id"`
	Timestamp time.Time `json:"timestamp"`
}

// AuditListResponse — страница журнала аудита.
type AuditListResponse struct {
	Data       []AuditLogResponse `json:"data"`
	Pagination Pagination         `json:"pagination"`
}
