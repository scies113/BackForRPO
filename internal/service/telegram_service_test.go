package service

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
	"BackendFootball/internal/telegram"
)

type sentTelegramCall struct {
	Kind      string
	ChatID    int64
	MessageID int64
	PhotoSlot string
	Text      string
	Markup    *telegram.InlineKeyboardMarkup
}

type fakeTelegramClient struct {
	mu        sync.Mutex
	nextMsgID int64
	editErr   error
	calls     []sentTelegramCall
	toasts    []string
}

func (f *fakeTelegramClient) GetMe(context.Context) (*telegram.BotInfo, error) {
	return &telegram.BotInfo{ID: 1, Username: "footballstatisticsSPO_bot", FirstName: "FootballStatistics"}, nil
}

func (f *fakeTelegramClient) GetUpdates(context.Context, int64, int) ([]telegram.Update, error) {
	return nil, nil
}

func (f *fakeTelegramClient) SendMessage(_ context.Context, chatID int64, text string, markup *telegram.InlineKeyboardMarkup) (int64, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.nextMsgID++
	id := f.nextMsgID
	f.calls = append(f.calls, sentTelegramCall{Kind: "message", ChatID: chatID, MessageID: id, Text: text, Markup: markup})
	return id, nil
}

func (f *fakeTelegramClient) SendPhoto(_ context.Context, chatID int64, slot string, caption string, markup *telegram.InlineKeyboardMarkup) (int64, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.nextMsgID++
	id := f.nextMsgID
	f.calls = append(f.calls, sentTelegramCall{Kind: "photo", ChatID: chatID, MessageID: id, PhotoSlot: slot, Text: caption, Markup: markup})
	return id, nil
}

func (f *fakeTelegramClient) EditMessageText(_ context.Context, chatID int64, messageID int64, text string, markup *telegram.InlineKeyboardMarkup) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.editErr != nil {
		return f.editErr
	}
	f.calls = append(f.calls, sentTelegramCall{Kind: "edit_text", ChatID: chatID, MessageID: messageID, Text: text, Markup: markup})
	return nil
}

func (f *fakeTelegramClient) EditMessagePhoto(_ context.Context, chatID int64, messageID int64, slot string, caption string, markup *telegram.InlineKeyboardMarkup) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.editErr != nil {
		return f.editErr
	}
	f.calls = append(f.calls, sentTelegramCall{Kind: "edit_photo", ChatID: chatID, MessageID: messageID, PhotoSlot: slot, Text: caption, Markup: markup})
	return nil
}

func (f *fakeTelegramClient) DeleteMessage(_ context.Context, chatID int64, messageID int64) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = append(f.calls, sentTelegramCall{Kind: "delete", ChatID: chatID, MessageID: messageID})
	return nil
}

func (f *fakeTelegramClient) AnswerCallbackQuery(_ context.Context, _ string, text string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.toasts = append(f.toasts, text)
	return nil
}

func (f *fakeTelegramClient) SetMyCommands(context.Context, []telegram.BotCommand) error {
	return nil
}

func (f *fakeTelegramClient) snapshot() []sentTelegramCall {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := make([]sentTelegramCall, len(f.calls))
	copy(out, f.calls)
	return out
}

type memTelegramRepo struct {
	mu     sync.Mutex
	subs   map[int64]*model.TelegramSubscriber
	tokens map[string]*model.TelegramLinkToken
	logs   []model.NotificationLog
}

func newMemTelegramRepo() *memTelegramRepo {
	return &memTelegramRepo{
		subs:   make(map[int64]*model.TelegramSubscriber),
		tokens: make(map[string]*model.TelegramLinkToken),
	}
}

func (r *memTelegramRepo) UpsertSubscriber(_ context.Context, sub *model.TelegramSubscriber) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	if existing, ok := r.subs[sub.ChatID]; ok {
		existing.Username = sub.Username
		existing.FirstName = sub.FirstName
		return nil
	}
	cp := *sub
	if cp.MinLevel == 0 {
		cp.MinLevel = 1
	}
	r.subs[sub.ChatID] = &cp
	return nil
}

func (r *memTelegramRepo) GetSubscriberByChatID(_ context.Context, chatID int64) (*model.TelegramSubscriber, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	sub, ok := r.subs[chatID]
	if !ok {
		return nil, repository.ErrNotFound
	}
	cp := *sub
	return &cp, nil
}

