package ml

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"

	"BackendFootball/internal/dto"
)

func TestHTTPClient_Analysis(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("tenant") != "testing" {
			t.Error("потерян параметр адреса ML")
		}
		switch r.Method + " " + r.URL.Path {
		case "GET /ml/analysis/lineups":
			if r.URL.Query().Get("home_team") != "Nott'm Forest" || r.URL.Query().Get("away_team") != "Chelsea" {
				t.Errorf("команды не переданы: %v", r.URL.Query())
			}
			_, _ = w.Write([]byte(`{"snapshot_date":"2026-05-24","home":{"name":"Nottingham Forest","players":[{"id":10,"name":"Player One","shirt_number":8}]},"away":{"name":"Chelsea","players":[{"id":20,"name":"Player Two","shirt_number":9}]}}`))
		case "POST /ml/analysis/compare":
			var payload struct {
				HomeTeam string `json:"home_team"`
				AwayTeam string `json:"away_team"`
				dto.AnalysisRequest
			}
			if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
				t.Errorf("неверный запрос: %v", err)
			}
			if payload.HomeTeam != "Nott'm Forest" || payload.AwayTeam != "Chelsea" || len(payload.HomeXI) != 11 || payload.WeatherTempC == nil || *payload.WeatherTempC != 0 {
				t.Errorf("неверные параметры сценария: %+v", payload)
			}
			_, _ = w.Write([]byte(`{"baseline":{"home_win_prob":0.5,"draw_prob":0.2,"away_win_prob":0.3,"model_version":"v3.0-b","mode_used":"v3_b"},"scenario":{"home_win_prob":0.6,"draw_prob":0.2,"away_win_prob":0.2,"model_version":"v3.0-c","mode_used":"v3_c"}}`))
		default:
			t.Errorf("неверный маршрут: %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer server.Close()
	client := newTestClient(t, server.URL+"/ml/predict?tenant=testing", 0)
	lineups, err := client.Lineups(context.Background(), "Nott'm Forest", "Chelsea")
	if err != nil {
		t.Fatal(err)
	}
	player := lineups.Home.Players[0]
	if player.ID != 10 || player.Name != "Player One" || player.ShirtNumber == nil || *player.ShirtNumber != 8 {
		t.Errorf("неверные данные игрока: %+v", player)
	}
	zero := 0.0
	result, err := client.Compare(context.Background(), "Nott'm Forest", "Chelsea", dto.AnalysisRequest{
		HomeXI: []uint{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11}, WeatherTempC: &zero,
	})
	if err != nil || result.Baseline.HomeWinProb != 50 || result.Scenario.HomeWinProb != 60 || result.Scenario.ModelVersion != "v3.0-c" {
		t.Fatalf("неверный результат сравнения: %+v, %v", result, err)
	}
}

func TestHTTPClient_AnalysisErrors(t *testing.T) {
	for _, tc := range []struct {
		name   string
		status int
		body   string
		want   error
	}{
		{"некорректный сценарий", 400, `{"detail":"invalid selection"}`, ErrAnalysisInput},
		{"сервис недоступен", 503, ``, ErrUnavailable},
		{"повреждённый JSON", 200, `{`, ErrBadResponse},
		{"нет вероятностей", 200, `{}`, ErrBadResponse},
		{"нет нужного режима", 200, `{"baseline":{"home_win_prob":0.5,"draw_prob":0.2,"away_win_prob":0.3}}`, ErrBadResponse},
	} {
		t.Run(tc.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				w.WriteHeader(tc.status)
				_, _ = w.Write([]byte(tc.body))
			}))
			defer server.Close()
			client := newTestClient(t, server.URL+"/predict", 0)
			if _, err := client.Compare(context.Background(), "Arsenal", "Chelsea", dto.AnalysisRequest{}); !errors.Is(err, tc.want) {
				t.Fatalf("прогноз: %v, ожидалось %v", err, tc.want)
			}
			if _, err := client.Lineups(context.Background(), "Arsenal", "Chelsea"); !errors.Is(err, tc.want) {
				t.Fatalf("составы: %v, ожидалось %v", err, tc.want)
			}
		})
	}
}
