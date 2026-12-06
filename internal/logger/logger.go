// Package logger настраивает структурированное логирование на стандартном
// log/slog: JSON в production, читаемый текст в development.
//
// Ранее использовался zap; переход на slog убрал внешнюю зависимость и дал
// единый API (key/value) во всех слоях, включая HTTP-middleware и БД.
package logger

import (
	"log/slog"
	"os"
	"strings"
)

// Init настраивает глобальный логгер приложения.
func Init(level, env string) {
	opts := &slog.HandlerOptions{
		Level:     parseLevel(level),
		AddSource: strings.EqualFold(env, "development"),
	}

	var handler slog.Handler
	if strings.EqualFold(env, "production") {
		handler = slog.NewJSONHandler(os.Stdout, opts)
	} else {
		handler = slog.NewTextHandler(os.Stdout, opts)
	}

	l := slog.New(handler)
	slog.SetDefault(l)
}

func parseLevel(raw string) slog.Level {
	switch strings.ToLower(strings.TrimSpace(raw)) {
	case "debug":
		return slog.LevelDebug
	case "warn", "warning":
		return slog.LevelWarn
	case "error":
		return slog.LevelError
	default:
		return slog.LevelInfo
	}
}

// Debug логирует сообщение уровня debug.
func Debug(msg string, args ...any) { slog.Debug(msg, args...) }

// Info логирует сообщение уровня info.
func Info(msg string, args ...any) { slog.Info(msg, args...) }

// Warn логирует сообщение уровня warn.
func Warn(msg string, args ...any) { slog.Warn(msg, args...) }

// Error логирует сообщение уровня error.
func Error(msg string, args ...any) { slog.Error(msg, args...) }

// With возвращает логгер с постоянными атрибутами.
func With(args ...any) *slog.Logger { return slog.Default().With(args...) }
