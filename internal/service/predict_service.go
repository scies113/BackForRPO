package service

import (
	"BackendFootball/internal/database"
	"BackendFootball/internal/errors"
	"BackendFootball/internal/model"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

// getMLPredictURL возвращает URL эндпоинта /predict ML-сервера.
func getMLPredictURL() string {
	u := os.Getenv("ML_PREDICT_URL")
	if u == "" {
		return "http://localhost:8000/predict"
	}
	return u
}

// getMLBaseURL возвращает базовый URL ML-сервера (например, http://ml:8000).
func getMLBaseURL() string {
	if base := os.Getenv("ML_BASE_URL"); base != "" {
		return strings.TrimRight(base, "/")
	}
	predictURL := getMLPredictURL()
	if idx := strings.LastIndex(predictURL, "/predict"); idx > 0 {
		return strings.TrimRight(predictURL[:idx], "/")
	}
	return strings.TrimRight(predictURL, "/")
}

type PredictService struct{}

func NewPredictService() *PredictService {
	return &PredictService{}
}

// MLResponse — ответ от Python ML v3 сервера.
type MLResponse struct {
	HomeWinProb    float32                `json:"home_win_prob"`
	DrawProb       float32                `json:"draw_prob"`
	AwayWinProb    float32                `json:"away_win_prob"`
	ModelVersion   string                 `json:"model_version"`
	ModeUsed       string                 `json:"mode_used"`
	AppliedContext map[string]interface{} `json:"applied_context,omitempty"`
}

// mlErrorResponse — ответ об ошибке от Python ML-сервера.
type mlErrorResponse struct {
	Detail string `json:"detail"`
}

// fetchMLPrediction отправляет полную конфигурацию матча в Python ML v3 сервер.
func fetchMLPrediction(cfg *model.MatchAnalysisConfig) (*MLResponse, error) {
	reqBody, err := json.Marshal(cfg)
	if err != nil {
		return nil, fmt.Errorf("ошибка формирования запроса к ML-серверу: %w", err)
	}

	client := &http.Client{Timeout: 15 * time.Second}
	resp, err := client.Post(getMLPredictURL(), "application/json", bytes.NewBuffer(reqBody))
	if err != nil {
		return nil, fmt.Errorf("ML-сервер недоступен: %w", err)
	}
	defer resp.Body.Close()

	body, _ := io.ReadAll(resp.Body)

	if resp.StatusCode != http.StatusOK {
		var mlErr mlErrorResponse
		if json.Unmarshal(body, &mlErr) == nil && mlErr.Detail != "" {
			return nil, errors.NewAppError(
				errors.PREDICTION_ERROR,
				fmt.Sprintf("Ошибка ML-модели: %s", mlErr.Detail),
				resp.StatusCode,
			)
		}
		return nil, errors.NewAppError(
			errors.PREDICTION_ERROR,
			fmt.Sprintf("ML-сервер вернул ошибку (HTTP %d)", resp.StatusCode),
			http.StatusBadGateway,
		)
	}

	var mlResp MLResponse
	if err := json.Unmarshal(body, &mlResp); err != nil {
		return nil, fmt.Errorf("ошибка декодирования ответа ML-сервера: %w", err)
	}
	if mlResp.ModelVersion == "" {
		mlResp.ModelVersion = "v3.0"
	}
	if mlResp.ModeUsed == "" {
		mlResp.ModeUsed = "v3_b"
	}

	return &mlResp, nil
}

// FetchMLTeams проксирует GET /teams из ML v3 (список всех 35 команд датасета с Elo, схемами и FPL).
func (s *PredictService) FetchMLTeams() (map[string]interface{}, error) {
	client := &http.Client{Timeout: 10 * time.Second}
	resp, err := client.Get(getMLBaseURL() + "/teams")
	if err != nil {
		return nil, errors.NewAppError(errors.PREDICTION_ERROR, "ML-сервер недоступен", http.StatusBadGateway)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != http.StatusOK {
		return nil, errors.NewAppError(errors.PREDICTION_ERROR, fmt.Sprintf("Ошибка ML-сервера (HTTP %d)", resp.StatusCode), resp.StatusCode)
	}
	var out map[string]interface{}
	if err := json.Unmarshal(body, &out); err != nil {
		return nil, fmt.Errorf("ошибка декодирования ответа /teams: %w", err)
	}
	return out, nil
}

// FetchMLTeamProfile проксирует GET /teams/{name}/profile (заявка игроков, Elo, FPL, формация).
func (s *PredictService) FetchMLTeamProfile(teamName string) (map[string]interface{}, error) {
	client := &http.Client{Timeout: 10 * time.Second}
	endpoint := fmt.Sprintf("%s/teams/%s/profile", getMLBaseURL(), url.PathEscape(teamName))
	resp, err := client.Get(endpoint)
	if err != nil {
		return nil, errors.NewAppError(errors.PREDICTION_ERROR, "ML-сервер недоступен", http.StatusBadGateway)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != http.StatusOK {
		var mlErr mlErrorResponse
		if json.Unmarshal(body, &mlErr) == nil && mlErr.Detail != "" {
			return nil, errors.NewAppError(errors.PREDICTION_ERROR, mlErr.Detail, resp.StatusCode)
		}
		return nil, errors.NewAppError(errors.PREDICTION_ERROR, fmt.Sprintf("Ошибка ML-сервера (HTTP %d)", resp.StatusCode), resp.StatusCode)
	}
	var out map[string]interface{}
	if err := json.Unmarshal(body, &out); err != nil {
		return nil, fmt.Errorf("ошибка декодирования ответа /teams/profile: %w", err)
	}
	return out, nil
}

// GetPrediction — обратная совместимость: возвращает сохранённый прогноз или генерирует новый по параметрам матча.
func (s *PredictService) GetPrediction(matchID uint, userID uint, userName string) (*model.Prediction, error) {
	pred, _, err := s.GetPredictionWithConfig(matchID, nil, false, userID, userName)
	return pred, err
}

// GetPredictionWithConfig — получение или пересчёт прогноза ML v3 с учётом сохранённых
// и/или переданных аналитиком параметров матча (составы, Elo, травмы, погода, FPL).
func (s *PredictService) GetPredictionWithConfig(
	matchID uint,
	overrideCfg *model.MatchAnalysisConfig,
	recalculate bool,
	userID uint,
	userName string,
) (*model.Prediction, map[string]interface{}, error) {
	var existing model.Prediction
	hasExisting := database.DB.Where("match_id = ?", matchID).First(&existing).Error == nil

	// Если прогноз уже есть, пересчёт не запрошен и новых настроек нет — возвращаем кэш
	if hasExisting && !recalculate && overrideCfg == nil {
		var ctx map[string]interface{}
		if existing.AppliedContext != "" {
			_ = json.Unmarshal([]byte(existing.AppliedContext), &ctx)
		}
		return &existing, ctx, nil
	}

	var match model.Match
	if err := database.DB.First(&match, matchID).Error; err != nil {
		return nil, nil, errors.ErrMatchNotFound
	}

	// Собираем эффективную конфигурацию: сначала сохранённая в матче, поверх неё — переданная аналитиком
	effectiveCfg := &model.MatchAnalysisConfig{}
	if match.AnalysisConfig != "" {
		_ = json.Unmarshal([]byte(match.AnalysisConfig), effectiveCfg)
	}
	if overrideCfg != nil {
		if err := ValidateAnalysisConfig(overrideCfg); err != nil {
			return nil, nil, err
		}
		effectiveCfg = overrideCfg
	}
	if effectiveCfg.HomeTeam == "" {
		effectiveCfg.HomeTeam = match.HomeTeam
	}
	if effectiveCfg.AwayTeam == "" {
		effectiveCfg.AwayTeam = match.AwayTeam
	}
	if effectiveCfg.HomeTeam == effectiveCfg.AwayTeam {
		return nil, nil, errors.ErrSameTeams
	}

	// Если аналитик передал обновлённую конфигурацию при пересчёте — сохраняем её в матч
	if overrideCfg != nil {
		match.HomeTeam = effectiveCfg.HomeTeam
		match.AwayTeam = effectiveCfg.AwayTeam
		if rawCfg, err := json.Marshal(effectiveCfg); err == nil {
			match.AnalysisConfig = string(rawCfg)
			_ = database.DB.Save(&match).Error
		}
	}

	mlResult, err := fetchMLPrediction(effectiveCfg)
	if err != nil {
		fmt.Printf("[ML v3] Ошибка получения прогноза для %s vs %s: %v\n",
			effectiveCfg.HomeTeam, effectiveCfg.AwayTeam, err)
		return nil, nil, err
	}

	homeWin := mlResult.HomeWinProb * 100
	draw := mlResult.DrawProb * 100
	awayWin := mlResult.AwayWinProb * 100
	ctxBytes, _ := json.Marshal(mlResult.AppliedContext)

	fmt.Printf("[ML v3] Прогноз (%s/%s): %s vs %s → H:%.1f%% D:%.1f%% A:%.1f%%\n",
		mlResult.ModelVersion, mlResult.ModeUsed, effectiveCfg.HomeTeam, effectiveCfg.AwayTeam, homeWin, draw, awayWin)

	action := "PREDICT"
	if hasExisting {
		action = "RECALCULATE_PREDICT"
		existing.HomeWinProb = homeWin
		existing.DrawProb = draw
		existing.AwayWinProb = awayWin
		existing.ModelVersion = mlResult.ModelVersion
		existing.ModeUsed = mlResult.ModeUsed
		existing.AppliedContext = string(ctxBytes)
		if err := database.DB.Save(&existing).Error; err != nil {
			return nil, nil, err
		}
		database.DB.Create(&model.AuditLog{
			UserID:    userID,
			UserName:  userName,
			Action:    action,
			Entity:    "Prediction",
			EntityID:  existing.ID,
			Timestamp: time.Now(),
		})
		return &existing, mlResult.AppliedContext, nil
	}

	prediction := model.Prediction{
		MatchID:        matchID,
		HomeWinProb:    homeWin,
		DrawProb:       draw,
		AwayWinProb:    awayWin,
		IsAccurate:     false,
		ModelVersion:   mlResult.ModelVersion,
		ModeUsed:       mlResult.ModeUsed,
		AppliedContext: string(ctxBytes),
	}
	if err := database.DB.Create(&prediction).Error; err != nil {
		return nil, nil, err
	}

	database.DB.Create(&model.AuditLog{
		UserID:    userID,
		UserName:  userName,
		Action:    action,
		Entity:    "Prediction",
		EntityID:  prediction.ID,
		Timestamp: time.Now(),
	})

	return &prediction, mlResult.AppliedContext, nil
}

// SimulatePrediction выполняет сценарное моделирование «что если» аналитиком без записи прогноза в БД.
func (s *PredictService) SimulatePrediction(cfg *model.MatchAnalysisConfig, userID uint, userName string) (*MLResponse, error) {
	if cfg == nil || cfg.HomeTeam == "" || cfg.AwayTeam == "" {
		return nil, errors.NewAppError(errors.INVALID_INPUT, "Необходимо указать home_team и away_team", http.StatusBadRequest)
	}
	if err := ValidateAnalysisConfig(cfg); err != nil {
		return nil, err
	}
	mlResp, err := fetchMLPrediction(cfg)
	if err != nil {
		return nil, err
	}
	if database.DB != nil {
		database.DB.Create(&model.AuditLog{
			UserID:    userID,
			UserName:  userName,
			Action:    "SIMULATE_PREDICT",
			Entity:    "Prediction",
			EntityID:  0,
			Timestamp: time.Now(),
		})
	}
	return mlResp, nil
}
