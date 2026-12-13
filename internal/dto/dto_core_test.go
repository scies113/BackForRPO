package dto

import (
	"testing"
	"time"

	"BackendFootball/internal/model"
)

func TestMatchFilter_Normalize(t *testing.T) {
	cases := []struct {
		name       string
		in         MatchFilter
		wantPage   int
		wantLimit  int
		wantOffset int
	}{
		{"значения по умолчанию", MatchFilter{}, 1, 20, 0},
		{"ограничение сверху", MatchFilter{Page: 3, Limit: 5000}, 3, 100, 200},
		{"отрицательная страница", MatchFilter{Page: -2, Limit: -5}, 1, 20, 0},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := tc.in
			f.Normalize()
			if f.Page != tc.wantPage || f.Limit != tc.wantLimit {
				t.Errorf("получено page=%d limit=%d, ожидалось page=%d limit=%d",
					f.Page, f.Limit, tc.wantPage, tc.wantLimit)
			}
			if got := f.Offset(); got != tc.wantOffset {
				t.Errorf("offset=%d, ожидалось %d", got, tc.wantOffset)
			}
		})
	}
}

func TestAuditFilter_Normalize(t *testing.T) {
	f := AuditFilter{Limit: 1000}
	f.Normalize()
	if f.Page != 1 {
		t.Errorf("страница по умолчанию 1, получено %d", f.Page)
	}
	if f.Limit != 200 {
		t.Errorf("лимит должен ограничиваться 200, получено %d", f.Limit)
	}

	f = AuditFilter{}
	f.Normalize()
	if f.Limit != 50 {
		t.Errorf("лимит по умолчанию 50, получено %d", f.Limit)
	}
}

func TestNewMatchResponse(t *testing.T) {
	t.Run("без прогноза", func(t *testing.T) {
		m := &model.Match{HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now()}
		m.ID = 7

		resp := NewMatchResponse(m)
		if resp.ID != 7 || resp.HomeTeam != "Arsenal" {
			t.Errorf("поля искажены: %+v", resp)
		}
		if resp.Prediction != nil {
			t.Error("при отсутствии прогноза блок prediction должен быть nil")
		}
	})

	t.Run("с прогнозом", func(t *testing.T) {
		m := &model.Match{HomeTeam: "Arsenal", AwayTeam: "Chelsea"}
		m.ID = 8
		m.Prediction = &model.Prediction{MatchID: 8, HomeWinProb: 55, DrawProb: 25, AwayWinProb: 20, IsAccurate: true}

		resp := NewMatchResponse(m)
		if resp.Prediction == nil {
			t.Fatal("ожидался блок прогноза")
		}
		if resp.Prediction.HomeWinProb != 55 || !resp.Prediction.IsAccurate {
			t.Errorf("прогноз искажён: %+v", resp.Prediction)
		}
	})

	t.Run("nil-матч не паникует", func(t *testing.T) {
		if resp := NewMatchResponse(nil); resp.ID != 0 {
			t.Errorf("ожидалась пустая структура, получено %+v", resp)
		}
	})
}

func TestNewMatchListResponse(t *testing.T) {
	items := []model.Match{
		{HomeTeam: "A", AwayTeam: "B"},
		{HomeTeam: "C", AwayTeam: "D"},
	}
	f := MatchFilter{Page: 2, Limit: 2}

	resp := NewMatchListResponse(items, 5, f)
	if len(resp.Data) != 2 {
		t.Errorf("ожидалось 2 элемента, получено %d", len(resp.Data))
	}
	if resp.Pagination.Total != 5 || resp.Pagination.Page != 2 || resp.Pagination.Limit != 2 {
		t.Errorf("пагинация искажена: %+v", resp.Pagination)
	}
	if resp.Pagination.TotalPages != 3 {
		t.Errorf("ожидалось 3 страницы, получено %d", resp.Pagination.TotalPages)
	}

	empty := NewMatchListResponse(nil, 0, MatchFilter{Limit: 20})
	if len(empty.Data) != 0 {
		t.Error("пустая выборка должна сериализоваться как [] а не null")
	}
	if empty.Pagination.TotalPages != 0 {
		t.Errorf("для пустой выборки страниц 0, получено %d", empty.Pagination.TotalPages)
	}
}

func TestActor(t *testing.T) {
	anon := Anonymous("10.0.0.1", "curl/8", "req-9")
	if anon.ID != 0 {
		t.Error("анонимный актор не должен иметь идентификатор")
	}
	if anon.IP != "10.0.0.1" || anon.RequestID != "req-9" {
		t.Error("метаданные запроса потеряны")
	}
	if !anon.IsZero() {
		t.Error("анонимный актор должен считаться пустым")
	}

	user := Actor{ID: 5, Username: "op", Role: "operator"}
	if user.IsZero() {
		t.Error("идентифицированный актор не должен считаться пустым")
	}
}

func TestNewsDTO(t *testing.T) {
	f := NewsFilter{Page: 0, Limit: 500}
	f.Normalize()
	if f.Page != 1 || f.Limit != 100 || f.Offset() != 0 {
		t.Errorf("NewsFilter.Normalize: получено %+v", f)
	}

	link := "https://example.com/news/1"
	uid := uint(3)
	n := &model.News{
		ID:          7,
		Title:       "Новость АПЛ",
		Summary:     "Краткое содержание",
		URL:         &link,
		Source:      "Чемпионат",
		PublishedAt: time.Now(),
		Teams:       model.StringSlice{"Arsenal"},
		Tags:        model.StringSlice{"injury"},
		IsPinned:    true,
		IsManual:    true,
		CreatedBy:   &uid,
	}
	resp := NewNewsResponse(n)
	if resp.ID != 7 || resp.URL != link || !resp.IsPinned || len(resp.Teams) != 1 || resp.Teams[0] != "Arsenal" {
		t.Errorf("NewNewsResponse исказил данные: %+v", resp)
	}
	if empty := NewNewsResponse(nil); empty.ID != 0 {
		t.Errorf("NewNewsResponse(nil) должен вернуть пустую структуру: %+v", empty)
	}

	list := NewNewsListResponse([]model.News{*n}, 21, NewsFilter{Page: 1, Limit: 10})
	if len(list.Data) != 1 || list.Pagination.TotalPages != 3 {
		t.Errorf("NewNewsListResponse: %+v", list)
	}
}
