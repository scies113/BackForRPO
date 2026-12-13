// Package telegram реализует HTTP-клиент для Telegram Bot API без сторонних
// библиотек: поддерживает long polling, отправку фото из локальной папки с
// автоматическим кэшированием file_id, inline-кнопки, кастомный base URL и
// прокси (HTTP/HTTPS/SOCKS5).
package telegram

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/logger"

	"golang.org/x/net/proxy"
)

const (
	maxCaptionRunes = 1000 // Telegram ограничивает caption до 1024 символов
	maxMessageRunes = 4000 // Telegram ограничивает text до 4096 символов
)

// Client — контракт взаимодействия с Telegram Bot API (подменяется в тестах).
type Client interface {
	GetMe(ctx context.Context) (*BotInfo, error)
	GetUpdates(ctx context.Context, offset int64, timeoutSec int) ([]Update, error)
	SendMessage(ctx context.Context, chatID int64, text string, markup *InlineKeyboardMarkup) (int64, error)
	SendPhoto(ctx context.Context, chatID int64, photoSlot string, caption string, markup *InlineKeyboardMarkup) (int64, error)
	EditMessageText(ctx context.Context, chatID int64, messageID int64, text string, markup *InlineKeyboardMarkup) error
	EditMessagePhoto(ctx context.Context, chatID int64, messageID int64, photoSlot string, caption string, markup *InlineKeyboardMarkup) error
	DeleteMessage(ctx context.Context, chatID int64, messageID int64) error
	AnswerCallbackQuery(ctx context.Context, callbackID string, text string) error
	SetMyCommands(ctx context.Context, commands []BotCommand) error
}

// BotInfo — базовые сведения о боте из /getMe.
type BotInfo struct {
	ID        int64  `json:"id"`
	Username  string `json:"username"`
	FirstName string `json:"first_name"`
}

// Update — входящее событие от Telegram Bot API.
type Update struct {
	UpdateID      int64          `json:"update_id"`
	Message       *Message       `json:"message,omitempty"`
	CallbackQuery *CallbackQuery `json:"callback_query,omitempty"`
}

// Message — входящее сообщение пользователя.
type Message struct {
	MessageID int64  `json:"message_id"`
	From      *User  `json:"from,omitempty"`
	Chat      Chat   `json:"chat"`
	Text      string `json:"text,omitempty"`
}

// CallbackQuery — нажатие на inline-кнопку.
type CallbackQuery struct {
	ID      string   `json:"id"`
	From    User     `json:"from"`
	Message *Message `json:"message,omitempty"`
	Data    string   `json:"data,omitempty"`
}

// User — пользователь Telegram.
type User struct {
	ID        int64  `json:"id"`
	Username  string `json:"username,omitempty"`
	FirstName string `json:"first_name,omitempty"`
}

// Chat — чат Telegram.
type Chat struct {
	ID   int64  `json:"id"`
	Type string `json:"type,omitempty"`
}

// InlineKeyboardMarkup — набор строк inline-кнопок под сообщением.
type InlineKeyboardMarkup struct {
	InlineKeyboard [][]InlineKeyboardButton `json:"inline_keyboard"`
}

// InlineKeyboardButton — отдельная inline-кнопка.
type InlineKeyboardButton struct {
	Text         string `json:"text"`
	CallbackData string `json:"callback_data,omitempty"`
	URL          string `json:"url,omitempty"`
}

// BotCommand — пункт системного меню команд Telegram.
type BotCommand struct {
	Command     string `json:"command"`
	Description string `json:"description"`
}

type apiEnvelope struct {
	OK          bool            `json:"ok"`
	Result      json.RawMessage `json:"result"`
	Description string          `json:"description,omitempty"`
	ErrorCode   int             `json:"error_code,omitempty"`
}

type sentMessageResult struct {
	MessageID int64 `json:"message_id"`
	Photo     []struct {
		FileID string `json:"file_id"`
	} `json:"photo"`
}

type cachedPhoto struct {
	signature string
	fileID    string
}

