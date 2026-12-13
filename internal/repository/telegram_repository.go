package repository

import (
	"context"
	"time"

	"BackendFootball/internal/model"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

type telegramRepository struct {
	db *gorm.DB
}

// NewTelegramRepository создаёт репозиторий данных Telegram-бота.
func NewTelegramRepository(db *gorm.DB) TelegramRepository {
	return &telegramRepository{db: db}
}

// UpsertSubscriber регистрирует нового подписчика или обновляет профиль существующего,
// не сбрасывая пользовательские настройки фильтра и паузы уведомлений.
func (r *telegramRepository) UpsertSubscriber(ctx context.Context, sub *model.TelegramSubscriber) error {
	if sub.MinLevel == 0 {
		sub.MinLevel = model.MatchLevelRegular
	}
	return mapError(Conn(ctx, r.db).Clauses(clause.OnConflict{
		Columns: []clause.Column{{Name: "chat_id"}},
		DoUpdates: clause.Assignments(map[string]any{
			"username":   sub.Username,
			"first_name": sub.FirstName,
			"updated_at": time.Now(),
		}),
	}).Create(sub).Error)
}

func (r *telegramRepository) GetSubscriberByChatID(ctx context.Context, chatID int64) (*model.TelegramSubscriber, error) {
	var sub model.TelegramSubscriber
	if err := Conn(ctx, r.db).Where("chat_id = ?", chatID).First(&sub).Error; err != nil {
		return nil, mapError(err)
	}
	return &sub, nil
}

func (r *telegramRepository) GetSubscriberByUserID(ctx context.Context, userID uint) (*model.TelegramSubscriber, error) {
	var sub model.TelegramSubscriber
	if err := Conn(ctx, r.db).Where("user_id = ?", userID).First(&sub).Error; err != nil {
		return nil, mapError(err)
	}
	return &sub, nil
}

func (r *telegramRepository) ListActiveSubscribersForLevel(ctx context.Context, level int) ([]model.TelegramSubscriber, error) {
	var subs []model.TelegramSubscriber
	err := Conn(ctx, r.db).
		Where("is_active = ? AND min_level <= ?", true, model.NormalizeMatchLevel(level)).
		Order("id ASC").
		Find(&subs).Error
	if err != nil {
		return nil, mapError(err)
	}
	return subs, nil
}

func (r *telegramRepository) CountActiveSubscribers(ctx context.Context) (int64, error) {
	var count int64
	err := Conn(ctx, r.db).
		Model(&model.TelegramSubscriber{}).
		Where("is_active = ?", true).
		Count(&count).Error
	if err != nil {
		return 0, mapError(err)
	}
	return count, nil
}

func (r *telegramRepository) UpdateSubscriberMinLevel(ctx context.Context, chatID int64, minLevel int) error {
	res := Conn(ctx, r.db).
		Model(&model.TelegramSubscriber{}).
		Where("chat_id = ?", chatID).
		Updates(map[string]any{
			"min_level":  minLevel,
			"updated_at": time.Now(),
		})
	if res.Error != nil {
		return mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return ErrNotFound
	}
	return nil
}

func (r *telegramRepository) UpdateSubscriberActive(ctx context.Context, chatID int64, active bool) error {
	res := Conn(ctx, r.db).
		Model(&model.TelegramSubscriber{}).
		Where("chat_id = ?", chatID).
		Updates(map[string]any{
			"is_active":  active,
			"updated_at": time.Now(),
		})
	if res.Error != nil {
		return mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return ErrNotFound
	}
	return nil
}

func (r *telegramRepository) UpdateSubscriberMenuMessageID(ctx context.Context, chatID int64, messageID int64) error {
	res := Conn(ctx, r.db).
		Model(&model.TelegramSubscriber{}).
		Where("chat_id = ?", chatID).
		Updates(map[string]any{
			"menu_message_id": messageID,
			"updated_at":      time.Now(),
		})
	if res.Error != nil {
		return mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return ErrNotFound
	}
	return nil
}

func (r *telegramRepository) LinkSubscriberToUser(ctx context.Context, chatID int64, userID uint) error {
	// Если пользователь ранее был привязан к другому chat_id — отвязываем старую запись.
	if err := Conn(ctx, r.db).
		Model(&model.TelegramSubscriber{}).
		Where("user_id = ? AND chat_id <> ?", userID, chatID).
		Update("user_id", nil).Error; err != nil {
		return mapError(err)
	}

	res := Conn(ctx, r.db).
		Model(&model.TelegramSubscriber{}).
		Where("chat_id = ?", chatID).
		Updates(map[string]any{
			"user_id":    userID,
			"is_active":  true,
			"updated_at": time.Now(),
		})
	if res.Error != nil {
		return mapError(res.Error)
	}
	if res.RowsAffected == 0 {
		return ErrNotFound
	}
	return nil
}

func (r *telegramRepository) CreateLinkToken(ctx context.Context, token *model.TelegramLinkToken) error {
	return mapError(Conn(ctx, r.db).Create(token).Error)
}

func (r *telegramRepository) ConsumeLinkToken(ctx context.Context, rawToken string, now time.Time) (*model.TelegramLinkToken, error) {
	var tok model.TelegramLinkToken
	if err := Conn(ctx, r.db).
		Where("token = ? AND used_at IS NULL AND expires_at > ?", rawToken, now).
		First(&tok).Error; err != nil {
		return nil, mapError(err)
	}
	tok.UsedAt = &now
	if err := Conn(ctx, r.db).Save(&tok).Error; err != nil {
		return nil, mapError(err)
	}
	return &tok, nil
}

func (r *telegramRepository) HasNotification(ctx context.Context, matchID uint, chatID int64, eventType string, since time.Time) (bool, error) {
	var count int64
	q := Conn(ctx, r.db).
		Model(&model.NotificationLog{}).
		Where("match_id = ? AND chat_id = ? AND event_type = ? AND success = ?", matchID, chatID, eventType, true)
	if !since.IsZero() {
		q = q.Where("sent_at >= ?", since)
	}
	if err := q.Count(&count).Error; err != nil {
		return false, mapError(err)
	}
	return count > 0, nil
}

func (r *telegramRepository) LogNotification(ctx context.Context, entry *model.NotificationLog) error {
	if entry.SentAt.IsZero() {
		entry.SentAt = time.Now()
	}
	return mapError(Conn(ctx, r.db).Create(entry).Error)
}

func (r *telegramRepository) DeleteNotificationsByMatch(ctx context.Context, matchID uint) error {
	return mapError(Conn(ctx, r.db).Where("match_id = ?", matchID).Delete(&model.NotificationLog{}).Error)
}
