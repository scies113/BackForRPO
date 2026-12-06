// Package token отвечает за выпуск, проверку и отзыв JWT-токенов.
//
// Токен содержит claim jti (идентификатор сессии). Наличие jti — принципиальное
// требование: без него нельзя отозвать конкретный токен при выходе из системы,
// и украденный токен остаётся валидным до истечения срока жизни.
package token

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/model"

	"github.com/golang-jwt/jwt/v5"
)

// ErrInvalidToken возвращается, если токен не прошёл проверку подписи,
// срока действия, алгоритма или обязательных claims.
var ErrInvalidToken = errors.New("token: недействительный токен")

// Claims — полезная нагрузка токена.
type Claims struct {
	UserID   uint   `json:"user_id"`
	Username string `json:"username"`
	Role     string `json:"role"`
	jwt.RegisteredClaims
}

// Issued — результат выпуска токена.
type Issued struct {
	Token     string
	TokenID   string
	ExpiresAt time.Time
}

// Issuer выпускает и проверяет токены.
type Issuer struct {
	secret []byte
	ttl    time.Duration
	issuer string
	now    func() time.Time
}

// NewIssuer создаёт издателя токенов.
func NewIssuer(cfg config.JWTConfig) *Issuer {
	return &Issuer{
		secret: []byte(cfg.Secret),
		ttl:    cfg.TTL,
		issuer: cfg.Issuer,
		now:    time.Now,
	}
}

// Issue выпускает токен для пользователя с указанной ролью.
func (i *Issuer) Issue(user *model.User, role string, meta SessionMeta) (Issued, error) {
	tokenID, err := randomID()
	if err != nil {
		return Issued{}, err
	}

	now := i.now()
	expiresAt := now.Add(i.ttl)

	claims := &Claims{
		UserID:   user.ID,
		Username: user.Username,
		Role:     role,
		RegisteredClaims: jwt.RegisteredClaims{
			ID:        tokenID,
			Subject:   fmt.Sprintf("%d", user.ID),
			Issuer:    i.issuer,
			IssuedAt:  jwt.NewNumericDate(now),
			NotBefore: jwt.NewNumericDate(now),
			ExpiresAt: jwt.NewNumericDate(expiresAt),
		},
	}

	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	signed, err := token.SignedString(i.secret)
	if err != nil {
		return Issued{}, fmt.Errorf("подпись токена: %w", err)
	}

	return Issued{Token: signed, TokenID: tokenID, ExpiresAt: expiresAt}, nil
}

// Parse проверяет токен и возвращает claims.
//
// Явно ограничивается алгоритм подписи (HS256): без этого проверка доверяет
// полю alg из заголовка токена, что открывает класс атак на понижение алгоритма.
func (i *Issuer) Parse(raw string) (*Claims, error) {
	claims := &Claims{}
	token, err := jwt.ParseWithClaims(
		raw,
		claims,
		func(t *jwt.Token) (any, error) { return i.secret, nil },
		jwt.WithValidMethods([]string{jwt.SigningMethodHS256.Alg()}),
		jwt.WithIssuer(i.issuer),
		jwt.WithExpirationRequired(),
		jwt.WithTimeFunc(i.now),
	)
	if err != nil || !token.Valid {
		return nil, ErrInvalidToken
	}
	if claims.ID == "" || claims.UserID == 0 {
		return nil, ErrInvalidToken
	}
	return claims, nil
}

// SessionMeta — метаданные устройства, сохраняемые вместе с сессией.
type SessionMeta struct {
	IP        string
	UserAgent string
}

func randomID() (string, error) {
	buf := make([]byte, 16)
	if _, err := rand.Read(buf); err != nil {
		return "", fmt.Errorf("генерация идентификатора сессии: %w", err)
	}
	return hex.EncodeToString(buf), nil
}
