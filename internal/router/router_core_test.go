package router_test

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/config"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
	"BackendFootball/internal/router"
)

// --- Подставные зависимости -------------------------------------------------

type stubAuth struct{}

func (stubAuth) Register(ctx context.Context, req dto.RegisterRequest, actor dto.Actor) (*dto.AuthResponse, error) {
	return &dto.AuthResponse{Token: "t", ExpiresAt: time.Now().Add(time.Hour)}, nil
}
func (stubAuth) CreateUser(ctx context.Context, req dto.AdminRegisterRequest, actor dto.Actor) (*dto.UserResponse, error) {
	return &dto.UserResponse{ID: 2, Username: req.Username, Role: req.Role}, nil
}
func (stubAuth) Login(ctx context.Context, req dto.LoginRequest, actor dto.Actor) (*dto.AuthResponse, error) {
	return &dto.AuthResponse{Token: "t", ExpiresAt: time.Now().Add(time.Hour)}, nil
}
func (stubAuth) Logout(ctx context.Context, tokenID string, actor dto.Actor) error { return nil }
func (stubAuth) Me(ctx context.Context, userID uint) (*dto.UserResponse, error) {
	return &dto.UserResponse{ID: userID, Username: "user", Role: "user"}, nil
}

type stubMatches struct{ created int }

func (s *stubMatches) Create(ctx context.Context, req dto.CreateMatchRequest, actor dto.Actor) (*model.Match, error) {
	s.created++
	m := &model.Match{HomeTeam: req.HomeTeam, AwayTeam: req.AwayTeam, MatchDate: req.MatchDate}
	m.ID = 1
	return m, nil
}
func (s *stubMatches) Get(ctx context.Context, id uint) (*model.Match, error) {
	if id == 404 {
		return nil, apperrors.ErrMatchNotFound
	}
	m := &model.Match{HomeTeam: "A", AwayTeam: "B", MatchDate: time.Now()}
	m.ID = id
	return m, nil
}
func (s *stubMatches) List(ctx context.Context, f dto.MatchFilter) (dto.MatchListResponse, error) {
	return dto.MatchListResponse{
		Data:       []dto.MatchResponse{{ID: 1, HomeTeam: "A", AwayTeam: "B"}},
		Pagination: dto.Pagination{Page: f.Page, Limit: f.Limit, Total: 1, TotalPages: 1},
	}, nil
}
func (s *stubMatches) Update(ctx context.Context, id uint, req dto.UpdateMatchRequest, actor dto.Actor) (*model.Match, error) {
	m := &model.Match{HomeTeam: req.HomeTeam, AwayTeam: req.AwayTeam, MatchDate: req.MatchDate}
	m.ID = id
	return m, nil
}
func (s *stubMatches) Delete(ctx context.Context, id uint, actor dto.Actor) error { return nil }

type stubPredict struct{}

func (stubPredict) Get(ctx context.Context, matchID uint, actor dto.Actor) (*model.Prediction, error) {
	p := &model.Prediction{MatchID: matchID, HomeWinProb: 50, DrawProb: 30, AwayWinProb: 20}
	p.ID = 1
	return p, nil
}

type stubPredictionAnalysis struct{}

func (stubPredictionAnalysis) Lineups(_ context.Context, id uint, _ dto.Actor) (dto.AnalysisLineups, error) {
	if id == 404 {
		return dto.AnalysisLineups{}, apperrors.ErrMatchNotFound
	}
	return dto.AnalysisLineups{SnapshotDate: "2026-05-24"}, nil
}

func (stubPredictionAnalysis) Compare(_ context.Context, id uint, _ dto.AnalysisRequest, _ dto.Actor) (dto.AnalysisComparison, error) {
	if id == 404 {
		return dto.AnalysisComparison{}, apperrors.ErrMatchNotFound
	}
	return dto.AnalysisComparison{Scenario: dto.AnalysisPrediction{ModelVersion: "v3.0-c"}}, nil
}

type stubAudit struct{ denied int }

