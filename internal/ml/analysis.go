package ml

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"path"

	"BackendFootball/internal/dto"
)

// ErrAnalysisInput indicates that ML rejected a team or a scenario selection.
var ErrAnalysisInput = errors.New("ml: параметры анализа отклонены")

// Lineups retrieves the roster for both teams from a single model snapshot.
func (c *HTTPClient) Lineups(ctx context.Context, home, away string) (dto.AnalysisLineups, error) {
	query := url.Values{"home_team": {home}, "away_team": {away}}
	var lineups dto.AnalysisLineups
	if err := c.analysis(ctx, http.MethodGet, "lineups", query, nil, &lineups); err != nil {
		return dto.AnalysisLineups{}, err
	}
	if lineups.SnapshotDate == "" || lineups.Home.Name == "" || lineups.Away.Name == "" ||
		len(lineups.Home.Players) == 0 || len(lineups.Away.Players) == 0 {
		return dto.AnalysisLineups{}, ErrBadResponse
	}
	return lineups, nil
}

// Compare calculates the base and analyst scenarios without storing a prediction.
func (c *HTTPClient) Compare(ctx context.Context, home, away string, req dto.AnalysisRequest) (dto.AnalysisComparison, error) {
	payload, err := json.Marshal(struct {
		HomeTeam string `json:"home_team"`
		AwayTeam string `json:"away_team"`
		dto.AnalysisRequest
	}{home, away, req})
	if err != nil {
		return dto.AnalysisComparison{}, err
	}
	var result struct {
		Baseline probabilityResponse `json:"baseline"`
		Scenario probabilityResponse `json:"scenario"`
	}
	if err := c.analysis(ctx, http.MethodPost, "compare", nil, payload, &result); err != nil {
		return dto.AnalysisComparison{}, err
	}
	baseline, err := analysisPrediction(result.Baseline, "v3_b")
	if err != nil {
		return dto.AnalysisComparison{}, err
	}
	scenario, err := analysisPrediction(result.Scenario, "v3_c")
	if err != nil {
		return dto.AnalysisComparison{}, err
	}
	return dto.AnalysisComparison{Baseline: baseline, Scenario: scenario}, nil
}

func analysisPrediction(res probabilityResponse, mode string) (dto.AnalysisPrediction, error) {
	probs, err := res.probabilities()
	if err != nil {
		return dto.AnalysisPrediction{}, err
	}
	if res.ModeUsed != mode || probs.ModelVersion == "" {
		return dto.AnalysisPrediction{}, fmt.Errorf("%w: ожидался режим %s с версией модели", ErrBadResponse, mode)
	}
	return dto.AnalysisPrediction{
		HomeWinProb:  probs.HomeWin * 100,
		DrawProb:     probs.Draw * 100,
		AwayWinProb:  probs.AwayWin * 100,
		ModelVersion: probs.ModelVersion,
	}, nil
}

func (c *HTTPClient) analysis(ctx context.Context, method, endpoint string, params url.Values, payload []byte, result any) error {
	u, err := url.Parse(c.url)
	if err != nil {
		return err
	}
	u.Path = path.Join(path.Dir(u.Path), "analysis", endpoint)
	u.RawPath = ""
	query := u.Query()
	for key, values := range params {
		query[key] = values
	}
	u.RawQuery = query.Encode()
	status, body, err := c.exchange(ctx, method, u.String(), payload)
	if err != nil {
		return err
	}
	switch status {
	case http.StatusOK:
		if err := json.Unmarshal(body, result); err != nil {
			return fmt.Errorf("%w: %v", ErrBadResponse, err)
		}
		return nil
	case http.StatusBadRequest, http.StatusUnprocessableEntity:
		return ErrAnalysisInput
	default:
		return fmt.Errorf("%w: HTTP %d", ErrUnavailable, status)
	}
}
