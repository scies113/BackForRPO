// Package ml содержит HTTP-клиент к Python-сервису прогнозирования.
//
// Клиент создаётся один раз на приложение: http.Client переиспользует
// keep-alive соединения, а таймаут и количество ретраев берутся из конфига.
// Ранее клиент создавался на каждый запрос, из-за чего на каждый прогноз
// выполнялось новое TCP-соединение и TLS/HTTP-рукопожатие.
package ml

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"time"

	"BackendFootball/internal/config"
)

// Сентинельные ошибки: прикладной слой не разбирает текст, а сравнивает тип.
var (
	// ErrTeamUnknown — ML-сервис не знает одну из команд (HTTP 400).
	ErrTeamUnknown = errors.New("ml: неизвестная команда")
	// ErrUnavailable — сервис недоступен или вернул 5xx после всех ретраев.
	ErrUnavailable = errors.New("ml: сервис недоступен")
	// ErrBadResponse — некорректный ответ ML-сервиса.
	ErrBadResponse = errors.New("ml: некорректный ответ")
)

// Probabilities — вероятности исходов матча в долях [0..1].
type Probabilities struct {
	HomeWin      float64
	Draw         float64
	AwayWin      float64
	ModelVersion string
}

// Sum возвращает сумму вероятностей (контроль корректности ответа).
func (p Probabilities) Sum() float64 { return p.HomeWin + p.Draw + p.AwayWin }

// Client — интерфейс модуля ИИ, используемый сервисом прогнозов.
type Client interface {
	Predict(ctx context.Context, homeTeam, awayTeam string) (Probabilities, error)
}

type predictRequest struct {
	HomeTeam string `json:"home_team"`
	AwayTeam string `json:"away_team"`
}

type predictResponse struct {
	HomeWinProb  float64 `json:"home_win_prob"`
	DrawProb     float64 `json:"draw_prob"`
	AwayWinProb  float64 `json:"away_win_prob"`
	ModelVersion string  `json:"model_version,omitempty"`
}

type errorResponse struct {
	Detail string `json:"detail"`
}

type probabilityResponse struct {
	HomeWinProb  *float64 `json:"home_win_prob"`
	DrawProb     *float64 `json:"draw_prob"`
	AwayWinProb  *float64 `json:"away_win_prob"`
	ModelVersion string   `json:"model_version"`
	ModeUsed     string   `json:"mode_used"`
}

// HTTPClient — реализация Client поверх REST API ML-сервиса.
type HTTPClient struct {
	url        string
	apiKey     string
	httpClient *http.Client
	retries    int
	backoff    time.Duration
}

// NewHTTPClient создаёт клиент с общим пулом соединений.
func NewHTTPClient(cfg config.MLConfig) *HTTPClient {
	return &HTTPClient{
		url:    cfg.URL,
		apiKey: cfg.APIKey,
		httpClient: &http.Client{
			Timeout: cfg.Timeout,
			Transport: &http.Transport{
				MaxIdleConns:        100,
				MaxIdleConnsPerHost: 20,
				IdleConnTimeout:     90 * time.Second,
				DisableCompression:  false,
			},
		},
		retries: cfg.Retries,
		backoff: 120 * time.Millisecond,
	}
}

// Predict запрашивает вероятности исходов у ML-сервиса.
func (c *HTTPClient) Predict(ctx context.Context, homeTeam, awayTeam string) (Probabilities, error) {
	// Единый бюджет на все попытки и backoff, а не Timeout на каждую попытку.
	if c.httpClient.Timeout > 0 {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, c.httpClient.Timeout)
		defer cancel()
	}
	payload, err := json.Marshal(predictRequest{HomeTeam: homeTeam, AwayTeam: awayTeam})
	if err != nil {
		return Probabilities{}, fmt.Errorf("ml: сериализация запроса: %w", err)
	}

	var lastErr error
	attempts := c.retries + 1
	for attempt := 0; attempt < attempts; attempt++ {
		if err := ctx.Err(); err != nil {
			return Probabilities{}, err
		}
		if attempt > 0 {
			delay := c.backoff * time.Duration(1<<(attempt-1))
			select {
			case <-ctx.Done():
				return Probabilities{}, ctx.Err()
			case <-time.After(delay):
			}
		}

		probs, err := c.do(ctx, payload)
		if err == nil {
			return probs, nil
		}
		lastErr = err
		if ctx.Err() != nil {
			return Probabilities{}, ctx.Err()
		}

		// Ошибки валидации (400/422) ретраить бессмысленно: результат не изменится.
		if errors.Is(err, ErrTeamUnknown) || errors.Is(err, ErrBadResponse) {
			return Probabilities{}, err
		}
	}

	return Probabilities{}, fmt.Errorf("%w: %v", ErrUnavailable, lastErr)
}

