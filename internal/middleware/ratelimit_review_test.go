package middleware

import (
	"fmt"
	"testing"
	"time"
)

func TestRateLimiter_Capacity(t *testing.T) {
	r := NewRateLimiter(1, 2)
	now := time.Now()
	r.now = func() time.Time { return now }
	r.lastPrune = now
	r.maxEntries = 2
	r.Allow("a")
	r.Allow("b")
	for i := 0; i < 100; i++ {
		if allowed, wait := r.Allow(fmt.Sprint(i)); allowed || wait <= 0 {
			t.Fatalf("новый ключ при заполненной карте: allowed=%v wait=%v", allowed, wait)
		}
	}
	if len(r.visitors) != 2 || !r.lastPrune.Equal(now) {
		t.Fatal("карта выросла или очистка выполнена раньше срока")
	}
	if allowed, _ := r.Allow("a"); !allowed {
		t.Fatal("заполненная карта не должна блокировать токены известного клиента")
	}
	now = now.Add(11 * time.Minute)
	if allowed, _ := r.Allow("new"); !allowed || len(r.visitors) != 1 {
		t.Fatal("остывшие записи не освобождены")
	}
}

func TestRateLimiter_PruneDoesNotResetSlowBucket(t *testing.T) {
	r := NewRateLimiter(0.0001, 1)
	now := time.Now()
	r.now = func() time.Time { return now }
	r.lastPrune = now
	r.Allow("slow")
	now = now.Add(11 * time.Minute)
	if allowed, _ := r.Allow("slow"); allowed {
		t.Fatal("очистка сбросила лимит, который ещё не восстановился")
	}
}

// Одинаковая карта из 50 000 активных IP. Legacy воспроизводит старое
// условие очистки при насыщении; Fixed использует производственный Allow.
func BenchmarkRateLimiterSaturated(b *testing.B) {
	for _, legacy := range []bool{true, false} {
		name := "Fixed"
		if legacy {
			name = "Legacy"
		}
		b.Run(name, func(b *testing.B) {
			r := NewRateLimiter(20, 40)
			now := time.Now()
			r.now = func() time.Time { return now }
			r.lastPrune = now
			for i := 0; i < r.maxEntries; i++ {
				r.visitors[fmt.Sprint(i)] = &bucket{tokens: 20, last: now}
			}
			b.ReportAllocs()
			b.ResetTimer()
			for i := 0; i < b.N; i++ {
				if legacy {
					r.mu.Lock()
					for key, bucket := range r.visitors {
						if now.Sub(bucket.last) > 10*time.Minute {
							delete(r.visitors, key)
						}
					}
					r.lastPrune = now
					r.mu.Unlock()
				}
				r.Allow("0")
			}
		})
	}
}
