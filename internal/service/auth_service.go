package service

import (
	"context"
	stderrors "errors"
	"strings"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
	"BackendFootball/internal/token"
)

// DefaultRole — роль, выдаваемая при самостоятельной регистрации.
const DefaultRole = "user"

// AuthService — регистрация, вход, выход и проверка токенов.
type AuthService struct {
	users    repository.UserRepository
	sessions repository.SessionRepository
	audit    *AuditService
	tx       repository.TxManager
	issuer   *token.Issuer
	now      func() time.Time
}

// NewAuthService создаёт сервис аутентификации.
func NewAuthService(
	users repository.UserRepository,
	sessions repository.SessionRepository,
	audit *AuditService,
	tx repository.TxManager,
	issuer *token.Issuer,
) *AuthService {
	return &AuthService{
		users:    users,
		sessions: sessions,
		audit:    audit,
		tx:       tx,
		issuer:   issuer,
		now:      time.Now,
	}
}

// Register создаёт пользователя с ролью по умолчанию и выдаёт токен.
func (s *AuthService) Register(ctx context.Context, req dto.RegisterRequest, actor dto.Actor) (*dto.AuthResponse, error) {
	role, err := s.users.RoleByName(ctx, DefaultRole)
	if err != nil {
		return nil, apperrors.ErrInternalError.WithDetails("роль по умолчанию не найдена")
	}

	user := &model.User{
		Username: strings.TrimSpace(req.Username),
		Email:    normalizeEmail(req.Email),
		RoleID:   role.ID,
	}
	if err := user.SetPassword(req.Password); err != nil {
		return nil, apperrors.ErrInternalError.WithDetails("не удалось обработать пароль")
	}

	var response *dto.AuthResponse
	err = s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.users.Create(ctx, user); err != nil {
			return err
		}
		actor.ID = user.ID
		actor.Username = user.Username
		if err := s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionCreate,
			Entity:   EntityUser,
			EntityID: user.ID,
			Success:  true,
		}); err != nil {
			return err
		}
		user.Role = *role
		response, err = s.issueToken(ctx, user, role.Name, actor)
		return err
	})
	if err != nil {
		return nil, mapAuthError(err)
	}

	return response, nil
}

// CreateUser создаёт пользователя с явно указанной ролью (только администратор).
//
// Метод намеренно не выпускает токен и не устанавливает cookie: администратор
// создаёт учётную запись, а не входит под ней. Ранее здесь вызывался
// setAuthCookie с токеном нового пользователя, из-за чего сессия администратора
// подменялась сессией созданного сотрудника.
func (s *AuthService) CreateUser(ctx context.Context, req dto.AdminRegisterRequest, actor dto.Actor) (*dto.UserResponse, error) {
	role, err := s.users.RoleByName(ctx, strings.ToLower(strings.TrimSpace(req.Role)))
	if err != nil {
		return nil, apperrors.ErrInvalidRole
	}

	user := &model.User{
		Username: strings.TrimSpace(req.Username),
		Email:    normalizeEmail(req.Email),
		RoleID:   role.ID,
	}
	if err := user.SetPassword(req.Password); err != nil {
		return nil, apperrors.ErrInternalError.WithDetails("не удалось обработать пароль")
	}

	err = s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.users.Create(ctx, user); err != nil {
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionCreate,
			Entity:   EntityUser,
			EntityID: user.ID,
			Success:  true,
		})
	})
	if err != nil {
		return nil, mapAuthError(err)
	}

	return &dto.UserResponse{
		ID:       user.ID,
		Username: user.Username,
		Email:    user.Email,
		Role:     role.Name,
	}, nil
}

