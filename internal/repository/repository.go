package repository

import (
	"context"
	"errors"

	"gorm.io/gorm"
)

// ErrNotFound возвращается репозиторием, если запись отсутствует.
// Прикладной слой не должен знать про gorm: он сравнивает с этой ошибкой.
var ErrNotFound = errors.New("repository: запись не найдена")

// ErrDuplicate возвращается при нарушении уникального ограничения.
var ErrDuplicate = errors.New("repository: запись уже существует")

// TxManager выполняет набор операций в одной транзакции.
//
// Сервис получает функцию, внутри которой все обращения к репозиториям
// автоматически идут через транзакцию (см. Conn): это позволяет писать
// «матч + запись аудита» атомарно, не протаскивая *gorm.DB через все слои.
type TxManager interface {
	WithTx(ctx context.Context, fn func(ctx context.Context) error) error
}

type txKey struct{}

// GormTxManager — реализация TxManager поверх GORM.
type GormTxManager struct {
	db *gorm.DB
}

// NewTxManager создаёт менеджер транзакций.
func NewTxManager(db *gorm.DB) *GormTxManager {
	return &GormTxManager{db: db}
}

// WithTx открывает транзакцию и выполняет fn. При ошибке — откат, при успехе — commit.
func (m *GormTxManager) WithTx(ctx context.Context, fn func(ctx context.Context) error) error {
	return m.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		return fn(context.WithValue(ctx, txKey{}, tx))
	})
}

// Conn возвращает соединение для запроса: транзакцию из контекста, если она открыта,
// иначе базовое соединение.
func Conn(ctx context.Context, base *gorm.DB) *gorm.DB {
	if tx, ok := ctx.Value(txKey{}).(*gorm.DB); ok && tx != nil {
		return tx.WithContext(ctx)
	}
	return base.WithContext(ctx)
}

// mapError приводит ошибки GORM к доменным ошибкам репозитория.
// Требует gorm.Config{TranslateError: true}.
func mapError(err error) error {
	switch {
	case err == nil:
		return nil
	case errors.Is(err, gorm.ErrRecordNotFound):
		return ErrNotFound
	case errors.Is(err, gorm.ErrDuplicatedKey):
		return ErrDuplicate
	default:
		return err
	}
}
