package handler

import (
	"BackendFootball/internal/middleware"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

// TestRoleMatrix_AnalystAndOperator проверяет новую карту ролей RBAC v3:
// - analyst: может создавать матч, настраивать анализ по датасету, симулировать и смотреть профили команд,
//            но НЕ может удалять матч или править официальный протокол PUT /api/matches/:id;
// - operator: может CRUD матчей и базовый прогноз, но НЕ может настраивать анализ, симулировать
//             или пересчитывать прогноз с параметрами датасета;
// - user: только чтение.
func TestRoleMatrix_AnalystAndOperator(t *testing.T) {
	gin.SetMode(gin.TestMode)

	buildRouter := func(role string) *gin.Engine {
		r := gin.New()
		r.Use(func(c *gin.Context) {
			c.Set("userID", uint(10))
			c.Set("userName", "tester")
			c.Set("userRole", role)
			c.Next()
		})
		okHandler := func(c *gin.Context) { c.JSON(http.StatusOK, gin.H{"ok": true}) }
		ph := NewPredictHandler()

		r.POST("/api/matches", middleware.RoleMiddleware("admin", "operator", "analyst"), okHandler)
		r.PUT("/api/matches/:id", middleware.RoleMiddleware("admin", "operator"), okHandler)
		r.DELETE("/api/matches/:id", middleware.RoleMiddleware("admin", "operator"), okHandler)
		r.PUT("/api/matches/:id/analysis", middleware.RoleMiddleware("admin", "analyst"), okHandler)
		r.GET("/api/ml/teams/:name/profile", middleware.RoleMiddleware("admin", "analyst"), okHandler)
		r.POST("/api/predict/simulate", middleware.RoleMiddleware("admin", "analyst"), okHandler)
		r.POST("/api/predict/:id", middleware.RoleMiddleware("admin", "operator", "analyst"), ph.GetPrediction)
		return r
	}

	tests := []struct {
		name       string
		role       string
		method     string
		path       string
		body       string
		expectCode int
	}{
		{"Analyst_CreateMatch_Allowed", "analyst", "POST", "/api/matches", `{}`, http.StatusOK},
		{"Analyst_ConfigureAnalysis_Allowed", "analyst", "PUT", "/api/matches/1/analysis", `{}`, http.StatusOK},
		{"Analyst_TeamProfile_Allowed", "analyst", "GET", "/api/ml/teams/Arsenal/profile", ``, http.StatusOK},
		{"Analyst_Simulate_Allowed", "analyst", "POST", "/api/predict/simulate", `{}`, http.StatusOK},
		{"Analyst_UpdateProtocol_Forbidden", "analyst", "PUT", "/api/matches/1", `{}`, http.StatusForbidden},
		{"Analyst_DeleteMatch_Forbidden", "analyst", "DELETE", "/api/matches/1", ``, http.StatusForbidden},
		{"Operator_UpdateProtocol_Allowed", "operator", "PUT", "/api/matches/1", `{}`, http.StatusOK},
		{"Operator_DeleteMatch_Allowed", "operator", "DELETE", "/api/matches/1", ``, http.StatusOK},
		{"Operator_ConfigureAnalysis_Forbidden", "operator", "PUT", "/api/matches/1/analysis", `{}`, http.StatusForbidden},
		{"Operator_TeamProfile_Forbidden", "operator", "GET", "/api/ml/teams/Arsenal/profile", ``, http.StatusForbidden},
		{"Operator_Simulate_Forbidden", "operator", "POST", "/api/predict/simulate", `{}`, http.StatusForbidden},
		{"Operator_RecalculatePredict_Forbidden", "operator", "POST", "/api/predict/1", `{"recalculate":true}`, http.StatusForbidden},
		{"User_CreateMatch_Forbidden", "user", "POST", "/api/matches", `{}`, http.StatusForbidden},
		{"User_ConfigureAnalysis_Forbidden", "user", "PUT", "/api/matches/1/analysis", `{}`, http.StatusForbidden},
		{"User_Predict_Forbidden", "user", "POST", "/api/predict/1", ``, http.StatusForbidden},
		{"Admin_ConfigureAnalysis_Allowed", "admin", "PUT", "/api/matches/1/analysis", `{}`, http.StatusOK},
		{"Admin_DeleteMatch_Allowed", "admin", "DELETE", "/api/matches/1", ``, http.StatusOK},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			r := buildRouter(tt.role)
			req := httptest.NewRequest(tt.method, tt.path, strings.NewReader(tt.body))
			req.Header.Set("Content-Type", "application/json")
			w := httptest.NewRecorder()
			r.ServeHTTP(w, req)
			if w.Code != tt.expectCode {
				t.Errorf("[%s] expected %d, got %d (body: %s)", tt.name, tt.expectCode, w.Code, w.Body.String())
			}
		})
	}
}
