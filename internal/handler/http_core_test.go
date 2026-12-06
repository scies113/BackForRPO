package handler_test

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/config"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/handler"
	"BackendFootball/internal/model"

	"github.com/gin-gonic/gin"
)

// --- Подставные сервисы -----------------------------------------------------

type fakeAuth struct {
	registerReq   dto.RegisterRequest
	createReq     dto.AdminRegisterRequest
	loginReq      dto.LoginRequest
	logoutTokenID string
	authErr       error
	user          *dto.UserResponse
}

func (f *fakeAuth) Register(ctx context.Context, req dto.RegisterRequest, actor dto.Actor) (*dto.AuthResponse, error) {
	f.registerReq = req
	if f.authErr != nil {
		return nil, f.authErr
	}
	return &dto.AuthResponse{
		Token:     "signed-token",
		ExpiresAt: time.Now().Add(time.Hour),
		User:      dto.UserResponse{ID: 1, Username: req.Username, Email: req.Email, Role: "user"},
	}, nil
}

func (f *fakeAuth) CreateUser(ctx context.Context, req dto.AdminRegisterRequest, actor dto.Actor) (*dto.UserResponse, error) {
	f.createReq = req
	if f.authErr != nil {
		return nil, f.authErr
	}
	return &dto.UserResponse{ID: 2, Username: req.Username, Email: req.Email, Role: req.Role}, nil
}

func (f *fakeAuth) Login(ctx context.Context, req dto.LoginRequest, actor dto.Actor) (*dto.AuthResponse, error) {
	f.loginReq = req
	if f.authErr != nil {
		return nil, f.authErr
	}
	return &dto.AuthResponse{
		Token:     "signed-token",
		ExpiresAt: time.Now().Add(time.Hour),
		User:      dto.UserResponse{ID: 1, Username: "fan", Email: req.Email, Role: "user"},
	}, nil
}

func (f *fakeAuth) Logout(ctx context.Context, tokenID string, actor dto.Actor) error {
	f.logoutTokenID = tokenID
	return f.authErr
}

func (f *fakeAuth) Me(ctx context.Context, userID uint) (*dto.UserResponse, error) {
	if f.authErr != nil {
		return nil, f.authErr
	}
	if f.user != nil {
		return f.user, nil
	}
	return &dto.UserResponse{ID: userID, Username: "fan", Email: "fan@example.com", Role: "user"}, nil
}

type fakeMatch struct {
	createReq  dto.CreateMatchRequest
	updateReq  dto.UpdateMatchRequest
	lastID     uint
	lastFilter dto.MatchFilter
	createErr  error
	getErr     error
	listErr    error
	deleteErr  error
}

func (f *fakeMatch) Create(ctx context.Context, req dto.CreateMatchRequest, actor dto.Actor) (*model.Match, error) {
	f.createReq = req
	if f.createErr != nil {
		return nil, f.createErr
	}
	m := &model.Match{HomeTeam: req.HomeTeam, AwayTeam: req.AwayTeam, MatchDate: req.MatchDate}
	m.ID = 1
	return m, nil
}

func (f *fakeMatch) Get(ctx context.Context, id uint) (*model.Match, error) {
	f.lastID = id
	if f.getErr != nil {
		return nil, f.getErr
	}
	m := &model.Match{HomeTeam: "Arsenal", AwayTeam: "Chelsea", MatchDate: time.Now()}
	m.ID = id
	return m, nil
}

func (f *fakeMatch) List(ctx context.Context, filter dto.MatchFilter) (dto.MatchListResponse, error) {
	f.lastFilter = filter
	if f.listErr != nil {
		return dto.MatchListResponse{}, f.listErr
	}
	return dto.MatchListResponse{
		Data:       []dto.MatchResponse{{ID: 1, HomeTeam: "Arsenal", AwayTeam: "Chelsea"}},
		Pagination: dto.Pagination{Page: filter.Page, Limit: filter.Limit, Total: 1, TotalPages: 1},
	}, nil
}

