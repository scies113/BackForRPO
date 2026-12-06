package handler_test

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/handler"
	"github.com/gin-gonic/gin"
)

type fakePredictionAnalysis struct {
	matchID uint
	req     dto.AnalysisRequest
	err     error
}

func (s *fakePredictionAnalysis) Lineups(_ context.Context, id uint, _ dto.Actor) (dto.AnalysisLineups, error) {
	s.matchID = id
	return dto.AnalysisLineups{SnapshotDate: "2026-05-24"}, s.err
}

func (s *fakePredictionAnalysis) Compare(_ context.Context, id uint, req dto.AnalysisRequest, _ dto.Actor) (dto.AnalysisComparison, error) {
	s.matchID, s.req = id, req
	return dto.AnalysisComparison{Scenario: dto.AnalysisPrediction{ModelVersion: "v3.0-c"}}, s.err
}

func TestPredictionAnalysisHandler(t *testing.T) {
	svc := &fakePredictionAnalysis{}
	h := handler.NewPredictionAnalysisHandler(svc)
	r := newEngine(func(r *gin.Engine) {
		r.GET("/matches/:id/analysis", h.Lineups)
		r.POST("/matches/:id/analysis", h.Compare)
	})
	const path = "/matches/7/analysis"
	const valid = `{"home_xi":[1,2,3,4,5,6,7,8,9,10,11],"away_xi":[21,22,23,24,25,26,27,28,29,30,31],"weather_temp_c":0}`

	check := func(t *testing.T, method, url, body string, status int, contains string) {
		t.Helper()
		w := httptest.NewRecorder()
		req := httptest.NewRequest(method, url, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		r.ServeHTTP(w, req)
		if w.Code != status || !strings.Contains(w.Body.String(), contains) {
			t.Fatalf("HTTP %d (%s), ожидалось %d (%s)", w.Code, w.Body.String(), status, contains)
		}
	}
	check(t, http.MethodGet, path, "", 200, "2026-05-24")
	check(t, http.MethodPost, path, valid, 200, "v3.0-c")
	if svc.matchID != 7 || len(svc.req.HomeXI) != 11 || svc.req.WeatherTempC == nil || *svc.req.WeatherTempC != 0 {
		t.Errorf("идентификатор или параметры сценария потерялись: %+v", svc)
	}
	check(t, http.MethodGet, "/matches/oops/analysis", "", 400, "")
	check(t, http.MethodPost, "/matches/oops/analysis", valid, 400, "")
	check(t, http.MethodPost, path, `{"home_xi":[1]}`, 400, "11")
	svc.err = apperrors.ErrPredictionFailed
	check(t, http.MethodGet, path, "", 502, "")
	check(t, http.MethodPost, path, valid, 502, "")
}
