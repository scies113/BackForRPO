package middleware

import (
	"math"
	"strconv"
	"sync"
	"time"

	"BackendFootball/internal/apperrors"

	"github.com/gin-gonic/gin"
)

// RateLimiter — ограничитель частоты запросов на основе token bucket.
//
// Реализация в памяти процесса: достаточна для одного инстанса и не требует
// внешних зависимостей (Redis). При горизонтальном масштабировании лимит
// становится «на инстанс» — это ограничение зафиксировано в отчёте.
type RateLimiter struct {
	mu         sync.Mutex
	visitors   map[string]*bucket
	rps        float64
	burst      float64
	now        func() time.Time
	lastPrune  time.Time
	pruneEvery time.Duration
	maxEntries int
}

type bucket struct {
	tokens float64
	last   time.Time
}

// NewRateLimiter создаёт ограничитель с указанной скоростью пополнения
// и максимальным «запасом» токенов.
func NewRateLimiter(rps float64, burst int) *RateLimiter {
	if rps <= 0 || math.IsNaN(rps) || math.IsInf(rps, 0) {
		rps = 1
	}
	if burst < 1 {
		burst = 1
	}
	return &RateLimiter{
		visitors:   make(map[string]*bucket),
		rps:        rps,
		burst:      float64(burst),
		now:        time.Now,
		pruneEvery: time.Minute,
		lastPrune:  time.Now(),
		maxEntries: 50_000,
	}
}

// Allow сообщает, можно ли выполнить запрос для ключа key.
// Второе значение — сколько ждать до следующей попытки (для заголовка Retry-After).
func (r *RateLimiter) Allow(key string) (bool, time.Duration) {
	r.mu.Lock()
	defer r.mu.Unlock()

	now := r.now()
	r.pruneLocked(now)

	b, ok := r.visitors[key]
	if !ok {
		// Не вытесняем активные ключи: иначе сменой IP можно сбросить лимит.
		// При заполнении карты новые ключи ждут следующей плановой очистки.
		if len(r.visitors) >= r.maxEntries {
			return false, r.pruneEvery - now.Sub(r.lastPrune)
		}
		r.visitors[key] = &bucket{tokens: r.burst - 1, last: now}
		return true, 0
	}

	elapsed := now.Sub(b.last).Seconds()
	b.tokens = math.Min(r.burst, b.tokens+elapsed*r.rps)
	b.last = now

	if b.tokens < 1 {
		wait := time.Duration((1 - b.tokens) / r.rps * float64(time.Second))
		return false, wait
	}

	b.tokens--
	return true, 0
}

// pruneLocked удаляет «остывшие» записи, чтобы карта не росла бесконечно.
func (r *RateLimiter) pruneLocked(now time.Time) {
	if now.Sub(r.lastPrune) < r.pruneEvery {
		return
	}
	r.lastPrune = now
	idleAfter := 10 * time.Minute
	for key, b := range r.visitors {
		// Удаление допустимо только после полного восстановления токенов.
		// Иначе малый RPS позволил бы сбросить лимит десятиминутным ожиданием.
		if idle := now.Sub(b.last); idle > idleAfter && idle.Seconds()*r.rps+b.tokens >= r.burst {
			delete(r.visitors, key)
		}
	}
}

// Middleware ограничивает частоту запросов по IP клиента.
func (r *RateLimiter) Middleware() gin.HandlerFunc {
	return func(c *gin.Context) {
		allowed, wait := r.Allow(c.ClientIP())
		if !allowed {
			seconds := int(math.Ceil(wait.Seconds()))
			if seconds < 1 {
				seconds = 1
			}
			c.Header("Retry-After", strconv.Itoa(seconds))
			apperrors.RespondWithError(c, apperrors.ErrTooManyRequests)
			c.Abort()
			return
		}
		c.Next()
	}
}
