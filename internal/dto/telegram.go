package dto

import "time"

// TelegramStatusResponse — статус Telegram-интеграции для текущего пользователя.
type TelegramStatusResponse struct {
	Enabled           bool   `json:"enabled"`
	BotUsername       string `json:"bot_username"`
	Linked            bool   `json:"linked"`
	TelegramUsername  string `json:"telegram_username,omitempty"`
	MinLevel          int    `json:"min_level,omitempty"`
	IsActive          bool   `json:"is_active,omitempty"`
	ActiveSubscribers *int64 `json:"active_subscribers,omitempty"`
}

// TelegramLinkTokenResponse — одноразовый код привязки аккаунта сайта к боту.
type TelegramLinkTokenResponse struct {
	Token       string    `json:"token"`
	BotUsername string    `json:"bot_username"`
	DeepLink    string    `json:"deep_link"`
	Command     string    `json:"command"`
	ExpiresAt   time.Time `json:"expires_at"`
}

// TelegramDigestRequest — опции ручного запуска приоритетного дайджеста АПЛ.
type TelegramDigestRequest struct {
	Force bool `json:"force"`
}

// TelegramBroadcastResponse — отчёт о рассылке уведомлений в Telegram.
type TelegramBroadcastResponse struct {
	EventType       string `json:"event_type"`
	SelectedLevel   int    `json:"selected_level"`
	MatchesIncluded int    `json:"matches_included"`
	Subscribers     int    `json:"subscribers"`
	Sent            int    `json:"sent"`
	Failed          int    `json:"failed"`
	Message         string `json:"message"`
}
