package service

import (
	"context"
	stderrors "errors"
	"strings"
	"testing"
	"time"

	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
)

func TestAuditService_Log(t *testing.T) {
	t.Run("сохраняет контекст запроса и обрезает слишком длинные поля", func(t *testing.T) {
		repo := &auditRepoStub{}
		svc := NewAuditService(repo)

		longUA := strings.Repeat("A", 300)
		actor := dto.Actor{
			ID:        42,
			Username:  "analyst1",
			Role:      "analyst",
			IP:        "203.0.113.5",
			UserAgent: longUA,
			RequestID: "req-abc",
		}

		if err := svc.Log(context.Background(), AuditEntry{
			Actor: actor, Action: ActionPredict, Entity: EntityPrediction, EntityID: 11, Success: true,
		}); err != nil {
			t.Fatalf("Log вернул ошибку: %v", err)
		}

		if len(repo.entries) != 1 {
			t.Fatalf("ожидалась одна запись, получено %d", len(repo.entries))
		}
		entry := repo.entries[0]
		if entry.UserID != 42 || entry.UserName != "analyst1" {
			t.Error("неверный автор записи")
		}
		if entry.IP != "203.0.113.5" || entry.RequestID != "req-abc" {
			t.Error("контекст запроса не сохранён")
		}
		if len([]rune(entry.UserAgent)) != 255 {
			t.Errorf("User-Agent должен обрезаться до 255 символов, получено %d", len([]rune(entry.UserAgent)))
		}
		if entry.Timestamp.IsZero() {
			t.Error("ожидалась отметка времени")
		}
	})

	t.Run("возвращает ошибку хранилища (fail-closed)", func(t *testing.T) {
		repo := &auditRepoStub{err: stderrors.New("disk full")}
		svc := NewAuditService(repo)

		err := svc.Log(context.Background(), AuditEntry{Actor: testActor(), Action: ActionCreate})
		if err == nil {
			t.Fatal("ожидалась ошибка записи аудита")
		}
	})

	t.Run("LogSafe не возвращает ошибку вызывающему", func(t *testing.T) {
		repo := &auditRepoStub{err: stderrors.New("disk full")}
		svc := NewAuditService(repo)

		svc.LogSafe(context.Background(), AuditEntry{Actor: testActor(), Action: ActionLoginFailed})
	})
}

func TestAuditService_RecordAccessDenied(t *testing.T) {
	repo := &auditRepoStub{}
	svc := NewAuditService(repo)

	svc.RecordAccessDenied(context.Background(), testActor(), "POST /api/admin/users")

	if len(repo.entries) != 1 {
		t.Fatalf("ожидалась одна запись, получено %d", len(repo.entries))
	}
	entry := repo.entries[0]
	if entry.Action != ActionAccessDenied {
		t.Errorf("ожидалось действие %q, получено %q", ActionAccessDenied, entry.Action)
	}
	if entry.Success {
		t.Error("отказ в доступе должен иметь success=false")
	}
	if entry.Detail != "POST /api/admin/users" {
		t.Errorf("не указан запрещённый эндпоинт: %q", entry.Detail)
	}
}

func TestAuditService_List(t *testing.T) {
	t.Run("нормализует лимит и передаёт фильтры", func(t *testing.T) {
		repo := &auditRepoStub{total: 250}
		svc := NewAuditService(repo)
		from := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
		to := time.Date(2026, 2, 1, 0, 0, 0, 0, time.UTC)

		result, err := svc.List(context.Background(), dto.AuditFilter{
			UserID: 5, Action: ActionCreate, DateFrom: &from, DateTo: &to, Page: 2, Limit: 1000,
		})
		if err != nil {
			t.Fatalf("List вернул ошибку: %v", err)
		}

		if repo.query.Limit != 200 {
			t.Errorf("лимит должен ограничиваться 200, получено %d", repo.query.Limit)
		}
		if repo.query.Offset != 200 {
			t.Errorf("смещение должно быть 200, получено %d", repo.query.Offset)
		}
		if repo.query.UserID != 5 || repo.query.Action != ActionCreate {
			t.Error("фильтры не переданы в хранилище")
		}
		if repo.query.DateFrom == nil || repo.query.DateTo == nil {
			t.Error("фильтр по датам не передан")
		}

		if result.Pagination.Total != 250 {
			t.Errorf("ожидалось 250 записей, получено %d", result.Pagination.Total)
		}
		if result.Pagination.TotalPages != 2 {
			t.Errorf("ожидалось 2 страницы, получено %d", result.Pagination.TotalPages)
		}
	})

	t.Run("преобразует записи в ответ API", func(t *testing.T) {
		repo := &auditRepoStub{
			total: 1,
			items: []model.AuditLog{{
				UserID: 7, UserName: "operator1", Action: ActionUpdate, Entity: EntityMatch,
				EntityID: 3, Detail: "изменение даты", Success: true, IP: "127.0.0.1",
				UserAgent: "curl/8", RequestID: "r-1", Timestamp: time.Now(),
			}},
		}
		svc := NewAuditService(repo)

		result, err := svc.List(context.Background(), dto.AuditFilter{})
		if err != nil {
			t.Fatalf("List вернул ошибку: %v", err)
		}
		if len(result.Data) != 1 {
			t.Fatalf("ожидалась одна запись, получено %d", len(result.Data))
		}
		item := result.Data[0]
		if item.Action != ActionUpdate || item.Entity != EntityMatch {
			t.Error("поля записи искажены при преобразовании")
		}
		if item.IP != "127.0.0.1" || item.RequestID != "r-1" || item.Detail != "изменение даты" {
			t.Error("контекстные поля потеряны при преобразовании")
		}
	})
}
