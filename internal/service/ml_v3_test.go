package service

import (
	"BackendFootball/internal/model"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"
)

func f64Ptr(v float64) *float64 { return &v }
func intPtr(v int) *int         { return &v }

func TestValidateAnalysisConfig_Valid(t *testing.T) {
	cfg := &model.MatchAnalysisConfig{
		Mode:               "v3_c",
		HomeTeam:           "Arsenal",
		AwayTeam:           "Chelsea",
		HomeElo:            f64Ptr(1710),
		AwayElo:            f64Ptr(1530),
		HomeXGElo:          f64Ptr(1635),
		AwayXGElo:          f64Ptr(1510),
		HomeFormation:      "4231",
		AwayFormation:      "433",
		HomeXI:             []string{"David Raya", "William Saliba", "Bukayo Saka"},
		HomeInjured:        []string{"Declan Rice"},
		HomeRedSuspensions: intPtr(1),
		WeatherTempC:       f64Ptr(8.5),
		WeatherPrecipMM:    f64Ptr(2.4),
		WeatherWindKMH:     f64Ptr(22.0),
	}
	if err := ValidateAnalysisConfig(cfg); err != nil {
		t.Fatalf("expected valid config, got error: %v", err)
	}
}

func TestValidateAnalysisConfig_InvalidCases(t *testing.T) {
	cases := []struct {
		name string
		cfg  *model.MatchAnalysisConfig
	}{
		{"SameTeams", &model.MatchAnalysisConfig{HomeTeam: "Arsenal", AwayTeam: "Arsenal"}},
		{"BadMode", &model.MatchAnalysisConfig{Mode: "v99"}},
		{"EloTooLow", &model.MatchAnalysisConfig{HomeElo: f64Ptr(500)}},
		{"EloTooHigh", &model.MatchAnalysisConfig{AwayXGElo: f64Ptr(3000)}},
		{"TooManyXI", &model.MatchAnalysisConfig{HomeXI: make([]string, 12)}},
		{"BadRedSusp", &model.MatchAnalysisConfig{HomeRedSuspensions: intPtr(6)}},
		{"BadTemp", &model.MatchAnalysisConfig{WeatherTempC: f64Ptr(99)}},
		{"BadPrecip", &model.MatchAnalysisConfig{WeatherPrecipMM: f64Ptr(-1)}},
		{"BadWind", &model.MatchAnalysisConfig{WeatherWindKMH: f64Ptr(200)}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if err := ValidateAnalysisConfig(tc.cfg); err == nil {
				t.Errorf("[%s] expected validation error, got nil", tc.name)
			}
		})
	}
}

func TestPredictService_MLv3IntegrationMock(t *testing.T) {
	var receivedCfg model.MatchAnalysisConfig
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/predict":
			_ = json.NewDecoder(r.Body).Decode(&receivedCfg)
			_ = json.NewEncoder(w).Encode(map[string]interface{}{
				"home_win_prob": 0.54,
				"draw_prob":     0.26,
				"away_win_prob": 0.20,
				"model_version": "v3.0-c",
				"mode_used":     "v3_c",
				"applied_context": map[string]interface{}{
					"home_elo": 1650.0,
					"away_elo": 1520.0,
				},
			})
		case r.Method == http.MethodGet && r.URL.Path == "/teams":
			_ = json.NewEncoder(w).Encode(map[string]interface{}{
				"teams": []string{"Arsenal", "Chelsea"},
			})
		case r.Method == http.MethodGet && r.URL.Path == "/teams/Arsenal/profile":
			_ = json.NewEncoder(w).Encode(map[string]interface{}{
				"team": "Arsenal",
				"elo":  1712.2,
			})
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()

	prevPredict := os.Getenv("ML_PREDICT_URL")
	prevBase := os.Getenv("ML_BASE_URL")
	os.Setenv("ML_PREDICT_URL", srv.URL+"/predict")
	os.Setenv("ML_BASE_URL", srv.URL)
	defer func() {
		os.Setenv("ML_PREDICT_URL", prevPredict)
		os.Setenv("ML_BASE_URL", prevBase)
	}()

	svc := NewPredictService()

	// 1. SimulatePrediction sends full analyst config and parses ML v3 response
	res, err := svc.SimulatePrediction(&model.MatchAnalysisConfig{
		HomeTeam:      "Arsenal",
		AwayTeam:      "Chelsea",
		HomeElo:       f64Ptr(1650),
		HomeInjured:   []string{"Bukayo Saka"},
		HomeFormation: "433",
		WeatherTempC:  f64Ptr(6.0),
	}, 1, "analyst1")
	if err != nil {
		t.Fatalf("SimulatePrediction failed: %v", err)
	}
	if res.ModelVersion != "v3.0-c" || res.ModeUsed != "v3_c" {
		t.Errorf("unexpected model version/mode: %s / %s", res.ModelVersion, res.ModeUsed)
	}
	if receivedCfg.HomeElo == nil || *receivedCfg.HomeElo != 1650 {
		t.Errorf("expected HomeElo=1650 sent to ML server, got %v", receivedCfg.HomeElo)
	}
	if len(receivedCfg.HomeInjured) != 1 || receivedCfg.HomeInjured[0] != "Bukayo Saka" {
		t.Errorf("expected HomeInjured forwarded, got %v", receivedCfg.HomeInjured)
	}

	// 2. FetchMLTeams
	teamsData, err := svc.FetchMLTeams()
	if err != nil || teamsData["teams"] == nil {
		t.Fatalf("FetchMLTeams failed: %v", err)
	}

	// 3. FetchMLTeamProfile
	prof, err := svc.FetchMLTeamProfile("Arsenal")
	if err != nil || prof["team"] != "Arsenal" {
		t.Fatalf("FetchMLTeamProfile failed: %v", err)
	}
}
