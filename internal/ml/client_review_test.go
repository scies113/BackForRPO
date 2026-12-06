package ml

import (
	"context"
	"errors"
	"math"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestHTTPClient_ResponseContract(t *testing.T) {
	for _, tc := range []struct {
		name   string
		status int
		body   string
		want   error
		calls  int32
	}{
		{"missing", 200, `{"home_win_prob":1}`, ErrBadResponse, 1},
		{"null", 200, `{"home_win_prob":1,"draw_prob":null,"away_win_prob":0}`, ErrBadResponse, 1},
		{"oversized", 200, strings.Repeat(" ", 65537), ErrBadResponse, 1},
		{"unauthorized", 401, `{}`, ErrBadResponse, 1},
		{"rate limited", 429, `{}`, ErrUnavailable, 3},
		{"unknown team", 422, `{}`, ErrTeamUnknown, 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var calls atomic.Int32
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				calls.Add(1)
				w.WriteHeader(tc.status)
				_, _ = w.Write([]byte(tc.body))
			}))
			defer srv.Close()
			client := newTestClient(t, srv.URL, 2)
			client.backoff = time.Millisecond
			defer client.httpClient.CloseIdleConnections()
			_, err := client.Predict(context.Background(), "A", "B")
			if !errors.Is(err, tc.want) || calls.Load() != tc.calls {
				t.Fatalf("error=%v calls=%d; want=%v calls=%d", err, calls.Load(), tc.want, tc.calls)
			}
		})
	}
}

func TestHTTPClient_TotalTimeoutIncludesBackoff(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.WriteHeader(503)
	}))
	defer srv.Close()
	client := newTestClient(t, srv.URL, 3)
	defer client.httpClient.CloseIdleConnections()
	client.httpClient.Timeout = 80 * time.Millisecond
	client.backoff = time.Second
	_, err := client.Predict(context.Background(), "A", "B")
	if !errors.Is(err, context.DeadlineExceeded) || calls.Load() != 1 {
		t.Fatalf("единый бюджет времени: error=%v calls=%d", err, calls.Load())
	}
}

func TestValidate_RejectsNonFinite(t *testing.T) {
	for _, v := range []float64{math.NaN(), math.Inf(1), math.Inf(-1)} {
		if err := validate(Probabilities{HomeWin: v}); !errors.Is(err, ErrBadResponse) {
			t.Fatalf("принято нечисловое значение %v", v)
		}
	}
}
