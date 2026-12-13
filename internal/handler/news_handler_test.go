package handler_test

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/handler"
	"BackendFootball/internal/model"

	"github.com/gin-gonic/gin"
)

type fakeNews struct {
	lastFilter dto.NewsFilter
	lastID     uint
	lastLimit  int
	createReq  dto.CreateNewsRequest
	lastPin    *bool
	err        error
	syncResp   dto.NewsSyncResponse
}

func (f *fakeNews) List(ctx context.Context, filter dto.NewsFilter) (dto.NewsListResponse, error) {
	f.lastFilter = filter
	if f.err != nil {
		return dto.NewsListResponse{}, f.err
	}
	return dto.NewsListResponse{
		Data: []dto.NewsResponse{{
			ID:          1,
			Title:       "Сака вернулся к тренировкам",
			Summary:     "Лидер Арсенала готов к игре",
			Source:      "Чемпионат",
			PublishedAt: time.Now(),
			Teams:       []string{"Arsenal"},
			Tags:        []string{"injury"},
			IsPinned:    true,
		}},
		Pagination: dto.Pagination{Page: filter.Page, Limit: filter.Limit, Total: 1, TotalPages: 1},
	}, nil
}

func (f *fakeNews) Get(ctx context.Context, id uint) (*model.News, error) {
	f.lastID = id
	if f.err != nil {
		return nil, f.err
	}
	return &model.News{
		ID:          id,
		Title:       "Новость АПЛ",
		Summary:     "Описание",
		Source:      "Sports.ru",
		PublishedAt: time.Now(),
		Teams:       model.StringSlice{"Chelsea"},
		Tags:        model.StringSlice{"transfer"},
	}, nil
}

func (f *fakeNews) ListForMatch(ctx context.Context, matchID uint, limit int) ([]model.News, error) {
	f.lastID = matchID
	f.lastLimit = limit
	if f.err != nil {
		return nil, f.err
	}
	return []model.News{{
		ID:          2,
		Title:       "Превью дерби",
		Summary:     "Арсенал против Челси",
		Source:      "Редакция",
		PublishedAt: time.Now(),
		Teams:       model.StringSlice{"Arsenal", "Chelsea"},
		Tags:        model.StringSlice{"match"},
	}}, nil
}

func (f *fakeNews) CreateManual(ctx context.Context, req dto.CreateNewsRequest, actor dto.Actor) (*model.News, error) {
	f.createReq = req
	if f.err != nil {
		return nil, f.err
	}
	return &model.News{
		ID:          42,
		Title:       req.Title,
		Summary:     req.Summary,
		Source:      "Редакция",
		PublishedAt: time.Now(),
		Teams:       model.StringSlice(req.Teams),
		Tags:        model.StringSlice(req.Tags),
		IsPinned:    req.IsPinned,
		IsManual:    true,
	}, nil
}

func (f *fakeNews) SetPin(ctx context.Context, id uint, pinned *bool, actor dto.Actor) (*model.News, error) {
	f.lastID = id
	f.lastPin = pinned
	if f.err != nil {
		return nil, f.err
	}
	state := true
	if pinned != nil {
		state = *pinned
	}
	return &model.News{ID: id, Title: "Закреплено", Summary: "Текст", Source: "Редакция", IsPinned: state}, nil
}

func (f *fakeNews) Delete(ctx context.Context, id uint, actor dto.Actor) error {
	f.lastID = id
	return f.err
}

func (f *fakeNews) SyncNow(ctx context.Context, actor dto.Actor) (dto.NewsSyncResponse, []model.News, error) {
	if f.err != nil {
		return dto.NewsSyncResponse{}, nil, f.err
	}
	return f.syncResp, nil, nil
}

