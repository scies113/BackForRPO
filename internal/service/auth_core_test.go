package service

import (
	"context"
	stderrors "errors"
	"strings"
	"testing"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/repository"
	"BackendFootball/internal/token"
)

func newAuthServiceUnderTest() (*AuthService, *userRepoStub, *sessionRepoStub, *auditRepoStub) {
	users := newUserRepo("admin", "operator", "analyst", "user")
	sessions := newSessionRepo()
	audit := &auditRepoStub{}
	issuer := token.NewIssuer(testJWTConfig())
	svc := NewAuthService(users, sessions, NewAuditService(audit), &txStub{}, issuer)
	return svc, users, sessions, audit
}

func TestAuthService_Register(t *testing.T) {
	t.Run("создаёт пользователя с ролью user и выдаёт токен", func(t *testing.T) {
		svc, users, sessions, audit := newAuthServiceUnderTest()

		resp, err := svc.Register(context.Background(), dto.RegisterRequest{
			Username: "fan1", Email: "Fan1@Example.com", Password: "strong-password",
		}, testActor())
		if err != nil {
			t.Fatalf("Register вернул ошибку: %v", err)
		}

		if resp.Token == "" || resp.ExpiresAt.Before(time.Now()) {
			t.Error("должен быть выдан действующий токен")
		}
		if resp.User.Role != DefaultRole {
			t.Errorf("ожидалась роль %q, получена %q", DefaultRole, resp.User.Role)
		}
		if resp.User.Email != "fan1@example.com" {
			t.Errorf("email не нормализован: %q", resp.User.Email)
		}

		created := users.users["fan1@example.com"]
		if created == nil {
			t.Fatal("пользователь не сохранён")
		}
		if created.PasswordHash == "strong-password" {
			t.Error("пароль сохранён в открытом виде")
		}
		if !created.CheckPassword("strong-password") {
			t.Error("хеш пароля не позволяет пройти проверку")
		}

		if len(sessions.created) != 1 {
			t.Errorf("ожидалась одна серверная сессия, получено %d", len(sessions.created))
		}
		if len(audit.entries) != 1 || audit.entries[0].Action != ActionCreate {
			t.Error("создание пользователя не зафиксировано в аудите")
		}
	})

	t.Run("отклоняет повторную регистрацию", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		req := dto.RegisterRequest{Username: "fan2", Email: "dup@example.com", Password: "strong-password"}

		if _, err := svc.Register(context.Background(), req, testActor()); err != nil {
			t.Fatalf("первая регистрация не должна падать: %v", err)
		}

		_, err := svc.Register(context.Background(), req, testActor())
		if !hasError(err, apperrors.ErrUserExists) {
			t.Errorf("ожидалась ErrUserExists, получено %v", err)
		}
	})

	t.Run("возвращает ошибку, если роль по умолчанию отсутствует", func(t *testing.T) {
		users := newUserRepo("admin") // роль user отсутствует
		svc := NewAuthService(users, newSessionRepo(), NewAuditService(&auditRepoStub{}), &txStub{}, token.NewIssuer(testJWTConfig()))

		_, err := svc.Register(context.Background(), dto.RegisterRequest{
			Username: "fan3", Email: "fan3@example.com", Password: "strong-password",
		}, testActor())
		if !hasError(err, apperrors.ErrInternalError) {
			t.Errorf("ожидалась ErrInternalError, получено %v", err)
		}
	})
}

func TestAuthService_CreateUser(t *testing.T) {
	t.Run("создаёт пользователя с указанной ролью и не выдаёт токен", func(t *testing.T) {
		svc, users, sessions, audit := newAuthServiceUnderTest()

		user, err := svc.CreateUser(context.Background(), dto.AdminRegisterRequest{
			Username: "op1", Email: "op1@example.com", Password: "strong-password", Role: "operator",
		}, testActor())
		if err != nil {
			t.Fatalf("CreateUser вернул ошибку: %v", err)
		}

		if user.Role != "operator" {
			t.Errorf("ожидалась роль operator, получена %q", user.Role)
		}
		if users.users["op1@example.com"] == nil {
			t.Fatal("пользователь не сохранён")
		}
		// Ключевая регрессия: администратор не должен получать сессию сотрудника.
		if len(sessions.created) != 0 {
			t.Errorf("создание пользователя не должно создавать сессию, создано %d", len(sessions.created))
		}
		if len(audit.entries) != 1 {
			t.Error("создание пользователя не зафиксировано в аудите")
		}
	})

	t.Run("отклоняет неизвестную роль", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		_, err := svc.CreateUser(context.Background(), dto.AdminRegisterRequest{
			Username: "x1", Email: "x1@example.com", Password: "strong-password", Role: "superuser",
		}, testActor())
		if !hasError(err, apperrors.ErrInvalidRole) {
			t.Errorf("ожидалась ErrInvalidRole, получено %v", err)
		}
	})
}