func (s *stubAudit) List(ctx context.Context, f dto.AuditFilter) (dto.AuditListResponse, error) {
	return dto.AuditListResponse{Data: []dto.AuditLogResponse{}}, nil
}
func (s *stubAudit) RecordAccessDenied(ctx context.Context, actor dto.Actor, path string) {
	s.denied++
}

type stubNews struct{}

func (stubNews) List(_ context.Context, f dto.NewsFilter) (dto.NewsListResponse, error) {
	return dto.NewsListResponse{
		Data:       []dto.NewsResponse{{ID: 1, Title: "Новость АПЛ", Summary: "Сводка", Source: "Чемпионат"}},
		Pagination: dto.Pagination{Page: f.Page, Limit: f.Limit, Total: 1, TotalPages: 1},
	}, nil
}
func (stubNews) Get(_ context.Context, id uint) (*model.News, error) {
	if id == 404 {
		return nil, apperrors.ErrNewsNotFound
	}
	return &model.News{ID: id, Title: "Новость АПЛ", Summary: "Сводка", Source: "Чемпионат"}, nil
}
func (stubNews) ListForMatch(_ context.Context, matchID uint, limit int) ([]model.News, error) {
	if matchID == 404 {
		return nil, apperrors.ErrMatchNotFound
	}
	return []model.News{{ID: 1, Title: "Новости команд", Summary: "Сводка", Source: "Sports.ru"}}, nil
}
func (stubNews) CreateManual(_ context.Context, req dto.CreateNewsRequest, _ dto.Actor) (*model.News, error) {
	return &model.News{ID: 10, Title: req.Title, Summary: req.Summary, Source: "Редакция", IsManual: true}, nil
}
func (stubNews) SetPin(_ context.Context, id uint, pinned *bool, _ dto.Actor) (*model.News, error) {
	state := true
	if pinned != nil {
		state = *pinned
	}
	return &model.News{ID: id, Title: "Новость", Summary: "Сводка", Source: "Редакция", IsPinned: state}, nil
}
func (stubNews) Delete(_ context.Context, id uint, _ dto.Actor) error { return nil }
func (stubNews) SyncNow(_ context.Context, _ dto.Actor) (dto.NewsSyncResponse, []model.News, error) {
	return dto.NewsSyncResponse{Added: 2, Checked: 5}, nil, nil
}

type stubTelegram struct{}

func (stubTelegram) Status(_ context.Context, _ dto.Actor) (dto.TelegramStatusResponse, error) {
	return dto.TelegramStatusResponse{Enabled: true, BotUsername: "footballstatisticsSPO_bot"}, nil
}
func (stubTelegram) CreateLinkToken(_ context.Context, _ dto.Actor) (dto.TelegramLinkTokenResponse, error) {
	return dto.TelegramLinkTokenResponse{Token: "ABCD1234", BotUsername: "footballstatisticsSPO_bot"}, nil
}
func (stubTelegram) SendPriorityDigest(_ context.Context, _ bool, _ dto.Actor) (dto.TelegramBroadcastResponse, error) {
	return dto.TelegramBroadcastResponse{SelectedLevel: 3, MatchesIncluded: 1, Sent: 2}, nil
}
func (stubTelegram) AnnounceMatch(_ context.Context, _ uint, _ dto.Actor) (dto.TelegramBroadcastResponse, error) {
	return dto.TelegramBroadcastResponse{SelectedLevel: 3, MatchesIncluded: 1, Sent: 2}, nil
}

type stubAuthenticator struct{}

func (stubAuthenticator) Authenticate(ctx context.Context, raw string) (dto.AuthResult, error) {
	switch raw {
	case "admin-token":
		return dto.AuthResult{Actor: dto.Actor{ID: 1, Username: "admin", Role: "admin"}, TokenID: "s1"}, nil
	case "user-token":
		return dto.AuthResult{Actor: dto.Actor{ID: 2, Username: "fan", Role: "user"}, TokenID: "s2"}, nil
	case "analyst-token":
		return dto.AuthResult{Actor: dto.Actor{ID: 3, Username: "analyst", Role: "analyst"}, TokenID: "s3"}, nil
	case "operator-token":
		return dto.AuthResult{Actor: dto.Actor{ID: 4, Username: "operator", Role: "operator"}, TokenID: "s4"}, nil
	default:
		return dto.AuthResult{}, apperrors.ErrTokenInvalid
	}
}

