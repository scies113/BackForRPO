package service

import (
	"context"
	stderrors "errors"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/config"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
)

func TestNewsService_CreateManual(t *testing.T) {
	t.Run("создаёт заметку, авто-тегирует команды/теги и пишет аудит в транзакции", func(t *testing.T) {
		newsRepo := newNewsRepoStub()
		matchRepo := newMatchRepo()
		auditRepo := &auditRepoStub{}
		tx := &txStub{}
		svc := NewNewsService(newsRepo, matchRepo, NewAuditService(auditRepo), tx, nil)

		created, err := svc.CreateManual(context.Background(), dto.CreateNewsRequest{
			Title:    "Травма лидера Арсенала перед матчем с Ливерпулем",
			Summary:  "Полузащитник выбыл на две недели из-за повреждения колена.",
			IsPinned: true,
		}, testActor())
		if err != nil {
			t.Fatalf("CreateManual: %v", err)
		}
		if !created.IsManual || !created.IsPinned {
			t.Errorf("ожидались is_manual=true и is_pinned=true: %+v", created)
		}
		if created.Source != "Редакция" {
			t.Errorf("источник по умолчанию должен быть 'Редакция', получено %q", created.Source)
		}
		if created.URL != nil {
			t.Errorf("у ручной заметки без ссылки URL должен быть nil, получено %v", *created.URL)
		}
		if !reflect.DeepEqual([]string(created.Teams), []string{"Arsenal", "Liverpool"}) {
			t.Errorf("команды не авто-определились: %v", created.Teams)
		}
		if !reflect.DeepEqual([]string(created.Tags), []string{"injury", "match"}) {
			t.Errorf("теги не авто-определились: %v", created.Tags)
		}
		if tx.calls != 1 {
			t.Errorf("ожидался 1 вызов транзакции, получено %d", tx.calls)
		}
		if len(auditRepo.entries) != 1 || auditRepo.entries[0].Action != ActionCreate || auditRepo.entries[0].Entity != EntityNews {
			t.Errorf("запись аудита не создана: %+v", auditRepo.entries)
		}
	})

	t.Run("отклоняет невалидный тег и URL", func(t *testing.T) {
		svc := NewNewsService(newNewsRepoStub(), newMatchRepo(), NewAuditService(&auditRepoStub{}), &txStub{}, nil)

		_, err := svc.CreateManual(context.Background(), dto.CreateNewsRequest{
			Title:   "Заметка",
			Summary: "Текст заметки",
			Tags:    []string{"unknown_tag"},
		}, testActor())
		if !apperrors.Is(err, apperrors.ErrInvalidInput) {
			t.Errorf("ожидалась ErrInvalidInput на невалидный тег, получено %v", err)
		}

		_, err = svc.CreateManual(context.Background(), dto.CreateNewsRequest{
			Title:   "Заметка",
			Summary: "Текст заметки",
			URL:     "javascript:alert(1)",
		}, testActor())
		if !apperrors.Is(err, apperrors.ErrInvalidInput) {
			t.Errorf("ожидалась ErrInvalidInput на небезопасный URL, получено %v", err)
		}
	})

	t.Run("ошибка аудита прерывает создание заметки (fail-closed)", func(t *testing.T) {
		auditRepo := &auditRepoStub{err: stderrors.New("audit down")}
		svc := NewNewsService(newNewsRepoStub(), newMatchRepo(), NewAuditService(auditRepo), &txStub{}, nil)

		_, err := svc.CreateManual(context.Background(), dto.CreateNewsRequest{
			Title:   "Аналитика тура АПЛ",
			Summary: "Подробный разбор предстоящего тура.",
		}, testActor())
		if err == nil {
			t.Fatal("ожидалась ошибка при сбое аудита")
		}
	})
}

