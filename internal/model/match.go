package model

import (
	"time"

	"gorm.io/gorm"
)

// MatchAnalysisConfig — полная аналитическая настройка матча по признакам датасета ML v3
// (OpenPlay + Fantasy Premier League + Open-Meteo). Настраивается аналитиком или администратором.
type MatchAnalysisConfig struct {
	// Режим инференса: "auto" (по умолчанию: V3-C при наличии составов/травм, иначе V3-B), "v3_b", "v3_c"
	Mode string `json:"mode,omitempty"`

	// Хозяин / гость (опциональное переопределение или обмен поля)
	HomeTeam string `json:"home_team,omitempty"`
	AwayTeam string `json:"away_team,omitempty"`

	// Внутренние рейтинги Elo и xG-Elo команд
	HomeElo   *float64 `json:"home_elo,omitempty"`
	AwayElo   *float64 `json:"away_elo,omitempty"`
	HomeXGElo *float64 `json:"home_xg_elo,omitempty"`
	AwayXGElo *float64 `json:"away_xg_elo,omitempty"`

	// Поле и контекст матча
	IsNeutralVenue bool     `json:"is_neutral_venue,omitempty"`
	IsEmptyStadium bool     `json:"is_empty_stadium,omitempty"`
	IsNightMatch   bool     `json:"is_night_match,omitempty"`
	SeasonMW       *float64 `json:"season_mw,omitempty"`

	// Стартовые составы (до 11 игроков) и тактические схемы (напр. "4231", "433")
	HomeFormation string   `json:"home_formation,omitempty"`
	AwayFormation string   `json:"away_formation,omitempty"`
	HomeXI        []string `json:"home_xi,omitempty"`
	AwayXI        []string `json:"away_xi,omitempty"`

	// Травмы и дисквалификации (выбывшие игроки и КК из прошлого тура)
	HomeInjured        []string `json:"home_injured,omitempty"`
	AwayInjured        []string `json:"away_injured,omitempty"`
	HomeRedSuspensions *int     `json:"home_red_suspensions,omitempty"`
	AwayRedSuspensions *int     `json:"away_red_suspensions,omitempty"`

	// Отдых, плотность календаря и статус новичка АПЛ
	HomeRestDays *float64 `json:"home_rest_days,omitempty"`
	AwayRestDays *float64 `json:"away_rest_days,omitempty"`
	HomeGames14d *float64 `json:"home_games_14d,omitempty"`
	AwayGames14d *float64 `json:"away_games_14d,omitempty"`
	HomeGames30d *float64 `json:"home_games_30d,omitempty"`
	AwayGames30d *float64 `json:"away_games_30d,omitempty"`
	HomePromoted *bool    `json:"home_promoted,omitempty"`
	AwayPromoted *bool    `json:"away_promoted,omitempty"`

	// Погодные условия (Open-Meteo)
	WeatherTempC       *float64 `json:"weather_temp_c,omitempty"`
	WeatherPrecipMM    *float64 `json:"weather_precip_mm,omitempty"`
	WeatherWindKMH     *float64 `json:"weather_wind_kmh,omitempty"`
	WeatherHumidityPct *float64 `json:"weather_humidity_pct,omitempty"`

	// Рыночные показатели Fantasy Premier League
	HomeFPLTop11Val    *float64 `json:"home_fpl_top11_val,omitempty"`
	AwayFPLTop11Val    *float64 `json:"away_fpl_top11_val,omitempty"`
	HomeFPLSelShare    *float64 `json:"home_fpl_sel_share,omitempty"`
	AwayFPLSelShare    *float64 `json:"away_fpl_sel_share,omitempty"`
	HomeFPLStarOutflow *float64 `json:"home_fpl_star_outflow,omitempty"`
	AwayFPLStarOutflow *float64 `json:"away_fpl_star_outflow,omitempty"`

	// Комментарий аналитика
	Notes string `json:"notes,omitempty"`
}

// Match - матч АПЛ
type Match struct {
	gorm.Model
	HomeTeamID     uint        `gorm:"default:0" json:"home_team_id"`
	HomeTeam       string      `gorm:"not null" json:"home_team"`
	AwayTeamID     uint        `gorm:"default:0" json:"away_team_id"`
	AwayTeam       string      `gorm:"not null" json:"away_team"`
	MatchDate      time.Time   `gorm:"not null" json:"match_date"`
	HomeScore      int         `gorm:"default:0" json:"home_score"`
	AwayScore      int         `gorm:"default:0" json:"away_score"`
	Status         string      `gorm:"default:scheduled" json:"status"` // scheduled, finished
	AnalysisConfig string      `gorm:"type:text;default:''" json:"analysis_config,omitempty"`
	Prediction     *Prediction `json:"prediction"` // Связь 1 к 1 с прогнозом
}

// Prediction - прогноз ИИ (ML v3)
type Prediction struct {
	gorm.Model
	MatchID        uint    `gorm:"unique;not null" json:"match_id"`
	HomeWinProb    float32 `json:"home_win_prob"`              // Вероятность победы хозяев %
	DrawProb       float32 `json:"draw_prob"`                  // Вероятность ничьей %
	AwayWinProb    float32 `json:"away_win_prob"`              // Вероятность победы гостей %
	IsAccurate     bool    `json:"is_accurate"`                // Сбылся ли прогноз (заполняется позже)
	ModelVersion   string  `gorm:"size:32;default:'v3.0'" json:"model_version"`
	ModeUsed       string  `gorm:"size:16;default:'v3_b'" json:"mode_used"`
	AppliedContext string  `gorm:"type:text;default:''" json:"applied_context,omitempty"`
}
