package middleware

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"

	"github.com/gin-gonic/gin"
)

type fakeAuthenticator struct {
	result  dto.AuthResult
	err     error
	lastRaw string
	calls   int
}

func (f *fakeAuthenticator) Authenticate(ctx context.Context, raw string) (dto.AuthResult, error) {
	f.calls++
	f.lastRaw = raw
	return f.result, f.err
}

func testEngine(handler gin.HandlerFunc) *gin.Engine {
	gin.SetMode(gin.TestMode)
	r := gin.New()
	r.Use(RequestID())
	r.GET("/protected", handler)
	return r
}

func TestAuth_RequiresToken(t *testing.T) {
	auth := &fakeAuthenticator{}
	r := testEngine(Auth(auth))

	req := httptest.NewRequest(http.MethodGet, "/protected", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	if w.Code != http.StatusUnauthorized {
		t.Fatalf("ожидался 401, получено %d", w.Code)
	}
	if auth.calls != 0 {
		t.Error("проверка токена не должна вызываться без токена")
	}

	var body map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &body)
	if body["code"] != string(apperrors.TokenRequired) {
		t.Errorf("ожидался код %q, получено %v", apperrors.TokenRequired, body["code"])
	}
}

func TestAuth_RejectsInvalidToken(t *testing.T) {
	auth := &fakeAuthenticator{err: apperrors.ErrTokenInvalid}
	r := testEngine(Auth(auth))

	req := httptest.NewRequest(http.MethodGet, "/protected", nil)
	req.Header.Set("Authorization", "Bearer broken")
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	if w.Code != http.StatusUnauthorized {
		t.Fatalf("ожидался 401, получено %d", w.Code)
	}
}

func TestAuth_AcceptsHeaderTokenAndEnrichesActor(t *testing.T) {
	auth := &fakeAuthenticator{result: dto.AuthResult{
		Actor:   dto.Actor{ID: 5, Username: "op", Role: "operator"},
		TokenID: "session-1",
	}}

	var got dto.Actor
	var gotTokenID string

	engine := gin.New()
	engine.Use(RequestID(), Auth(auth))
	engine.GET("/protected", func(c *gin.Context) {
		actor, _ := ActorFrom(c)
		got = actor
		gotTokenID = TokenIDFrom(c)
		c.Status(http.StatusOK)
	})

	req := httptest.NewRequest(http.MethodGet, "/protected", nil)
	req.Header.Set("Authorization", "Bearer valid-token")
	req.Header.Set("User-Agent", "test-agent")
	w := httptest.NewRecorder()
	engine.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("ожидался 200, получено %d", w.Code)
	}
	if auth.lastRaw != "valid-token" {
		t.Errorf("токен извлечён неверно: %q", auth.lastRaw)
	}
	if got.ID != 5 || got.Role != "operator" {
		t.Errorf("неверный актор: %+v", got)
	}
	if got.UserAgent != "test-agent" {
		t.Errorf("User-Agent не проброшен в актора: %q", got.UserAgent)
	}
	if got.RequestID == "" {
		t.Error("request_id не проброшен в актора")
	}
	if gotTokenID != "session-1" {
		t.Errorf("идентификатор сессии потерян: %q", gotTokenID)
	}
}

func TestAuth_AcceptsCookieToken(t *testing.T) {
	auth := &fakeAuthenticator{result: dto.AuthResult{Actor: dto.Actor{ID: 1, Role: "user"}}}
	engine := gin.New()
	engine.Use(RequestID(), Auth(auth))
	engine.GET("/protected", func(c *gin.Context) { c.Status(http.StatusOK) })

	req := httptest.NewRequest(http.MethodGet, "/protected", nil)
	req.AddCookie(&http.Cookie{Name: "token", Value: "cookie-token"})
	w := httptest.NewRecorder()
	engine.ServeHTTP(w, req)

	if w.Code != http.StatusOK {
		t.Fatalf("ожидался 200, получено %d", w.Code)
	}
	if auth.lastRaw != "cookie-token" {
		t.Errorf("токен из cookie не прочитан: %q", auth.lastRaw)
	}
}

