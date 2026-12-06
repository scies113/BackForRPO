package service

import (
	"context"
	"errors"
	"testing"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/ml"
)

type analysisClientStub struct {
	home, away string
	req        dto.AnalysisRequest
	calls      int
	err        error
}

func (c *analysisClientStub) Lineups(_ context.Context, home, away string) (dto.AnalysisLineups, error) {
	c.home, c.away = home, away
	c.calls++
	return dto.AnalysisLineups{SnapshotDate: "2026-05-24"}, c.err
}

func (c *analysisClientStub) Compare(_ context.Context, home, away string, req dto.AnalysisRequest) (dto.AnalysisComparison, error) {
	c.home, c.away, c.req = home, away, req
	c.calls++
	return dto.AnalysisComparison{Scenario: dto.AnalysisPrediction{ModelVersion: "v3.0-c"}}, c.err
}

func TestPredictionAnalysis_MatchAndErrors(t *testing.T) {
	ctx := context.Background()
	match := scheduledMatch(1)
	match.ID = 1
	client := &analysisClientStub{}
	service := NewPredictionAnalysis(newMatchRepo(match), client)
	if _, err := service.Lineups(ctx, 404, testActor()); !errors.Is(err, apperrors.ErrMatchNotFound) {
		t.Fatalf("составы для неизвестного матча: %v", err)
	}
	if _, err := service.Compare(ctx, 404, dto.AnalysisRequest{}, testActor()); !errors.Is(err, apperrors.ErrMatchNotFound) || client.calls != 0 {
		t.Fatalf("прогноз для неизвестного матча: %v, вызовов ML: %d", err, client.calls)
	}
	if lineups, err := service.Lineups(ctx, 1, testActor()); err != nil || lineups.SnapshotDate == "" || client.home != "Arsenal" || client.away != "Chelsea" {
		t.Fatalf("составы: %+v, %v", lineups, err)
	}
	request := dto.AnalysisRequest{HomeXI: []uint{7}}
	if result, err := service.Compare(ctx, 1, request, testActor()); err != nil || result.Scenario.ModelVersion != "v3.0-c" || client.req.HomeXI[0] != 7 {
		t.Fatalf("сравнение: %+v, %v", result, err)
	}
	client.err = ml.ErrAnalysisInput
	if _, err := service.Compare(ctx, 1, request, testActor()); !errors.Is(err, apperrors.ErrInvalidInput) {
		t.Errorf("неверные данные: %v", err)
	}
	client.err = ml.ErrUnavailable
	if _, err := service.Lineups(ctx, 1, testActor()); !errors.Is(err, apperrors.ErrPredictionFailed) {
		t.Errorf("недоступный ML: %v", err)
	}
}