func testConfig() *config.Config {
	return &config.Config{
		Env:    config.EnvTest,
		HTTP:   config.HTTPConfig{MaxBodyBytes: 1 << 20, Port: "0"},
		Cookie: config.CookieConfig{TTL: time.Hour},
		Rate:   config.RateLimitConfig{Enabled: false},
		CORS:   config.CORSConfig{AllowedOrigins: []string{"https://frontend.example.com"}},
	}
}

func newTestRouter(t *testing.T, cfg *config.Config, audit *stubAudit) http.Handler {
	t.Helper()
	if audit == nil {
		audit = &stubAudit{}
	}
	return router.New(router.Deps{
		Config:        cfg,
		Auth:          stubAuth{},
		Matches:       &stubMatches{},
		Predict:       stubPredict{},
		Analysis:      stubPredictionAnalysis{},
		Audit:         audit,
		News:          stubNews{},
		Telegram:      stubTelegram{},
		Authenticator: stubAuthenticator{},
		Denier:        audit,
		Ready:         func() error { return nil },
	})
}

func do(t *testing.T, h http.Handler, method, path, token, body string) *httptest.ResponseRecorder {
	t.Helper()
	var reader *strings.Reader
	if body == "" {
		reader = strings.NewReader("")
	} else {
		reader = strings.NewReader(body)
	}
	req := httptest.NewRequest(method, path, reader)
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	req.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)
	return w
}

// --- Тесты ------------------------------------------------------------------

func TestRouter_Health(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)

	for _, path := range []string{"/healthz", "/readyz"} {
		w := do(t, h, http.MethodGet, path, "", "")
		if w.Code != http.StatusOK {
			t.Errorf("%s: ожидался 200, получено %d", path, w.Code)
		}
	}
}

func TestRouter_ReadinessDoesNotExposeInternalError(t *testing.T) {
	previousLogger := slog.Default()
	var logs bytes.Buffer
	slog.SetDefault(slog.New(slog.NewTextHandler(&logs, nil)))
	t.Cleanup(func() { slog.SetDefault(previousLogger) })
	h := router.New(router.Deps{
		Config: testConfig(), Auth: stubAuth{}, Matches: &stubMatches{},
		Predict: stubPredict{}, Audit: &stubAudit{}, Authenticator: stubAuthenticator{},
		Denier: &stubAudit{}, Ready: func() error { return errors.New("private database address") },
	})
	w := do(t, h, http.MethodGet, "/readyz", "", "")
	if w.Code != 503 || strings.Contains(w.Body.String(), "private") {
		t.Fatalf("небезопасная ошибка готовности: %d %s", w.Code, w.Body.String())
	}
	requestID := w.Header().Get("X-Request-ID")
	if requestID == "" || !strings.Contains(logs.String(), "request_id="+requestID) {
		t.Fatal("ошибка готовности не связана с request_id запроса")
	}
}

func TestRouter_RateLimitCannotBeBypassedWithForwardedIP(t *testing.T) {
	cfg := testConfig()
	cfg.Rate = config.RateLimitConfig{Enabled: true, RPS: 0.001, Burst: 1}
	h := newTestRouter(t, cfg, nil)
	for i, ip := range []string{"1.1.1.1", "2.2.2.2"} {
		req := httptest.NewRequest(http.MethodGet, "/api/me", nil)
		req.Header.Set("Authorization", "Bearer admin-token")
		req.Header.Set("X-Forwarded-For", ip)
		req.RemoteAddr = "192.0.2.1:1234"
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		want := 200
		if i == 1 {
			want = 429
		}
		if w.Code != want {
			t.Fatalf("запрос %d: %d, ожидался %d", i, w.Code, want)
		}
	}
}

func TestRouter_RequiresAuth(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)

	w := do(t, h, http.MethodGet, "/api/matches", "", "")
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("ожидался 401, получено %d", w.Code)
	}

	var body map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &body)
	if body["code"] != string(apperrors.TokenRequired) {
		t.Errorf("ожидался код TOKEN_REQUIRED, получено %v", body["code"])
	}
}

