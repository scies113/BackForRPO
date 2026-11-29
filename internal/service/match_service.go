package service

import (
	"BackendFootball/internal/database"
	"BackendFootball/internal/errors"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

type MatchService struct {
	repo *repository.MatchRepository
}

func NewMatchService() *MatchService {
	return &MatchService{repo: repository.NewMatchRepository()}
}

// ValidateAnalysisConfig проверяет корректность аналитической конфигурации матча по датасету ML v3.
func ValidateAnalysisConfig(cfg *model.MatchAnalysisConfig) error {
	if cfg == nil {
		return nil
	}
	if cfg.HomeTeam != "" && cfg.AwayTeam != "" && cfg.HomeTeam == cfg.AwayTeam {
		return errors.ErrSameTeams
	}
	if cfg.Mode != "" && cfg.Mode != "auto" && cfg.Mode != "v3_b" && cfg.Mode != "v3_c" {
		return errors.NewAppError(errors.INVALID_INPUT, "Некорректный режим модели (допустимо: auto, v3_b, v3_c)", http.StatusBadRequest)
	}
	checkElo := func(val *float64, name string) error {
		if val != nil && (*val < 800 || *val > 2400) {
			return errors.NewAppError(errors.INVALID_INPUT, fmt.Sprintf("Некорректный рейтинг %s (допустимо 800–2400)", name), http.StatusBadRequest)
		}
		return nil
	}
	if err := checkElo(cfg.HomeElo, "home_elo"); err != nil {
		return err
	}
	if err := checkElo(cfg.AwayElo, "away_elo"); err != nil {
		return err
	}
	if err := checkElo(cfg.HomeXGElo, "home_xg_elo"); err != nil {
		return err
	}
	if err := checkElo(cfg.AwayXGElo, "away_xg_elo"); err != nil {
		return err
	}
	if len(cfg.HomeXI) > 11 {
		return errors.NewAppError(errors.INVALID_INPUT, "Стартовый состав хозяев не может содержать более 11 игроков", http.StatusBadRequest)
	}
	if len(cfg.AwayXI) > 11 {
		return errors.NewAppError(errors.INVALID_INPUT, "Стартовый состав гостей не может содержать более 11 игроков", http.StatusBadRequest)
	}
	if cfg.HomeRedSuspensions != nil && (*cfg.HomeRedSuspensions < 0 || *cfg.HomeRedSuspensions > 5) {
		return errors.NewAppError(errors.INVALID_INPUT, "Количество дисквалификаций хозяев должно быть от 0 до 5", http.StatusBadRequest)
	}
	if cfg.AwayRedSuspensions != nil && (*cfg.AwayRedSuspensions < 0 || *cfg.AwayRedSuspensions > 5) {
		return errors.NewAppError(errors.INVALID_INPUT, "Количество дисквалификаций гостей должно быть от 0 до 5", http.StatusBadRequest)
	}
	if cfg.WeatherTempC != nil && (*cfg.WeatherTempC < -25 || *cfg.WeatherTempC > 50) {
		return errors.NewAppError(errors.INVALID_INPUT, "Некорректная температура (допустимо -25..50 °C)", http.StatusBadRequest)
	}
	if cfg.WeatherPrecipMM != nil && (*cfg.WeatherPrecipMM < 0 || *cfg.WeatherPrecipMM > 100) {
		return errors.NewAppError(errors.INVALID_INPUT, "Некорректные осадки (допустимо 0..100 мм)", http.StatusBadRequest)
	}
	if cfg.WeatherWindKMH != nil && (*cfg.WeatherWindKMH < 0 || *cfg.WeatherWindKMH > 150) {
		return errors.NewAppError(errors.INVALID_INPUT, "Некорректная скорость ветра (допустимо 0..150 км/ч)", http.StatusBadRequest)
	}
	return nil
}

// CreateMatch - бизнес-процесс создания матча
func (s *MatchService) CreateMatch(match *model.Match, userID uint, userName string) error {
	// 1. Валидация
	if match.HomeTeam == "" || match.AwayTeam == "" {
		return fmt.Errorf("home_team and away_team are required")
	}

	if match.HomeTeam == match.AwayTeam {
		return errors.ErrSameTeams
	}

	// Проверка даты (не в прошлом)
	if match.MatchDate.Before(time.Now()) {
		return errors.ErrInvalidDate
	}

	// Если передана аналитическая конфигурация — валидируем JSON
	if match.AnalysisConfig != "" {
		var cfg model.MatchAnalysisConfig
		if err := json.Unmarshal([]byte(match.AnalysisConfig), &cfg); err != nil {
			return errors.NewAppErrorWithDetails(errors.INVALID_INPUT, "Некорректный JSON в analysis_config", http.StatusBadRequest, err.Error())
		}
		if err := ValidateAnalysisConfig(&cfg); err != nil {
			return err
		}
	}

	// 2. Сохранение
	if err := s.repo.Create(match); err != nil {
		return err
	}

	// 3. Аудит (Обязательно по ТЗ!)
	s.logAudit(userID, userName, "CREATE", "Match", match.ID)

	return nil
}

// ConfigureMatchAnalysis — полная настройка параметров матча аналитиком по датасету ML v3
// (хозяин/гость, стартовый состав, схема, Elo/xG-Elo, травмы, дисквалификации, отдых, погода, FPL).
func (s *MatchService) ConfigureMatchAnalysis(id uint, cfg *model.MatchAnalysisConfig, userID uint, userName string) (*model.Match, error) {
	existingMatch, err := s.repo.GetByID(id)
	if err != nil {
		return nil, errors.ErrMatchNotFound
	}

	if err := ValidateAnalysisConfig(cfg); err != nil {
		return nil, err
	}

	// Поддержка настройки / смены хозяев и гостей аналитиком
	newHome := existingMatch.HomeTeam
	newAway := existingMatch.AwayTeam
	if cfg.HomeTeam != "" {
		newHome = cfg.HomeTeam
	}
	if cfg.AwayTeam != "" {
		newAway = cfg.AwayTeam
	}
	if newHome == newAway {
		return nil, errors.ErrSameTeams
	}
	existingMatch.HomeTeam = newHome
	existingMatch.AwayTeam = newAway
	cfg.HomeTeam = newHome
	cfg.AwayTeam = newAway

	rawCfg, err := json.Marshal(cfg)
	if err != nil {
		return nil, fmt.Errorf("ошибка сериализации analysis_config: %w", err)
	}
	existingMatch.AnalysisConfig = string(rawCfg)

	if err := s.repo.Update(existingMatch); err != nil {
		return nil, err
	}

	s.logAudit(userID, userName, "CONFIGURE_ANALYSIS", "Match", id)
	return existingMatch, nil
}

// GetMatchByID - получение матча по ID
func (s *MatchService) GetMatchByID(id uint) (*model.Match, error) {
	match, err := s.repo.GetByID(id)
	if err != nil {
		return nil, errors.ErrMatchNotFound
	}
	return match, nil
}

// UpdateMatch - бизнес-процесс обновления матча
func (s *MatchService) UpdateMatch(match *model.Match, id uint, userID uint, userName string) error {
	// 1. Проверка существования
	existingMatch, err := s.repo.GetByID(id)
	if err != nil {
		return errors.ErrMatchNotFound
	}

	// 2. Валидация
	if match.HomeTeam == "" || match.AwayTeam == "" {
		return fmt.Errorf("home_team and away_team are required")
	}

	if match.HomeTeam == match.AwayTeam {
		return errors.ErrSameTeams
	}

	// 3. Обновление полей
	existingMatch.HomeTeam = match.HomeTeam
	existingMatch.AwayTeam = match.AwayTeam
	existingMatch.MatchDate = match.MatchDate
	existingMatch.HomeScore = match.HomeScore
	existingMatch.AwayScore = match.AwayScore
	existingMatch.Status = match.Status
	if match.AnalysisConfig != "" {
		existingMatch.AnalysisConfig = match.AnalysisConfig
	}

	if err := s.repo.Update(existingMatch); err != nil {
		return err
	}

	// 4. Аудит
	s.logAudit(userID, userName, "UPDATE", "Match", id)

	return nil
}

// DeleteMatch - бизнес-процесс удаления матча
func (s *MatchService) DeleteMatch(id uint, userID uint, userName string) error {
	// 1. Проверка существования
	_, err := s.repo.GetByID(id)
	if err != nil {
		return errors.ErrMatchNotFound
	}

	// 2. Удаление
	if err := s.repo.Delete(id); err != nil {
		return err
	}

	// 3. Аудит
	s.logAudit(userID, userName, "DELETE", "Match", id)

	return nil
}

// logAudit - вспомогательная функция записи в журнал
func (s *MatchService) logAudit(userID uint, userName, action, entity string, entityID uint) {
	database.DB.Create(&model.AuditLog{
		UserID:    userID,
		UserName:  userName,
		Action:    action,
		Entity:    entity,
		EntityID:  entityID,
		Timestamp: time.Now(),
	})
}

// GetAllMatches - получение всех матчей
func (s *MatchService) GetAllMatches() ([]model.Match, error) {
	return s.repo.GetAll()
}
