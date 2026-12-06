package dto

import "time"

// Actor — субъект, выполняющий операцию. Заполняется middleware авторизации
// и передаётся в сервисы, чтобы те писали достоверный аудит без доступа к *gin.Context.
type Actor struct {
	ID        uint
	Username  string
	Role      string
	IP        string
	UserAgent string
	RequestID string
}

// Anonymous возвращает актора для неаутентифицированных сценариев (например,
// неудачная попытка входа), сохраняя при этом метаданные запроса для аудита.
func Anonymous(ip, userAgent, requestID string) Actor {
	return Actor{IP: ip, UserAgent: userAgent, RequestID: requestID}
}

// IsZero сообщает, что актор не идентифицирован.
func (a Actor) IsZero() bool { return a.ID == 0 && a.Username == "" }

// RegisterRequest — тело запроса на самостоятельную регистрацию.
type RegisterRequest struct {
	Username string `json:"username" binding:"required,min=3,max=32,alphanumunicode"`
	Email    string `json:"email" binding:"required,email,max=100"`
	Password string `json:"password" binding:"required,min=8,max=72"`
}

// AdminRegisterRequest — тело запроса на регистрацию пользователя с ролью (только admin).
type AdminRegisterRequest struct {
	Username string `json:"username" binding:"required,min=3,max=32"`
	Email    string `json:"email" binding:"required,email,max=100"`
	Password string `json:"password" binding:"required,min=8,max=72"`
	Role     string `json:"role" binding:"required,oneof=admin operator analyst user"`
}

// LoginRequest — тело запроса на вход.
type LoginRequest struct {
	Email    string `json:"email" binding:"required,email"`
	Password string `json:"password" binding:"required"`
}

// UserResponse — представление пользователя в API (без хеша пароля).
type UserResponse struct {
	ID       uint   `json:"id"`
	Username string `json:"username"`
	Email    string `json:"email"`
	Role     string `json:"role"`
}

// AuthResult — результат проверки токена: кто выполняет запрос и в какой сессии.
type AuthResult struct {
	Actor   Actor
	TokenID string
}

// AuthResponse — результат успешной аутентификации.
type AuthResponse struct {
	Token     string       `json:"token"`
	ExpiresAt time.Time    `json:"expires_at"`
	User      UserResponse `json:"user"`
}
