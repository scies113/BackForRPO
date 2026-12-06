package service

import (
	"context"
	stderrors "errors"
	"testing"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/ml"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

func newPredictServiceUnderTest(
	matches *matchRepoStub,
	predictions *predictionRepoStub,
	audit *auditRepoStub,
	client *mlClientStub,
) *PredictService {
	return NewPredictService(matches, predictions, NewAuditService(audit), &txStub{}, client)
}

func scheduledMatch(id uint) *model.Match {
	return &model.Match{
		HomeTeam:  "Arsenal",
		AwayTeam:  "Chelsea",
		MatchDate: time.Now().Add(24 * time.Hour),
	}
}

func TestPredictService_Get(t *testing.T) {
	t.Run("возвращает кэшированный прогноз без обращения к модели", func(t *testing.T) {
		match := scheduledMatch(1)
		match.ID = 1
		predictions := newPredictionRepo()
		predictions.byMatch[1] = &model.Prediction{MatchID: 1, HomeWinProb: 50, DrawProb: 30, AwayWinProb: 20, ModelVersion: "v1.0"}
		client := &mlClientStub{probs: ml.Probabilities{HomeWin: 0.5, Draw: 0.3, AwayWin: 0.2}}

		svc := newPredictServiceUnderTest(newMatchRepo(match), predictions, &auditRepoStub{}, client)

		got, err := svc.Get(context.Background(), 1, testActor())
		if err != nil {
			t.Fatalf("Get вернул ошибку: %v", err)
		}
		if got.HomeWinProb != 50 || got.ModelVersion != "v1.0" {
			t.Errorf("ожидался кэшированный прогноз, получено %+v", got)
		}
		if client.calls != 0 {
			t.Errorf("модель не должна вызываться при наличии кэша, вызовов: %d", client.calls)
		}
	})

	t.Run("запрашивает модель при отсутствии кэша и сохраняет результат", func(t *testing.T) {
		match := scheduledMatch(2)
		match.ID = 2
		predictions := newPredictionRepo()
		audit := &auditRepoStub{}
		client := &mlClientStub{probs: ml.Probabilities{HomeWin: 0.55, Draw: 0.25, AwayWin: 0.20, ModelVersion: "v3.0-b"}}

		svc := newPredictServiceUnderTest(newMatchRepo(match), predictions, audit, client)

		got, err := svc.Get(context.Background(), 2, testActor())
		if err != nil {
			t.Fatalf("Get вернул ошибку: %v", err)
		}

		if client.calls != 1 {
			t.Errorf("ожидался один вызов модели, получено %d", client.calls)
		}
		if client.home != "Arsenal" || client.away != "Chelsea" {
			t.Errorf("в модель переданы неверные команды: %q vs %q", client.home, client.away)
		}
		if got.HomeWinProb < 54.9 || got.HomeWinProb > 55.1 {
			t.Errorf("доли должны переводиться в проценты, получено %f", got.HomeWinProb)
		}
		if predictions.upserts != 1 {
			t.Errorf("прогноз должен сохраняться, вставок: %d", predictions.upserts)
		}
		if got.ModelVersion != "v3.0-b" || predictions.byMatch[2].ModelVersion != got.ModelVersion {
			t.Errorf("версия модели должна сохраняться вместе с прогнозом: %+v", got)
		}
		if len(audit.entries) != 1 || audit.entries[0].Action != ActionPredict {
			t.Error("запрос прогноза не зафиксирован в аудите")
		}
	})

	t.Run("возвращает 404, если матч не найден", func(t *testing.T) {
		client := &mlClientStub{}
		svc := newPredictServiceUnderTest(newMatchRepo(), newPredictionRepo(), &auditRepoStub{}, client)

		_, err := svc.Get(context.Background(), 404, testActor())
		if !hasError(err, apperrors.ErrMatchNotFound) {
			t.Errorf("ожидалась ErrMatchNotFound, получено %v", err)
		}
		if client.calls != 0 {
			t.Error("модель не должна вызываться для несуществующего матча")
		}
	})

	t.Run("переводит неизвестную команду в 400 с понятным текстом", func(t *testing.T) {
		match := scheduledMatch(3)
		match.ID = 3
		client := &mlClientStub{err: ml.ErrTeamUnknown}

		svc := newPredictServiceUnderTest(newMatchRepo(match), newPredictionRepo(), &auditRepoStub{}, client)

		_, err := svc.Get(context.Background(), 3, testActor())
		if !stderrors.Is(err, apperrors.ErrInvalidInput) {
			t.Errorf("ожидалась ErrInvalidInput, получено %v", err)
		}
		var appErr *apperrors.AppError
		if !apperrors.As(err, &appErr) || appErr.Details == "" {
			t.Error("ожидалось понятное пояснение для пользователя")
		}
	})

	t.Run("переводит недоступность ML в 502", func(t *testing.T) {
		match := scheduledMatch(4)
		match.ID = 4
		client := &mlClientStub{err: stderrors.New("connection refused")}

		svc := newPredictServiceUnderTest(newMatchRepo(match), newPredictionRepo(), &auditRepoStub{}, client)

		_, err := svc.Get(context.Background(), 4, testActor())
		if !hasError(err, apperrors.ErrPredictionFailed) {
			t.Errorf("ожидалась ErrPredictionFailed, получено %v", err)
		}
	})

	t.Run("не падает при параллельном создании прогноза", func(t *testing.T) {
		match := scheduledMatch(5)
		match.ID = 5

		existing := &model.Prediction{MatchID: 5, HomeWinProb: 40, DrawProb: 30, AwayWinProb: 30}
		predictions := &racingPredictionRepo{existing: existing}
		client := &mlClientStub{probs: ml.Probabilities{HomeWin: 0.6, Draw: 0.2, AwayWin: 0.2}}

		svc := NewPredictService(newMatchRepo(match), predictions, NewAuditService(&auditRepoStub{}), &txStub{}, client)

		got, err := svc.Get(context.Background(), 5, testActor())
		if err != nil {
			t.Fatalf("конфликт вставки не должен возвращать ошибку клиенту: %v", err)
		}
		if got.HomeWinProb != 40 {
			t.Errorf("ожидался прогноз, созданный параллельным запросом, получено %+v", got)
		}
	})

	t.Run("пробрасывает ошибку чтения кэша", func(t *testing.T) {
		predictions := newPredictionRepo()
		predictions.getErr = stderrors.New("db timeout")
		svc := newPredictServiceUnderTest(newMatchRepo(), predictions, &auditRepoStub{}, &mlClientStub{})

		if _, err := svc.Get(context.Background(), 1, testActor()); err == nil {
			t.Fatal("ожидалась ошибка хранилища")
		}
	})
}

// racingPredictionRepo имитирует гонку: чтение не находит прогноз,
// а вставка сообщает о конфликте уникального индекса.
type racingPredictionRepo struct {
	existing *model.Prediction
	calls    int
}

func (r *racingPredictionRepo) GetByMatchID(ctx context.Context, matchID uint) (*model.Prediction, error) {
	r.calls++
	if r.calls == 1 {
		return nil, repository.ErrNotFound
	}
	return r.existing, nil
}

func (r *racingPredictionRepo) Upsert(ctx context.Context, p *model.Prediction) error {
	return repository.ErrDuplicate
}