func TestAuthService_Login(t *testing.T) {
	register := func(t *testing.T, svc *AuthService) dto.RegisterRequest {
		t.Helper()
		req := dto.RegisterRequest{Username: "fan", Email: "login@example.com", Password: "strong-password"}
		if _, err := svc.Register(context.Background(), req, testActor()); err != nil {
			t.Fatalf("подготовка пользователя: %v", err)
		}
		return req
	}

	t.Run("выдаёт токен при верных данных", func(t *testing.T) {
		svc, _, sessions, audit := newAuthServiceUnderTest()
		req := register(t, svc)

		resp, err := svc.Login(context.Background(), dto.LoginRequest{Email: req.Email, Password: req.Password}, testActor())
		if err != nil {
			t.Fatalf("Login вернул ошибку: %v", err)
		}
		if resp.Token == "" {
			t.Error("ожидался токен")
		}
		if len(sessions.created) != 2 {
			t.Errorf("ожидались сессии от регистрации и входа, получено %d", len(sessions.created))
		}

		var loginAudit bool
		for _, e := range audit.entries {
			if e.Action == ActionLogin && e.Success {
				loginAudit = true
			}
		}
		if !loginAudit {
			t.Error("успешный вход не зафиксирован в аудите")
		}
	})

	t.Run("отклоняет неверный пароль и фиксирует попытку", func(t *testing.T) {
		svc, _, _, audit := newAuthServiceUnderTest()
		req := register(t, svc)

		_, err := svc.Login(context.Background(), dto.LoginRequest{Email: req.Email, Password: "wrong-password"}, testActor())
		if !hasError(err, apperrors.ErrInvalidCredentials) {
			t.Errorf("ожидалась ErrInvalidCredentials, получено %v", err)
		}

		var failed bool
		for _, e := range audit.entries {
			if e.Action == ActionLoginFailed && !e.Success {
				failed = true
			}
		}
		if !failed {
			t.Error("неудачная попытка входа не зафиксирована в аудите")
		}
	})

	t.Run("не раскрывает существование пользователя", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		_, err := svc.Login(context.Background(), dto.LoginRequest{
			Email: "nobody@example.com", Password: "strong-password",
		}, testActor())
		if !hasError(err, apperrors.ErrInvalidCredentials) {
			t.Errorf("ожидалась та же ошибка, что и при неверном пароле, получено %v", err)
		}
	})

	t.Run("не принимает email в другом регистре как другого пользователя", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		req := register(t, svc)

		if _, err := svc.Login(context.Background(), dto.LoginRequest{
			Email: strings.ToUpper(req.Email), Password: req.Password,
		}, testActor()); err != nil {
			t.Errorf("вход по email в другом регистре должен работать: %v", err)
		}
	})
}

func TestAuthService_Authenticate(t *testing.T) {
	t.Run("возвращает актора по действующему токену", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		resp, err := svc.Register(context.Background(), dto.RegisterRequest{
			Username: "fan", Email: "auth@example.com", Password: "strong-password",
		}, testActor())
		if err != nil {
			t.Fatalf("Register вернул ошибку: %v", err)
		}

		result, err := svc.Authenticate(context.Background(), resp.Token)
		if err != nil {
			t.Fatalf("Authenticate вернул ошибку: %v", err)
		}
		if result.Actor.Username != "fan" || result.Actor.Role != DefaultRole {
			t.Errorf("неверный актор: %+v", result.Actor)
		}
		if result.TokenID == "" {
			t.Error("ожидался идентификатор сессии (jti)")
		}
	})

	t.Run("отклоняет мусорный токен", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		if _, err := svc.Authenticate(context.Background(), "not-a-jwt"); !hasError(err, apperrors.ErrTokenInvalid) {
			t.Errorf("ожидалась ErrTokenInvalid, получено %v", err)
		}
	})

	t.Run("отклоняет токен отозванной сессии", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		resp, err := svc.Register(context.Background(), dto.RegisterRequest{
			Username: "fan", Email: "revoked@example.com", Password: "strong-password",
		}, testActor())
		if err != nil {
			t.Fatalf("Register вернул ошибку: %v", err)
		}

		if err := svc.Logout(context.Background(), mustTokenID(t, svc, resp.Token), testActor()); err != nil {
			t.Fatalf("Logout вернул ошибку: %v", err)
		}

		_, err = svc.Authenticate(context.Background(), resp.Token)
		if !hasError(err, apperrors.ErrTokenRevoked) {
			t.Errorf("после выхода токен должен быть отозван, получено %v", err)
		}
	})

	t.Run("отклоняет токен без серверной сессии", func(t *testing.T) {
		svc, _, sessions, _ := newAuthServiceUnderTest()
		resp, err := svc.Register(context.Background(), dto.RegisterRequest{
			Username: "fan", Email: "nosession@example.com", Password: "strong-password",
		}, testActor())
		if err != nil {
			t.Fatalf("Register вернул ошибку: %v", err)
		}

		tokenID := sessions.created[0].TokenID
		delete(sessions.byToken, tokenID)

		if _, err := svc.Authenticate(context.Background(), resp.Token); !hasError(err, apperrors.ErrTokenRevoked) {
			t.Errorf("ожидалась ErrTokenRevoked, получено %v", err)
		}
	})
}

