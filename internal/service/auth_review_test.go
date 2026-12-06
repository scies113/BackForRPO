package service

import (
	"context"
	"errors"
	"testing"

	"BackendFootball/internal/dto"
)

func TestAuthService_AuditFailureIsReturned(t *testing.T) {
	for _, action := range []string{"register", "login", "logout"} {
		t.Run(action, func(t *testing.T) {
			svc, _, _, audit := newAuthServiceUnderTest()
			req := dto.RegisterRequest{Username: "auditfan", Email: "audit@example.com", Password: "strong-password"}
			if action != "register" {
				if _, err := svc.Register(context.Background(), req, testActor()); err != nil {
					t.Fatal(err)
				}
			}
			failure := errors.New("audit unavailable")
			audit.err = failure
			var err error
			switch action {
			case "register":
				response, e := svc.Register(context.Background(), req, testActor())
				err = e
				if response != nil {
					t.Fatal("выдан токен при отказе аудита")
				}
			case "login":
				response, e := svc.Login(context.Background(), dto.LoginRequest{Email: req.Email, Password: req.Password}, testActor())
				err = e
				if response != nil {
					t.Fatal("выдан токен при отказе аудита")
				}
			case "logout":
				err = svc.Logout(context.Background(), "session", testActor())
			}
			if !errors.Is(err, failure) {
				t.Fatalf("ошибка аудита потеряна: %v", err)
			}
		})
	}
}
