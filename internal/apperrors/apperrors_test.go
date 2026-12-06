package apperrors

import (
	"encoding/json"
	stderrors "errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestNewAppError(t *testing.T) {
	err := New(InvalidInput, "плохой ввод", http.StatusBadRequest)
	if err.Status != 400 || err.Code != InvalidInput || err.Message != "плохой ввод" {
		t.Errorf("поля ошибки искажены: %+v", err)
	}
	if err.Details != "" {
		t.Errorf("детали должны быть пустыми: %q", err.Details)
	}

	withDetails := NewWithDetails(MatchNotFound, "нет матча", 404, "id=5")
	if withDetails.Details != "id=5" {
		t.Errorf("детали не сохранены: %+v", withDetails)
	}
	if withDetails.Error() == "" {
		t.Error("Error() не должен быть пустым")
	}
}

func TestWithDetailsDoesNotMutateSharedError(t *testing.T) {
	custom := ErrInvalidInput.WithDetails("конкретное поле")
	if custom == ErrInvalidInput {
		t.Fatal("WithDetails должен возвращать копию, а не тот же указатель")
	}
	if ErrInvalidInput.Details != "" {
		t.Error("общий экземпляр ошибки был изменён")
	}
	if custom.Code != ErrInvalidInput.Code {
		t.Error("код ошибки должен сохраняться")
	}
}

func TestIsComparesByCode(t *testing.T) {
	cases := []struct {
		name   string
		err    error
		target *AppError
		want   bool
	}{
		{"тот же код через копию", ErrInvalidInput.WithDetails("x"), ErrInvalidInput, true},
		{"обёрнутая ошибка", fmt.Errorf("контекст: %w", ErrMatchNotFound), ErrMatchNotFound, true},
		{"другой код", ErrForbidden, ErrInvalidInput, false},
		{"обычная ошибка", stderrors.New("sql error"), ErrInternalError, false},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := stderrors.Is(tc.err, tc.target); got != tc.want {
				t.Errorf("errors.Is = %v, ожидалось %v", got, tc.want)
			}
		})
	}
}

func TestAsReturnsAppError(t *testing.T) {
	wrapped := fmt.Errorf("обёртка: %w", ErrUserExists)

	var target *AppError
	if !As(wrapped, &target) {
		t.Fatal("errors.As должен находить *AppError в цепочке")
	}
	if target.Code != UserExists {
		t.Errorf("неверный код: %q", target.Code)
	}
}

func TestRespondWithError(t *testing.T) {
	gin.SetMode(gin.TestMode)

	t.Run("отдаёт код и статус прикладной ошибки", func(t *testing.T) {
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)

		RespondWithError(c, ErrMatchNotFound)

		if w.Code != http.StatusNotFound {
			t.Fatalf("ожидался 404, получено %d", w.Code)
		}
		var body map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
			t.Fatalf("ответ не JSON: %v", err)
		}
		if body["code"] != string(MatchNotFound) {
			t.Errorf("неверный код: %v", body["code"])
		}
		if body["message"] == "" {
			t.Error("сообщение должно быть заполнено")
		}
	})

	t.Run("не раскрывает внутреннюю ошибку", func(t *testing.T) {
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)

		secret := stderrors.New(`pq: relation "users" does not exist`)
		RespondWithError(c, secret)

		if w.Code != http.StatusInternalServerError {
			t.Fatalf("ожидался 500, получено %d", w.Code)
		}
		if body := w.Body.String(); strings.Contains(body, "pq:") || strings.Contains(body, "users") {
			t.Errorf("внутренняя ошибка утекла в ответ: %s", body)
		}
		if !strings.Contains(w.Body.String(), "Внутренняя ошибка") {
			t.Errorf("ожидалось обезличенное сообщение, получено: %s", w.Body.String())
		}
	})

	t.Run("распознаёт обёрнутую прикладную ошибку", func(t *testing.T) {
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)

		RespondWithError(c, fmt.Errorf("слой: %w", ErrForbidden))

		if w.Code != http.StatusForbidden {
			t.Fatalf("ожидался 403, получено %d", w.Code)
		}
	})
}

func TestRespondWithSuccess(t *testing.T) {
	gin.SetMode(gin.TestMode)
	w := httptest.NewRecorder()
	c, _ := gin.CreateTestContext(w)

	RespondWithSuccess(c, http.StatusCreated, gin.H{"id": 1})

	if w.Code != http.StatusCreated {
		t.Fatalf("ожидался 201, получено %d", w.Code)
	}
	if !strings.Contains(w.Body.String(), `"id":1`) {
		t.Errorf("тело ответа искажено: %s", w.Body.String())
	}
}
