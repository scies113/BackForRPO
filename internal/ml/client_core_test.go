package ml

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"BackendFootball/internal/config"
)

func newTestClient(t *testing.T, url string, retries int) *HTTPClient {
	t.Helper()
	return NewHTTPClient(config.MLConfig{URL: url, Timeout: 2 * time.Second, Retries: retries})
}

func TestHTTPClient_Predict(t *testing.T) {
	t.Run("разбирает успешный ответ", func(t *testing.T) {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Method != http.MethodPost {
				t.Errorf("ожидался POST, получено %s", r.Method)
			}
			_ = json.NewEncoder(w).Encode(predictResponse{HomeWinProb: 0.5, DrawProb: 0.3, AwayWinProb: 0.2, ModelVersion: "v3.0-b"})
		}))
		defer server.Close()

		client := newTestClient(t, server.URL, 0)
		probs, err := client.Predict(context.Background(), "Arsenal", "Chelsea")
		if err != nil {
			t.Fatalf("Predict вернул ошибку: %v", err)
		}
		if probs.HomeWin != 0.5 || probs.Draw != 0.3 || probs.AwayWin != 0.2 {
			t.Errorf("неверные вероятности: %+v", probs)
		}
		if probs.ModelVersion != "v3.0-b" {
			t.Errorf("неверная версия модели: %q", probs.ModelVersion)
		}
	})

	t.Run("передаёт названия команд и X-API-Key в запросе", func(t *testing.T) {
		var got predictRequest
		var gotKey string
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			gotKey = r.Header.Get("X-API-Key")
			_ = json.NewDecoder(r.Body).Decode(&got)
			_ = json.NewEncoder(w).Encode(predictResponse{HomeWinProb: 0.4, DrawProb: 0.3, AwayWinProb: 0.3})
		}))
		defer server.Close()

		client := NewHTTPClient(config.MLConfig{URL: server.URL, APIKey: "secret-ml-key", Timeout: 2 * time.Second})
		if _, err := client.Predict(context.Background(), "Arsenal", "Chelsea"); err != nil {
			t.Fatalf("Predict вернул ошибку: %v", err)
		}
		if got.HomeTeam != "Arsenal" || got.AwayTeam != "Chelsea" {
			t.Errorf("команды переданы неверно: %+v", got)
		}
		if gotKey != "secret-ml-key" {
			t.Errorf("ожидался заголовок X-API-Key='secret-ml-key', получено %q", gotKey)
		}
	})

	t.Run("распознаёт неизвестную команду", func(t *testing.T) {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(http.StatusBadRequest)
			_ = json.NewEncoder(w).Encode(errorResponse{Detail: "Неизвестная команда: Спартак"})
		}))
		defer server.Close()

		client := newTestClient(t, server.URL, 0)
		_, err := client.Predict(context.Background(), "Спартак", "Chelsea")
		if err == nil || !isErr(err, ErrTeamUnknown) {
			t.Fatalf("ожидалась ErrTeamUnknown, получено %v", err)
		}
	})

	t.Run("повторяет запрос при 5xx и сообщает о недоступности", func(t *testing.T) {
		calls := 0
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			calls++
			w.WriteHeader(http.StatusInternalServerError)
		}))
		defer server.Close()

		client := newTestClient(t, server.URL, 2)
		client.backoff = time.Millisecond
		_, err := client.Predict(context.Background(), "Arsenal", "Chelsea")

		if err == nil || !isErr(err, ErrUnavailable) {
			t.Fatalf("ожидалась ErrUnavailable, получено %v", err)
		}
		if calls != 3 {
			t.Errorf("ожидалось 3 попытки (1 + 2 ретрая), выполнено %d", calls)
		}
	})

	t.Run("не повторяет запрос при 4xx", func(t *testing.T) {
		calls := 0
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			calls++
			w.WriteHeader(http.StatusBadRequest)
			_ = json.NewEncoder(w).Encode(errorResponse{Detail: "bad team"})
		}))
		defer server.Close()

		client := newTestClient(t, server.URL, 3)
		_, _ = client.Predict(context.Background(), "A", "B")

		if calls != 1 {
			t.Errorf("ошибка валидации не должна ретраиться, попыток: %d", calls)
		}
	})

	t.Run("отклоняет некорректный JSON", func(t *testing.T) {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			_, _ = w.Write([]byte("not json"))
		}))
		defer server.Close()

		client := newTestClient(t, server.URL, 0)
		_, err := client.Predict(context.Background(), "A", "B")
		if err == nil || !isErr(err, ErrBadResponse) {
			t.Fatalf("ожидалась ErrBadResponse, получено %v", err)
		}
	})

	t.Run("отклоняет вероятности вне диапазона", func(t *testing.T) {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			_ = json.NewEncoder(w).Encode(predictResponse{HomeWinProb: 1.7, DrawProb: -0.2, AwayWinProb: 0.5})
		}))
		defer server.Close()

		client := newTestClient(t, server.URL, 0)
		_, err := client.Predict(context.Background(), "A", "B")
		if err == nil || !isErr(err, ErrBadResponse) {
			t.Fatalf("ожидалась ErrBadResponse, получено %v", err)
		}
	})

	t.Run("уважает отмену контекста", func(t *testing.T) {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			time.Sleep(200 * time.Millisecond)
			_ = json.NewEncoder(w).Encode(predictResponse{HomeWinProb: 0.5, DrawProb: 0.3, AwayWinProb: 0.2})
		}))
		defer server.Close()

		client := newTestClient(t, server.URL, 1)
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
		defer cancel()

		start := time.Now()
		_, err := client.Predict(ctx, "A", "B")
		if err == nil {
			t.Fatal("ожидалась ошибка при отменённом контексте")
		}
		if elapsed := time.Since(start); elapsed > 150*time.Millisecond {
			t.Errorf("запрос не был прерван по контексту, занял %v", elapsed)
		}
	})
}

func TestValidate(t *testing.T) {
	cases := []struct {
		name  string
		probs Probabilities
		ok    bool
	}{
		{"корректные", Probabilities{HomeWin: 0.5, Draw: 0.3, AwayWin: 0.2}, true},
		{"сумма больше единицы", Probabilities{HomeWin: 0.9, Draw: 0.9, AwayWin: 0.9}, false},
		{"отрицательная", Probabilities{HomeWin: -0.1, Draw: 0.6, AwayWin: 0.5}, false},
		{"больше единицы", Probabilities{HomeWin: 1.2}, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := validate(tc.probs)
			if tc.ok && err != nil {
				t.Errorf("ожидалось отсутствие ошибки, получено %v", err)
			}
			if !tc.ok && err == nil {
				t.Error("ожидалась ошибка валидации")
			}
		})
	}
}

func isErr(err, target error) bool { return errors.Is(err, target) }