// HTTPClient — реализация Client поверх net/http.
type HTTPClient struct {
	baseURL    string
	token      string
	photosDir  string
	httpClient *http.Client
	pollClient *http.Client

	mu         sync.RWMutex
	photoCache map[string]cachedPhoto
}

// NewHTTPClient создаёт клиент Telegram Bot API с поддержкой прокси и кэша фото.
func NewHTTPClient(cfg config.TelegramConfig) (*HTTPClient, error) {
	transport, err := buildTransport(cfg.ProxyURL)
	if err != nil {
		return nil, err
	}

	timeout := cfg.Timeout
	if timeout <= 0 {
		timeout = 20 * time.Second
	}
	pollTimeout := cfg.PollTimeout
	if pollTimeout <= 0 {
		pollTimeout = 25 * time.Second
	}

	baseURL := strings.TrimRight(cfg.APIBaseURL, "/")
	if baseURL == "" {
		baseURL = "https://api.telegram.org"
	}

	return &HTTPClient{
		baseURL:    baseURL,
		token:      cfg.Token,
		photosDir:  cfg.PhotosDir,
		httpClient: &http.Client{Timeout: timeout, Transport: transport},
		pollClient: &http.Client{Timeout: pollTimeout + 15*time.Second, Transport: transport},
		photoCache: make(map[string]cachedPhoto),
	}, nil
}

func buildTransport(proxyRaw string) (*http.Transport, error) {
	tr := &http.Transport{
		MaxIdleConns:        20,
		IdleConnTimeout:     60 * time.Second,
		TLSHandshakeTimeout: 15 * time.Second,
	}
	if strings.TrimSpace(proxyRaw) == "" {
		return tr, nil
	}

	u, err := url.Parse(proxyRaw)
	if err != nil {
		return nil, fmt.Errorf("невалидный TELEGRAM_PROXY_URL: %w", err)
	}

	switch strings.ToLower(u.Scheme) {
	case "http", "https":
		tr.Proxy = http.ProxyURL(u)
	case "socks5", "socks5h":
		dialer, err := proxy.FromURL(u, proxy.Direct)
		if err != nil {
			return nil, fmt.Errorf("настройка SOCKS5-прокси: %w", err)
		}
		if ctxDialer, ok := dialer.(proxy.ContextDialer); ok {
			tr.DialContext = ctxDialer.DialContext
		} else {
			tr.DialContext = func(_ context.Context, network, addr string) (net.Conn, error) {
				return dialer.Dial(network, addr)
			}
		}
	default:
		return nil, fmt.Errorf("неподдерживаемая схема TELEGRAM_PROXY_URL: %s", u.Scheme)
	}
	return tr, nil
}

func (c *HTTPClient) endpoint(method string) string {
	return fmt.Sprintf("%s/bot%s/%s", c.baseURL, c.token, method)
}

func (c *HTTPClient) GetMe(ctx context.Context) (*BotInfo, error) {
	var info BotInfo
	if err := c.callJSON(ctx, c.httpClient, "getMe", nil, &info); err != nil {
		return nil, err
	}
	return &info, nil
}

func (c *HTTPClient) GetUpdates(ctx context.Context, offset int64, timeoutSec int) ([]Update, error) {
	payload := map[string]any{
		"offset":          offset,
		"timeout":         timeoutSec,
		"allowed_updates": []string{"message", "callback_query"},
	}
	var updates []Update
	if err := c.callJSON(ctx, c.pollClient, "getUpdates", payload, &updates); err != nil {
		return nil, err
	}
	return updates, nil
}

func (c *HTTPClient) SendMessage(ctx context.Context, chatID int64, text string, markup *InlineKeyboardMarkup) (int64, error) {
	payload := map[string]any{
		"chat_id":                  chatID,
		"text":                     truncateRunes(text, maxMessageRunes),
		"parse_mode":               "HTML",
		"disable_web_page_preview": true,
	}
	if markup != nil {
		payload["reply_markup"] = markup
	}
	var res sentMessageResult
	if err := c.callJSON(ctx, c.httpClient, "sendMessage", payload, &res); err != nil {
		return 0, err
	}
	return res.MessageID, nil
}