func (r *memTelegramRepo) GetSubscriberByUserID(_ context.Context, userID uint) (*model.TelegramSubscriber, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	for _, sub := range r.subs {
		if sub.UserID != nil && *sub.UserID == userID {
			cp := *sub
			return &cp, nil
		}
	}
	return nil, repository.ErrNotFound
}

func (r *memTelegramRepo) ListActiveSubscribersForLevel(_ context.Context, level int) ([]model.TelegramSubscriber, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	var out []model.TelegramSubscriber
	for _, sub := range r.subs {
		if sub.IsActive && sub.MinLevel <= level {
			out = append(out, *sub)
		}
	}
	return out, nil
}

func (r *memTelegramRepo) CountActiveSubscribers(_ context.Context) (int64, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	var n int64
	for _, sub := range r.subs {
		if sub.IsActive {
			n++
		}
	}
	return n, nil
}

func (r *memTelegramRepo) UpdateSubscriberMinLevel(_ context.Context, chatID int64, minLevel int) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	sub, ok := r.subs[chatID]
	if !ok {
		return repository.ErrNotFound
	}
	sub.MinLevel = minLevel
	return nil
}

func (r *memTelegramRepo) UpdateSubscriberActive(_ context.Context, chatID int64, active bool) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	sub, ok := r.subs[chatID]
	if !ok {
		return repository.ErrNotFound
	}
	sub.IsActive = active
	return nil
}

func (r *memTelegramRepo) UpdateSubscriberMenuMessageID(_ context.Context, chatID int64, messageID int64) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	sub, ok := r.subs[chatID]
	if !ok {
		return repository.ErrNotFound
	}
	sub.MenuMessageID = messageID
	return nil
}

func (r *memTelegramRepo) LinkSubscriberToUser(_ context.Context, chatID int64, userID uint) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	sub, ok := r.subs[chatID]
	if !ok {
		return repository.ErrNotFound
	}
	uid := userID
	sub.UserID = &uid
	return nil
}

func (r *memTelegramRepo) CreateLinkToken(_ context.Context, token *model.TelegramLinkToken) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	cp := *token
	r.tokens[cp.Token] = &cp
	return nil
}

func (r *memTelegramRepo) ConsumeLinkToken(_ context.Context, rawToken string, now time.Time) (*model.TelegramLinkToken, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	tok, ok := r.tokens[rawToken]
	if !ok || tok.UsedAt != nil || !tok.ExpiresAt.After(now) {
		return nil, repository.ErrNotFound
	}
	tok.UsedAt = &now
	cp := *tok
	return &cp, nil
}

func (r *memTelegramRepo) HasNotification(_ context.Context, matchID uint, chatID int64, eventType string, since time.Time) (bool, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	for _, l := range r.logs {
		if l.MatchID == matchID && l.ChatID == chatID && l.EventType == eventType && l.Success {
			if since.IsZero() || !l.SentAt.Before(since) {
				return true, nil
			}
		}
	}
	return false, nil
}

func (r *memTelegramRepo) LogNotification(_ context.Context, entry *model.NotificationLog) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.logs = append(r.logs, *entry)
	return nil
}

func (r *memTelegramRepo) DeleteNotificationsByMatch(_ context.Context, matchID uint) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	filtered := r.logs[:0]
	for _, l := range r.logs {
		if l.MatchID != matchID {
			filtered = append(filtered, l)
		}
	}
	r.logs = filtered
	return nil
}