func TestNewsService_SetPinAndDelete(t *testing.T) {
	newsRepo := newNewsRepoStub(&model.News{
		ID:          10,
		Title:       "Новость АПЛ",
		Summary:     "Описание",
		Source:      "Редакция",
		PublishedAt: time.Now(),
		IsPinned:    false,
	})
	auditRepo := &auditRepoStub{}
	svc := NewNewsService(newsRepo, newMatchRepo(), NewAuditService(auditRepo), &txStub{}, nil)

	// Toggle при nil: false -> true
	updated, err := svc.SetPin(context.Background(), 10, nil, testActor())
	if err != nil {
		t.Fatalf("SetPin toggle: %v", err)
	}
	if !updated.IsPinned {
		t.Error("ожидалось is_pinned=true после переключения")
	}

	// Явное открепление: true -> false
	f := false
	updated, err = svc.SetPin(context.Background(), 10, &f, testActor())
	if err != nil {
		t.Fatalf("SetPin false: %v", err)
	}
	if updated.IsPinned {
		t.Error("ожидалось is_pinned=false")
	}

	// Отсутствующая запись -> ErrNewsNotFound
	if _, err := svc.SetPin(context.Background(), 999, nil, testActor()); !apperrors.Is(err, apperrors.ErrNewsNotFound) {
		t.Errorf("ожидалась ErrNewsNotFound, получено %v", err)
	}

	// Удаление + аудит
	if err := svc.Delete(context.Background(), 10, testActor()); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if err := svc.Delete(context.Background(), 10, testActor()); !apperrors.Is(err, apperrors.ErrNewsNotFound) {
		t.Errorf("повторное удаление должно вернуть ErrNewsNotFound, получено %v", err)
	}
	if len(auditRepo.entries) != 3 {
		t.Errorf("ожидалось 3 записи аудита (2 pin + 1 delete), получено %d", len(auditRepo.entries))
	}
}

func TestNewsService_ListAndListForMatch(t *testing.T) {
	match := &model.Match{HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now().Add(time.Hour)}
	match.ID = 5

	newsRepo := newNewsRepoStub(&model.News{
		ID:          1,
		Title:       "Дерби Лондона",
		Summary:     "Превью",
		Source:      "Чемпионат",
		PublishedAt: time.Now(),
		Teams:       model.StringSlice{"Arsenal", "Chelsea"},
		Tags:        model.StringSlice{"match"},
	})
	svc := NewNewsService(newsRepo, newMatchRepo(match), NewAuditService(&auditRepoStub{}), &txStub{}, nil)

	res, err := svc.List(context.Background(), dto.NewsFilter{Team: "Арсенал", Tag: "match", Search: "Дерби"})
	if err != nil {
		t.Fatalf("List: %v", err)
	}
	if len(res.Data) != 1 || newsRepo.lastQuery.Team != "Arsenal" || newsRepo.lastQuery.Tag != "match" {
		t.Errorf("фильтры списка неверны: query=%+v, res=%+v", newsRepo.lastQuery, res)
	}

	if _, err := svc.List(context.Background(), dto.NewsFilter{Tag: "badtag"}); !apperrors.Is(err, apperrors.ErrInvalidInput) {
		t.Errorf("ожидалась ErrInvalidInput на неверный тег фильтра, получено %v", err)
	}

	matchNews, err := svc.ListForMatch(context.Background(), 5, 10)
	if err != nil {
		t.Fatalf("ListForMatch: %v", err)
	}
	if len(matchNews) != 1 || !reflect.DeepEqual(newsRepo.lastTeams, []string{"Arsenal", "Chelsea"}) || newsRepo.lastLimit != 10 {
		t.Errorf("ListForMatch передал неверные параметры: teams=%v limit=%d", newsRepo.lastTeams, newsRepo.lastLimit)
	}

	if _, err := svc.ListForMatch(context.Background(), 404, 8); !apperrors.Is(err, apperrors.ErrMatchNotFound) {
		t.Errorf("ожидалась ErrMatchNotFound, получено %v", err)
	}
}

func TestNewsService_SyncNow(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(sampleRSSFixture))
	}))
	defer srv.Close()

	newsRepo := newNewsRepoStub()
	auditRepo := &auditRepoStub{}
	tx := &txStub{}
	worker := NewNewsWorker(config.NewsConfig{
		RSSFeeds:     []string{srv.URL},
		SyncInterval: 15 * time.Minute,
		FetchTimeout: 3 * time.Second,
	}, newsRepo)
	svc := NewNewsService(newsRepo, newMatchRepo(), NewAuditService(auditRepo), tx, worker)

	resp, inserted, err := svc.SyncNow(context.Background(), testActor())
	if err != nil {
		t.Fatalf("SyncNow: %v", err)
	}
	if resp.Added != 3 || resp.Checked != 5 || len(inserted) != 3 {
		t.Fatalf("неожиданный результат SyncNow: resp=%+v len(inserted)=%d", resp, len(inserted))
	}
	if len(auditRepo.entries) != 1 || auditRepo.entries[0].Action != ActionSync || auditRepo.entries[0].Entity != EntityNews {
		t.Errorf("синхронизация должна фиксироваться в аудите: %+v", auditRepo.entries)
	}
}
