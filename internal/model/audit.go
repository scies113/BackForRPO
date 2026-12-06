package model

import (
	"time"

	"gorm.io/gorm"
)

// AuditLog — запись журнала действий (ГОСТ Р ИСО/МЭК 27001).
//
// Запись содержит не только «кто и что сделал», но и контекст запроса
// (IP, User-Agent, идентификатор запроса) и признак успешности операции.
// Неуспешные операции (отказ в доступе, неверный пароль) также фиксируются —
// иначе журнал нельзя использовать для расследования инцидентов.
type AuditLog struct {
	gorm.Model
	UserID   uint   `gorm:"index" json:"user_id"`
	UserName string `gorm:"size:100" json:"user_name"`
	Action   string `gorm:"size:50;not null;index" json:"action"`
	Entity   string `gorm:"size:50" json:"entity_type"`
	EntityID uint   `json:"entity_id"`
	Detail   string `gorm:"size:255" json:"detail"`
	// Внимание: тег default здесь недопустим. GORM не записывает нулевые
	// значения полей с default, поэтому success=false превращался в true
	// (дефолт из схемы), и отказы в доступе выглядели как успешные операции.
	Success   bool      `gorm:"not null" json:"success"`
	IP        string    `gorm:"size:64" json:"ip"`
	UserAgent string    `gorm:"size:255" json:"user_agent"`
	RequestID string    `gorm:"size:64;index" json:"request_id"`
	Timestamp time.Time `gorm:"autoCreateTime;index" json:"timestamp"`
}

// Session — серверная сессия, привязанная к конкретному JWT (по claim jti).
//
// Без серверного хранилища сессий выход из системы удалял только cookie,
// а сам токен оставался валидным до истечения срока. Теперь токен можно
// отозвать: middleware проверяет, что сессия существует и не отозвана.
type Session struct {
	ID        uint       `gorm:"primaryKey" json:"id"`
	UserID    uint       `gorm:"not null;index" json:"user_id"`
	TokenID   string     `gorm:"size:64;uniqueIndex;not null" json:"token_id"`
	ExpiresAt time.Time  `gorm:"not null;index" json:"expires_at"`
	RevokedAt *time.Time `json:"revoked_at"`
	IP        string     `gorm:"size:64" json:"ip"`
	UserAgent string     `gorm:"size:255" json:"user_agent"`
	CreatedAt time.Time  `json:"created_at"`
	UpdatedAt time.Time  `json:"updated_at"`
}

// IsActive сообщает, что сессия ещё действительна на момент now.
func (s *Session) IsActive(now time.Time) bool {
	return s.RevokedAt == nil && s.ExpiresAt.After(now)
}