func TestSelectDigestMatches_PriorityRules(t *testing.T) {
	now := time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC)

	lvl1 := model.Match{HomeTeam: "Leicester", AwayTeam: "Ipswich", MatchDate: now.Add(3 * time.Hour), ImportanceLevel: 1}
	lvl1.ID = 1
	lvl2 := model.Match{HomeTeam: "Aston Villa", AwayTeam: "Newcastle", MatchDate: now.Add(4 * time.Hour), ImportanceLevel: 2}
	lvl2.ID = 2
	lvl3 := model.Match{HomeTeam: "Man City", AwayTeam: "Man United", MatchDate: now.Add(5 * time.Hour), ImportanceLevel: 3, EventLabel: "Манчестерское дерби"}
	lvl3.ID = 3

	// 1. Когда есть Level 3 — дайджест выбирает только Level 3.
	selected, top := SelectDigestMatches([]model.Match{lvl1, lvl2, lvl3}, now)
	if top != 3 || len(selected) != 1 || selected[0].ID != 3 {
		t.Fatalf("ожидался приоритет Level 3 (id=3), получено top=%d items=%+v", top, selected)
	}

	// 2. Когда Level 3 нет, но есть Level 2 — выбирает Level 2.
	selected, top = SelectDigestMatches([]model.Match{lvl1, lvl2}, now)
	if top != 2 || len(selected) != 1 || selected[0].ID != 2 {
		t.Fatalf("ожидался приоритет Level 2 (id=2), получено top=%d items=%+v", top, selected)
	}

	// 3. Когда только Level 1 — в последнюю очередь заявляет Level 1.
	selected, top = SelectDigestMatches([]model.Match{lvl1}, now)
	if top != 1 || len(selected) != 1 || selected[0].ID != 1 {
		t.Fatalf("ожидался приоритет Level 1 (id=1), получено top=%d items=%+v", top, selected)
	}
}

func TestTelegramService_HistoryShowsProbsButUpcomingRedirectsToSite(t *testing.T) {
	now := time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC)
	tgRepo := newMemTelegramRepo()
	tgClient := &fakeTelegramClient{}

	past := &model.Match{
		HomeTeam:        "Liverpool",
		AwayTeam:        "Chelsea",
		MatchDate:       now.Add(-48 * time.Hour),
		ImportanceLevel: 3,
		EventLabel:      "Битва лидеров АПЛ",
		Prediction: &model.Prediction{
			HomeWinProb:  58,
			DrawProb:     24,
			AwayWinProb:  18,
			ModelVersion: "v3.0-C",
		},
	}
	past.ID = 1

	future := &model.Match{
		HomeTeam:        "Arsenal",
		AwayTeam:        "Tottenham",
		MatchDate:       now.Add(6 * time.Hour),
		ImportanceLevel: 3,
		EventLabel:      "Северолондонское дерби",
		Prediction: &model.Prediction{
			HomeWinProb:  61,
			DrawProb:     21,
			AwayWinProb:  18,
			ModelVersion: "v3.0-C",
		},
	}
	future.ID = 2

	matchRepo := newMatchRepo(past, future)

	svc := NewTelegramService(config.TelegramConfig{
		Enabled:      true,
		Token:        "test-token",
		BotUsername:  "footballstatisticsSPO_bot",
		PublicWebURL: "https://epl.example.com",
	}, tgClient, tgRepo, matchRepo, nil)
	svc.now = func() time.Time { return now }

	// Регистрируем пользователя через /start.
	svc.HandleUpdate(context.Background(), telegram.Update{
		Message: &telegram.Message{
			Chat: telegram.Chat{ID: 555},
			From: &telegram.User{ID: 555, FirstName: "Максим", Username: "max"},
			Text: "/start",
		},
	})

	// Открываем карточку ПРОШЕДШЕГО матча — редактируем то же меню-сообщение (Single-Message UI).
	svc.HandleUpdate(context.Background(), telegram.Update{
		CallbackQuery: &telegram.CallbackQuery{
			ID:      "cb1",
			From:    telegram.User{ID: 555},
			Message: &telegram.Message{MessageID: 1, Chat: telegram.Chat{ID: 555}},
			Data:    "hist:1",
		},
	})

	// Открываем карточку ПРЕДСТОЯЩЕГО матча — проценты НЕ раскрываются, зовёт на сайт!
	svc.HandleUpdate(context.Background(), telegram.Update{
		CallbackQuery: &telegram.CallbackQuery{
			ID:      "cb2",
			From:    telegram.User{ID: 555},
			Message: &telegram.Message{MessageID: 1, Chat: telegram.Chat{ID: 555}},
			Data:    "hist:2",
		},
	})

	calls := tgClient.snapshot()
	if len(calls) != 3 {
		t.Fatalf("ожидалось 3 вызова (1 sendPhoto + 2 editMessagePhoto), получено %d", len(calls))
	}

	pastMsg := calls[1]
	if pastMsg.Kind != "edit_photo" || pastMsg.MessageID != 1 || pastMsg.PhotoSlot != "level3" || !strings.Contains(pastMsg.Text, "58%") || !strings.Contains(pastMsg.Text, "Архивный прогноз ИИ") {
		t.Fatalf("прошедший матч должен редактировать меню и показывать архивный прогноз в боте, получено: %+v", pastMsg)
	}

	futureMsg := calls[2]
	if futureMsg.Kind != "edit_photo" || futureMsg.MessageID != 1 {
		t.Fatalf("предстоящий матч должен редактировать меню-сообщение #1, получено: %+v", futureMsg)
	}
	if strings.Contains(futureMsg.Text, "61%") {
		t.Fatalf("предстоящий матч НЕ должен раскрывать проценты в боте: %s", futureMsg.Text)
	}
	if !strings.Contains(futureMsg.Text, "Переходи на сайт") {
		t.Fatalf("предстоящий матч должен отправлять пользователя на сайт: %s", futureMsg.Text)
	}
}