func TestAuthService_Logout(t *testing.T) {
	t.Run("отзывает сессию", func(t *testing.T) {
		svc, _, sessions, audit := newAuthServiceUnderTest()
		resp, err := svc.Register(context.Background(), dto.RegisterRequest{
			Username: "fan", Email: "logout@example.com", Password: "strong-password",
		}, testActor())
		if err != nil {
			t.Fatalf("Register вернул ошибку: %v", err)
		}

		if err := svc.Logout(context.Background(), mustTokenID(t, svc, resp.Token), testActor()); err != nil {
			t.Fatalf("Logout вернул ошибку: %v", err)
		}
		if len(sessions.revoked) != 1 {
			t.Errorf("ожидался один отзыв сессии, получено %d", len(sessions.revoked))
		}

		var logoutAudit bool
		for _, e := range audit.entries {
			if e.Action == ActionLogout {
				logoutAudit = true
			}
		}
		if !logoutAudit {
			t.Error("выход не зафиксирован в аудите")
		}
	})

	t.Run("отклоняет пустой идентификатор сессии", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		if err := svc.Logout(context.Background(), "", testActor()); !hasError(err, apperrors.ErrTokenInvalid) {
			t.Errorf("ожидалась ErrTokenInvalid, получено %v", err)
		}
	})
}

func TestAuthService_Me(t *testing.T) {
	t.Run("возвращает профиль", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		if _, err := svc.Register(context.Background(), dto.RegisterRequest{
			Username: "fan", Email: "me@example.com", Password: "strong-password",
		}, testActor()); err != nil {
			t.Fatalf("Register вернул ошибку: %v", err)
		}

		user, err := svc.Me(context.Background(), 1)
		if err != nil {
			t.Fatalf("Me вернул ошибку: %v", err)
		}
		if user.Username != "fan" {
			t.Errorf("неверный пользователь: %+v", user)
		}
	})

	t.Run("возвращает 404 для удалённого пользователя", func(t *testing.T) {
		svc, _, _, _ := newAuthServiceUnderTest()
		if _, err := svc.Me(context.Background(), 999); !hasError(err, apperrors.ErrUserNotFound) {
			t.Errorf("ожидалась ErrUserNotFound, получено %v", err)
		}
	})
}

func TestMapAuthError(t *testing.T) {
	if !hasError(mapAuthError(repository.ErrDuplicate), apperrors.ErrUserExists) {
		t.Error("ErrDuplicate должен превращаться в ErrUserExists")
	}
	if !hasError(mapAuthError(repository.ErrNotFound), apperrors.ErrUserNotFound) {
		t.Error("ErrNotFound должен превращаться в ErrUserNotFound")
	}
	original := stderrors.New("boom")
	if !stderrors.Is(mapAuthError(original), original) {
		t.Error("неизвестная ошибка должна пробрасываться")
	}
}

// mustTokenID извлекает jti из уже выпущенного токена для сценариев выхода.
func mustTokenID(t *testing.T, svc *AuthService, raw string) string {
	t.Helper()
	claims, err := svc.issuer.Parse(raw)
	if err != nil {
		t.Fatalf("не удалось разобрать выданный токен: %v", err)
	}
	return claims.ID
}
