//go:build integration

// Интеграционные тесты репозиториев на реальном PostgreSQL.
//
// Запуск (нужна поднятая БД):
//
//	TEST_DB_DSN="host=localhost port=5433 user=postgres password=... dbname=football_stats sslmode=disable" \
//	  go test ./internal/repository -tags=integration -count=1 -cover
//
// Каждый тест выполняется внутри транзакции и откатывается: данные в БД
// не остаются, поэтому можно работать на той же базе, что и приложение.
// Без TEST_DB_DSN тесты пропускаются. Если DSN задан, сбой подключения — ошибка.
// Схема должна быть подготовлена миграциями; тесты не меняют её через AutoMigrate.
package repository

import (
	"context"
	stderrors "errors"
	"os"
	"reflect"
	"testing"
	"time"

	"BackendFootball/internal/model"

	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// errRollback прерывает транзакцию после проверок: так тест не оставляет данных.
var errRollback = stderrors.New("rollback теста")

func testDB(t *testing.T) *gorm.DB {
	t.Helper()

	dsn := os.Getenv("TEST_DB_DSN")
	if dsn == "" {
		t.Skip("TEST_DB_DSN не задан — интеграционные тесты пропущены")
	}

	db, err := gorm.Open(postgres.Open(dsn), &gorm.Config{
		TranslateError: true,
		Logger:         logger.Default.LogMode(logger.Silent),
	})
	if err != nil {
		t.Fatalf("нет подключения к тестовой БД: %v", err)
	}

	sqlDB, err := db.DB()
	if err != nil {
		t.Fatalf("пул соединений: %v", err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	if err := sqlDB.PingContext(ctx); err != nil {
		t.Fatalf("тестовая БД недоступна: %v", err)
	}
	var schema struct {
		Version int
		Dirty   bool
	}
	if err := db.Raw("SELECT version, dirty FROM schema_migrations").Scan(&schema).Error; err != nil || schema.Version < 10 || schema.Dirty {
		t.Fatalf("нужна чистая схема версии >= 10 из миграций (version=%d, dirty=%v, error=%v)", schema.Version, schema.Dirty, err)
	}
	return db
}

// inTx выполняет сценарий в транзакции и откатывает её в конце.
func inTx(t *testing.T, db *gorm.DB, fn func(ctx context.Context)) {
	t.Helper()
	tx := NewTxManager(db)
	err := tx.WithTx(context.Background(), func(ctx context.Context) error {
		fn(ctx)
		return errRollback
	})
	if !stderrors.Is(err, errRollback) {
		t.Fatalf("транзакция завершилась неожиданно: %v", err)
	}
}

func TestMatchRepository_CRUD(t *testing.T) {
	db := testDB(t)
	repo := NewMatchRepository(db)

	inTx(t, db, func(ctx context.Context) {
		match := &model.Match{
			HomeTeam:  "Integration Arsenal",
			AwayTeam:  "Integration Chelsea",
			MatchDate: time.Now().Add(24 * time.Hour).Truncate(time.Second),
		}
		if err := repo.Create(ctx, match); err != nil {
			t.Fatalf("Create: %v", err)
		}
		if match.ID == 0 {
			t.Fatal("Create не заполнил идентификатор")
		}

		got, err := repo.GetByID(ctx, match.ID)
		if err != nil {
			t.Fatalf("GetByID: %v", err)
		}
		if got.HomeTeam != match.HomeTeam || got.AwayTeam != match.AwayTeam {
			t.Errorf("данные искажены: %+v", got)
		}

		got.AwayTeam = "Integration Everton"
		if err := repo.Update(ctx, got); err != nil {
			t.Fatalf("Update: %v", err)
		}
		again, err := repo.GetByID(ctx, match.ID)
		if err != nil {
			t.Fatalf("GetByID после Update: %v", err)
		}
		if again.AwayTeam != "Integration Everton" {
			t.Errorf("изменение не сохранено: %q", again.AwayTeam)
		}

		if err := repo.Delete(ctx, match.ID); err != nil {
			t.Fatalf("Delete: %v", err)
		}
		if _, err := repo.GetByID(ctx, match.ID); !stderrors.Is(err, ErrNotFound) {
			t.Errorf("после удаления ожидалась ErrNotFound, получено %v", err)
		}
	})
}

func TestMatchRepository_ListFilters(t *testing.T) {
	db := testDB(t)
	repo := NewMatchRepository(db)

	inTx(t, db, func(ctx context.Context) {
		base := time.Now().Add(48 * time.Hour).Truncate(time.Second)
		fixtures := []*model.Match{
			{HomeTeam: "ListTeam", AwayTeam: "List Opponent B", MatchDate: base},
			{HomeTeam: "ListTeam", AwayTeam: "List Opponent C", MatchDate: base.Add(24 * time.Hour)},
			{HomeTeam: "Other A", AwayTeam: "Other B", MatchDate: base.Add(48 * time.Hour)},
		}
		for _, m := range fixtures {
			if err := repo.Create(ctx, m); err != nil {
				t.Fatalf("Create: %v", err)
			}
		}

		items, total, err := repo.List(ctx, MatchQuery{Team: "ListTeam", ListOptions: ListOptions{Limit: 10}})
		if err != nil {
			t.Fatalf("List: %v", err)
		}
		if total != 2 {
			t.Errorf("ожидалось 2 матча по фильтру, получено %d", total)
		}
		if len(items) != 2 {
			t.Errorf("ожидалось 2 записи, получено %d", len(items))
		}

		// Пагинация: страница по одной записи, вторая страница не пустая.
		page1, _, err := repo.List(ctx, MatchQuery{Team: "ListTeam", ListOptions: ListOptions{Limit: 1, Offset: 0}})
		if err != nil {
			t.Fatalf("List page1: %v", err)
		}
		page2, _, err := repo.List(ctx, MatchQuery{Team: "ListTeam", ListOptions: ListOptions{Limit: 1, Offset: 1}})
		if err != nil {
			t.Fatalf("List page2: %v", err)
		}
		if len(page1) != 1 || len(page2) != 1 {
			t.Fatalf("пагинация работает неверно: %d / %d", len(page1), len(page2))
		}
		if page1[0].ID == page2[0].ID {
			t.Error("вторая страница повторяет первую")
		}

		// Сортировка по дате по возрастанию.
		if !page1[0].MatchDate.Before(page2[0].MatchDate) {
			t.Error("нарушена сортировка по дате")
		}

		// Фильтр по дате вместе с фильтром по команде, чтобы результат не зависел
		// от данных, созданных вне транзакции этого теста.
		from := base.Add(12 * time.Hour)
		byDate, totalByDate, err := repo.List(ctx, MatchQuery{
			Team: "ListTeam", DateFrom: &from, ListOptions: ListOptions{Limit: 10},
		})
		if err != nil {
			t.Fatalf("List by date: %v", err)
		}
		if len(byDate) != 1 || totalByDate != 1 {
			t.Errorf("фильтр по дате вернул %d записей (total=%d), ожидалось 1", len(byDate), totalByDate)
		}
	})
}

func TestUserRepository(t *testing.T) {
	db := testDB(t)
	repo := NewUserRepository(db)

	inTx(t, db, func(ctx context.Context) {
		roleName := "integration_role_" + time.Now().Format("150405.000000")
		role := &model.Role{Name: roleName}
		if err := Conn(ctx, db).Create(role).Error; err != nil {
			t.Fatalf("создание роли: %v", err)
		}

		user := &model.User{
			Username: "integration_user",
			Email:    "integration_" + time.Now().Format("150405.000000") + "@example.com",
			RoleID:   role.ID,
		}
		if err := user.SetPassword("strong-password"); err != nil {
			t.Fatalf("хеширование пароля: %v", err)
		}
		if err := repo.Create(ctx, user); err != nil {
			t.Fatalf("Create: %v", err)
		}

		// Дубликат по email проверяем через SAVEPOINT: ошибка уникальности
		// обрывает текущую транзакцию, а нам нужно продолжить проверки.
		txDB := Conn(ctx, db)
		if err := txDB.SavePoint("before_duplicate").Error; err != nil {
			t.Fatalf("savepoint: %v", err)
		}
		dup := &model.User{Username: "integration_user2", Email: user.Email, RoleID: role.ID}
		_ = dup.SetPassword("strong-password")
		dupErr := repo.Create(ctx, dup)
		if err := txDB.RollbackTo("before_duplicate").Error; err != nil {
			t.Fatalf("rollback to savepoint: %v", err)
		}
		if !stderrors.Is(dupErr, ErrDuplicate) {
			t.Errorf("ожидалась ErrDuplicate, получено %v", dupErr)
		}

		found, err := repo.GetByEmail(ctx, user.Email)
		if err != nil {
			t.Fatalf("GetByEmail: %v", err)
		}
		if !found.CheckPassword("strong-password") {
			t.Error("пароль не прошёл проверку после чтения из БД")
		}
		if found.Role.Name != role.Name {
			t.Errorf("роль не подгружена: %q", found.Role.Name)
		}

		byID, err := repo.GetByID(ctx, user.ID)
		if err != nil {
			t.Fatalf("GetByID: %v", err)
		}
		if byID.Email != user.Email {
			t.Errorf("GetByID вернул не того пользователя: %+v", byID)
		}

		if _, err := repo.GetByEmail(ctx, "missing@example.com"); !stderrors.Is(err, ErrNotFound) {
			t.Errorf("ожидалась ErrNotFound, получено %v", err)
		}
	})
}

func TestPredictionRepository_Upsert(t *testing.T) {
	db := testDB(t)
	matches := NewMatchRepository(db)
	predictions := NewPredictionRepository(db)

	inTx(t, db, func(ctx context.Context) {
		match := &model.Match{
			HomeTeam: "Pred A", AwayTeam: "Pred B",
			MatchDate: time.Now().Add(72 * time.Hour).Truncate(time.Second),
		}
		if err := matches.Create(ctx, match); err != nil {
			t.Fatalf("создание матча: %v", err)
		}

		first := &model.Prediction{MatchID: match.ID, HomeWinProb: 50, DrawProb: 30, AwayWinProb: 20, ModelVersion: "v3.0-b"}
		if err := predictions.Upsert(ctx, first); err != nil {
			t.Fatalf("Upsert: %v", err)
		}

		// Повторная вставка не должна падать: возвращается ErrDuplicate.
		second := &model.Prediction{MatchID: match.ID, HomeWinProb: 10, DrawProb: 10, AwayWinProb: 80}
		if err := predictions.Upsert(ctx, second); !stderrors.Is(err, ErrDuplicate) {
			t.Errorf("ожидалась ErrDuplicate, получено %v", err)
		}

		got, err := predictions.GetByMatchID(ctx, match.ID)
		if err != nil {
			t.Fatalf("GetByMatchID: %v", err)
		}
		if got.HomeWinProb != 50 || got.ModelVersion != "v3.0-b" {
			t.Errorf("сохранён не первый прогноз: %+v", got)
		}
	})
}

func TestAuditRepository_Persistence(t *testing.T) {
	db := testDB(t)
	repo := NewAuditRepository(db)

	inTx(t, db, func(ctx context.Context) {
		denied := &model.AuditLog{
			UserID: 1, UserName: "fan", Action: "ACCESS_DENIED",
			Entity: "Endpoint", Detail: "POST /api/matches",
			Success: false, IP: "127.0.0.1", UserAgent: "curl/8",
			RequestID: "req-int-1", Timestamp: time.Now(),
		}
		if err := repo.Create(ctx, denied); err != nil {
			t.Fatalf("Create: %v", err)
		}

		// Ключевая проверка: success=false не должен подменяться значением по умолчанию.
		var stored model.AuditLog
		if err := Conn(ctx, db).First(&stored, denied.ID).Error; err != nil {
			t.Fatalf("чтение записи: %v", err)
		}
		if stored.Success {
			t.Error("success=false сохранён как true: проверьте gorm-тег default у поля")
		}
		if stored.Detail != "POST /api/matches" || stored.RequestID != "req-int-1" {
			t.Errorf("контекст записи искажён: %+v", stored)
		}

		items, total, err := repo.List(ctx, AuditQuery{
			UserID: 1, Action: "ACCESS_DENIED",
			ListOptions: ListOptions{Limit: 10},
		})
		if err != nil {
			t.Fatalf("List: %v", err)
		}
		if total < 1 {
			t.Errorf("фильтр по действию не нашёл запись (total=%d)", total)
		}
		if len(items) < 1 {
			t.Fatal("List вернул пустой список")
		}
		if !reflect.DeepEqual(items[0].Action, "ACCESS_DENIED") {
			t.Errorf("неверное действие в выборке: %q", items[0].Action)
		}
	})
}

func TestSessionRepository(t *testing.T) {
	db := testDB(t)
	users := NewUserRepository(db)
	sessions := NewSessionRepository(db)

	inTx(t, db, func(ctx context.Context) {
		roleName := "session_role_" + time.Now().Format("150405.000000")
		role := &model.Role{Name: roleName}
		if err := Conn(ctx, db).Create(role).Error; err != nil {
			t.Fatalf("создание роли: %v", err)
		}
		user := &model.User{
			Username: "session_user",
			Email:    "session_" + time.Now().Format("150405.000000") + "@example.com",
			RoleID:   role.ID,
		}
		_ = user.SetPassword("strong-password")
		if err := users.Create(ctx, user); err != nil {
			t.Fatalf("создание пользователя: %v", err)
		}

		session := &model.Session{
			UserID:    user.ID,
			TokenID:   "token-" + time.Now().Format("150405.000000"),
			ExpiresAt: time.Now().Add(time.Hour),
			IP:        "127.0.0.1",
		}
		if err := sessions.Create(ctx, session); err != nil {
			t.Fatalf("Create: %v", err)
		}

		found, err := sessions.GetByTokenID(ctx, session.TokenID)
		if err != nil {
			t.Fatalf("GetByTokenID: %v", err)
		}
		if !found.IsActive(time.Now()) {
			t.Error("новая сессия должна быть активной")
		}

		if err := sessions.Revoke(ctx, session.TokenID, time.Now()); err != nil {
			t.Fatalf("Revoke: %v", err)
		}
		revoked, err := sessions.GetByTokenID(ctx, session.TokenID)
		if err != nil {
			t.Fatalf("GetByTokenID после Revoke: %v", err)
		}
		if revoked.IsActive(time.Now()) {
			t.Error("после Revoke сессия не должна быть активной")
		}

		if err := sessions.RevokeAllForUser(ctx, user.ID, time.Now()); err != nil {
			t.Fatalf("RevokeAllForUser: %v", err)
		}
	})
}

func TestNewsRepository(t *testing.T) {
	db := testDB(t)
	repo := NewNewsRepository(db)

	inTx(t, db, func(ctx context.Context) {
		u1 := "https://integration.local/news-1-" + time.Now().Format("150405.000000")
		u2 := "https://integration.local/news-2-" + time.Now().Format("150405.000000")
		now := time.Now().UTC().Truncate(time.Second)

		batch := []model.News{
			{
				Title:       "Травма Сака в Арсенале",
				Summary:     "Вингер пропустит тренировку",
				URL:         &u1,
				Source:      "Чемпионат",
				PublishedAt: now.Add(-2 * time.Hour),
				Teams:       model.StringSlice{"Arsenal"},
				Tags:        model.StringSlice{"injury"},
				IsPinned:    false,
			},
			{
				Title:       "Челси готовит трансфер",
				Summary:     "Клуб ищет защитника",
				URL:         &u2,
				Source:      "Sports.ru",
				PublishedAt: now.Add(-time.Hour),
				Teams:       model.StringSlice{"Chelsea"},
				Tags:        model.StringSlice{"transfer"},
				IsPinned:    false,
			},
		}

		inserted, err := repo.CreateBatchIgnoreConflict(ctx, batch)
		if err != nil {
			t.Fatalf("CreateBatchIgnoreConflict: %v", err)
		}
		if len(inserted) != 2 {
			t.Fatalf("ожидалось 2 вставленные новости, получено %d", len(inserted))
		}

		// Повторная вставка с теми же URL не создаёт дубликатов.
		insertedAgain, err := repo.CreateBatchIgnoreConflict(ctx, batch)
		if err != nil {
			t.Fatalf("CreateBatchIgnoreConflict повторно: %v", err)
		}
		if len(insertedAgain) != 0 {
			t.Errorf("ожидалось 0 новых при конфликте URL, получено %d", len(insertedAgain))
		}

		// Закрепляем более старую новость и проверяем, что она идёт первой.
		pinned, err := repo.SetPinned(ctx, inserted[0].ID, true)
		if err != nil || !pinned.IsPinned {
			t.Fatalf("SetPinned(true): err=%v item=%+v", err, pinned)
		}

		items, total, err := repo.List(ctx, NewsQuery{
			Team:        "Arsenal",
			Tag:         "injury",
			Search:      "Сака",
			ListOptions: ListOptions{Limit: 10},
		})
		if err != nil || total < 1 || len(items) < 1 || items[0].ID != inserted[0].ID {
			t.Fatalf("List с фильтрами не нашёл новость: total=%d items=%+v err=%v", total, items, err)
		}

		byTeams, err := repo.ListByTeams(ctx, []string{"Arsenal", "Chelsea"}, 10)
		if err != nil || len(byTeams) < 2 {
			t.Fatalf("ListByTeams: len=%d err=%v", len(byTeams), err)
		}
		if byTeams[0].ID != inserted[0].ID {
			t.Errorf("закреплённая новость должна идти первой, получено ID=%d", byTeams[0].ID)
		}

		// Открепляем (is_pinned=false должен записаться явно).
		unpinned, err := repo.SetPinned(ctx, inserted[0].ID, false)
		if err != nil || unpinned.IsPinned {
			t.Fatalf("SetPinned(false) не сбросил флаг: err=%v item=%+v", err, unpinned)
		}

		if err := repo.Delete(ctx, inserted[0].ID); err != nil {
			t.Fatalf("Delete: %v", err)
		}
		if _, err := repo.GetByID(ctx, inserted[0].ID); !stderrors.Is(err, ErrNotFound) {
			t.Errorf("после Delete ожидалась ErrNotFound, получено %v", err)
		}
	})
}

func TestTelegramRepository_SingleMessageUI(t *testing.T) {
	db := testDB(t)
	repo := NewTelegramRepository(db)

	inTx(t, db, func(ctx context.Context) {
		chatID := time.Now().UnixNano()
		if err := repo.UpsertSubscriber(ctx, &model.TelegramSubscriber{
			ChatID:    chatID,
			Username:  "single_ui_user",
			FirstName: "Тест",
			MinLevel:  1,
			IsActive:  true,
		}); err != nil {
			t.Fatalf("UpsertSubscriber create: %v", err)
		}

		if err := repo.UpdateSubscriberMenuMessageID(ctx, chatID, 4242); err != nil {
			t.Fatalf("UpdateSubscriberMenuMessageID: %v", err)
		}
		if err := repo.UpdateSubscriberActive(ctx, chatID, false); err != nil {
			t.Fatalf("UpdateSubscriberActive(false): %v", err)
		}

		// Повторный Upsert обновляет профиль, но не сбрасывает паузу (is_active=false) и menu_message_id.
		if err := repo.UpsertSubscriber(ctx, &model.TelegramSubscriber{
			ChatID:    chatID,
			Username:  "single_ui_user_v2",
			FirstName: "Тест2",
			MinLevel:  1,
			IsActive:  true,
		}); err != nil {
			t.Fatalf("UpsertSubscriber update: %v", err)
		}

		sub, err := repo.GetSubscriberByChatID(ctx, chatID)
		if err != nil {
			t.Fatalf("GetSubscriberByChatID: %v", err)
		}
		if sub.MenuMessageID != 4242 || sub.IsActive || sub.Username != "single_ui_user_v2" {
			t.Fatalf("неожиданное состояние подписчика: %+v", sub)
		}
	})
}