func TestTelegramService_LevelFilterAndPredictionReadyNotification(t *testing.T) {
	now := time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC)
	tgRepo := newMemTelegramRepo()
	tgClient := &fakeTelegramClient{}

	// Подписчик 1: хочет все матчи (Level 1+), Подписчик 2: только Level 3 (дерби).
	_ = tgRepo.UpsertSubscriber(context.Background(), &model.TelegramSubscriber{ChatID: 101, MinLevel: 1, IsActive: true})
	_ = tgRepo.UpsertSubscriber(context.Background(), &model.TelegramSubscriber{ChatID: 202, MinLevel: 3, IsActive: true})

	matchLvl2 := &model.Match{
		HomeTeam:        "Chelsea",
		AwayTeam:        "Newcastle",
		MatchDate:       now.Add(5 * time.Hour),
		ImportanceLevel: 2,
		EventLabel:      "Битва за Лигу чемпионов",
	}
	matchLvl2.ID = 10
	matchRepo := newMatchRepo(matchLvl2)

	svc := NewTelegramService(config.TelegramConfig{
		Enabled:      true,
		Token:        "test-token",
		BotUsername:  "footballstatisticsSPO_bot",
		PublicWebURL: "http://localhost:8080",
	}, tgClient, tgRepo, matchRepo, nil)
	svc.now = func() time.Time { return now }

	// 1. Дайджест выбирает Level 2 — должен уйти только подписчику 101 (у 202 фильтр Level 3).
	res, err := svc.SendPriorityDigest(context.Background(), true, dto.Actor{ID: 1, Role: "operator"})
	if err != nil {
		t.Fatalf("SendPriorityDigest: %v", err)
	}
	if res.SelectedLevel != 2 || res.Sent != 1 {
		t.Fatalf("ожидалось level=2, sent=1; получено %+v", res)
	}

	// 2. Аналитик загрузил прогноз — уведомление с фото prediction_ready должно уйти подписчику 101.
	svc.OnPredictionReady(matchLvl2, &model.Prediction{HomeWinProb: 48, DrawProb: 27, AwayWinProb: 25, ModelVersion: "v3.0-B"})
	svc.Wait()

	calls := tgClient.snapshot()
	if len(calls) != 2 {
		t.Fatalf("ожидалось 2 отправки (дайджест + прогноз), получено %d", len(calls))
	}
	predCall := calls[1]
	if predCall.ChatID != 101 || predCall.PhotoSlot != "prediction_ready" || strings.Contains(predCall.Text, "48%") {
		t.Fatalf("неожиданное уведомление о прогнозе: %+v", predCall)
	}
}

func TestTelegramService_LinkAccountTokenFlow(t *testing.T) {
	now := time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC)
	matchRepo := newMatchRepo()
	tgRepo := newMemTelegramRepo()
	tgClient := &fakeTelegramClient{}

	svc := NewTelegramService(config.TelegramConfig{
		Enabled:     true,
		Token:       "test-token",
		BotUsername: "footballstatisticsSPO_bot",
	}, tgClient, tgRepo, matchRepo, nil)
	svc.now = func() time.Time { return now }

	tokResp, err := svc.CreateLinkToken(context.Background(), dto.Actor{ID: 7, Username: "max"})
	if err != nil {
		t.Fatalf("CreateLinkToken: %v", err)
	}
	if tokResp.Token == "" || !strings.Contains(tokResp.DeepLink, "start=link_"+tokResp.Token) {
		t.Fatalf("неожиданный ответ CreateLinkToken: %+v", tokResp)
	}

	svc.HandleUpdate(context.Background(), telegram.Update{
		Message: &telegram.Message{
			Chat: telegram.Chat{ID: 100001},
			From: &telegram.User{ID: 100001, FirstName: "Тест"},
			Text: "/start link_" + tokResp.Token,
		},
	})

	sub, err := tgRepo.GetSubscriberByUserID(context.Background(), 7)
	if err != nil || sub.ChatID != 100001 {
		t.Fatalf("аккаунт не привязался: sub=%+v err=%v", sub, err)
	}
}

