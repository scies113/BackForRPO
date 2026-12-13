package telegram

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"BackendFootball/internal/config"
)

func TestHTTPClient_GetMeAndSendMessage(t *testing.T) {
	var gotPath string
	var gotBody map[string]any

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotPath = r.URL.Path
		if strings.HasSuffix(r.URL.Path, "/getMe") {
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte(`{"ok":true,"result":{"id":42,"username":"epl_test_bot","first_name":"EPL Bot"}}`))
			return
		}
		_ = json.NewDecoder(r.Body).Decode(&gotBody)
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":101}}`))
	}))
	defer srv.Close()

	client, err := NewHTTPClient(config.TelegramConfig{
		Enabled:    true,
		Token:      "123:ABC",
		APIBaseURL: srv.URL,
		Timeout:    5 * time.Second,
	})
	if err != nil {
		t.Fatalf("NewHTTPClient: %v", err)
	}

	me, err := client.GetMe(context.Background())
	if err != nil {
		t.Fatalf("GetMe: %v", err)
	}
	if me.Username != "epl_test_bot" || gotPath != "/bot123:ABC/getMe" {
		t.Fatalf("неожиданный ответ GetMe: %+v, path=%s", me, gotPath)
	}

	err = client.SendMessage(context.Background(), 777, "<b>Матч АПЛ</b>", nil)
	if err != nil {
		t.Fatalf("SendMessage: %v", err)
	}
	if gotPath != "/bot123:ABC/sendMessage" {
		t.Fatalf("неожиданный path: %s", gotPath)
	}
	if gotBody["parse_mode"] != "HTML" {
		t.Fatalf("ожидался parse_mode=HTML, получено %v", gotBody["parse_mode"])
	}
}

func TestHTTPClient_SendPhotoCachesFileIDAndFallsBack(t *testing.T) {
	dir := t.TempDir()
	photoPath := filepath.Join(dir, "level3.jpg")
	if err := os.WriteFile(photoPath, []byte("fake-jpeg-bytes-v1"), 0o600); err != nil {
		t.Fatal(err)
	}

	var multipartUploads atomic.Int32
	var jsonPhotoCalls atomic.Int32
	var fallbackMessages atomic.Int32

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case strings.HasSuffix(r.URL.Path, "/sendPhoto"):
			ct := r.Header.Get("Content-Type")
			if strings.HasPrefix(ct, "multipart/form-data") {
				multipartUploads.Add(1)
				_, _ = w.Write([]byte(`{"ok":true,"result":{"photo":[{"file_id":"cached-file-id-1"}]}}`))
				return
			}
			jsonPhotoCalls.Add(1)
			_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":55}}`))
		case strings.HasSuffix(r.URL.Path, "/sendMessage"):
			fallbackMessages.Add(1)
			_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":56}}`))
		}
	}))
	defer srv.Close()

	client, err := NewHTTPClient(config.TelegramConfig{
		Enabled:    true,
		Token:      "123:ABC",
		APIBaseURL: srv.URL,
		PhotosDir:  dir,
		Timeout:    5 * time.Second,
	})
	if err != nil {
		t.Fatalf("NewHTTPClient: %v", err)
	}

	// 1-я отправка — multipart загрузка файла + кэш file_id.
	if err := client.SendPhoto(context.Background(), 100, "level3", "Дерби АПЛ", nil); err != nil {
		t.Fatalf("1st SendPhoto: %v", err)
	}
	// 2-я отправка того же слота — должна использовать кэшированный file_id (JSON).
	if err := client.SendPhoto(context.Background(), 100, "level3", "Дерби АПЛ #2", nil); err != nil {
		t.Fatalf("2nd SendPhoto: %v", err)
	}
	if multipartUploads.Load() != 1 || jsonPhotoCalls.Load() != 1 {
		t.Fatalf("ожидались 1 multipart и 1 json-кэш вызов, получено multipart=%d json=%d",
			multipartUploads.Load(), jsonPhotoCalls.Load())
	}

	// Заменяем картинку (размер изменился) — кэш должен сброситься и загрузить файл заново.
	if err := os.WriteFile(photoPath, []byte("fake-jpeg-bytes-v2-updated-art"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := client.SendPhoto(context.Background(), 100, "level3", "Новое фото", nil); err != nil {
		t.Fatalf("3rd SendPhoto: %v", err)
	}
	if multipartUploads.Load() != 2 {
		t.Fatalf("после замены файла ожидалась повторная multipart-загрузка, всего=%d", multipartUploads.Load())
	}

	// Отсутствующий слот фото — безопасный откат на SendMessage.
	if err := client.SendPhoto(context.Background(), 100, "nonexistent_slot", "Текст без фото", nil); err != nil {
		t.Fatalf("fallback SendPhoto: %v", err)
	}
	if fallbackMessages.Load() != 1 {
		t.Fatalf("ожидался 1 откат на sendMessage, получено %d", fallbackMessages.Load())
	}
}
