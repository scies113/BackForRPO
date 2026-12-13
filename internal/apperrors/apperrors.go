// Package apperrors содержит типизированные ошибки прикладного уровня
// и единый формат ответа об ошибке для HTTP API.
//
// Пакет называется apperrors (а не errors), чтобы не перекрывать стандартный
// пакет errors — иначе в вызывающем коде невозможно использовать errors.Is/As
// без алиасов.
package apperrors

import (
	stderrors "errors"
	"log/slog"
	"net/http"

	"github.com/gin-gonic/gin"
)

// Code — машиночитаемый код ошибки.
type Code string

const (
	// Общие ошибки.
	InternalError   Code = "INTERNAL_ERROR"
	InvalidInput    Code = "INVALID_INPUT"
	Unauthorized    Code = "UNAUTHORIZED"
	Forbidden       Code = "FORBIDDEN"
	NotFound        Code = "NOT_FOUND"
	TooManyRequests Code = "TOO_MANY_REQUESTS"

	// Ошибки аутентификации.
	InvalidCredentials Code = "INVALID_CREDENTIALS"
	TokenRequired      Code = "TOKEN_REQUIRED"
	TokenInvalid       Code = "TOKEN_INVALID"
	TokenRevoked       Code = "TOKEN_REVOKED"

	// Ошибки матча.
	MatchNotFound Code = "MATCH_NOT_FOUND"
	SameTeams     Code = "SAME_TEAMS"
	InvalidDate   Code = "INVALID_DATE"

	// Ошибки пользователя.
	UserNotFound Code = "USER_NOT_FOUND"
	UserExists   Code = "USER_EXISTS"
	InvalidRole  Code = "INVALID_ROLE"

	// Ошибки прогноза.
	PredictionError  Code = "PREDICTION_ERROR"
	PredictionFailed Code = "PREDICTION_FAILED"

	// Ошибки новостей.
	NewsNotFound Code = "NEWS_NOT_FOUND"
	NewsExists   Code = "NEWS_EXISTS"
)

// AppError — структурированная ошибка приложения.
// Details заполняется только безопасными для клиента сведениями.
type AppError struct {
	Code    Code   `json:"code"`
	Message string `json:"message"`
	Status  int    `json:"status"`
	Details string `json:"details,omitempty"`
}

// Error реализует интерфейс error.
func (e *AppError) Error() string { return string(e.Code) + ": " + e.Message }

// Is позволяет сравнивать ошибки по коду, а не по указателю.
//
// Без этого errors.Is не работал бы для копий ошибок, созданных через
// WithDetails: каждая копия — отдельный указатель, хотя код один и тот же.
func (e *AppError) Is(target error) bool {
	var t *AppError
	if !stderrors.As(target, &t) {
		return false
	}
	return e.Code == t.Code
}

// New создаёт ошибку приложения.
func New(code Code, message string, status int) *AppError {
	return &AppError{Code: code, Message: message, Status: status}
}

// NewWithDetails создаёт ошибку с безопасными деталями для клиента.
func NewWithDetails(code Code, message string, status int, details string) *AppError {
	return &AppError{Code: code, Message: message, Status: status, Details: details}
}

// WithDetails возвращает копию ошибки с деталями (не мутирует общий экземпляр).
func (e *AppError) WithDetails(details string) *AppError {
	clone := *e
	clone.Details = details
	return &clone
}

// Предопределённые ошибки. Возвращаются как значения, чтобы вызывающий код
// не мог случайно изменить общий экземпляр.
var (
	ErrInternalError      = New(InternalError, "Внутренняя ошибка сервера", http.StatusInternalServerError)
	ErrInvalidInput       = New(InvalidInput, "Некорректные входные данные", http.StatusBadRequest)
	ErrUnauthorized       = New(Unauthorized, "Требуется авторизация", http.StatusUnauthorized)
	ErrForbidden          = New(Forbidden, "Недостаточно прав", http.StatusForbidden)
	ErrNotFound           = New(NotFound, "Ресурс не найден", http.StatusNotFound)
	ErrTooManyRequests    = New(TooManyRequests, "Слишком много запросов, попробуйте позже", http.StatusTooManyRequests)
	ErrInvalidCredentials = New(InvalidCredentials, "Неверный email или пароль", http.StatusUnauthorized)
	ErrTokenRequired      = New(TokenRequired, "Требуется токен авторизации", http.StatusUnauthorized)
	ErrTokenInvalid       = New(TokenInvalid, "Неверный или истёкший токен", http.StatusUnauthorized)
	ErrTokenRevoked       = New(TokenRevoked, "Сессия завершена, требуется повторный вход", http.StatusUnauthorized)
	ErrMatchNotFound      = New(MatchNotFound, "Матч не найден", http.StatusNotFound)
	ErrSameTeams          = New(SameTeams, "Команды не могут совпадать", http.StatusBadRequest)
	ErrInvalidDate        = New(InvalidDate, "Дата матча не может быть в прошлом", http.StatusBadRequest)
	ErrUserNotFound       = New(UserNotFound, "Пользователь не найден", http.StatusNotFound)
	ErrUserExists         = New(UserExists, "Пользователь уже существует", http.StatusConflict)
	ErrInvalidRole        = New(InvalidRole, "Неверная роль", http.StatusBadRequest)
	ErrPredictionFailed   = New(PredictionFailed, "Не удалось получить прогноз", http.StatusBadGateway)
	ErrNewsNotFound       = New(NewsNotFound, "Новость не найдена", http.StatusNotFound)
	ErrNewsExists         = New(NewsExists, "Новость с таким URL уже существует", http.StatusConflict)
)

// RespondWithError отправляет клиенту структурированную ошибку.
//
// Важное свойство: наружу никогда не попадает текст внутренней ошибки (SQL,
// ошибка драйвера, паника) — только код и понятное сообщение. Подробности
// пишутся в лог сервера.
func RespondWithError(c *gin.Context, err error) {
	var appErr *AppError
	if stderrors.As(err, &appErr) {
		c.AbortWithStatusJSON(appErr.Status, appErr)
		return
	}

	requestID, _ := c.Get("requestID")
	slog.Error("необработанная ошибка",
		"error", err,
		"path", c.FullPath(),
		"request_id", requestID,
	)

	payload := *ErrInternalError
	payload.Details = "Обратитесь к администратору"
	c.AbortWithStatusJSON(payload.Status, payload)
}

// RespondWithSuccess отправляет успешный ответ.
func RespondWithSuccess(c *gin.Context, status int, data any) {
	c.JSON(status, data)
}

// Is помогает вызывающему коду проверять тип ошибки, не импортируя stdlib errors.
func Is(err error, target *AppError) bool { return stderrors.Is(err, target) }

// As обёртка над errors.As для удобства.
func As(err error, target **AppError) bool { return stderrors.As(err, target) }
