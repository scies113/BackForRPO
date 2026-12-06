//go:build integration

package service

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
	"BackendFootball/internal/token"

	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// Проверяем реальный ROLLBACK, который не может подтвердить txStub.
func TestAuthService_AtomicSessionsIntegration(t *testing.T) {
	dsn := os.Getenv("TEST_DB_DSN")
	if dsn == "" {
		t.Skip("TEST_DB_DSN не задан")
	}
	db, err := gorm.Open(postgres.Open(dsn), &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })

	// Внешняя транзакция откатывает все фикстуры; менеджер ниже открывает
	// SAVEPOINT внутри неё, поэтому проверяется откат каждой операции.
	outer := db.Begin()
	if outer.Error != nil {
		t.Fatal(outer.Error)
	}
	defer outer.Rollback()
	users := repository.NewUserRepository(outer)
	sessions := repository.NewSessionRepository(outer)
	audit := &auditRepoStub{}
	svc := NewAuthService(users, sessions, NewAuditService(audit), repository.NewTxManager(outer), token.NewIssuer(testJWTConfig()))
	ctx := context.Background()
	req := dto.RegisterRequest{Username: "atomic-session-check", Email: "atomic-session-check@example.com", Password: "strong-password"}
	failure := errors.New("audit unavailable")

	audit.err = failure
	if _, err := svc.Register(ctx, req, testActor()); !errors.Is(err, failure) {
		t.Fatalf("register: %v", err)
	}
	if _, err := users.GetByEmail(ctx, req.Email); !errors.Is(err, repository.ErrNotFound) {
		t.Fatalf("пользователь пережил откат: %v", err)
	}

	audit.err = nil
	registered, err := svc.Register(ctx, req, testActor())
	if err != nil {
		t.Fatal(err)
	}
	var countBefore, countAfter int64
	outer.Model(&model.Session{}).Where("user_id = ?", registered.User.ID).Count(&countBefore)
	audit.err = failure
	if _, err := svc.Login(ctx, dto.LoginRequest{Email: req.Email, Password: req.Password}, testActor()); !errors.Is(err, failure) {
		t.Fatalf("login: %v", err)
	}
	if err := outer.Model(&model.Session{}).Where("user_id = ?", registered.User.ID).Count(&countAfter).Error; err != nil {
		t.Fatal(err)
	}
	if countAfter != countBefore {
		t.Fatalf("сессия пережила откат: %d -> %d", countBefore, countAfter)
	}

	claims, err := svc.issuer.Parse(registered.Token)
	if err != nil {
		t.Fatal(err)
	}
	if err := svc.Logout(ctx, claims.ID, testActor()); !errors.Is(err, failure) {
		t.Fatalf("logout: %v", err)
	}
	session, err := sessions.GetByTokenID(ctx, claims.ID)
	if err != nil || !session.IsActive(time.Now()) {
		t.Fatalf("отзыв не откатился: %v", err)
	}
}
