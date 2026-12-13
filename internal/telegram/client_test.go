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

	msgID, err := client.SendMessage(context.Background(), 777, "<b>Матч АПЛ</b>", nil)
	if err != nil {
		t.Fatalf("SendMessage: %v", err)
	}
	if msgID != 101 {
		t.Fatalf("ожидался message_id=101, получено %d", msgID)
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
				_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":54,"photo":[{"file_id":"cached-file-id-1"}]}}`))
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
	msgID, err := client.SendPhoto(context.Background(), 100, "level3", "Дерби АПЛ", nil)
	if err != nil || msgID != 54 {
		t.Fatalf("1st SendPhoto: msgID=%d err=%v", msgID, err)
	}
	// 2-я отправка того же слота — должна использовать кэшированный file_id (JSON).
	msgID, err = client.SendPhoto(context.Background(), 100, "level3", "Дерби АПЛ #2", nil)
	if err != nil || msgID != 55 {
		t.Fatalf("2nd SendPhoto: msgID=%d err=%v", msgID, err)
	}
	if multipartUploads.Load() != 1 || jsonPhotoCalls.Load() != 1 {
		t.Fatalf("ожидались 1 multipart и 1 json-кэш вызов, получено multipart=%d json=%d",
			multipartUploads.Load(), jsonPhotoCalls.Load())
	}

	// Заменяем картинку (размер изменился) — кэш должен сброситься и загрузить файл заново.
	if err := os.WriteFile(photoPath, []byte("fake-jpeg-bytes-v2-updated-art"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := client.SendPhoto(context.Background(), 100, "level3", "Новое фото", nil); err != nil {
		t.Fatalf("3rd SendPhoto: %v", err)
	}
	if multipartUploads.Load() != 2 {
		t.Fatalf("после замены файла ожидалась повторная multipart-загрузка, всего=%d", multipartUploads.Load())
	}

	// Отсутствующий слот фото — безопасный откат на SendMessage.
	msgID, err = client.SendPhoto(context.Background(), 100, "nonexistent_slot", "Текст без фото", nil)
	if err != nil || msgID != 56 {
		t.Fatalf("fallback SendPhoto: msgID=%d err=%v", msgID, err)
	}
	if fallbackMessages.Load() != 1 {
		t.Fatalf("ожидался 1 откат на sendMessage, получено %d", fallbackMessages.Load())
	}
}

func TestHTTPClient_EditMessagePhotoAndDeleteMessage(t *testing.T) {
	dir := t.TempDir()
	photoPath := filepath.Join(dir, "settings.jpg")
	if err := os.WriteFile(photoPath, []byte("fake-settings-jpeg"), 0o600); err != nil {
		t.Fatal(err)
	}

	var editMultipart atomic.Int32
	var editJSON atomic.Int32
	var editText atomic.Int32
	var deleteCalls atomic.Int32
	var mode atomic.Int32 // 0=ok, 1=not_modified, 2=not_found

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case strings.HasSuffix(r.URL.Path, "/editMessageMedia"):
			ct := r.Header.Get("Content-Type")
			if strings.HasPrefix(ct, "multipart/form-data") {
				editMultipart.Add(1)
				if err := r.ParseMultipartForm(1 << 20); err != nil {
					t.Errorf("ParseMultipartForm: %v", err)
				}
				if !strings.Contains(r.FormValue("media"), `"attach://photo"`) {
					t.Errorf("ожидалась ссылка attach://photo в поле media, получено %s", r.FormValue("media"))
				}
				_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":77,"photo":[{"file_id":"settings-file-id-1"}]}}`))
				return
			}
			editJSON.Add(1)
			switch mode.Load() {
			case 1:
				_, _ = w.Write([]byte(`{"ok":false,"error_code":400,"description":"Bad Request: message is not modified"}`))
			case 2:
				_, _ = w.Write([]byte(`{"ok":false,"error_code":400,"description":"Bad Request: message to edit not found"}`))
			default:
				_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":77}}`))
			}
		case strings.HasSuffix(r.URL.Path, "/editMessageText"):
			editText.Add(1)
			if mode.Load() == 1 {
				_, _ = w.Write([]byte(`{"ok":false,"error_code":400,"description":"Bad Request: message is not modified"}`))
				return
			}
			_, _ = w.Write([]byte(`{"ok":true,"result":{"message_id":77}}`))
		case strings.HasSuffix(r.URL.Path, "/deleteMessage"):
			deleteCalls.Add(1)
			_, _ = w.Write([]byte(`{"ok":true,"result":true}`))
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

	// 1-е редактирование слота — multipart загрузка + кэширование file_id.
	if err := client.EditMessagePhoto(context.Background(), 100, 77, "settings", "Настройки", nil); err != nil {
		t.Fatalf("1st EditMessagePhoto: %v", err)
	}
	// 2-е редактирование слота — мгновенный JSON-вызов через кэш file_id.
	if err := client.EditMessagePhoto(context.Background(), 100, 77, "settings", "Настройки v2", nil); err != nil {
		t.Fatalf("2nd EditMessagePhoto: %v", err)
	}
	if editMultipart.Load() != 1 || editJSON.Load() != 1 {
		t.Fatalf("ожидались 1 multipart и 1 json editMessageMedia, получено multipart=%d json=%d",
			editMultipart.Load(), editJSON.Load())
	}

	// Ответ Telegram "message is not modified" считается успехом.
	mode.Store(1)
	if err := client.EditMessagePhoto(context.Background(), 100, 77, "settings", "Настройки v2", nil); err != nil {
		t.Fatalf("message is not modified должен возвращать nil, получено: %v", err)
	}

	// Ответ "message to edit not found" сразу возвращает ошибку без повторной multipart-загрузки.
	mode.Store(2)
	if err := client.EditMessagePhoto(context.Background(), 100, 77, "settings", "Настройки v3", nil); err == nil {
		t.Fatal("ожидалась ошибка при message to edit not found")
	}
	if editMultipart.Load() != 1 {
		t.Fatalf("при message to edit not found не должно быть повторной multipart-загрузки, всего=%d", editMultipart.Load())
	}

	// Отсутствующий слот откатывается на editMessageText (включая обработку not modified).
	mode.Store(1)
	if err := client.EditMessagePhoto(context.Background(), 100, 77, "missing_slot", "Текст", nil); err != nil {
		t.Fatalf("fallback editMessageText (not modified): %v", err)
	}
	if editText.Load() != 1 {
		t.Fatalf("ожидался 1 вызов editMessageText, получено %d", editText.Load())
	}

	if err := client.DeleteMessage(context.Background(), 100, 77); err != nil {
		t.Fatalf("DeleteMessage: %v", err)
	}
	if deleteCalls.Load() != 1 {
		t.Fatalf("ожидался 1 вызов deleteMessage, получено %d", deleteCalls.Load())
	}
}