// SendPhoto отправляет фото по имени слота (например "level3", "prediction_ready").
// Если файл в папке фото отсутствует или загрузка не удалась, аккуратно откатывается на SendMessage.
func (c *HTTPClient) SendPhoto(ctx context.Context, chatID int64, photoSlot string, caption string, markup *InlineKeyboardMarkup) (int64, error) {
	photoPath, sig, ok := c.resolvePhoto(photoSlot)
	if !ok {
		return c.SendMessage(ctx, chatID, caption, markup)
	}

	safeCaption := truncateRunes(caption, maxCaptionRunes)

	// Пробуем отправить через закэшированный file_id (мгновенно, без повторной загрузки файла).
	if cachedID := c.getCachedFileID(photoSlot, sig); cachedID != "" {
		payload := map[string]any{
			"chat_id":    chatID,
			"photo":      cachedID,
			"caption":    safeCaption,
			"parse_mode": "HTML",
		}
		if markup != nil {
			payload["reply_markup"] = markup
		}
		var res sentMessageResult
		if err := c.callJSON(ctx, c.httpClient, "sendPhoto", payload, &res); err == nil {
			return res.MessageID, nil
		}
		// Если file_id устарел (например, сменили бота/токен) — очистим и загрузим файл заново.
		c.clearCachedFileID(photoSlot)
	}

	msgID, err := c.uploadPhotoMultipart(ctx, chatID, photoSlot, photoPath, sig, safeCaption, markup)
	if err != nil {
		logger.Warn("не удалось отправить фото в Telegram, откат на текстовое сообщение",
			"slot", photoSlot, "error", err)
		return c.SendMessage(ctx, chatID, caption, markup)
	}
	return msgID, nil
}

// EditMessageText редактирует текст и inline-кнопки существующего текстового сообщения.
func (c *HTTPClient) EditMessageText(ctx context.Context, chatID int64, messageID int64, text string, markup *InlineKeyboardMarkup) error {
	payload := map[string]any{
		"chat_id":                  chatID,
		"message_id":               messageID,
		"text":                     truncateRunes(text, maxMessageRunes),
		"parse_mode":               "HTML",
		"disable_web_page_preview": true,
	}
	if markup != nil {
		payload["reply_markup"] = markup
	}
	err := c.callJSON(ctx, c.httpClient, "editMessageText", payload, nil)
	if isMessageNotModifiedError(err) {
		return nil
	}
	return err
}

// EditMessagePhoto заменяет фото, подпись и inline-кнопки в существующем сообщении (Single-Message UI).
// Если слот фото отсутствует на диске, откатывается на EditMessageText.
func (c *HTTPClient) EditMessagePhoto(ctx context.Context, chatID int64, messageID int64, photoSlot string, caption string, markup *InlineKeyboardMarkup) error {
	photoPath, sig, ok := c.resolvePhoto(photoSlot)
	if !ok {
		return c.EditMessageText(ctx, chatID, messageID, caption, markup)
	}

	safeCaption := truncateRunes(caption, maxCaptionRunes)

	if cachedID := c.getCachedFileID(photoSlot, sig); cachedID != "" {
		payload := map[string]any{
			"chat_id":    chatID,
			"message_id": messageID,
			"media": map[string]any{
				"type":       "photo",
				"media":      cachedID,
				"caption":    safeCaption,
				"parse_mode": "HTML",
			},
		}
		if markup != nil {
			payload["reply_markup"] = markup
		}
		err := c.callJSON(ctx, c.httpClient, "editMessageMedia", payload, nil)
		if err == nil || isMessageNotModifiedError(err) {
			return nil
		}
		if isUneditableMessageError(err) {
			return err
		}
		// file_id мог устареть — очищаем кэш и загружаем фото заново.
		c.clearCachedFileID(photoSlot)
	}

	err := c.uploadEditPhotoMultipart(ctx, chatID, messageID, photoSlot, photoPath, sig, safeCaption, markup)
	if isMessageNotModifiedError(err) {
		return nil
	}
	return err
}