func TestRouter_RejectsInvalidToken(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)

	w := do(t, h, http.MethodGet, "/api/matches", "garbage-token", "")
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("ожидался 401, получено %d", w.Code)
	}
}

func TestRouter_RBAC(t *testing.T) {
	t.Run("роль user не может создавать матчи и отказ попадает в аудит", func(t *testing.T) {
		audit := &stubAudit{}
		h := newTestRouter(t, testConfig(), audit)

		body := `{"home_team":"Arsenal","away_team":"Chelsea","match_date":"2030-06-01T15:00:00Z"}`
		w := do(t, h, http.MethodPost, "/api/matches", "user-token", body)

		if w.Code != http.StatusForbidden {
			t.Fatalf("ожидался 403, получено %d (%s)", w.Code, w.Body.String())
		}
		if audit.denied != 1 {
			t.Errorf("отказ в доступе должен фиксироваться в аудите, записей: %d", audit.denied)
		}
	})

	t.Run("администратор может создавать матчи", func(t *testing.T) {
		h := newTestRouter(t, testConfig(), nil)

		body := `{"home_team":"Arsenal","away_team":"Chelsea","match_date":"2030-06-01T15:00:00Z"}`
		w := do(t, h, http.MethodPost, "/api/matches", "admin-token", body)

		if w.Code != http.StatusCreated {
			t.Fatalf("ожидался 201, получено %d (%s)", w.Code, w.Body.String())
		}
	})

	t.Run("роль user не может запускать прогноз", func(t *testing.T) {
		h := newTestRouter(t, testConfig(), nil)
		w := do(t, h, http.MethodPost, "/api/predict/1", "user-token", "")
		if w.Code != http.StatusForbidden {
			t.Fatalf("ожидался 403, получено %d", w.Code)
		}
	})

	t.Run("журнал аудита доступен только администратору", func(t *testing.T) {
		h := newTestRouter(t, testConfig(), nil)

		if w := do(t, h, http.MethodGet, "/api/audit", "user-token", ""); w.Code != http.StatusForbidden {
			t.Errorf("для user ожидался 403, получено %d", w.Code)
		}
		if w := do(t, h, http.MethodGet, "/api/audit", "admin-token", ""); w.Code != http.StatusOK {
			t.Errorf("для admin ожидался 200, получено %d", w.Code)
		}
	})
}

func TestRouter_Analysis(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)
	valid := `{"home_xi":[1,2,3,4,5,6,7,8,9,10,11],"away_xi":[12,13,14,15,16,17,18,19,20,21,22],"weather_temp_c":0}`
	for _, tc := range []struct {
		name, method, path, token, body, contains string
		status                                    int
	}{
		{"составы для аналитика", "GET", "/api/matches/1/analysis", "analyst-token", "", "2026-05-24", 200},
		{"сценарий для администратора", "POST", "/api/matches/1/analysis", "admin-token", valid, "v3.0-c", 200},
		{"составы защищены RBAC", "GET", "/api/matches/1/analysis", "user-token", "", "", 403},
		{"симуляция защищена RBAC", "POST", "/api/matches/1/analysis", "user-token", valid, "", 403},
		{"неполный состав", "POST", "/api/matches/1/analysis", "analyst-token", `{"home_xi":[1]}`, "11", 400},
		{"дубликат игрока", "POST", "/api/matches/1/analysis", "analyst-token", strings.Replace(valid, "1,2,3", "1,1,3", 1), "уникальными", 400},
		{"неверный ID при загрузке", "GET", "/api/matches/abc/analysis", "analyst-token", "", "", 400},
		{"неверный ID при расчёте", "POST", "/api/matches/abc/analysis", "analyst-token", valid, "", 400},
		{"матч отсутствует при загрузке", "GET", "/api/matches/404/analysis", "analyst-token", "", "MATCH_NOT_FOUND", 404},
		{"матч отсутствует при расчёте", "POST", "/api/matches/404/analysis", "analyst-token", valid, "MATCH_NOT_FOUND", 404},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := do(t, h, tc.method, tc.path, tc.token, tc.body)
			if w.Code != tc.status || !strings.Contains(w.Body.String(), tc.contains) {
				t.Fatalf("HTTP %d (%s), ожидалось %d (%s)", w.Code, w.Body.String(), tc.status, tc.contains)
			}
		})
	}
}

