package service

import (
	"context"
	stderrors "errors"
	"testing"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

func newMatchServiceUnderTest(matches *matchRepoStub, audit *auditRepoStub, tx *txStub) *MatchService {
	return NewMatchService(matches, NewAuditService(audit), tx)
}

func TestMatchService_Create(t *testing.T) {
	t.Run("создаёт матч и пишет аудит в одной транзакции", func(t *testing.T) {
		repo := newMatchRepo()
		audit := &auditRepoStub{}
		tx := &txStub{}
		svc := newMatchServiceUnderTest(repo, audit, tx)

		match, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(48 * time.Hour),
		}, testActor())
		if err != nil {
			t.Fatalf("Create вернул ошибку: %v", err)
		}
		if match.ID == 0 {
			t.Error("матч должен получить идентификатор после сохранения")
		}
		if tx.calls != 1 {
			t.Errorf("ожидалась одна транзакция, получено %d", tx.calls)
		}
		if len(audit.entries) != 1 {
			t.Fatalf("ожидалась одна запись аудита, получено %d", len(audit.entries))
		}

		entry := audit.entries[0]
		if entry.Action != ActionCreate || entry.Entity != EntityMatch {
			t.Errorf("неверное действие в аудите: %s/%s", entry.Action, entry.Entity)
		}
		if entry.EntityID != match.ID {
			t.Errorf("аудит ссылается на чужой матч: %d != %d", entry.EntityID, match.ID)
		}
		if entry.UserID != testActor().ID || entry.UserName != testActor().Username {
			t.Error("в аудите не зафиксирован автор операции")
		}
		if entry.IP != "192.0.2.10" || entry.RequestID != "req-1" {
			t.Error("в аудите не зафиксирован контекст запроса (IP/request_id)")
		}
		if !entry.Success {
			t.Error("успешная операция должна иметь success=true")
		}
	})

	t.Run("обрезает пробелы в названиях команд", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		match, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "  Liverpool  ", AwayTeam: " Everton ", MatchDate: time.Now().Add(time.Hour),
		}, testActor())
		if err != nil {
			t.Fatalf("Create вернул ошибку: %v", err)
		}
		if match.HomeTeam != "Liverpool" || match.AwayTeam != "Everton" {
			t.Errorf("названия не нормализованы: %q vs %q", match.HomeTeam, match.AwayTeam)
		}
	})

	t.Run("отклоняет совпадающие команды", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		_, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Arsenal", MatchDate: time.Now().Add(time.Hour),
		}, testActor())
		if !hasError(err, apperrors.ErrSameTeams) {
			t.Errorf("ожидалась ErrSameTeams, получено %v", err)
		}
	})

	t.Run("отклоняет совпадающие команды без учёта регистра", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		_, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "Chelsea", AwayTeam: "chelsea", MatchDate: time.Now().Add(time.Hour),
		}, testActor())
		if !hasError(err, apperrors.ErrSameTeams) {
			t.Errorf("ожидалась ErrSameTeams, получено %v", err)
		}
	})

	t.Run("отклоняет дату в прошлом", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		_, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(-time.Hour),
		}, testActor())
		if !hasError(err, apperrors.ErrInvalidDate) {
			t.Errorf("ожидалась ErrInvalidDate, получено %v", err)
		}
	})

	t.Run("отклоняет пустое название команды", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		_, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "   ", AwayTeam: "Chelsea", MatchDate: time.Now().Add(time.Hour),
		}, testActor())
		if !stderrors.Is(err, apperrors.ErrInvalidInput) {
			t.Errorf("ожидалась ErrInvalidInput, получено %v", err)
		}
	})

	t.Run("не пишет аудит, если операция не выполнена", func(t *testing.T) {
		repo := newMatchRepo()
		repo.createErr = stderrors.New("db down")
		audit := &auditRepoStub{}
		svc := newMatchServiceUnderTest(repo, audit, &txStub{})

		_, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(time.Hour),
		}, testActor())
		if err == nil {
			t.Fatal("ожидалась ошибка хранилища")
		}
		if len(audit.entries) != 0 {
			t.Error("аудит не должен писаться, если операция не выполнена")
		}
	})

	t.Run("возвращает ошибку, если аудит недоступен (fail-closed)", func(t *testing.T) {
		audit := &auditRepoStub{err: stderrors.New("audit unavailable")}
		svc := newMatchServiceUnderTest(newMatchRepo(), audit, &txStub{})

		_, err := svc.Create(context.Background(), dto.CreateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(time.Hour),
		}, testActor())
		if err == nil {
			t.Fatal("операция должна считаться неуспешной, если аудит не записан")
		}
	})
}