func (f *fakeMatch) Update(ctx context.Context, id uint, req dto.UpdateMatchRequest, actor dto.Actor) (*model.Match, error) {
	f.lastID = id
	f.updateReq = req
	m := &model.Match{HomeTeam: req.HomeTeam, AwayTeam: req.AwayTeam, MatchDate: req.MatchDate}
	m.ID = id
	return m, nil
}

func (f *fakeMatch) Delete(ctx context.Context, id uint, actor dto.Actor) error {
	f.lastID = id
	return f.deleteErr
}

type fakePredict struct {
	lastID uint
	err    error
}

func (f *fakePredict) Get(ctx context.Context, matchID uint, actor dto.Actor) (*model.Prediction, error) {
	f.lastID = matchID
	if f.err != nil {
		return nil, f.err
	}
	p := &model.Prediction{MatchID: matchID, HomeWinProb: 55, DrawProb: 25, AwayWinProb: 20, ModelVersion: "v3.0-b"}
	p.ID = 3
	p.CreatedAt = time.Now()
	return p, nil
}

type fakeAudit struct {
	lastFilter dto.AuditFilter
}

func (f *fakeAudit) List(ctx context.Context, filter dto.AuditFilter) (dto.AuditListResponse, error) {
	f.lastFilter = filter
	return dto.AuditListResponse{
		Data:       []dto.AuditLogResponse{},
		Pagination: dto.Pagination{Page: filter.Page, Limit: filter.Limit},
	}, nil
}

// --- Помощники --------------------------------------------------------------

func newEngine(setup func(r *gin.Engine)) *gin.Engine {
	gin.SetMode(gin.TestMode)
	r := gin.New()
	setup(r)
	return r
}

func withActor(actor dto.Actor) gin.HandlerFunc {
	return func(c *gin.Context) {
		c.Set("actor", actor)
		c.Set("tokenID", "session-1")
		c.Next()
	}
}

func decode(t *testing.T, w *httptest.ResponseRecorder) map[string]any {
	t.Helper()
	var body map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatalf("ответ не является JSON: %v (%s)", err, w.Body.String())
	}
	return body
}

func testCookieConfig() config.CookieConfig {
	return config.CookieConfig{Secure: false, TTL: time.Hour}
}

// --- Тесты ------------------------------------------------------------------

