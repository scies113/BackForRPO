package middleware

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

func TestRateLimiter_Allow(t *testing.T) {
	limiter := NewRateLimiter(1, 2)
	now := time.Now()
	limiter.now = func() time.Time { return now }

	if ok, _ := limiter.Allow("1.2.3.4"); !ok {
		t.Fatal("первый запрос должен проходить")
	}
	if ok, _ := limiter.Allow("1.2.3.4"); !ok {
		t.Fatal("второй запрос в пределах burst должен проходить")
	}

	ok, wait := limiter.Allow("1.2.3.4")
	if ok {
		t.Fatal("третий подряд запрос должен отклоняться")
	}
	if wait <= 0 {
		t.Errorf("ожидалось положительное время ожидания, получено %v", wait)
	}

	// Другой клиент не должен страдать от лимита первого.
	if ok, _ := limiter.Allow("5.6.7.8"); !ok {
		t.Error("лимит должен считаться отдельно для каждого клиента")
	}

	// Через секунду при rps=1 токен пополняется.
	now = now.Add(1100 * time.Millisecond)
	if ok, _ := limiter.Allow("1.2.3.4"); !ok {
		t.Error("после пополнения запрос должен проходить")
	}
}

func TestRateLimiter_Middleware(t *testing.T) {
	gin.SetMode(gin.TestMode)
	limiter := NewRateLimiter(0.001, 1)
	limiter.now = func() time.Time { return time.Unix(1_700_000_000, 0) }

	engine := gin.New()
	engine.Use(limiter.Middleware())
	engine.GET("/", func(c *gin.Context) { c.Status(http.StatusOK) })

	first := httptest.NewRecorder()
	engine.ServeHTTP(first, httptest.NewRequest(http.MethodGet, "/", nil))
	if first.Code != http.StatusOK {
		t.Fatalf("первый запрос должен проходить, получено %d", first.Code)
	}

	second := httptest.NewRecorder()
	engine.ServeHTTP(second, httptest.NewRequest(http.MethodGet, "/", nil))

	if second.Code != http.StatusTooManyRequests {
		t.Fatalf("ожидался 429, получено %d", second.Code)
	}
	if second.Header().Get("Retry-After") == "" {
		t.Error("ожидался заголовок Retry-After")
	}
	if body := second.Body.String(); body == "" {
		t.Error("ожидалось тело ошибки в едином формате")
	}
}