func TestRouter_SwaggerProtected(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)

	if w := do(t, h, http.MethodGet, "/swagger/index.html", "", ""); w.Code != http.StatusUnauthorized {
		t.Errorf("Swagger должен требовать авторизацию, получено %d", w.Code)
	}
	if w := do(t, h, http.MethodGet, "/swagger/index.html", "user-token", ""); w.Code != http.StatusForbidden {
		t.Errorf("Swagger должен быть запрещён не-администратору, получено %d", w.Code)
	}
}

func TestRouter_RateLimit(t *testing.T) {
	cfg := testConfig()
	cfg.Rate = config.RateLimitConfig{Enabled: true, RPS: 0.0001, Burst: 1}
	h := newTestRouter(t, cfg, nil)

	first := do(t, h, http.MethodGet, "/api/matches", "", "")
	if first.Code == http.StatusTooManyRequests {
		t.Fatal("первый запрос не должен ограничиваться")
	}

	second := do(t, h, http.MethodGet, "/api/matches", "", "")
	if second.Code != http.StatusTooManyRequests {
		t.Fatalf("ожидался 429, получено %d", second.Code)
	}
	if second.Header().Get("Retry-After") == "" {
		t.Error("ожидался заголовок Retry-After")
	}
}

func TestRouter_SecurityHeaders(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)
	w := do(t, h, http.MethodGet, "/healthz", "", "")

	if w.Header().Get("X-Content-Type-Options") != "nosniff" {
		t.Error("ожидался заголовок X-Content-Type-Options")
	}
	if w.Header().Get("Content-Security-Policy") == "" {
		t.Error("ожидался заголовок Content-Security-Policy")
	}
	if w.Header().Get("X-Request-ID") == "" {
		t.Error("ожидался заголовок X-Request-ID")
	}
}

func TestRouter_NoRoute(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)
	w := do(t, h, http.MethodGet, "/api/unknown", "admin-token", "")

	if w.Code != http.StatusNotFound {
		t.Fatalf("ожидался 404, получено %d", w.Code)
	}
	var body map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatalf("ответ не JSON: %v", err)
	}
	if body["code"] != "NOT_FOUND" {
		t.Errorf("ожидался код NOT_FOUND, получено %v", body["code"])
	}
}

func TestRouter_CORS(t *testing.T) {
	h := newTestRouter(t, testConfig(), nil)

	req := httptest.NewRequest(http.MethodOptions, "/api/matches", nil)
	req.Header.Set("Origin", "https://frontend.example.com")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, req)

	if w.Header().Get("Access-Control-Allow-Origin") != "https://frontend.example.com" {
		t.Errorf("разрешённый origin не получил заголовок CORS: %q", w.Header().Get("Access-Control-Allow-Origin"))
	}

	req2 := httptest.NewRequest(http.MethodOptions, "/api/matches", nil)
	req2.Header.Set("Origin", "https://evil.example.com")
	w2 := httptest.NewRecorder()
	h.ServeHTTP(w2, req2)

	if w2.Header().Get("Access-Control-Allow-Origin") != "" {
		t.Error("посторонний origin не должен получать заголовок CORS")
	}
}