func TestAuthHandler_Register(t *testing.T) {
	t.Run("создаёт пользователя, возвращает 201 и ставит HttpOnly cookie", func(t *testing.T) {
		svc := &fakeAuth{}
		h := handler.NewAuthHandler(svc, testCookieConfig())
		r := newEngine(func(r *gin.Engine) { r.POST("/api/register", h.Register) })

		body := `{"username":"fan1","email":"fan1@example.com","password":"strong-password"}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/register", strings.NewReader(body)))

		if w.Code != http.StatusCreated {
			t.Fatalf("ожидался 201, получено %d (%s)", w.Code, w.Body.String())
		}

		cookies := w.Result().Cookies()
		var tokenCookie *http.Cookie
		for _, c := range cookies {
			if c.Name == "token" {
				tokenCookie = c
			}
		}
		if tokenCookie == nil {
			t.Fatal("ожидалась cookie с токеном")
		}
		if !tokenCookie.HttpOnly {
			t.Error("cookie с токеном должна быть HttpOnly")
		}
		if tokenCookie.SameSite != http.SameSiteLaxMode {
			t.Error("ожидался SameSite=Lax")
		}
		if svc.registerReq.Username != "fan1" {
			t.Errorf("в сервис переданы неверные данные: %+v", svc.registerReq)
		}
	})

	t.Run("возвращает 400 с понятным текстом при неверном email", func(t *testing.T) {
		h := handler.NewAuthHandler(&fakeAuth{}, testCookieConfig())
		r := newEngine(func(r *gin.Engine) { r.POST("/api/register", h.Register) })

		body := `{"username":"fan1","email":"not-an-email","password":"strong-password"}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/register", strings.NewReader(body)))

		if w.Code != http.StatusBadRequest {
			t.Fatalf("ожидался 400, получено %d", w.Code)
		}
		resp := decode(t, w)
		if resp["code"] != string(apperrors.InvalidInput) {
			t.Errorf("ожидался код INVALID_INPUT, получено %v", resp["code"])
		}
		details, _ := resp["details"].(string)
		if !strings.Contains(details, "email") {
			t.Errorf("ожидалось упоминание поля email в пояснении, получено %q", details)
		}
	})

	t.Run("пробрасывает конфликт от сервиса как 409", func(t *testing.T) {
		h := handler.NewAuthHandler(&fakeAuth{authErr: apperrors.ErrUserExists}, testCookieConfig())
		r := newEngine(func(r *gin.Engine) { r.POST("/api/register", h.Register) })

		body := `{"username":"fan1","email":"fan1@example.com","password":"strong-password"}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/register", strings.NewReader(body)))

		if w.Code != http.StatusConflict {
			t.Fatalf("ожидался 409, получено %d", w.Code)
		}
	})
}

func TestAuthHandler_CreateUserDoesNotHijackSession(t *testing.T) {
	svc := &fakeAuth{}
	h := handler.NewAuthHandler(svc, testCookieConfig())
	r := newEngine(func(r *gin.Engine) {
		r.Use(withActor(dto.Actor{ID: 1, Username: "admin", Role: "admin"}))
		r.POST("/api/admin/users", h.CreateUser)
	})

	body := `{"username":"op1","email":"op1@example.com","password":"strong-password","role":"operator"}`
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/admin/users", strings.NewReader(body)))

	if w.Code != http.StatusCreated {
		t.Fatalf("ожидался 201, получено %d (%s)", w.Code, w.Body.String())
	}
	// Регрессия КР1: создание сотрудника не должно подменять сессию администратора.
	for _, c := range w.Result().Cookies() {
		if c.Name == "token" && c.Value != "" {
			t.Fatal("создание пользователя не должно устанавливать cookie с токеном")
		}
	}
}

func TestAuthHandler_LoginAndLogout(t *testing.T) {
	t.Run("вход возвращает 200 и cookie", func(t *testing.T) {
		h := handler.NewAuthHandler(&fakeAuth{}, testCookieConfig())
		r := newEngine(func(r *gin.Engine) { r.POST("/api/login", h.Login) })

		body := `{"email":"fan@example.com","password":"strong-password"}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/login", strings.NewReader(body)))

		if w.Code != http.StatusOK {
			t.Fatalf("ожидался 200, получено %d", w.Code)
		}
		if len(w.Result().Cookies()) == 0 {
			t.Error("ожидалась cookie с токеном")
		}
	})

	t.Run("выход отзывает сессию и очищает cookie", func(t *testing.T) {
		svc := &fakeAuth{}
		h := handler.NewAuthHandler(svc, testCookieConfig())
		r := newEngine(func(r *gin.Engine) {
			r.Use(withActor(dto.Actor{ID: 1, Username: "fan", Role: "user"}))
			r.POST("/api/logout", h.Logout)
		})

		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/logout", nil))

		if w.Code != http.StatusOK {
			t.Fatalf("ожидался 200, получено %d", w.Code)
		}
		if svc.logoutTokenID != "session-1" {
			t.Errorf("в сервис передан неверный идентификатор сессии: %q", svc.logoutTokenID)
		}

		var cleared bool
		for _, c := range w.Result().Cookies() {
			if c.Name == "token" && c.MaxAge < 0 {
				cleared = true
			}
		}
		if !cleared {
			t.Error("ожидалось удаление cookie с токеном")
		}
	})

	t.Run("вход с неверным паролем возвращает 401", func(t *testing.T) {
		h := handler.NewAuthHandler(&fakeAuth{authErr: apperrors.ErrInvalidCredentials}, testCookieConfig())
		r := newEngine(func(r *gin.Engine) { r.POST("/api/login", h.Login) })

		body := `{"email":"fan@example.com","password":"wrong-password"}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/login", strings.NewReader(body)))

		if w.Code != http.StatusUnauthorized {
			t.Fatalf("ожидался 401, получено %d", w.Code)
		}
	})
}

func TestMatchHandler_Create(t *testing.T) {
	t.Run("создаёт матч и возвращает 201", func(t *testing.T) {
		svc := &fakeMatch{}
		h := handler.NewMatchHandler(svc)
		r := newEngine(func(r *gin.Engine) {
			r.Use(withActor(dto.Actor{ID: 3, Username: "op", Role: "operator"}))
			r.POST("/api/matches", h.Create)
		})

		body := `{"home_team":"Arsenal","away_team":"Chelsea","match_date":"2030-06-01T15:00:00Z"}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/matches", strings.NewReader(body)))

		if w.Code != http.StatusCreated {
			t.Fatalf("ожидался 201, получено %d (%s)", w.Code, w.Body.String())
		}
		if svc.createReq.HomeTeam != "Arsenal" {
			t.Errorf("данные не дошли до сервиса: %+v", svc.createReq)
		}
	})

	t.Run("игнорирует поля, которые клиент не должен задавать", func(t *testing.T) {
		svc := &fakeMatch{}
		h := handler.NewMatchHandler(svc)
		r := newEngine(func(r *gin.Engine) {
			r.Use(withActor(dto.Actor{ID: 3, Username: "op", Role: "operator"}))
			r.POST("/api/matches", h.Create)
		})

		// ID, deleted_at и prediction в запросе должны быть проигнорированы:
		// тело биндится в DTO, а не в gorm-модель.
		body := `{"id":999,"deleted_at":"2020-01-01T00:00:00Z","home_team":"Arsenal","away_team":"Chelsea","match_date":"2030-06-01T15:00:00Z"}`
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/matches", strings.NewReader(body)))

		if w.Code != http.StatusCreated {
			t.Fatalf("ожидался 201, получено %d (%s)", w.Code, w.Body.String())
		}
		resp := decode(t, w)
		if id, ok := resp["id"].(float64); ok && id == 999 {
			t.Error("клиент не должен иметь возможности задать идентификатор")
		}
	})

	t.Run("возвращает 400 при отсутствии обязательных полей", func(t *testing.T) {
		h := handler.NewMatchHandler(&fakeMatch{})
		r := newEngine(func(r *gin.Engine) { r.POST("/api/matches", h.Create) })

		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/matches", strings.NewReader(`{}`)))

		if w.Code != http.StatusBadRequest {
			t.Fatalf("ожидался 400, получено %d", w.Code)
		}
		details, _ := decode(t, w)["details"].(string)
		if !strings.Contains(details, "домашняя команда") {
			t.Errorf("ожидалось понятное пояснение по полям, получено %q", details)
		}
	})

	t.Run("возвращает 400 на некорректный JSON", func(t *testing.T) {
		h := handler.NewMatchHandler(&fakeMatch{})
		r := newEngine(func(r *gin.Engine) { r.POST("/api/matches", h.Create) })

		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/matches", strings.NewReader(`{`)))

		if w.Code != http.StatusBadRequest {
			t.Fatalf("ожидался 400, получено %d", w.Code)
		}
	})
}