// DeleteMessage удаляет сообщение в чате Telegram (best-effort для Single-Message UI).
func (c *HTTPClient) DeleteMessage(ctx context.Context, chatID int64, messageID int64) error {
	payload := map[string]any{
		"chat_id":    chatID,
		"message_id": messageID,
	}
	return c.callJSON(ctx, c.httpClient, "deleteMessage", payload, nil)
}

func (c *HTTPClient) uploadPhotoMultipart(
	ctx context.Context,
	chatID int64,
	photoSlot string,
	photoPath string,
	sig string,
	caption string,
	markup *InlineKeyboardMarkup,
) (int64, error) {
	f, err := os.Open(photoPath)
	if err != nil {
		return 0, err
	}
	defer f.Close()

	var body bytes.Buffer
	writer := multipart.NewWriter(&body)

	_ = writer.WriteField("chat_id", strconv.FormatInt(chatID, 10))
	_ = writer.WriteField("caption", caption)
	_ = writer.WriteField("parse_mode", "HTML")
	if markup != nil {
		rawMarkup, err := json.Marshal(markup)
		if err != nil {
			return 0, err
		}
		_ = writer.WriteField("reply_markup", string(rawMarkup))
	}

	part, err := writer.CreateFormFile("photo", filepath.Base(photoPath))
	if err != nil {
		return 0, err
	}
	if _, err := io.Copy(part, f); err != nil {
		return 0, err
	}
	if err := writer.Close(); err != nil {
		return 0, err
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.endpoint("sendPhoto"), &body)
	if err != nil {
		return 0, err
	}
	req.Header.Set("Content-Type", writer.FormDataContentType())

	resp, err := c.httpClient.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()

	raw, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return 0, err
	}

	var env apiEnvelope
	if err := json.Unmarshal(raw, &env); err != nil {
		return 0, fmt.Errorf("разбор ответа sendPhoto (HTTP %d): %w", resp.StatusCode, err)
	}
	if !env.OK {
		return 0, fmt.Errorf("telegram sendPhoto (%d): %s", env.ErrorCode, env.Description)
	}

	// Сохраняем file_id самого крупного размера фото в кэш и возвращаем message_id.
	var res sentMessageResult
	if err := json.Unmarshal(env.Result, &res); err == nil {
		if len(res.Photo) > 0 {
			fileID := res.Photo[len(res.Photo)-1].FileID
			if fileID != "" {
				c.setCachedFileID(photoSlot, sig, fileID)
			}
		}
		return res.MessageID, nil
	}
	return 0, nil
}

func (c *HTTPClient) uploadEditPhotoMultipart(
	ctx context.Context,
	chatID int64,
	messageID int64,
	photoSlot string,
	photoPath string,
	sig string,
	caption string,
	markup *InlineKeyboardMarkup,
) error {
	f, err := os.Open(photoPath)
	if err != nil {
		return err
	}
	defer f.Close()

	var body bytes.Buffer
	writer := multipart.NewWriter(&body)

	_ = writer.WriteField("chat_id", strconv.FormatInt(chatID, 10))
	_ = writer.WriteField("message_id", strconv.FormatInt(messageID, 10))

	mediaJSON, err := json.Marshal(map[string]any{
		"type":       "photo",
		"media":      "attach://photo",
		"caption":    caption,
		"parse_mode": "HTML",
	})
	if err != nil {
		return err
	}
	_ = writer.WriteField("media", string(mediaJSON))

	if markup != nil {
		rawMarkup, err := json.Marshal(markup)
		if err != nil {
			return err
		}
		_ = writer.WriteField("reply_markup", string(rawMarkup))
	}

	part, err := writer.CreateFormFile("photo", filepath.Base(photoPath))
	if err != nil {
		return err
	}
	if _, err := io.Copy(part, f); err != nil {
		return err
	}
	if err := writer.Close(); err != nil {
		return err
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.endpoint("editMessageMedia"), &body)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", writer.FormDataContentType())

	resp, err := c.httpClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()

	raw, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return err
	}

	var env apiEnvelope
	if err := json.Unmarshal(raw, &env); err != nil {
		return fmt.Errorf("разбор ответа editMessageMedia (HTTP %d): %w", resp.StatusCode, err)
	}
	if !env.OK {
		return fmt.Errorf("telegram editMessageMedia (%d): %s", env.ErrorCode, env.Description)
	}

	var res sentMessageResult
	if err := json.Unmarshal(env.Result, &res); err == nil && len(res.Photo) > 0 {
		fileID := res.Photo[len(res.Photo)-1].FileID
		if fileID != "" {
			c.setCachedFileID(photoSlot, sig, fileID)
		}
	}
	return nil
}

