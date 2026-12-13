// Package database отвечает за подключение к PostgreSQL, пул соединений
// и начальное наполнение справочника ролей.
package database

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/model"

	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// Connect открывает пул соединений с PostgreSQL и настраивает его.
func Connect(cfg *config.Config) (*gorm.DB, error) {
	gormCfg := &gorm.Config{
		// TranslateError превращает ошибки драйвера в ошибки GORM
		// (например, нарушение UNIQUE -> gorm.ErrDuplicatedKey), чтобы
		// прикладной слой не зависел от конкретного драйвера.
		TranslateError: true,
		Logger:         logger.Default.LogMode(logger.Warn),
	}
	if cfg.IsTest() {
		gormCfg.Logger = logger.Default.LogMode(logger.Silent)
	}

	db, err := gorm.Open(postgres.Open(cfg.DB.DSN()), gormCfg)
	if err != nil {
		return nil, fmt.Errorf("подключение к БД: %w", err)
	}

	sqlDB, err := db.DB()
	if err != nil {
		return nil, fmt.Errorf("получение пула соединений: %w", err)
	}
	sqlDB.SetMaxOpenConns(cfg.DB.MaxOpenConns)
	sqlDB.SetMaxIdleConns(cfg.DB.MaxIdleConns)
	sqlDB.SetConnMaxLifetime(cfg.DB.ConnMaxLifetime)

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := sqlDB.PingContext(ctx); err != nil {
		return nil, fmt.Errorf("проверка соединения с БД: %w", err)
	}

	// AutoMigrate оставлен только для локальной разработки: в production схема
	// меняется исключительно через миграции (golang-migrate), иначе появляются
	// два источника правды и расхождение схемы между окружениями.
	if cfg.DB.AutoMigrate {
		if err := AutoMigrate(db); err != nil {
			return nil, err
		}
		slog.Warn("AutoMigrate включён — используйте только для локальной разработки")
	}

	if err := SeedRoles(db); err != nil {
		return nil, err
	}

	return db, nil
}

// AutoMigrate создаёт/обновляет таблицы по gorm-моделям (только dev).
func AutoMigrate(db *gorm.DB) error {
	if err := db.AutoMigrate(
		&model.Role{},
		&model.User{},
		&model.Match{},
		&model.Prediction{},
		&model.AuditLog{},
		&model.Session{},
		&model.News{},
		&model.TelegramSubscriber{},
		&model.TelegramLinkToken{},
		&model.NotificationLog{},
	); err != nil {
		return fmt.Errorf("automigrate: %w", err)
	}
	return nil
}

// SeedRoles гарантирует наличие базовых ролей.
func SeedRoles(db *gorm.DB) error {
	roles := []string{"admin", "operator", "analyst", "user"}
	for _, name := range roles {
		role := model.Role{Name: name}
		if err := db.Where("name = ?", name).FirstOrCreate(&role).Error; err != nil {
			return fmt.Errorf("создание роли %q: %w", name, err)
		}
	}
	return nil
}

// SeedAdmin создаёт администратора, если ни одного ещё нет.
// Пароль в лог не выводится: единственный источник — переменные окружения.
func SeedAdmin(db *gorm.DB, cfg *config.Config) error {
	var adminRole model.Role
	if err := db.Where("name = ?", "admin").First(&adminRole).Error; err != nil {
		return fmt.Errorf("роль admin не найдена: %w", err)
	}

	var count int64
	if err := db.Model(&model.User{}).Where("role_id = ?", adminRole.ID).Count(&count).Error; err != nil {
		return fmt.Errorf("подсчёт администраторов: %w", err)
	}
	if count > 0 {
		return nil
	}

	admin := &model.User{
		Username: cfg.Admin.Username,
		Email:    cfg.Admin.Email,
		RoleID:   adminRole.ID,
	}
	if err := admin.SetPassword(cfg.Admin.Password); err != nil {
		return fmt.Errorf("хеширование пароля администратора: %w", err)
	}
	if err := db.Create(admin).Error; err != nil {
		return fmt.Errorf("создание администратора: %w", err)
	}

	slog.Info("создан администратор по умолчанию", "email", cfg.Admin.Email)
	return nil
}

// Close закрывает пул соединений.
func Close(db *gorm.DB) error {
	sqlDB, err := db.DB()
	if err != nil {
		return err
	}
	return sqlDB.Close()
}