func TestMatchService_Get(t *testing.T) {
	t.Run("возвращает матч", func(t *testing.T) {
		existing := &model.Match{HomeTeam: "Arsenal", AwayTeam: "Chelsea"}
		existing.ID = 5
		svc := newMatchServiceUnderTest(newMatchRepo(existing), &auditRepoStub{}, &txStub{})

		got, err := svc.Get(context.Background(), 5)
		if err != nil {
			t.Fatalf("Get вернул ошибку: %v", err)
		}
		if got.ID != 5 {
			t.Errorf("ожидался матч 5, получен %d", got.ID)
		}
	})

	t.Run("переводит отсутствие записи в 404", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		_, err := svc.Get(context.Background(), 999)
		if !hasError(err, apperrors.ErrMatchNotFound) {
			t.Errorf("ожидалась ErrMatchNotFound, получено %v", err)
		}
	})
}

func TestMatchService_Update(t *testing.T) {
	futureMatch := func() *model.Match {
		m := &model.Match{HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(24 * time.Hour)}
		m.ID = 1
		return m
	}

	t.Run("обновляет матч и пишет аудит", func(t *testing.T) {
		audit := &auditRepoStub{}
		tx := &txStub{}
		svc := newMatchServiceUnderTest(newMatchRepo(futureMatch()), audit, tx)

		updated, err := svc.Update(context.Background(), 1, dto.UpdateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Liverpool", MatchDate: time.Now().Add(72 * time.Hour),
		}, testActor())
		if err != nil {
			t.Fatalf("Update вернул ошибку: %v", err)
		}
		if updated.AwayTeam != "Liverpool" {
			t.Errorf("изменение не применено: %q", updated.AwayTeam)
		}
		if len(audit.entries) != 1 || audit.entries[0].Action != ActionUpdate {
			t.Error("изменение не зафиксировано в аудите")
		}
		if tx.calls != 1 {
			t.Errorf("изменение должно выполняться в транзакции, вызовов: %d", tx.calls)
		}
	})

	t.Run("запрещает перенос матча в прошлое", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(futureMatch()), &auditRepoStub{}, &txStub{})
		_, err := svc.Update(context.Background(), 1, dto.UpdateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(-48 * time.Hour),
		}, testActor())
		if !hasError(err, apperrors.ErrInvalidDate) {
			t.Errorf("ожидалась ErrInvalidDate, получено %v", err)
		}
	})

	t.Run("разрешает корректировку уже прошедшего матча", func(t *testing.T) {
		past := &model.Match{HomeTeam: "Arsenl", AwayTeam: "Chelsea", MatchDate: time.Now().Add(-48 * time.Hour)}
		past.ID = 2
		svc := newMatchServiceUnderTest(newMatchRepo(past), &auditRepoStub{}, &txStub{})

		updated, err := svc.Update(context.Background(), 2, dto.UpdateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: past.MatchDate,
		}, testActor())
		if err != nil {
			t.Fatalf("исправление опечатки в прошедшем матче должно быть разрешено: %v", err)
		}
		if updated.HomeTeam != "Arsenal" {
			t.Errorf("название не исправлено: %q", updated.HomeTeam)
		}
	})

	t.Run("возвращает 404 для несуществующего матча", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		_, err := svc.Update(context.Background(), 42, dto.UpdateMatchRequest{
			HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(time.Hour),
		}, testActor())
		if !hasError(err, apperrors.ErrMatchNotFound) {
			t.Errorf("ожидалась ErrMatchNotFound, получено %v", err)
		}
	})
}