func (c *HTTPClient) exchange(ctx context.Context, method, endpoint string, payload []byte) (int, []byte, error) {
	req, err := http.NewRequestWithContext(ctx, method, endpoint, bytes.NewReader(payload))
	if err != nil {
		return 0, nil, fmt.Errorf("ml: формирование запроса: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")
	if c.apiKey != "" {
		req.Header.Set("X-API-Key", c.apiKey)
	}

	resp, err := c.httpClient.Do(req)
	if err != nil {
		return 0, nil, fmt.Errorf("ml: вызов сервиса: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	// Ограничиваем чтение тела: защита от некорректно большого ответа.
	const maxResponseBytes = 64 << 10
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxResponseBytes+1))
	if err != nil {
		return 0, nil, fmt.Errorf("ml: чтение ответа: %w", err)
	}
	if len(body) > maxResponseBytes {
		return 0, nil, fmt.Errorf("%w: ответ превышает 64 KiB", ErrBadResponse)
	}
	return resp.StatusCode, body, nil
}

func (c *HTTPClient) do(ctx context.Context, payload []byte) (Probabilities, error) {
	status, body, err := c.exchange(ctx, http.MethodPost, c.url, payload)
	if err != nil {
		return Probabilities{}, err
	}
	switch {
	case status == http.StatusOK:
		var parsed probabilityResponse
		if err := json.Unmarshal(body, &parsed); err != nil {
			return Probabilities{}, fmt.Errorf("%w: %v", ErrBadResponse, err)
		}
		return parsed.probabilities()

	case status == http.StatusBadRequest || status == http.StatusUnprocessableEntity:
		var mlErr errorResponse
		detail := ""
		if json.Unmarshal(body, &mlErr) == nil {
			detail = mlErr.Detail
		}
		return Probabilities{}, fmt.Errorf("%w: %s", ErrTeamUnknown, detail)
	case status == http.StatusTooManyRequests:
		return Probabilities{}, fmt.Errorf("%w: HTTP %d", ErrUnavailable, status)
	case status >= 400 && status < 500:
		return Probabilities{}, fmt.Errorf("%w: HTTP %d", ErrBadResponse, status)

	default:
		return Probabilities{}, fmt.Errorf("%w: HTTP %d", ErrUnavailable, status)
	}
}

func (p probabilityResponse) probabilities() (Probabilities, error) {
	if p.HomeWinProb == nil || p.DrawProb == nil || p.AwayWinProb == nil {
		return Probabilities{}, fmt.Errorf("%w: отсутствуют вероятности исходов", ErrBadResponse)
	}
	probs := Probabilities{
		HomeWin:      *p.HomeWinProb,
		Draw:         *p.DrawProb,
		AwayWin:      *p.AwayWinProb,
		ModelVersion: p.ModelVersion,
	}
	return probs, validate(probs)
}

// validate проверяет, что вероятности лежат в допустимом диапазоне
// и в сумме дают единицу: так защищаемся от «мусорного» ответа модели.
func validate(p Probabilities) error {
	for _, v := range []float64{p.HomeWin, p.Draw, p.AwayWin} {
		if math.IsNaN(v) || math.IsInf(v, 0) || v < 0 || v > 1 {
			return fmt.Errorf("%w: вероятность вне диапазона [0,1]", ErrBadResponse)
		}
	}
	if sum := p.Sum(); sum < 0.95 || sum > 1.05 {
		return fmt.Errorf("%w: сумма вероятностей %.3f", ErrBadResponse, sum)
	}
	return nil
}
