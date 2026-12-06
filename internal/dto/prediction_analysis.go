package dto

// AnalysisPlayer is a player from the model's squad snapshot.
type AnalysisPlayer struct {
	ID          uint   `json:"id"`
	Name        string `json:"name"`
	Position    string `json:"position"`
	ShirtNumber *uint  `json:"shirt_number"`
	Starter     bool   `json:"starter"`
}

type AnalysisTeam struct {
	Name          string           `json:"name"`
	LineupDate    string           `json:"lineup_date"`
	Formation     string           `json:"formation"`
	Players       []AnalysisPlayer `json:"players"`
	ExpectedGoals float64          `json:"expected_goals"`
	Elo           float64          `json:"elo"`
	XGElo         float64          `json:"xg_elo"`
	RestDays      float64          `json:"rest_days"`
	FPLValue      float64          `json:"fpl_value"`
}

type AnalysisLineups struct {
	SnapshotDate string          `json:"snapshot_date"`
	Home         AnalysisTeam    `json:"home"`
	Away         AnalysisTeam    `json:"away"`
	Weather      AnalysisWeather `json:"weather"`
}

type AnalysisWeather struct {
	TempC       float64 `json:"temp_c"`
	PrecipMM    float64 `json:"precip_mm"`
	WindKMH     float64 `json:"wind_kmh"`
	HumidityPct float64 `json:"humidity_pct"`
}

// AnalysisRequest contains only analyst overrides. The match supplies both teams.
type AnalysisRequest struct {
	HomeXI             []uint   `json:"home_xi" binding:"required,len=11,unique,dive,gt=0"`
	AwayXI             []uint   `json:"away_xi" binding:"required,len=11,unique,dive,gt=0"`
	HomeInjured        []uint   `json:"home_injured,omitempty" binding:"omitempty,max=26,unique,dive,gt=0"`
	AwayInjured        []uint   `json:"away_injured,omitempty" binding:"omitempty,max=26,unique,dive,gt=0"`
	HomeRedSuspensions *int     `json:"home_red_suspensions,omitempty" binding:"omitempty,min=0,max=11"`
	AwayRedSuspensions *int     `json:"away_red_suspensions,omitempty" binding:"omitempty,min=0,max=11"`
	WeatherTempC       *float64 `json:"weather_temp_c,omitempty" binding:"omitempty,gte=-50,lte=60"`
	WeatherPrecipMM    *float64 `json:"weather_precip_mm,omitempty" binding:"omitempty,gte=0,lte=200"`
	WeatherWindKMH     *float64 `json:"weather_wind_kmh,omitempty" binding:"omitempty,gte=0,lte=250"`
	WeatherHumidity    *float64 `json:"weather_humidity_pct,omitempty" binding:"omitempty,gte=0,lte=100"`
}

type AnalysisPrediction struct {
	HomeWinProb  float64 `json:"home_win_prob"`
	DrawProb     float64 `json:"draw_prob"`
	AwayWinProb  float64 `json:"away_win_prob"`
	ModelVersion string  `json:"model_version"`
}

type AnalysisComparison struct {
	Baseline AnalysisPrediction `json:"baseline"`
	Scenario AnalysisPrediction `json:"scenario"`
}