func TestRequireRoles(t *testing.T) {
	newDenier := func() *denialSpy { return &denialSpy{} }

	t.Run("пропускает разрешённую роль", func(t *testing.T) {
		denier := newDenier()
		engine := gin.New()
		engine.Use(func(c *gin.Context) {
			c.Set(ctxActor, dto.Actor{ID: 1, Username: "op", Role: "operator"})
			c.Next()
		})
		engine.GET("/x", RequireRoles(denier, "admin", "operator"), func(c *gin.Context) {
			c.Status(http.StatusOK)
		})

		w := httptest.NewRecorder()
		engine.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/x", nil))

		if w.Code != http.StatusOK {
			t.Fatalf("ожидался 200, получено %d", w.Code)
		}
		if denier.calls != 0 {
			t.Error("для разрешённой роли отказ фиксироваться не должен")
		}
	})

	t.Run("блокирует запрещённую роль и фиксирует отказ", func(t *testing.T) {
		denier := newDenier()
		engine := gin.New()
		engine.Use(func(c *gin.Context) {
			c.Set(ctxActor, dto.Actor{ID: 2, Username: "fan", Role: "user"})
			c.Next()
		})
		engine.POST("/admin/users", RequireRoles(denier, "admin"), func(c *gin.Context) {
			c.Status(http.StatusOK)
		})

		w := httptest.NewRecorder()
		engine.ServeHTTP(w, httptest.NewRequest(http.MethodPost, "/admin/users", nil))

		if w.Code != http.StatusForbidden {
			t.Fatalf("ожидался 403, получено %d", w.Code)
		}
		if denier.calls != 1 {
			t.Fatalf("ожидалась одна запись об отказе, получено %d", denier.calls)
		}
		if denier.path != "POST /admin/users" {
			t.Errorf("неверный путь в записи об отказе: %q", denier.path)
		}
	})

	t.Run("блокирует запрос без актора", func(t *testing.T) {
		engine := gin.New()
		engine.GET("/x", RequireRoles(nil, "admin"), func(c *gin.Context) { c.Status(http.StatusOK) })

		w := httptest.NewRecorder()
		engine.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/x", nil))

		if w.Code != http.StatusForbidden {
			t.Fatalf("ожидался 403, получено %d", w.Code)
		}
	})
}

type denialSpy struct {
	calls int
	path  string
	actor dto.Actor
}

func (d *denialSpy) RecordAccessDenied(ctx context.Context, actor dto.Actor, path string) {
	d.calls++
	d.actor = actor
	d.path = path
}

func TestSecurityHeaders(t *testing.T) {
	engine := gin.New()
	engine.Use(SecurityHeaders())
	engine.GET("/", func(c *gin.Context) { c.Status(http.StatusOK) })

	w := httptest.NewRecorder()
	engine.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/", nil))

	expected := map[string]string{
		"X-Content-Type-Options": "nosniff",
		"X-Frame-Options":        "DENY",
		"Referrer-Policy":        "strict-origin-when-cross-origin",
	}
	for header, want := range expected {
		if got := w.Header().Get(header); got != want {
			t.Errorf("%s = %q, ожидалось %q", header, got, want)
		}
	}
	if w.Header().Get("Content-Security-Policy") == "" {
		t.Error("ожидался заголовок Content-Security-Policy")
	}
	if w.Header().Get("Strict-Transport-Security") != "" {
		t.Error("HSTS не должен отправляться по HTTP")
	}
}

func TestRequestID_EchoesIncomingHeader(t *testing.T) {
	engine := gin.New()
	engine.Use(RequestID())
	engine.GET("/", func(c *gin.Context) { c.Status(http.StatusOK) })

	req := httptest.NewRequest(http.MethodGet, "/", nil)
	req.Header.Set("X-Request-ID", "incoming-id")
	w := httptest.NewRecorder()
	engine.ServeHTTP(w, req)

	if got := w.Header().Get("X-Request-ID"); got != "incoming-id" {
		t.Errorf("входящий идентификатор должен сохраняться, получено %q", got)
	}
}
