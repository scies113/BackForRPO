package model

import "time"

// Уровни значимости матча АПЛ для приоритизации уведомлений в Telegram.
const (
	MatchLevelRegular = 1 // Рядовой матч тура АПЛ
	MatchLevelTop     = 2 // Центральный / топовый матч тура АПЛ
	MatchLevelDerby   = 3 // Главное дерби / суперматч АПЛ
)

// NormalizeMatchLevel возвращает валидный уровень важности (по умолчанию Level 1).
func NormalizeMatchLevel(level int) int {
	if level == 0 {
		return MatchLevelRegular
	}
	return level
}

// IsValidMatchLevel проверяет, что уровень находится в диапазоне 1..3.
func IsValidMatchLevel(level int) bool {
	return level >= MatchLevelRegular && level <= MatchLevelDerby
}

// MatchLevelName возвращает человекочитаемое название уровня матча АПЛ.
func MatchLevelName(level int) string {
	switch level {
	case MatchLevelDerby:
		return "Level 3 — Дерби / Суперматч АПЛ"
	case MatchLevelTop:
		return "Level 2 — Топ-матч тура АПЛ"
	default:
		return "Level 1 — Матч тура АПЛ"
	}
}

// MatchLevelEmoji возвращает визуальный индикатор уровня матча.
func MatchLevelEmoji(level int) string {
	switch level {
	case MatchLevelDerby:
		return "🔥🔥🔥"
	case MatchLevelTop:
		return "⚡⚡"
	default:
		return "⚽"
	}
}

// TelegramSubscriber — подписчик Telegram-бота FootballStatistics (АПЛ).
type TelegramSubscriber struct {
	ID            uint      `gorm:"primaryKey" json:"id"`
	ChatID        int64     `gorm:"uniqueIndex;not null" json:"chat_id"`
	Username      string    `gorm:"type:varchar(100);not null;default:''" json:"username"`
	FirstName     string    `gorm:"type:varchar(100);not null;default:''" json:"first_name"`
	UserID        *uint     `gorm:"index" json:"user_id,omitempty"`
	MinLevel      int       `gorm:"not null;default:1" json:"min_level"`
	IsActive      bool      `gorm:"not null;default:true" json:"is_active"`
	MenuMessageID int64     `gorm:"not null;default:0" json:"menu_message_id"`
	CreatedAt     time.Time `json:"created_at"`
	UpdatedAt     time.Time `json:"updated_at"`
}

// TelegramLinkToken — одноразовый код привязки аккаунта сайта к Telegram.
type TelegramLinkToken struct {
	ID        uint      `gorm:"primaryKey"`
	Token     string    `gorm:"uniqueIndex;type:varchar(32);not null"`
	UserID    uint      `gorm:"not null;index"`
	ExpiresAt time.Time `gorm:"not null"`
	UsedAt    *time.Time
	CreatedAt time.Time
}

// Типы событий, фиксируемые в журнале отправленных уведомлений Telegram.
const (
	NotifyMatchLevel3     = "match_level3"
	NotifyMatchManual     = "match_manual"
	NotifyDailyDigest     = "daily_digest"
	NotifyPredictionReady = "prediction_ready"
	NotifyMatchKickoff    = "match_kickoff"
)

// NotificationLog — запись об отправке уведомления в Telegram (защита от дублей и история).
type NotificationLog struct {
	ID        uint      `gorm:"primaryKey" json:"id"`
	MatchID   uint      `gorm:"not null;index" json:"match_id"`
	ChatID    int64     `gorm:"not null;index" json:"chat_id"`
	EventType string    `gorm:"type:varchar(40);not null" json:"event_type"`
	SentAt    time.Time `gorm:"not null" json:"sent_at"`
	Success   bool      `gorm:"not null;default:true" json:"success"`
	ErrorText string    `gorm:"type:varchar(255);not null;default:''" json:"error_text,omitempty"`
}