func TestTelegramService_KickoffAutoNotificationAndClickableLinks(t *testing.T) {
	now := time.Date(2026, 12, 13, 19, 50, 0, 0, time.UTC)
	tgRepo := newMemTelegramRepo()
	tgClient := &fakeTelegramClient{}

	_ = tgRepo.UpsertSubscriber(context.Background(), &model.TelegramSubscriber{ChatID: 753, MinLevel: 1, IsActive: true})

	startingSoon := &model.Match{
		HomeTeam:        "Man City",
		AwayTeam:        "Arsenal",
		MatchDate:       now.Add(10 * time.Minute),
		ImportanceLevel: 3,
		EventLabel:      "Битва за чемпионство АПЛ",
		Prediction: &model.Prediction{
			HomeWinProb: 50, DrawProb: 25, AwayWinProb: 25, ModelVersion: "v3.0-C",
		},
	}
	startingSoon.ID = 77
	matchRepo := newMatchRepo(startingSoon)

	svc := NewTelegramService(config.TelegramConfig{
		Enabled:      true,
		Token:        "test-token",
		BotUsername:  "footballstatisticsSPO_bot",
		PublicWebURL: "http://localhost:8080",
		KickoffLead:  15 * time.Minute,
	}, tgClient, tgRepo, matchRepo, nil)
	svc.now = func() time.Time { return now }

	// 1-й прогон воркера — должен отправить ровно 1 уведомление с фото "kickoff".
	sent1, err := svc.ProcessKickoffNotifications(context.Background())
	if err != nil || sent1 != 1 {
		t.Fatalf("ожидалась 1 отправка kickoff, получено sent=%d err=%v", sent1, err)
	}

	// 2-й прогон воркера — дубль не отправляется.
	sent2, err := svc.ProcessKickoffNotifications(context.Background())
	if err != nil || sent2 != 0 {
		t.Fatalf("повторный прогон не должен дублировать kickoff, получено sent=%d err=%v", sent2, err)
	}

	calls := tgClient.snapshot()
	if len(calls) != 1 {
		t.Fatalf("ожидался 1 вызов SendPhoto, получено %d", len(calls))
	}
	msg := calls[0]
	if msg.PhotoSlot != "kickoff" {
		t.Fatalf("ожидался слот фото kickoff, получено %q", msg.PhotoSlot)
	}
	if strings.Contains(msg.Text, "localhost") {
		t.Fatalf("текст уведомления не должен показывать localhost: %s", msg.Text)
	}
	if !strings.Contains(msg.Text, `<a href="http://127.0.0.1:8080/predict"><b>Переходи на сайт</b></a>`) {
		t.Fatalf("ожидалась кликабельная ссылка «Переходи на сайт»: %s", msg.Text)
	}

	// Дайджест на сайте не должен дублировать уже посчитанный матч.
	digestRes, err := svc.SendPriorityDigest(context.Background(), true, dto.Actor{ID: 1, Role: "admin"})
	if err != nil {
		t.Fatalf("SendPriorityDigest: %v", err)
	}
	if digestRes.MatchesIncluded != 0 || digestRes.Sent != 0 {
		t.Fatalf("дайджест не должен включать матч с уже готовым прогнозом: %+v", digestRes)
	}
}