// Login проверяет учётные данные и выдаёт токен.
//
// Ответ на «пользователь не найден» и «неверный пароль» одинаков: иначе
// endpoint превращается в средство перебора существующих адресов.
func (s *AuthService) Login(ctx context.Context, req dto.LoginRequest, actor dto.Actor) (*dto.AuthResponse, error) {
	user, err := s.users.GetByEmail(ctx, normalizeEmail(req.Email))
	if err != nil {
		if stderrors.Is(err, repository.ErrNotFound) {
			s.audit.LogSafe(ctx, AuditEntry{
				Actor: actor, Action: ActionLoginFailed, Entity: EntityUser, Success: false,
			})
			return nil, apperrors.ErrInvalidCredentials
		}
		return nil, err
	}

	if !user.CheckPassword(req.Password) {
		actor.ID = user.ID
		actor.Username = user.Username
		s.audit.LogSafe(ctx, AuditEntry{
			Actor: actor, Action: ActionLoginFailed, Entity: EntityUser, EntityID: user.ID, Success: false,
		})
		return nil, apperrors.ErrInvalidCredentials
	}

	roleName := user.Role.Name
	if roleName == "" {
		role, err := s.users.RoleByName(ctx, DefaultRole)
		if err != nil {
			return nil, apperrors.ErrInternalError
		}
		roleName = role.Name
	}

	actor.ID = user.ID
	actor.Username = user.Username
	actor.Role = roleName

	var response *dto.AuthResponse
	err = s.tx.WithTx(ctx, func(ctx context.Context) error {
		var issueErr error
		response, issueErr = s.issueToken(ctx, user, roleName, actor)
		if issueErr != nil {
			return issueErr
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor: actor, Action: ActionLogin, Entity: EntityUser, EntityID: user.ID, Success: true,
		})
	})
	if err != nil {
		return nil, err
	}
	return response, nil
}

// Logout отзывает текущую сессию: токен перестаёт действовать немедленно.
func (s *AuthService) Logout(ctx context.Context, tokenID string, actor dto.Actor) error {
	if tokenID == "" {
		return apperrors.ErrTokenInvalid
	}
	return s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.sessions.Revoke(ctx, tokenID, s.now()); err != nil {
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor: actor, Action: ActionLogout, Entity: EntityUser, EntityID: actor.ID, Success: true,
		})
	})
}

// Authenticate проверяет токен и состояние сессии. Используется middleware.
func (s *AuthService) Authenticate(ctx context.Context, rawToken string) (dto.AuthResult, error) {
	claims, err := s.issuer.Parse(rawToken)
	if err != nil {
		return dto.AuthResult{}, apperrors.ErrTokenInvalid
	}

	session, err := s.sessions.GetByTokenID(ctx, claims.ID)
	if err != nil {
		if stderrors.Is(err, repository.ErrNotFound) {
			return dto.AuthResult{}, apperrors.ErrTokenRevoked
		}
		return dto.AuthResult{}, err
	}
	if !session.IsActive(s.now()) {
		return dto.AuthResult{}, apperrors.ErrTokenRevoked
	}

	return dto.AuthResult{
		Actor: dto.Actor{
			ID:       claims.UserID,
			Username: claims.Username,
			Role:     claims.Role,
		},
		TokenID: claims.ID,
	}, nil
}

// Me возвращает профиль пользователя по идентификатору из токена.
func (s *AuthService) Me(ctx context.Context, userID uint) (*dto.UserResponse, error) {
	user, err := s.users.GetByID(ctx, userID)
	if err != nil {
		if stderrors.Is(err, repository.ErrNotFound) {
			return nil, apperrors.ErrUserNotFound
		}
		return nil, err
	}
	return &dto.UserResponse{
		ID:       user.ID,
		Username: user.Username,
		Email:    user.Email,
		Role:     user.Role.Name,
	}, nil
}

// issueToken выпускает токен и создаёт серверную сессию.
func (s *AuthService) issueToken(ctx context.Context, user *model.User, roleName string, actor dto.Actor) (*dto.AuthResponse, error) {
	issued, err := s.issuer.Issue(user, roleName, token.SessionMeta{
		IP:        truncate(actor.IP, 64),
		UserAgent: truncate(actor.UserAgent, 255),
	})
	if err != nil {
		return nil, apperrors.ErrInternalError.WithDetails("не удалось выпустить токен")
	}

	session := &model.Session{
		UserID:    user.ID,
		TokenID:   issued.TokenID,
		ExpiresAt: issued.ExpiresAt,
		IP:        truncate(actor.IP, 64),
		UserAgent: truncate(actor.UserAgent, 255),
	}
	if err := s.sessions.Create(ctx, session); err != nil {
		return nil, err
	}

	return &dto.AuthResponse{
		Token:     issued.Token,
		ExpiresAt: issued.ExpiresAt,
		User: dto.UserResponse{
			ID:       user.ID,
			Username: user.Username,
			Email:    user.Email,
			Role:     roleName,
		},
	}, nil
}

func normalizeEmail(email string) string {
	return strings.ToLower(strings.TrimSpace(email))
}

// mapAuthError переводит ошибки хранилища в прикладные ошибки.
func mapAuthError(err error) error {
	switch {
	case err == nil:
		return nil
	case stderrors.Is(err, repository.ErrDuplicate):
		return apperrors.ErrUserExists
	case stderrors.Is(err, repository.ErrNotFound):
		return apperrors.ErrUserNotFound
	default:
		return err
	}
}