func TestMatchService_Delete(t *testing.T) {
	t.Run("удаляет матч и пишет аудит", func(t *testing.T) {
		existing := &model.Match{HomeTeam: "Arsenal", AwayTeam: "Chelsea"}
		existing.ID = 3
		repo := newMatchRepo(existing)
		audit := &auditRepoStub{}
		tx := &txStub{}
		svc := newMatchServiceUnderTest(repo, audit, tx)

		if err := svc.Delete(context.Background(), 3, testActor()); err != nil {
			t.Fatalf("Delete вернул ошибку: %v", err)
		}
		if repo.deleteCnt != 1 {
			t.Errorf("ожидалось одно удаление, получено %d", repo.deleteCnt)
		}
		if len(audit.entries) != 1 || audit.entries[0].Action != ActionDelete {
			t.Error("удаление не зафиксировано в аудите")
		}
		if tx.calls != 1 {
			t.Errorf("удаление должно выполняться в транзакции, вызовов: %d", tx.calls)
		}
	})

	t.Run("возвращает 404 для несуществующего матча", func(t *testing.T) {
		svc := newMatchServiceUnderTest(newMatchRepo(), &auditRepoStub{}, &txStub{})
		if err := svc.Delete(context.Background(), 404, testActor()); !hasError(err, apperrors.ErrMatchNotFound) {
			t.Errorf("ожидалась ErrMatchNotFound, получено %v", err)
		}
	})
}

func TestMatchService_List(t *testing.T) {
	t.Run("нормализует размер страницы", func(t *testing.T) {
		repo := newMatchRepo()
		svc := newMatchServiceUnderTest(repo, &auditRepoStub{}, &txStub{})

		if _, err := svc.List(context.Background(), dto.MatchFilter{Page: 2, Limit: 1000}); err != nil {
			t.Fatalf("List вернул ошибку: %v", err)
		}
		if repo.lastQuery.Limit != 100 {
			t.Errorf("лимит должен быть ограничен 100, получено %d", repo.lastQuery.Limit)
		}
		if repo.lastQuery.Offset != 100 {
			t.Errorf("смещение должно быть 100, получено %d", repo.lastQuery.Offset)
		}
	})

	t.Run("передаёт фильтр по команде в хранилище", func(t *testing.T) {
		repo := newMatchRepo()
		svc := newMatchServiceUnderTest(repo, &auditRepoStub{}, &txStub{})

		if _, err := svc.List(context.Background(), dto.MatchFilter{Team: " Arsenal "}); err != nil {
			t.Fatalf("List вернул ошибку: %v", err)
		}
		if repo.lastQuery.Team != "Arsenal" {
			t.Errorf("фильтр не нормализован: %q", repo.lastQuery.Team)
		}
	})

	t.Run("считает количество страниц", func(t *testing.T) {
		repo := newMatchRepo()
		repo.total = 45
		svc := newMatchServiceUnderTest(repo, &auditRepoStub{}, &txStub{})

		resp, err := svc.List(context.Background(), dto.MatchFilter{Page: 1, Limit: 20})
		if err != nil {
			t.Fatalf("List вернул ошибку: %v", err)
		}
		if resp.Pagination.TotalPages != 3 {
			t.Errorf("ожидалось 3 страницы, получено %d", resp.Pagination.TotalPages)
		}
		if resp.Pagination.Total != 45 {
			t.Errorf("ожидалось 45 записей, получено %d", resp.Pagination.Total)
		}
	})

	t.Run("пробрасывает ошибку хранилища", func(t *testing.T) {
		repo := newMatchRepo()
		repo.listErr = stderrors.New("timeout")
		svc := newMatchServiceUnderTest(repo, &auditRepoStub{}, &txStub{})

		if _, err := svc.List(context.Background(), dto.MatchFilter{}); err == nil {
			t.Fatal("ожидалась ошибка хранилища")
		}
	})
}

func TestMapMatchError(t *testing.T) {
	if err := mapMatchError(nil); err != nil {
		t.Errorf("nil должен оставаться nil, получено %v", err)
	}
	if err := mapMatchError(repository.ErrNotFound); !hasError(err, apperrors.ErrMatchNotFound) {
		t.Errorf("ErrNotFound должен превращаться в ErrMatchNotFound, получено %v", err)
	}
	original := stderrors.New("boom")
	if err := mapMatchError(original); !stderrors.Is(err, original) {
		t.Errorf("неизвестная ошибка должна пробрасываться как есть, получено %v", err)
	}
}