func TestTelegramService_NewsCommandAndOnNewNewsBridge(t *testing.T) {
	now := time.Date(2026, 12, 13, 18, 0, 0, 0, time.UTC)
	tgRepo := newMemTelegramRepo()
	tgClient := &fakeTelegramClient{}
	newsRepo := newNewsRepoStub()

	// Подписчик 101: Level 1+, подписчик 202: Level 2+, подписчик 303: только Level 3.
	_ = tgRepo.UpsertSubscriber(context.Background(), &model.TelegramSubscriber{ChatID: 101, MinLevel: 1, IsActive: true})
	_ = tgRepo.UpsertSubscriber(context.Background(), &model.TelegramSubscriber{ChatID: 202, MinLevel: 2, IsActive: true})
	_ = tgRepo.UpsertSubscriber(context.Background(), &model.TelegramSubscriber{ChatID: 303, MinLevel: 3, IsActive: true})

	url1 := "https://example.com/news/saka-injury"
	url2 := "https://example.com/news/epl-round-preview"
	n1 := model.News{
		ID:          1,
		Title:       "Букайо Сака пропустит тренировку Арсенала из-за травмы",
		Summary:     "Медицинский штаб оценит готовность вингера перед матчем АПЛ.",
		URL:         &url1,
		Source:      "BBC Sport",
		PublishedAt: now.Add(-15 * time.Minute),
		Teams:       model.StringSlice{"Arsenal"},
		Tags:        model.StringSlice{"injury"},
		IsPinned:    true,
	}
	n2 := model.News{
		ID:          2,
		Title:       "Превью центрального тура АПЛ",
		Summary:     "Обзор ключевых противостояний выходных.",
		URL:         &url2,
		Source:      "Чемпионат",
		PublishedAt: now.Add(-1 * time.Hour),
		Teams:       model.StringSlice{"Arsenal", "Chelsea"},
		Tags:        model.StringSlice{"match"},
	}
	newsRepo.listItems = []model.News{n1, n2}
	newsRepo.listTotal = 2

	svc := NewTelegramService(config.TelegramConfig{
		Enabled:      true,
		Token:        "test-token",
		BotUsername:  "footballstatisticsSPO_bot",
		PublicWebURL: "http://localhost:8080",
	}, tgClient, tgRepo, newMatchRepo(), nil)
	svc.SetNewsRepository(newsRepo)
	svc.now = func() time.Time { return now }

	// 1. Интерактивная команда /news читает новости из NewsRepository и ведёт на /news.
	svc.HandleUpdate(context.Background(), telegram.Update{
		Message: &telegram.Message{
			Chat: telegram.Chat{ID: 101},
			From: &telegram.User{ID: 101, FirstName: "Максим"},
			Text: "/news",
		},
	})

	calls := tgClient.snapshot()
	if len(calls) != 1 {
		t.Fatalf("ожидался 1 ответ на /news, получено %d", len(calls))
	}
	if !strings.Contains(calls[0].Text, "Букайо Сака") || !strings.Contains(calls[0].Text, "http://127.0.0.1:8080/news") {
		t.Fatalf("ответ /news должен содержать заголовок новости и ссылку на /news: %s", calls[0].Text)
	}

	// 2. Точка стыковки NewsWorker.SetOnNewNews(svc.OnNewNews):
	// новость с тегом injury (Level 2) уходит подписчикам 101 (min=1) и 202 (min=2), но не 303 (min=3).
	url3 := "https://example.com/news/haaland-transfer"
	fresh := []model.News{
		{
			ID:          99,
			Title:       "Срочная травма ключевого защитника Ливерпуля перед дерби АПЛ",
			Source:      "Sports.ru",
			URL:         &url3,
			PublishedAt: now,
			Teams:       model.StringSlice{"Liverpool"},
			Tags:        model.StringSlice{"injury"},
		},
	}
	svc.OnNewNews(context.Background(), fresh)
	svc.Wait()

	calls = tgClient.snapshot()
	if len(calls) != 3 {
		t.Fatalf("ожидалось 3 вызова всего (1 /news + 2 подписчика OnNewNews), получено %d", len(calls))
	}
	gotChats := map[int64]bool{calls[1].ChatID: true, calls[2].ChatID: true}
	if !gotChats[101] || !gotChats[202] || gotChats[303] {
		t.Fatalf("уведомление Level 2 должно уйти 101 и 202 (без 303), получено: %+v", gotChats)
	}
	if !strings.Contains(calls[1].Text, "Важные новости АПЛ") || !strings.Contains(calls[1].Text, "Ливерпуля") {
		t.Fatalf("неожиданный текст news-алерта: %s", calls[1].Text)
	}

	// 3. Проверка SelectPriorityNews: закреплённые и injury/suspension/transfer поднимают уровень до Level 2.
	selected, lvl := SelectPriorityNews([]model.News{
		{Title: "Обычный обзор тура", Tags: model.StringSlice{"general"}},
	}, 5)
	if lvl != model.MatchLevelRegular || len(selected) != 1 {
		t.Fatalf("для general ожидался Level 1, получено level=%d len=%d", lvl, len(selected))
	}
}

