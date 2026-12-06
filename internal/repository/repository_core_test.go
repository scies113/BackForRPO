package repository

import (
	stderrors "errors"
	"testing"

	"gorm.io/gorm"
)

// Тестируется маппинг ошибок драйвера в доменные ошибки: от него зависит,
// получит клиент 409 (конфликт) или 500 (внутренняя ошибка).
func TestMapError(t *testing.T) {
	cases := []struct {
		name string
		in   error
		want error
	}{
		{"nil", nil, nil},
		{"запись не найдена", gorm.ErrRecordNotFound, ErrNotFound},
		{"уникальное ограничение", gorm.ErrDuplicatedKey, ErrDuplicate},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := mapError(tc.in)
			if tc.want == nil {
				if got != nil {
					t.Fatalf("ожидался nil, получено %v", got)
				}
				return
			}
			if !stderrors.Is(got, tc.want) {
				t.Errorf("ожидалась %v, получено %v", tc.want, got)
			}
		})
	}

	t.Run("неизвестная ошибка пробрасывается", func(t *testing.T) {
		original := stderrors.New("connection reset")
		if got := mapError(original); !stderrors.Is(got, original) {
			t.Errorf("ожидалась исходная ошибка, получено %v", got)
		}
	})
}