func isMessageNotModifiedError(err error) bool {
	if err == nil {
		return false
	}
	return strings.Contains(strings.ToLower(err.Error()), "message is not modified")
}

func isUneditableMessageError(err error) bool {
	if err == nil {
		return false
	}
	lower := strings.ToLower(err.Error())
	return strings.Contains(lower, "message to edit not found") ||
		strings.Contains(lower, "message can't be edited") ||
		strings.Contains(lower, "there is no media in the message") ||
		strings.Contains(lower, "message_id_invalid") ||
		strings.Contains(lower, "chat not found")
}

func (c *HTTPClient) AnswerCallbackQuery(ctx context.Context, callbackID string, text string) error {
	payload := map[string]any{
		"callback_query_id": callbackID,
	}
	if text != "" {
		payload["text"] = text
	}
	return c.callJSON(ctx, c.httpClient, "answerCallbackQuery", payload, nil)
}

func (c *HTTPClient) SetMyCommands(ctx context.Context, commands []BotCommand) error {
	payload := map[string]any{
		"commands": commands,
	}
	return c.callJSON(ctx, c.httpClient, "setMyCommands", payload, nil)
}

func (c *HTTPClient) callJSON(ctx context.Context, hc *http.Client, method string, payload any, out any) error {
	var bodyReader io.Reader
	if payload != nil {
		data, err := json.Marshal(payload)
		if err != nil {
			return err
		}
		bodyReader = bytes.NewReader(data)
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.endpoint(method), bodyReader)
	if err != nil {
		return err
	}
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
	}

	resp, err := hc.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()

	raw, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if err != nil {
		return err
	}

	var env apiEnvelope
	if err := json.Unmarshal(raw, &env); err != nil {
		return fmt.Errorf("разбор ответа %s (HTTP %d): %w", method, resp.StatusCode, err)
	}
	if !env.OK {
		return fmt.Errorf("telegram %s (%d): %s", method, env.ErrorCode, env.Description)
	}
	if out != nil && len(env.Result) > 0 {
		if err := json.Unmarshal(env.Result, out); err != nil {
			return fmt.Errorf("разбор result %s: %w", method, err)
		}
	}
	return nil
}

// resolvePhoto ищет изображение по имени слота с любым из популярных расширений.
func (c *HTTPClient) resolvePhoto(slot string) (string, string, bool) {
	if strings.TrimSpace(c.photosDir) == "" || strings.TrimSpace(slot) == "" {
		return "", "", false
	}
	exts := []string{".jpg", ".jpeg", ".png", ".webp"}
	for _, ext := range exts {
		candidate := filepath.Join(c.photosDir, slot+ext)
		info, err := os.Stat(candidate)
		if err == nil && !info.IsDir() && info.Size() > 0 {
			sig := fmt.Sprintf("%s|%d|%d", candidate, info.ModTime().UnixNano(), info.Size())
			return candidate, sig, true
		}
	}
	return "", "", false
}

func (c *HTTPClient) getCachedFileID(slot, sig string) string {
	c.mu.RLock()
	defer c.mu.RUnlock()
	if item, ok := c.photoCache[slot]; ok && item.signature == sig {
		return item.fileID
	}
	return ""
}

func (c *HTTPClient) setCachedFileID(slot, sig, fileID string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.photoCache[slot] = cachedPhoto{signature: sig, fileID: fileID}
}

func (c *HTTPClient) clearCachedFileID(slot string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	delete(c.photoCache, slot)
}

func truncateRunes(s string, max int) string {
	runes := []rune(s)
	if len(runes) <= max {
		return s
	}
	return string(runes[:max-1]) + "…"
}