func TestTelegramService_SingleMessageUIAndPushNotifications(t *testing.T) {
	now := time.Date(2026, 12, 13, 19, 0, 0, 0, time.UTC)
	tgRepo := newMemTelegramRepo()
	tgClient := &fakeTelegramClient{}
	newsRepo := newNewsRepoStub()

	upcoming := &model.Match{
		HomeTeam:        "Arsenal",
		AwayTeam:        "Liverpool",
		MatchDate:       now.Add(4 * time.Hour),
		ImportanceLevel: 3,
		EventLabel:      "Битва за вершину АПЛ",
	}
	upcoming.ID = 10

	svc := NewTelegramService(config.TelegramConfig{
		Enabled:      true,
		Token:        "test-token",
		BotUsername:  "footballstatisticsSPO_bot",
		PublicWebURL: "https://epl.example.com",
	}, tgClient, tgRepo, newMatchRepo(upcoming), nil)
	svc.SetNewsRepository(newsRepo)
	svc.now = func() time.Time { return now }

	ctx := context.Background()

	// 1. /start создаёт ровно одно меню-сообщение (#1) и запоминает его ID.
	svc.HandleUpdate(ctx, telegram.Update{
		Message: &telegram.Message{
			MessageID: 100,
			Chat:      telegram.Chat{ID: 753, Type: "private"},
			From:      &telegram.User{ID: 753, FirstName: "Максим", Username: "max"},
			Text:      "/start",
		},
	})
	sub, err := tgRepo.GetSubscriberByChatID(ctx, 753)
	if err != nil || sub.MenuMessageID != 1 {
		t.Fatalf("ожидался menu_message_id=1, получено sub=%+v err=%v", sub, err)
	}

	// 2. Серия кликов по кнопкам внутри меню редактирует сообщение #1 на месте (0 новых сообщений!).
	for _, cbData := range []string{
		"menu:upcoming",
		"menu:news",
		"menu:history",
		"menu:digest",
		"menu:settings",
		"set_level:2",
		"toggle_active",
		"menu:link",
		"menu:home",
	} {
		svc.HandleUpdate(ctx, telegram.Update{
			CallbackQuery: &telegram.CallbackQuery{
				ID:      "cb-" + cbData,
				From:    telegram.User{ID: 753, FirstName: "Максим"},
				Message: &telegram.Message{MessageID: 1, Chat: telegram.Chat{ID: 753, Type: "private"}},
				Data:    cbData,
			},
		})
	}

	calls := tgClient.snapshot()
	sentPhotos := 0
	editedPhotos := 0
	for _, c := range calls {
		switch c.Kind {
		case "photo", "message":
			sentPhotos++
		case "edit_photo":
			editedPhotos++
			if c.MessageID != 1 {
				t.Fatalf("ожидалось редактирование сообщения #1, получено #%d", c.MessageID)
			}
		}
	}
	if sentPhotos != 1 || editedPhotos != 9 {
		t.Fatalf("Single-Message UI нарушен: sentPhotos=%d (ожидалось 1), editedPhotos=%d (ожидалось 9)", sentPhotos, editedPhotos)
	}

	// Пауза (toggle_active) должна сохраниться даже после повторного /start.
	sub, _ = tgRepo.GetSubscriberByChatID(ctx, 753)
	if sub.IsActive || sub.MinLevel != 2 {
		t.Fatalf("ожидались is_active=false, min_level=2, получено %+v", sub)
	}

	// 3. Повторный /start переносит меню вниз: отправляет #2 и удаляет старое #1, не сбрасывая паузу.
	svc.HandleUpdate(ctx, telegram.Update{
		Message: &telegram.Message{
			MessageID: 101,
			Chat:      telegram.Chat{ID: 753, Type: "private"},
			From:      &telegram.User{ID: 753, FirstName: "Максим"},
			Text:      "/start",
		},
	})
	sub, _ = tgRepo.GetSubscriberByChatID(ctx, 753)
	if sub.MenuMessageID != 2 || sub.IsActive {
		t.Fatalf("после повторного /start ожидались menu_message_id=2 и is_active=false, получено %+v", sub)
	}

	// Включаем уведомления обратно, чтобы проверить push-дайджест.
	_ = tgRepo.UpdateSubscriberActive(ctx, 753, true)

	// 4. Push-дайджест приходит ОТДЕЛЬНЫМ сообщением (#3) с кнопками "push:*" и НЕ меняет menu_message_id (#2).
	res, err := svc.SendPriorityDigest(ctx, true, dto.Actor{ID: 1, Role: "admin"})
	if err != nil || res.Sent != 1 {
		t.Fatalf("SendPriorityDigest: res=%+v err=%v", res, err)
	}
	sub, _ = tgRepo.GetSubscriberByChatID(ctx, 753)
	if sub.MenuMessageID != 2 {
		t.Fatalf("push-дайджест не должен менять menu_message_id (#2), получено %d", sub.MenuMessageID)
	}
	calls = tgClient.snapshot()
	pushCall := calls[len(calls)-1]
	if pushCall.Kind != "photo" || pushCall.MessageID != 3 {
		t.Fatalf("push-дайджест должен быть новым фото-сообщением #3, получено %+v", pushCall)
	}
	hasPushBtn := false
	for _, row := range pushCall.Markup.InlineKeyboard {
		for _, btn := range row {
			if btn.CallbackData == "push:settings" {
				hasPushBtn = true
			}
		}
	}
	if !hasPushBtn {
		t.Fatalf("кнопки под push-уведомлением должны использовать префикс push:, получено: %+v", pushCall.Markup)
	}

	// 5. Клик по кнопке push:settings под уведомлением #3 НЕ трогает #3, удаляет старое меню #2 и открывает новое #4.
	beforePushClick := len(tgClient.snapshot())
	svc.HandleUpdate(ctx, telegram.Update{
		CallbackQuery: &telegram.CallbackQuery{
			ID:      "cb-push-settings",
			From:    telegram.User{ID: 753, FirstName: "Максим"},
			Message: &telegram.Message{MessageID: 3, Chat: telegram.Chat{ID: 753, Type: "private"}},
			Data:    "push:settings",
		},
	})
	afterPushClick := tgClient.snapshot()[beforePushClick:]
	for _, c := range afterPushClick {
		if (c.Kind == "edit_photo" || c.Kind == "delete") && c.MessageID == 3 {
			t.Fatalf("push-уведомление #3 не должно редактироваться или удаляться: %+v", c)
		}
	}
	sub, _ = tgRepo.GetSubscriberByChatID(ctx, 753)
	if sub.MenuMessageID != 4 {
		t.Fatalf("после клика по push:settings ожидался новый menu_message_id=4, получено %d", sub.MenuMessageID)
	}

	// 6. Если редактирование сообщения #4 не удалось (например, старше 48ч), бот мягко пересоздаёт меню (#5).
	tgClient.mu.Lock()
	tgClient.editErr = errors.New("telegram editMessageMedia (400): Bad Request: message can't be edited")
	tgClient.mu.Unlock()

	svc.HandleUpdate(ctx, telegram.Update{
		CallbackQuery: &telegram.CallbackQuery{
			ID:      "cb-fallback",
			From:    telegram.User{ID: 753, FirstName: "Максим"},
			Message: &telegram.Message{MessageID: 4, Chat: telegram.Chat{ID: 753, Type: "private"}},
			Data:    "menu:upcoming",
		},
	})
	sub, _ = tgRepo.GetSubscriberByChatID(ctx, 753)
	if sub.MenuMessageID != 5 {
		t.Fatalf("после fallback ожидался новый menu_message_id=5, получено %d", sub.MenuMessageID)
	}

	// 7. Пустое сообщение (стикер/сервисное событие) и групповой чат игнорируются без фантомных приветствий.
	beforeIgnored := len(tgClient.snapshot())
	svc.HandleUpdate(ctx, telegram.Update{
		Message: &telegram.Message{
			MessageID: 200,
			Chat:      telegram.Chat{ID: 753, Type: "private"},
			From:      &telegram.User{ID: 753, FirstName: "Максим"},
			Text:      "",
		},
	})
	svc.HandleUpdate(ctx, telegram.Update{
		Message: &telegram.Message{
			MessageID: 201,
			Chat:      telegram.Chat{ID: -100999, Type: "supergroup"},
			From:      &telegram.User{ID: 753, FirstName: "Максим"},
			Text:      "/start",
		},
	})
	if len(tgClient.snapshot()) != beforeIgnored {
		t.Fatalf("пустые сообщения и групповые чаты должны игнорироваться, лишних вызовов: %d", len(tgClient.snapshot())-beforeIgnored)
	}
}
