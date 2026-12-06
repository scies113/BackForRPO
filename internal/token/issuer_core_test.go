package token

import (
	"strings"
	"testing"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/model"

	"github.com/golang-jwt/jwt/v5"
)

func testConfig() config.JWTConfig {
	return config.JWTConfig{
		Secret: "unit-test-secret-value-with-32-chars!!",
		TTL:    time.Hour,
		Issuer: "football-stats",
	}
}

func testUser() *model.User {
	u := &model.User{Username: "analyst1"}
	u.ID = 11
	return u
}

func TestIssuer_IssueAndParse(t *testing.T) {
	issuer := NewIssuer(testConfig())

	issued, err := issuer.Issue(testUser(), "analyst", SessionMeta{IP: "127.0.0.1", UserAgent: "test"})
	if err != nil {
		t.Fatalf("Issue вернул ошибку: %v", err)
	}
	if issued.Token == "" || issued.TokenID == "" {
		t.Fatal("ожидались токен и идентификатор сессии")
	}
	if time.Until(issued.ExpiresAt) <= 0 {
		t.Error("срок действия должен быть в будущем")
	}

	claims, err := issuer.Parse(issued.Token)
	if err != nil {
		t.Fatalf("Parse вернул ошибку: %v", err)
	}
	if claims.UserID != 11 || claims.Username != "analyst1" || claims.Role != "analyst" {
		t.Errorf("claims искажены: %+v", claims)
	}
	if claims.ID != issued.TokenID {
		t.Errorf("identификатор сессии не совпадает: %q != %q", claims.ID, issued.TokenID)
	}
	if claims.Issuer != "football-stats" {
		t.Errorf("издатель не сохранён: %q", claims.Issuer)
	}
	if claims.Subject != "11" {
		t.Errorf("subject не заполнен: %q", claims.Subject)
	}
}

func TestIssuer_RejectsInvalidTokens(t *testing.T) {
	cfg := testConfig()
	issuer := NewIssuer(cfg)

	t.Run("токен, подписанный другим секретом", func(t *testing.T) {
		other := NewIssuer(config.JWTConfig{
			Secret: "another-secret-value-that-is-long-enough",
			TTL:    time.Hour,
			Issuer: cfg.Issuer,
		})
		issued, err := other.Issue(testUser(), "user", SessionMeta{})
		if err != nil {
			t.Fatalf("подготовка токена: %v", err)
		}
		if _, err := issuer.Parse(issued.Token); err == nil {
			t.Fatal("токен с чужой подписью должен отклоняться")
		}
	})

	t.Run("токен другого издателя", func(t *testing.T) {
		other := NewIssuer(config.JWTConfig{
			Secret: cfg.Secret,
			TTL:    time.Hour,
			Issuer: "someone-else",
		})
		issued, err := other.Issue(testUser(), "user", SessionMeta{})
		if err != nil {
			t.Fatalf("подготовка токена: %v", err)
		}
		if _, err := issuer.Parse(issued.Token); err == nil {
			t.Fatal("токен чужого издателя должен отклоняться")
		}
	})

	t.Run("истёкший токен", func(t *testing.T) {
		expired := NewIssuer(config.JWTConfig{Secret: cfg.Secret, TTL: -time.Minute, Issuer: cfg.Issuer})
		issued, err := expired.Issue(testUser(), "user", SessionMeta{})
		if err != nil {
			t.Fatalf("подготовка токена: %v", err)
		}
		if _, err := issuer.Parse(issued.Token); err == nil {
			t.Fatal("истёкший токен должен отклоняться")
		}
	})

	t.Run("алгоритм none", func(t *testing.T) {
		claims := &Claims{
			UserID: 1, Username: "attacker", Role: "admin",
			RegisteredClaims: jwt.RegisteredClaims{
				ID: "forged", Issuer: cfg.Issuer,
				ExpiresAt: jwt.NewNumericDate(time.Now().Add(time.Hour)),
			},
		}
		forged, err := jwt.NewWithClaims(jwt.SigningMethodNone, claims).
			SignedString(jwt.UnsafeAllowNoneSignatureType)
		if err != nil {
			t.Fatalf("подготовка токена: %v", err)
		}
		if _, err := issuer.Parse(forged); err == nil {
			t.Fatal("токен с alg=none должен отклоняться")
		}
	})

	t.Run("токен без идентификатора сессии", func(t *testing.T) {
		claims := &Claims{
			UserID: 1, Username: "user", Role: "user",
			RegisteredClaims: jwt.RegisteredClaims{
				Issuer:    cfg.Issuer,
				ExpiresAt: jwt.NewNumericDate(time.Now().Add(time.Hour)),
			},
		}
		raw, err := jwt.NewWithClaims(jwt.SigningMethodHS256, claims).SignedString([]byte(cfg.Secret))
		if err != nil {
			t.Fatalf("подготовка токена: %v", err)
		}
		if _, err := issuer.Parse(raw); err == nil {
			t.Fatal("токен без jti нельзя отозвать, он должен отклоняться")
		}
	})

	t.Run("мусор вместо токена", func(t *testing.T) {
		if _, err := issuer.Parse("not.a.jwt"); err == nil {
			t.Fatal("мусорная строка должна отклоняться")
		}
		if _, err := issuer.Parse(""); err == nil {
			t.Fatal("пустая строка должна отклоняться")
		}
	})
}

func TestIssuer_SessionIDsAreUnique(t *testing.T) {
	issuer := NewIssuer(testConfig())
	seen := make(map[string]struct{}, 50)

	for i := 0; i < 50; i++ {
		issued, err := issuer.Issue(testUser(), "user", SessionMeta{})
		if err != nil {
			t.Fatalf("Issue вернул ошибку: %v", err)
		}
		if _, exists := seen[issued.TokenID]; exists {
			t.Fatal("идентификаторы сессий должны быть уникальными")
		}
		seen[issued.TokenID] = struct{}{}
		if len(issued.TokenID) != 32 {
			t.Fatalf("ожидался 32-символьный hex-идентификатор, получено %q", issued.TokenID)
		}
		if strings.Contains(issued.TokenID, "-") {
			t.Error("идентификатор должен быть в hex-формате")
		}
	}
}