func TestNewsHandler_Endpoints(t *testing.T) {
	t.Run("GET /api/news разбирает фильтры и пагинацию", func(t *testing.T) {
		svc := &fakeNews{}
		h := handler.NewNewsHandler(svc)
		r := newEngine(func(r *gin.Engine) { r.GET("/api/news", h.List) })

		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/news?team=Arsenal&tag=injury&search=Сака&page=2&limit=10", nil))

		if w.Code != http.StatusOK {
			t.Fatalf("ожидался 200, получено %d (%s)", w.Code, w.Body.String())
		}
		if svc.lastFilter.Team != "Arsenal" || svc.lastFilter.Tag != "injury" || svc.lastFilter.Search != "Сака" || svc.lastFilter.Page != 2 || svc.lastFilter.Limit != 10 {
			t.Errorf("фильтры разобраны неверно: %+v", svc.lastFilter)
		}
	})

	t.Run("GET /api/news/:id возвращает 200, 400 и 404", func(t *testing.T) {
		svc := &fakeNews{}
		h := handler.NewNewsHandler(svc)
		r := newEngine(func(r *gin.Engine) { r.GET("/api/news/:id", h.Get) })

		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/news/7", nil))
		if w.Code != http.StatusOK || svc.lastID != 7 {
			t.Fatalf("ожидался 200 для id=7, получено %d", w.Code)
		}

		wBad := httptest.NewRecorder()
		r.ServeHTTP(wBad, httptest.NewRequest(http.MethodGet, "/api/news/abc", nil))
		if wBad.Code != http.StatusBadRequest {
			t.Fatalf("ожидался 400 на нечисловой id, получено %d", wBad.Code)
		}

		svc.err = apperrors.ErrNewsNotFound
		w404 := httptest.NewRecorder()
		r.ServeHTTP(w404, httptest.NewRequest(http.MethodGet, "/api/news/404", nil))
		if w404.Code != http.StatusNotFound {
			t.Fatalf("ожидался 404, получено %d", w404.Code)
		}
	})

	t.Run("GET /api/matches/:id/news возвращает список новостей матча", func(t *testing.T) {
		svc := &fakeNews{}
		h := handler.NewNewsHandler(svc)
		r := newEngine(func(r *gin.Engine) { r.GET("/api/matches/:id/news", h.ListForMatch) })

		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/matches/9/news?limit=6", nil))
		if w.Code != http.StatusOK || svc.lastID != 9 || svc.lastLimit != 6 {
			t.Fatalf("ожидался 200 (id=9, limit=6), получено %d (%d, %d)", w.Code, svc.lastID, svc.lastLimit)
		}
	})

	t.Run("POST /api/news создаёт заметку и валидирует поля", func(t *testing.T) {
		svc := &fakeNews{}
		h := handler.NewNewsHandler(svc)
		r := newEngine(func(r *gin.Engine) {
			r.Use(withActor(dto.Actor{ID: 3, Username: "analyst", Role: "analyst"}))
			r.POST("/api/news", h.Create)
		})

		body := `{"title":"Заметка по Арсеналу","summary":"Сака вернулся в строй","teams":["Arsenal"],"tags":["injury"]}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/news", strings.NewReader(body)))
		if w.Code != http.StatusCreated {
			t.Fatalf("ожидался 201, получено %d (%s)", w.Code, w.Body.String())
		}

		wBad := httptest.NewRecorder()
		r.ServeHTTP(wBad, httptest.NewRequest(http.MethodPost, "/api/news", strings.NewReader(`{}`)))
		if wBad.Code != http.StatusBadRequest {
			t.Fatalf("ожидался 400 на пустое тело, получено %d", wBad.Code)
		}
	})

	t.Run("PATCH /api/news/:id/pin поддерживает пустое тело и явный флаг", func(t *testing.T) {
		svc := &fakeNews{}
		h := handler.NewNewsHandler(svc)
		r := newEngine(func(r *gin.Engine) {
			r.Use(withActor(dto.Actor{ID: 1, Username: "admin", Role: "admin"}))
			r.PATCH("/api/news/:id/pin", h.Pin)
		})

		w1 := httptest.NewRecorder()
		r.ServeHTTP(w1, httptest.NewRequest(http.MethodPatch, "/api/news/3/pin", nil))
		if w1.Code != http.StatusOK || svc.lastPin != nil {
			t.Fatalf("ожидался 200 и toggle (nil), получено %d (%v)", w1.Code, svc.lastPin)
		}

		w2 := httptest.NewRecorder()
		r.ServeHTTP(w2, httptest.NewRequest(http.MethodPatch, "/api/news/3/pin", strings.NewReader(`{"is_pinned":false}`)))
		if w2.Code != http.StatusOK || svc.lastPin == nil || *svc.lastPin != false {
			t.Fatalf("ожидался 200 и is_pinned=false, получено %d (%v)", w2.Code, svc.lastPin)
		}
	})

	t.Run("DELETE /api/news/:id и POST /api/news/sync", func(t *testing.T) {
		svc := &fakeNews{syncResp: dto.NewsSyncResponse{Added: 4, Checked: 12}}
		h := handler.NewNewsHandler(svc)
		r := newEngine(func(r *gin.Engine) {
			r.Use(withActor(dto.Actor{ID: 1, Username: "admin", Role: "admin"}))
			r.DELETE("/api/news/:id", h.Delete)
			r.POST("/api/news/sync", h.Sync)
		})

		wDel := httptest.NewRecorder()
		r.ServeHTTP(wDel, httptest.NewRequest(http.MethodDelete, "/api/news/5", nil))
		if wDel.Code != http.StatusOK || svc.lastID != 5 {
			t.Fatalf("ожидался 200 при удалении, получено %d", wDel.Code)
		}

		wSync := httptest.NewRecorder()
		r.ServeHTTP(wSync, httptest.NewRequest(http.MethodPost, "/api/news/sync", nil))
		if wSync.Code != http.StatusOK {
			t.Fatalf("ожидался 200 при синхронизации, получено %d", wSync.Code)
		}
		resp := decode(t, wSync)
		if resp["added"] != float64(4) || resp["checked"] != float64(12) {
			t.Errorf("неожиданный ответ sync: %+v", resp)
		}
	})
}
