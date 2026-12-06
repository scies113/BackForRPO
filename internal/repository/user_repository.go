package repository

import (
	"context"

	"BackendFootball/internal/model"

	"gorm.io/gorm"
)

type userRepository struct {
	db *gorm.DB
}

// NewUserRepository создаёт репозиторий пользователей.
func NewUserRepository(db *gorm.DB) UserRepository {
	return &userRepository{db: db}
}

// Create сохраняет пользователя.
func (r *userRepository) Create(ctx context.Context, user *model.User) error {
	return mapError(Conn(ctx, r.db).Create(user).Error)
}

// GetByEmail находит пользователя по email вместе с ролью.
func (r *userRepository) GetByEmail(ctx context.Context, email string) (*model.User, error) {
	var user model.User
	if err := Conn(ctx, r.db).Preload("Role").Where("email = ?", email).First(&user).Error; err != nil {
		return nil, mapError(err)
	}
	return &user, nil
}

// GetByID находит пользователя по идентификатору вместе с ролью.
func (r *userRepository) GetByID(ctx context.Context, id uint) (*model.User, error) {
	var user model.User
	if err := Conn(ctx, r.db).Preload("Role").First(&user, id).Error; err != nil {
		return nil, mapError(err)
	}
	return &user, nil
}

// RoleByName находит роль по названию.
func (r *userRepository) RoleByName(ctx context.Context, name string) (*model.Role, error) {
	var role model.Role
	if err := Conn(ctx, r.db).Where("name = ?", name).First(&role).Error; err != nil {
		return nil, mapError(err)
	}
	return &role, nil
}
