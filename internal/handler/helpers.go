package handler

import (
	stderrors "errors"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/middleware"

	"github.com/gin-gonic/gin"
	"github.com/go-playground/validator/v10"
)

// actor возвращает субъекта запроса: авторизованного пользователя либо
// анонимного с метаданными запроса (IP, User-Agent, request_id).
func actor(c *gin.Context) dto.Actor {
	if a, ok := middleware.ActorFrom(c); ok {
		return a
	}
	return dto.Anonymous(c.ClientIP(), c.Request.UserAgent(), middleware.RequestIDFrom(c))
}

// tokenID возвращает идентификатор текущей сессии (claim jti).
func tokenID(c *gin.Context) string { return middleware.TokenIDFrom(c) }

// parseID разбирает числовой параметр пути.
func parseID(c *gin.Context, name string) (uint, error) {
	raw := c.Param(name)
	value, err := strconv.ParseUint(raw, 10, 32)
	if err != nil || value == 0 {
		return 0, apperrors.ErrInvalidInput.WithDetails("идентификатор должен быть положительным числом")
	}
	return uint(value), nil
}

// bindJSON разбирает тело запроса и переводит ошибки валидатора в понятные
// сообщения на русском (требование ГОСТ 19.301-79 к текстам ошибок).
func bindJSON(c *gin.Context, dst any) error {
	if err := c.ShouldBindJSON(dst); err != nil {
		return apperrors.ErrInvalidInput.WithDetails(validationDetails(err))
	}
	return nil
}

func validationDetails(err error) string {
	var verrs validator.ValidationErrors
	if !stderrors.As(err, &verrs) {
		return "тело запроса должно быть корректным JSON"
	}
	parts := make([]string, 0, len(verrs))
	for _, fe := range verrs {
		parts = append(parts, fmt.Sprintf("%s: %s", fieldName(fe.Field()), validationMessage(fe)))
	}
	return strings.Join(parts, "; ")
}

func fieldName(field string) string {
	switch field {
	case "Username":
		return "имя пользователя"
	case "Email":
		return "email"
	case "Password":
		return "пароль"
	case "Role":
		return "роль"
	case "HomeTeam":
		return "домашняя команда"
	case "AwayTeam":
		return "гостевая команда"
	case "MatchDate":
		return "дата матча"
	case "HomeXI":
		return "стартовый состав хозяев"
	case "AwayXI":
		return "стартовый состав гостей"
	case "Title":
		return "заголовок"
	case "Summary":
		return "краткое содержание"
	case "Source":
		return "источник"
	case "URL":
		return "ссылка"
	case "ImageURL":
		return "ссылка на изображение"
	default:
		return field
	}
}

func validationMessage(fe validator.FieldError) string {
	switch fe.Tag() {
	case "required":
		return "обязательное поле"
	case "email":
		return "некорректный формат email"
	case "min":
		return fmt.Sprintf("минимум %s символов", fe.Param())
	case "max":
		return fmt.Sprintf("максимум %s символов", fe.Param())
	case "len":
		return "ожидается количество элементов " + fe.Param()
	case "unique":
		return "значения должны быть уникальными"
	case "oneof":
		return "недопустимое значение, ожидается одно из: " + fe.Param()
	case "alphanumunicode":
		return "допустимы только буквы и цифры"
	default:
		return "некорректное значение"
	}
}

// parseDate разбирает дату в формате YYYY-MM-DD (query-параметр фильтра).
func parseDate(raw string) (*time.Time, error) {
	if strings.TrimSpace(raw) == "" {
		return nil, nil
	}
	t, err := time.Parse(time.DateOnly, raw)
	if err != nil {
		return nil, apperrors.ErrInvalidInput.WithDetails("дата должна быть в формате YYYY-MM-DD")
	}
	return &t, nil
}

// intQuery читает целочисленный query-параметр.
func intQuery(c *gin.Context, name string, def int) int {
	raw := c.Query(name)
	if raw == "" {
		return def
	}
	v, err := strconv.Atoi(raw)
	if err != nil {
		return def
	}
	return v
}

// boolQuery читает булев query-параметр.
func boolQuery(c *gin.Context, name string) bool {
	v, err := strconv.ParseBool(c.Query(name))
	return err == nil && v
}

// statusOK отправляет успешный ответ.
func statusOK(c *gin.Context, data any) {
	apperrors.RespondWithSuccess(c, http.StatusOK, data)
}