func TestRouter_NewsRBAC(t *testing.T) {
	validNote := `{"title":"Заметка по Арсеналу","summary":"Сака вернулся к тренировкам перед туром АПЛ"}`

	cases := []struct {
		name     string
		method   string
		path     string
		token    string
		body     string
		wantCode int
		wantDeny bool
	}{
		{"без токена список новостей закрыт", http.MethodGet, "/api/news", "", "", http.StatusUnauthorized, false},
		{"user может читать список новостей", http.MethodGet, "/api/news", "user-token", "", http.StatusOK, false},
		{"user может читать одну новость", http.MethodGet, "/api/news/1", "user-token", "", http.StatusOK, false},
		{"user может читать новости матча", http.MethodGet, "/api/matches/1/news", "user-token", "", http.StatusOK, false},

		{"user получает 403 на POST /api/news", http.MethodPost, "/api/news", "user-token", validNote, http.StatusForbidden, true},
		{"user получает 403 на PATCH /api/news/:id/pin", http.MethodPatch, "/api/news/1/pin", "user-token", "", http.StatusForbidden, true},
		{"user получает 403 на DELETE /api/news/:id", http.MethodDelete, "/api/news/1", "user-token", "", http.StatusForbidden, true},
		{"user получает 403 на POST /api/news/sync", http.MethodPost, "/api/news/sync", "user-token", "", http.StatusForbidden, true},

		{"analyst может создавать заметку", http.MethodPost, "/api/news", "analyst-token", validNote, http.StatusCreated, false},
		{"analyst может закреплять новость", http.MethodPatch, "/api/news/1/pin", "analyst-token", "", http.StatusOK, false},
		{"analyst получает 403 на DELETE /api/news/:id", http.MethodDelete, "/api/news/1", "analyst-token", "", http.StatusForbidden, true},
		{"analyst получает 403 на POST /api/news/sync", http.MethodPost, "/api/news/sync", "analyst-token", "", http.StatusForbidden, true},

		{"operator может удалять новость", http.MethodDelete, "/api/news/1", "operator-token", "", http.StatusOK, false},
		{"operator может запускать синхронизацию RSS", http.MethodPost, "/api/news/sync", "operator-token", "", http.StatusOK, false},
		{"admin может запускать синхронизацию RSS", http.MethodPost, "/api/news/sync", "admin-token", "", http.StatusOK, false},
		{"admin может удалять новость", http.MethodDelete, "/api/news/1", "admin-token", "", http.StatusOK, false},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			audit := &stubAudit{}
			h := newTestRouter(t, testConfig(), audit)
			w := do(t, h, tc.method, tc.path, tc.token, tc.body)
			if w.Code != tc.wantCode {
				t.Fatalf("ожидался HTTP %d, получено %d (%s)", tc.wantCode, w.Code, w.Body.String())
			}
			if tc.wantDeny && audit.denied != 1 {
				t.Errorf("ожидалась фиксация отказа в аудите, записей: %d", audit.denied)
			}
		})
	}
}

func TestRouter_TelegramRBAC(t *testing.T) {
	cases := []struct {
		name     string
		method   string
		path     string
		token    string
		wantCode int
		wantDeny bool
	}{
		{"без токена статус Telegram закрыт", http.MethodGet, "/api/telegram/status", "", http.StatusUnauthorized, false},
		{"user может проверять статус Telegram", http.MethodGet, "/api/telegram/status", "user-token", http.StatusOK, false},
		{"user может генерировать код привязки", http.MethodPost, "/api/telegram/link-token", "user-token", http.StatusCreated, false},
		{"user получает 403 на рассылку дайджеста", http.MethodPost, "/api/telegram/digest", "user-token", http.StatusForbidden, true},
		{"analyst получает 403 на анонс матча", http.MethodPost, "/api/telegram/announce/1", "analyst-token", http.StatusForbidden, true},
		{"operator может запускать дайджест", http.MethodPost, "/api/telegram/digest", "operator-token", http.StatusOK, false},
		{"admin может анонсировать матч", http.MethodPost, "/api/telegram/announce/1", "admin-token", http.StatusOK, false},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			audit := &stubAudit{}
			h := newTestRouter(t, testConfig(), audit)
			w := do(t, h, tc.method, tc.path, tc.token, "")
			if w.Code != tc.wantCode {
				t.Fatalf("ожидался HTTP %d, получено %d (%s)", tc.wantCode, w.Code, w.Body.String())
			}
			if tc.wantDeny && audit.denied != 1 {
				t.Errorf("ожидалась фиксация отказа в аудите, записей: %d", audit.denied)
			}
		})
	}
}