func TestMatchHandler_Get(t *testing.T) {
	h := handler.NewMatchHandler(&fakeMatch{})

	cases := []struct {
		name string
		path string
		want int
	}{
		{"корректный id", "/api/matches/10", http.StatusOK},
		{"нечисловой id", "/api/matches/abc", http.StatusBadRequest},
		{"нулевой id", "/api/matches/0", http.StatusBadRequest},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			r := newEngine(func(r *gin.Engine) { r.GET("/api/matches/:id", h.Get) })
			w := httptest.NewRecorder()
			r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, tc.path, nil))
			if w.Code != tc.want {
				t.Errorf("ожидался %d, получено %d", tc.want, w.Code)
			}
		})
	}

	t.Run("возвращает 404 для отсутствующего матча", func(t *testing.T) {
		h := handler.NewMatchHandler(&fakeMatch{getErr: apperrors.ErrMatchNotFound})
		r := newEngine(func(r *gin.Engine) { r.GET("/api/matches/:id", h.Get) })

		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/matches/404", nil))

		if w.Code != http.StatusNotFound {
			t.Fatalf("ожидался 404, получено %d", w.Code)
		}
	})
}

func TestMatchHandler_List(t *testing.T) {
	svc := &fakeMatch{}
	h := handler.NewMatchHandler(svc)
	r := newEngine(func(r *gin.Engine) { r.GET("/api/matches", h.List) })

	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodGet,
		"/api/matches?page=2&limit=5&team=Arsenal&upcoming=true&date_from=2026-01-01", nil))

	if w.Code != http.StatusOK {
		t.Fatalf("ожидался 200, получено %d (%s)", w.Code, w.Body.String())
	}
	if svc.lastFilter.Page != 2 || svc.lastFilter.Limit != 5 {
		t.Errorf("пагинация не разобрана: %+v", svc.lastFilter)
	}
	if svc.lastFilter.Team != "Arsenal" || !svc.lastFilter.OnlyUpcoming {
		t.Errorf("фильтры не разобраны: %+v", svc.lastFilter)
	}
	if svc.lastFilter.DateFrom == nil {
		t.Error("дата начала не разобрана")
	}

	resp := decode(t, w)
	if _, ok := resp["pagination"]; !ok {
		t.Error("ответ должен содержать блок pagination")
	}
}

