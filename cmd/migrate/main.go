// Command migrate применяет и откатывает SQL-миграции схемы БД.
//
// Использование:
//
//	go run ./cmd/migrate -direction=up
//	go run ./cmd/migrate -direction=down
//	go run ./cmd/migrate -direction=force -version=6
package main

import (
	"flag"
	"fmt"
	"log/slog"
	"os"
	"path/filepath"

	"BackendFootball/internal/config"

	"github.com/golang-migrate/migrate/v4"
	_ "github.com/golang-migrate/migrate/v4/database/postgres"
	_ "github.com/golang-migrate/migrate/v4/source/file"
	"github.com/joho/godotenv"
)

func main() {
	if err := run(); err != nil {
		slog.Error("миграция не выполнена", "error", err)
		os.Exit(1)
	}
}

func run() error {
	if dir, err := os.Getwd(); err == nil {
		_ = godotenv.Load(filepath.Join(dir, ".env"))
	}

	direction := flag.String("direction", "up", "направление: up, down, force")
	version := flag.Int("version", -1, "версия для force")
	path := flag.String("path", "migrations", "каталог с SQL-миграциями")
	flag.Parse()

	dbCfg, err := config.LoadDB()
	if err != nil {
		return err
	}

	m, err := migrate.New("file://"+*path, dbCfg.URL())
	if err != nil {
		return fmt.Errorf("инициализация мигратора: %w", err)
	}
	defer func() {
		srcErr, dbErr := m.Close()
		if srcErr != nil {
			slog.Warn("закрытие источника миграций", "error", srcErr)
		}
		if dbErr != nil {
			slog.Warn("закрытие соединения мигратора", "error", dbErr)
		}
	}()

	switch *direction {
	case "up":
		if err := m.Up(); err != nil {
			if err == migrate.ErrNoChange {
				slog.Info("новых миграций нет")
				break
			}
			return fmt.Errorf("применение миграций: %w", err)
		}
		slog.Info("миграции применены")

	case "down":
		if err := m.Down(); err != nil {
			if err == migrate.ErrNoChange {
				slog.Info("нечего откатывать")
				break
			}
			return fmt.Errorf("откат миграций: %w", err)
		}
		slog.Info("миграции откачены")

	case "force":
		if *version < 0 {
			return fmt.Errorf("для force требуется -version=N")
		}
		if err := m.Force(*version); err != nil {
			return fmt.Errorf("принудительная установка версии: %w", err)
		}
		slog.Info("версия установлена принудительно", "version", *version)

	default:
		return fmt.Errorf("неизвестное направление %q (допустимо: up, down, force)", *direction)
	}

	ver, dirty, err := m.Version()
	if err != nil {
		if err == migrate.ErrNilVersion {
			slog.Info("текущая версия схемы: не установлена")
			return nil
		}
		return fmt.Errorf("чтение версии схемы: %w", err)
	}
	slog.Info("текущая версия схемы", "version", ver, "dirty", dirty)
	return nil
}