func TestMatchHandler_ListRejectsInvalidDate(t *testing.T) {
	h := handler.NewMatchHandler(&fakeMatch{})
	r := newEngine(func(r *gin.Engine) { r.GET("/api/matches", h.List) })

	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/matches?date_from=01.01.2026", nil))

	if w.Code != http.StatusBadRequest {
		t.Fatalf("ожидался 400, получено %d", w.Code)
	}
}

func TestPredictHandler_GetPrediction(t *testing.T) {
	svc := &fakePredict{}
	h := handler.NewPredictHandler(svc)
	r := newEngine(func(r *gin.Engine) {
		r.Use(withActor(dto.Actor{ID: 4, Username: "analyst", Role: "analyst"}))
		r.POST("/api/predict/:id", h.GetPrediction)
	})

	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/predict/7", nil))

	if w.Code != http.StatusOK {
		t.Fatalf("ожидался 200, получено %d (%s)", w.Code, w.Body.String())
	}
	if svc.lastID != 7 {
		t.Errorf("неверный идентификатор матча: %d", svc.lastID)
	}

	resp := decode(t, w)
	if resp["model_version"] != "v3.0-b" {
		t.Errorf("ожидалась версия модели v3.0-b, получено %v", resp["model_version"])
	}
	if _, ok := resp["prediction"]; !ok {
		t.Error("ответ должен содержать блок prediction")
	}

	t.Run("отказ ML возвращает 502 без версии модели", func(t *testing.T) {
		svc.err = apperrors.ErrPredictionFailed
		w := httptest.NewRecorder()
		r.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/api/predict/8", nil))
		if w.Code != http.StatusBadGateway {
			t.Fatalf("ожидался 502, получено %d (%s)", w.Code, w.Body.String())
		}
		if _, ok := decode(t, w)["model_version"]; ok {
			t.Error("ошибка не должна содержать версию модели")
		}
	})
}

func TestAuditHandler_List(t *testing.T) {
	svc := &fakeAudit{}
	h := handler.NewAuditHandler(svc)
	r := newEngine(func(r *gin.Engine) { r.GET("/api/audit", h.GetAuditLogs) })

	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/audit?action=LOGIN&user_id=5&limit=10", nil))

	if w.Code != http.StatusOK {
		t.Fatalf("ожидался 200, получено %d", w.Code)
	}
	if svc.lastFilter.Action != "LOGIN" || svc.lastFilter.UserID != 5 || svc.lastFilter.Limit != 10 {
		t.Errorf("фильтры не разобраны: %+v", svc.lastFilter)
	}
}
