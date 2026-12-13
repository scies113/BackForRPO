package service

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	stderrors "errors"
	"fmt"
	"html"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/config"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/logger"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
	"BackendFootball/internal/telegram"
)

// MatchEventNotifier — абстракция событий матчей и прогнозов для сервисов.
// Позволяет MatchService и PredictService не зависеть напрямую от Telegram.
type MatchEventNotifier interface {
	OnMatchCreated(match *model.Match)
	OnMatchDeleted(matchID uint)
	OnPredictionReady(match *model.Match, prediction *model.Prediction)
}

// Дополнительные действия журнала аудита для Telegram-интеграции.
const (
	ActionTelegramDigest   = "TG_DIGEST"
	ActionTelegramAnnounce = "TG_ANNOUNCE"
	ActionTelegramLink     = "TG_LINK"

	EntityTelegram = "Telegram"
)

// TelegramService управляет ботом, приоритетной рассылкой АПЛ и привязкой аккаунтов.
type TelegramService struct {
	cfg      config.TelegramConfig
	client   telegram.Client
	repo     repository.TelegramRepository
	matches  repository.MatchRepository
	news     repository.NewsRepository
	audit    *AuditService
	now      func() time.Time
	loc      *time.Location
	asyncWg  sync.WaitGroup
	disabled bool
}

// SetNewsRepository подключает хранилище новостей АПЛ (единый источник правды PostgreSQL)
// для команды /news и кнопки «Новости АПЛ» в Telegram-боте.
func (s *TelegramService) SetNewsRepository(repo repository.NewsRepository) {
	if s == nil {
		return
	}
	s.news = repo
}

// NewTelegramService создаёт сервис Telegram-бота.
// Если Telegram отключён или client == nil, сервис работает в безопасном no-op режиме.
func NewTelegramService(
	cfg config.TelegramConfig,
	client telegram.Client,
	repo repository.TelegramRepository,
	matches repository.MatchRepository,
	audit *AuditService,
) *TelegramService {
	loc, err := time.LoadLocation("Europe/Moscow")
	if err != nil {
		loc = time.FixedZone("MSK", 3*3600)
	}
	return &TelegramService{
		cfg:      cfg,
		client:   client,
		repo:     repo,
		matches:  matches,
		audit:    audit,
		now:      time.Now,
		loc:      loc,
		disabled: !cfg.Enabled || client == nil,
	}
}

// IsEnabled сообщает, активен ли Telegram-бот.
func (s *TelegramService) IsEnabled() bool {
	return s != nil && !s.disabled
}

// Wait дожидается завершения фоновых отправок уведомлений при graceful shutdown.
func (s *TelegramService) Wait() {
	if s == nil {
		return
	}
	s.asyncWg.Wait()
}

// StartPolling запускает цикл long polling Telegram Bot API и опциональный планировщик дайджеста.
// Останавливается корректно при отмене ctx.
func (s *TelegramService) StartPolling(ctx context.Context) {
	if !s.IsEnabled() {
		logger.Info("Telegram-бот отключён (TELEGRAM_BOT_TOKEN не задан или TELEGRAM_ENABLED=false)")
		return
	}

	// Проверяем подключение и настраиваем меню команд при старте.
	go func() {
		initCtx, cancel := context.WithTimeout(ctx, 20*time.Second)
		defer cancel()

		if info, err := s.client.GetMe(initCtx); err != nil {
			logger.Warn("Telegram getMe не удался при старте (бот продолжит попытки polling)", "error", err)
		} else {
			if info.Username != "" {
				s.cfg.BotUsername = info.Username
			}
			logger.Info("Telegram-бот подключён", "username", "@"+s.cfg.BotUsername, "name", info.FirstName)
		}

		_ = s.client.SetMyCommands(initCtx, []telegram.BotCommand{
			{Command: "start", Description: "Открыть главное меню АПЛ"},
			{Command: "upcoming", Description: "Ближайшие матчи АПЛ"},
			{Command: "history", Description: "История матчей и архив прогнозов"},
			{Command: "news", Description: "Свежие новости АПЛ"},
			{Command: "digest", Description: "Главный дайджест АПЛ"},
			{Command: "settings", Description: "Фильтр уровней (Level 1 / 2 / 3)"},
			{Command: "link", Description: "Привязать аккаунт сайта (/link КОД)"},
		})
	}()

	// Автоматический воркер Этапа 3: «Стартовый свисток — матч вот-вот начнётся!».
	go s.runKickoffTicker(ctx)

	// Опциональный периодический дайджест.
	if s.cfg.DigestInterval > 0 {
		go s.runDigestTicker(ctx)
	}

	pollSec := int(s.cfg.PollTimeout.Seconds())
	if pollSec < 5 {
		pollSec = 20
	}

	var offset int64
	var ackedOffset int64
	// При graceful shutdown подтверждаем последний обработанный offset в Telegram,
	// чтобы при следующем старте бота уже выполненные команды не проигрывались повторно.
	defer func() {
		if offset <= ackedOffset {
			return
		}
		ackCtx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		if _, err := s.client.GetUpdates(ackCtx, offset, 0); err == nil {
			ackedOffset = offset
		}
	}()

	for {
		if ctx.Err() != nil {
			logger.Info("Telegram long polling остановлен")
			return
		}

		reqOffset := offset
		updates, err := s.client.GetUpdates(ctx, reqOffset, pollSec)
		if err != nil {
			if ctx.Err() != nil {
				return
			}
			logger.Warn("ошибка Telegram getUpdates, повтор через 3с", "error", err)
			select {
			case <-ctx.Done():
				return
			case <-time.After(3 * time.Second):
			}
			continue
		}
		if reqOffset > ackedOffset {
			ackedOffset = reqOffset
		}

		for _, upd := range updates {
			if ctx.Err() != nil {
				return
			}
			if upd.UpdateID >= offset {
				offset = upd.UpdateID + 1
			}
			s.HandleUpdate(ctx, upd)
		}
	}
}

func (s *TelegramService) runDigestTicker(ctx context.Context) {
	ticker := time.NewTicker(s.cfg.DigestInterval)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			res, err := s.SendPriorityDigest(ctx, false, dto.Actor{Username: "scheduler", Role: "system"})
			if err != nil {
				logger.Warn("плановый дайджест Telegram завершился с ошибкой", "error", err)
				continue
			}
			if res.Sent > 0 {
				logger.Info("плановый дайджест АПЛ отправлен",
					"level", res.SelectedLevel, "matches", res.MatchesIncluded, "sent", res.Sent)
			}
		}
	}
}

// runKickoffTicker раз в KickoffCheckInterval проверяет ближайшие матчи АПЛ
// и автоматически отправляет Этап 3 («Матч начинается!») за KickoffLead до старта.
func (s *TelegramService) runKickoffTicker(ctx context.Context) {
	interval := s.cfg.KickoffCheckInterval
	if interval <= 0 {
		interval = 30 * time.Second
	}

	// Первая проверка через пару секунд после старта, чтобы успел пройти getMe.
	select {
	case <-ctx.Done():
		return
	case <-time.After(3 * time.Second):
	}
	s.checkKickoffs(ctx)

	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			s.checkKickoffs(ctx)
		}
	}
}

func (s *TelegramService) checkKickoffs(ctx context.Context) {
	sent, err := s.ProcessKickoffNotifications(ctx)
	if err != nil {
		logger.Warn("ошибка проверки стартового свистка Telegram", "error", err)
		return
	}
	if sent > 0 {
		logger.Info("отправлены авто-уведомления «Матч начинается!»", "sent", sent)
	}
}

// ProcessKickoffNotifications находит матчи АПЛ, которые начинаются в ближайшие
// KickoffLead минут (или только что стартовали в последние 5 минут), и ровно 1 раз
// рассылает уведомление Этапа 3 с фото слота "kickoff".
func (s *TelegramService) ProcessKickoffNotifications(ctx context.Context) (int, error) {
	if !s.IsEnabled() || s.matches == nil || s.repo == nil {
		return 0, nil
	}

	lead := s.cfg.KickoffLead
	if lead <= 0 {
		lead = 15 * time.Minute
	}

	now := s.now()
	windowFrom := now.Add(-5 * time.Minute)
	windowTo := now.Add(lead)

	items, _, err := s.matches.List(ctx, repository.MatchQuery{
		ListOptions:    repository.ListOptions{Limit: 50, Offset: 0},
		DateFrom:       &windowFrom,
		DateTo:         &windowTo,
		SortByPriority: true,
	})
	if err != nil {
		return 0, err
	}

	totalSent := 0
	for i := range items {
		m := &items[i]
		lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
		subs, err := s.repo.ListActiveSubscribersForLevel(ctx, lvl)
		if err != nil || len(subs) == 0 {
			continue
		}

		caption := s.formatKickoffCaption(m)
		markup := s.buildPushMarkup("/predict", "⚽ Переходи на сайт")

		for _, sub := range subs {
			alreadySent, err := s.repo.HasNotification(ctx, m.ID, sub.ChatID, model.NotifyMatchKickoff, time.Time{})
			if err == nil && alreadySent {
				continue
			}
			_, sendErr := s.client.SendPhoto(ctx, sub.ChatID, "kickoff", caption, markup)
			s.recordNotification(ctx, m.ID, sub.ChatID, model.NotifyMatchKickoff, sendErr)
			if sendErr == nil {
				totalSent++
			}
		}
	}
	return totalSent, nil
}

// ─────────────────────────── События из доменных сервисов ───────────────────────────

// OnMatchCreated вызывается после создания матча АПЛ.
// Для матчей Level 3 (дерби / суперматчи) мгновенно рассылает анонс в фоне.
func (s *TelegramService) OnMatchCreated(match *model.Match) {
	if !s.IsEnabled() || match == nil {
		return
	}
	if model.NormalizeMatchLevel(match.ImportanceLevel) < model.MatchLevelDerby {
		return
	}
	if match.MatchDate.Before(s.now()) {
		return
	}

	matchCopy := *match
	s.asyncWg.Add(1)
	go func() {
		defer s.asyncWg.Done()
		ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
		defer cancel()
		if _, err := s.broadcastMatchAnnouncement(ctx, &matchCopy, model.NotifyMatchLevel3, false); err != nil {
			logger.Warn("ошибка отправки анонса Level 3 в Telegram", "match_id", matchCopy.ID, "error", err)
		}
	}()
}

// OnMatchDeleted очищает журнал уведомлений удалённого матча.
// Сами матчи бот всегда читает напрямую из MatchRepository, поэтому удалённый матч
// автоматически исчезает из всех списков и истории бота.
func (s *TelegramService) OnMatchDeleted(matchID uint) {
	if s == nil || s.repo == nil || matchID == 0 {
		return
	}
	s.asyncWg.Add(1)
	go func() {
		defer s.asyncWg.Done()
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := s.repo.DeleteNotificationsByMatch(ctx, matchID); err != nil {
			logger.Warn("не удалось очистить notification_logs удалённого матча", "match_id", matchID, "error", err)
		}
	}()
}

// OnPredictionReady вызывается, когда аналитик рассчитал и сохранил новый прогноз.
// Отправляет пользователям тизер-уведомление с переходом на сайт (без раскрытия процентов в боте).
func (s *TelegramService) OnPredictionReady(match *model.Match, prediction *model.Prediction) {
	if !s.IsEnabled() || match == nil || prediction == nil {
		return
	}
	// Не рассылаем уведомление «свежий прогноз готов» для уже прошедших матчей.
	if match.MatchDate.Before(s.now()) {
		return
	}

	matchCopy := *match
	predCopy := *prediction
	s.asyncWg.Add(1)
	go func() {
		defer s.asyncWg.Done()
		ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
		defer cancel()
		if _, err := s.broadcastPredictionReady(ctx, &matchCopy, &predCopy); err != nil {
			logger.Warn("ошибка рассылки уведомления о прогнозе в Telegram", "match_id", matchCopy.ID, "error", err)
		}
	}()
}

// OnNewNews — точка стыковки с фоновым новостным агрегатором АПЛ (NewsWorker.SetOnNewNews).
// Принимает только фактически вставленные в БД новые публикации (дедупликация гарантируется
// ограничением uni_news_url и ON CONFLICT DO NOTHING) и в фоне рассылает подписчикам
// компактную сводку свежих новостей со ссылкой на /news.
func (s *TelegramService) OnNewNews(_ context.Context, items []model.News) {
	if !s.IsEnabled() || len(items) == 0 {
		return
	}

	batch := make([]model.News, len(items))
	copy(batch, items)

	s.asyncWg.Add(1)
	go func() {
		defer s.asyncWg.Done()
		ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
		defer cancel()
		if _, err := s.broadcastNewsBatch(ctx, batch); err != nil {
			logger.Warn("ошибка рассылки свежих новостей АПЛ в Telegram", "count", len(batch), "error", err)
		}
	}()
}

// ─────────────────────────── HTTP API методы для сайта ───────────────────────────

// Status возвращает состояние Telegram-интеграции для текущего пользователя.
func (s *TelegramService) Status(ctx context.Context, actor dto.Actor) (dto.TelegramStatusResponse, error) {
	resp := dto.TelegramStatusResponse{
		Enabled:     s.IsEnabled(),
		BotUsername: s.cfg.BotUsername,
	}

	if s.repo != nil && actor.ID > 0 {
		sub, err := s.repo.GetSubscriberByUserID(ctx, actor.ID)
		if err == nil && sub != nil {
			resp.Linked = true
			resp.TelegramUsername = sub.Username
			resp.MinLevel = sub.MinLevel
			resp.IsActive = sub.IsActive
		}
	}

	if s.repo != nil && (actor.Role == "admin" || actor.Role == "operator") {
		if count, err := s.repo.CountActiveSubscribers(ctx); err == nil {
			resp.ActiveSubscribers = &count
		}
	}

	return resp, nil
}

// CreateLinkToken генерирует одноразовый код привязки аккаунта сайта к Telegram.
func (s *TelegramService) CreateLinkToken(ctx context.Context, actor dto.Actor) (dto.TelegramLinkTokenResponse, error) {
	if s.repo == nil {
		return dto.TelegramLinkTokenResponse{}, apperrors.ErrInternalError
	}

	rawBytes := make([]byte, 4)
	if _, err := rand.Read(rawBytes); err != nil {
		return dto.TelegramLinkTokenResponse{}, apperrors.ErrInternalError
	}
	code := strings.ToUpper(hex.EncodeToString(rawBytes))
	expiresAt := s.now().Add(10 * time.Minute)

	tok := &model.TelegramLinkToken{
		Token:     code,
		UserID:    actor.ID,
		ExpiresAt: expiresAt,
	}
	if err := s.repo.CreateLinkToken(ctx, tok); err != nil {
		return dto.TelegramLinkTokenResponse{}, err
	}

	deepLink := ""
	if s.cfg.BotUsername != "" {
		deepLink = fmt.Sprintf("https://t.me/%s?start=link_%s", s.cfg.BotUsername, code)
	}

	return dto.TelegramLinkTokenResponse{
		Token:       code,
		BotUsername: s.cfg.BotUsername,
		DeepLink:    deepLink,
		Command:     "/link " + code,
		ExpiresAt:   expiresAt,
	}, nil
}

// SendPriorityDigest выбирает предстоящие матчи АПЛ без готового прогноза по приоритету
// (Level 3 > Level 2 > Level 1) и отправляет дайджест активным подписчикам.
// Матчи, по которым аналитик уже опубликовал прогноз (Этап 2), не дублируются.
func (s *TelegramService) SendPriorityDigest(ctx context.Context, force bool, actor dto.Actor) (dto.TelegramBroadcastResponse, error) {
	if !s.IsEnabled() {
		return dto.TelegramBroadcastResponse{}, apperrors.ErrInvalidInput.WithDetails(
			"Telegram-бот не настроен: укажите TELEGRAM_BOT_TOKEN в окружении.")
	}

	upcoming, _, err := s.matches.List(ctx, repository.MatchQuery{
		ListOptions:    repository.ListOptions{Limit: 100, Offset: 0},
		OnlyUpcoming:   true,
		SortByPriority: true,
	})
	if err != nil {
		return dto.TelegramBroadcastResponse{}, err
	}

	// Дайджест анонсирует только матчи, по которым прогноз ещё не рассчитан,
	// чтобы не дублировать Этап 2 («Прогноз ИИ готов»).
	awaitingPrediction := make([]model.Match, 0, len(upcoming))
	for _, m := range upcoming {
		if m.Prediction == nil {
			awaitingPrediction = append(awaitingPrediction, m)
		}
	}

	selected, topLevel := SelectDigestMatches(awaitingPrediction, s.now())
	if len(selected) == 0 {
		return dto.TelegramBroadcastResponse{
			EventType: model.NotifyDailyDigest,
			Message:   "Нет предстоящих матчей АПЛ, ожидающих прогноза (по готовым прогнозам уведомления уже уходят автоматически).",
		}, nil
	}

	subs, err := s.repo.ListActiveSubscribersForLevel(ctx, topLevel)
	if err != nil {
		return dto.TelegramBroadcastResponse{}, err
	}

	resp := dto.TelegramBroadcastResponse{
		EventType:       model.NotifyDailyDigest,
		SelectedLevel:   topLevel,
		MatchesIncluded: len(selected),
		Subscribers:     len(subs),
	}
	if len(subs) == 0 {
		resp.Message = "Нет активных подписчиков Telegram для этого уровня важности."
		return resp, nil
	}

	caption := s.formatDigestCaption(selected, topLevel)
	photoSlot := photoSlotForLevel(topLevel)
	markup := s.buildPushMarkup("/predict", "📊 Открыть прогнозы на сайте")
	dedupSince := s.now().Add(-12 * time.Hour)
	primaryMatchID := selected[0].ID

	for _, sub := range subs {
		if !force {
			alreadySent, err := s.repo.HasNotification(ctx, primaryMatchID, sub.ChatID, model.NotifyDailyDigest, dedupSince)
			if err == nil && alreadySent {
				continue
			}
		}
		_, err := s.client.SendPhoto(ctx, sub.ChatID, photoSlot, caption, markup)
		s.recordNotification(ctx, primaryMatchID, sub.ChatID, model.NotifyDailyDigest, err)
		if err != nil {
			resp.Failed++
		} else {
			resp.Sent++
		}
	}

	resp.Message = fmt.Sprintf("Дайджест АПЛ (%s): отправлено %d из %d подписчикам.",
		model.MatchLevelName(topLevel), resp.Sent, resp.Subscribers)

	if s.audit != nil && actor.ID > 0 {
		_ = s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionTelegramDigest,
			Entity:   EntityTelegram,
			EntityID: primaryMatchID,
			Detail:   fmt.Sprintf("level=%d matches=%d sent=%d failed=%d", topLevel, len(selected), resp.Sent, resp.Failed),
			Success:  true,
		})
	}

	return resp, nil
}

// AnnounceMatch вручную анонсирует конкретный предстоящий матч АПЛ в Telegram.
func (s *TelegramService) AnnounceMatch(ctx context.Context, matchID uint, actor dto.Actor) (dto.TelegramBroadcastResponse, error) {
	if !s.IsEnabled() {
		return dto.TelegramBroadcastResponse{}, apperrors.ErrInvalidInput.WithDetails(
			"Telegram-бот не настроен: укажите TELEGRAM_BOT_TOKEN в окружении.")
	}

	match, err := s.matches.GetByID(ctx, matchID)
	if err != nil {
		return dto.TelegramBroadcastResponse{}, mapMatchError(err)
	}
	if match.MatchDate.Before(s.now()) {
		return dto.TelegramBroadcastResponse{}, apperrors.ErrInvalidInput.WithDetails(
			"Нельзя анонсировать уже прошедший матч — он доступен пользователям в разделе «История» бота.")
	}

	resp, err := s.broadcastMatchAnnouncement(ctx, match, model.NotifyMatchManual, true)
	if err != nil {
		return dto.TelegramBroadcastResponse{}, err
	}

	if s.audit != nil && actor.ID > 0 {
		_ = s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionTelegramAnnounce,
			Entity:   EntityMatch,
			EntityID: match.ID,
			Detail:   fmt.Sprintf("level=%d sent=%d failed=%d", model.NormalizeMatchLevel(match.ImportanceLevel), resp.Sent, resp.Failed),
			Success:  true,
		})
	}

	return resp, nil
}

// ─────────────────────────── Приоритетный отбор матчей (ядро логики) ───────────────────────────

// SelectDigestMatches реализует правило приоритетов пользователя для АПЛ:
// 1) Сначала рассматриваются матчи ближайших 24 часов (игрового дня); если сегодня их нет — все предстоящие.
// 2) Если среди них есть Level 3 (дерби/суперматчи) — выбираются они.
// 3) Иначе, если есть Level 2 (топ-матчи тура) — выбираются они.
// 4) Иначе в последнюю очередь берутся матчи Level 1 (рядовые матчи тура АПЛ).
func SelectDigestMatches(upcoming []model.Match, now time.Time) ([]model.Match, int) {
	if len(upcoming) == 0 {
		return nil, 0
	}

	dayEnd := now.Add(24 * time.Hour)
	var today []model.Match
	for _, m := range upcoming {
		if !m.MatchDate.Before(now) && !m.MatchDate.After(dayEnd) {
			today = append(today, m)
		}
	}

	pool := today
	if len(pool) == 0 {
		for _, m := range upcoming {
			if !m.MatchDate.Before(now) {
				pool = append(pool, m)
			}
		}
	}
	if len(pool) == 0 {
		return nil, 0
	}

	topLevel := model.MatchLevelRegular
	for _, m := range pool {
		lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
		if lvl > topLevel {
			topLevel = lvl
		}
	}

	selected := make([]model.Match, 0, len(pool))
	for _, m := range pool {
		if model.NormalizeMatchLevel(m.ImportanceLevel) == topLevel {
			selected = append(selected, m)
		}
	}
	if len(selected) > 5 {
		selected = selected[:5]
	}
	return selected, topLevel
}

// ─────────────────────────── Обработка входящих команд и кнопок бота ───────────────────────────

// HandleUpdate обрабатывает одно входящее сообщение или нажатие inline-кнопки.
func (s *TelegramService) HandleUpdate(ctx context.Context, upd telegram.Update) {
	if upd.Message != nil {
		s.handleMessage(ctx, upd.Message)
		return
	}
	if upd.CallbackQuery != nil {
		s.handleCallback(ctx, upd.CallbackQuery)
	}
}

func (s *TelegramService) handleMessage(ctx context.Context, msg *telegram.Message) {
	// Работаем только в личных чатах (пустой Type допускается в юнит-тестах).
	if msg.Chat.Type != "" && msg.Chat.Type != "private" {
		return
	}

	text := strings.TrimSpace(msg.Text)
	if text == "" {
		// Игнорируем стикеры, фото и сервисные события чата, чтобы не слать фантомное приветствие.
		return
	}

	chatID := msg.Chat.ID
	username := ""
	firstName := ""
	if msg.From != nil {
		username = msg.From.Username
		firstName = msg.From.FirstName
	}

	_ = s.repo.UpsertSubscriber(ctx, &model.TelegramSubscriber{
		ChatID:    chatID,
		Username:  username,
		FirstName: firstName,
		MinLevel:  model.MatchLevelRegular,
		IsActive:  true,
	})

	fields := strings.Fields(text)
	cmd := strings.ToLower(fields[0])
	// Убираем суффикс @bot_username (например /start@footballstatisticsSPO_bot).
	if idx := strings.Index(cmd, "@"); idx != -1 {
		cmd = cmd[:idx]
	}

	logger.Info("telegram message", "chat_id", chatID, "cmd", cmd)

	switch cmd {
	case "/start":
		if len(fields) > 1 && strings.HasPrefix(fields[1], "link_") {
			code := strings.TrimPrefix(fields[1], "link_")
			s.renderFreshMenu(ctx, chatID, 0, s.buildLinkCodeScreen(ctx, chatID, code))
			return
		}
		s.renderFreshMenu(ctx, chatID, 0, s.buildWelcomeScreen(firstName))
	case "/upcoming", "/matches":
		s.deleteCommandMessage(ctx, chatID, msg.MessageID)
		s.renderFreshMenu(ctx, chatID, 0, s.buildUpcomingScreen(ctx))
	case "/history", "/predictions":
		s.deleteCommandMessage(ctx, chatID, msg.MessageID)
		s.renderFreshMenu(ctx, chatID, 0, s.buildHistoryScreen(ctx))
	case "/news":
		s.deleteCommandMessage(ctx, chatID, msg.MessageID)
		s.renderFreshMenu(ctx, chatID, 0, s.buildLatestNewsScreen(ctx))
	case "/digest":
		s.deleteCommandMessage(ctx, chatID, msg.MessageID)
		s.renderFreshMenu(ctx, chatID, 0, s.buildPersonalDigestScreen(ctx))
	case "/settings":
		s.deleteCommandMessage(ctx, chatID, msg.MessageID)
		s.renderFreshMenu(ctx, chatID, 0, s.buildSettingsScreen(ctx, chatID))
	case "/link":
		s.deleteCommandMessage(ctx, chatID, msg.MessageID)
		if len(fields) < 2 {
			s.renderFreshMenu(ctx, chatID, 0, s.buildLinkHelpScreen())
			return
		}
		s.renderFreshMenu(ctx, chatID, 0, s.buildLinkCodeScreen(ctx, chatID, fields[1]))
	default:
		// В Single-Message UI переносим единственное главное меню вниз, удаляя предыдущее.
		s.renderFreshMenu(ctx, chatID, 0, s.buildWelcomeScreen(firstName))
	}
}

func (s *TelegramService) handleCallback(ctx context.Context, cb *telegram.CallbackQuery) {
	if cb.Message == nil {
		_ = s.client.AnswerCallbackQuery(ctx, cb.ID, "")
		return
	}
	if cb.Message.Chat.Type != "" && cb.Message.Chat.Type != "private" {
		_ = s.client.AnswerCallbackQuery(ctx, cb.ID, "")
		return
	}

	chatID := cb.Message.Chat.ID
	msgID := cb.Message.MessageID
	data := strings.TrimSpace(cb.Data)
	firstName := cb.From.FirstName

	logger.Info("telegram callback", "chat_id", chatID, "message_id", msgID, "data", data)

	_ = s.repo.UpsertSubscriber(ctx, &model.TelegramSubscriber{
		ChatID:    chatID,
		Username:  cb.From.Username,
		FirstName: firstName,
		MinLevel:  model.MatchLevelRegular,
		IsActive:  true,
	})

	// Кнопки с префиксом "push:" приходят из уведомлений/дайджестов:
	// само уведомление оставляем нетронутым в истории чата, а единое меню открываем ниже.
	fromPush := strings.HasPrefix(data, "push:")
	action := data
	if fromPush {
		action = "menu:" + strings.TrimPrefix(data, "push:")
	}

	toast := ""
	var screen *botScreen

	switch {
	case action == "menu:home":
		sc := s.buildWelcomeScreen(firstName)
		screen = &sc
	case action == "menu:upcoming":
		sc := s.buildUpcomingScreen(ctx)
		screen = &sc
	case action == "menu:history":
		sc := s.buildHistoryScreen(ctx)
		screen = &sc
	case action == "menu:news":
		sc := s.buildLatestNewsScreen(ctx)
		screen = &sc
	case action == "menu:digest":
		sc := s.buildPersonalDigestScreen(ctx)
		screen = &sc
	case action == "menu:settings":
		sc := s.buildSettingsScreen(ctx, chatID)
		screen = &sc
	case action == "menu:link":
		sc := s.buildLinkHelpScreen()
		screen = &sc
	case strings.HasPrefix(action, "hist:"):
		idStr := strings.TrimPrefix(action, "hist:")
		if id, err := strconv.ParseUint(idStr, 10, 64); err == nil {
			sc := s.buildHistoryMatchDetailScreen(ctx, uint(id))
			screen = &sc
		}
	case strings.HasPrefix(action, "set_level:"):
		lvlStr := strings.TrimPrefix(action, "set_level:")
		if lvl, err := strconv.Atoi(lvlStr); err == nil && model.IsValidMatchLevel(lvl) {
			_ = s.repo.UpdateSubscriberMinLevel(ctx, chatID, lvl)
			if lvl == model.MatchLevelDerby {
				toast = "Фильтр обновлён: только Level 3"
			} else {
				toast = fmt.Sprintf("Фильтр обновлён: Level %d+", lvl)
			}
			sc := s.buildSettingsScreen(ctx, chatID)
			screen = &sc
		}
	case action == "toggle_active":
		if sub, err := s.repo.GetSubscriberByChatID(ctx, chatID); err == nil && sub != nil {
			nextActive := !sub.IsActive
			_ = s.repo.UpdateSubscriberActive(ctx, chatID, nextActive)
			if nextActive {
				toast = "🔔 Уведомления включены"
			} else {
				toast = "🔕 Уведомления на паузе"
			}
		}
		sc := s.buildSettingsScreen(ctx, chatID)
		screen = &sc
	}

	_ = s.client.AnswerCallbackQuery(ctx, cb.ID, toast)
	if screen == nil {
		return
	}

	if fromPush {
		s.renderFreshMenu(ctx, chatID, 0, *screen)
		return
	}
	s.renderInPlace(ctx, chatID, msgID, *screen)
}

// ─────────────────────────── Single-Message UI рендеринг ───────────────────────────

type botScreen struct {
	photoSlot string
	caption   string
	markup    *telegram.InlineKeyboardMarkup
}

// renderInPlace обновляет текущее сообщение-меню на месте без отправки новых сообщений.
// Если Telegram не позволяет отредактировать сообщение (удалено, старше 48ч, другой тип),
// безопасно пересоздаёт единое окно меню и сохраняет его message_id.
func (s *TelegramService) renderInPlace(ctx context.Context, chatID int64, targetMsgID int64, screen botScreen) {
	if targetMsgID <= 0 {
		s.renderFreshMenu(ctx, chatID, 0, screen)
		return
	}

	if err := s.client.EditMessagePhoto(ctx, chatID, targetMsgID, screen.photoSlot, screen.caption, screen.markup); err == nil {
		s.syncMenuMessageID(ctx, chatID, targetMsgID)
		return
	} else {
		logger.Warn("не удалось отредактировать меню-сообщение на месте, пересоздаём экран",
			"chat_id", chatID, "message_id", targetMsgID, "slot", screen.photoSlot, "error", err)
	}

	s.renderFreshMenu(ctx, chatID, targetMsgID, screen)
}

// renderFreshMenu отправляет свежее единое меню-окно внизу чата, удаляет предыдущее
// меню (если было) и сохраняет новый menu_message_id.
func (s *TelegramService) renderFreshMenu(ctx context.Context, chatID int64, extraOldMsgID int64, screen botScreen) {
	var prevMenuID int64
	if s.repo != nil {
		if sub, err := s.repo.GetSubscriberByChatID(ctx, chatID); err == nil && sub != nil {
			prevMenuID = sub.MenuMessageID
		}
	}

	newID, err := s.client.SendPhoto(ctx, chatID, screen.photoSlot, screen.caption, screen.markup)
	if err != nil {
		logger.Warn("ошибка отправки меню-сообщения Telegram",
			"chat_id", chatID, "slot", screen.photoSlot, "error", err)
		return
	}

	if prevMenuID > 0 && prevMenuID != newID {
		_ = s.client.DeleteMessage(ctx, chatID, prevMenuID)
	}
	if extraOldMsgID > 0 && extraOldMsgID != newID && extraOldMsgID != prevMenuID {
		_ = s.client.DeleteMessage(ctx, chatID, extraOldMsgID)
	}
	if newID > 0 && s.repo != nil {
		_ = s.repo.UpdateSubscriberMenuMessageID(ctx, chatID, newID)
	}
}

func (s *TelegramService) syncMenuMessageID(ctx context.Context, chatID int64, currentMsgID int64) {
	if s.repo == nil || currentMsgID <= 0 {
		return
	}
	sub, err := s.repo.GetSubscriberByChatID(ctx, chatID)
	if err != nil || sub == nil {
		return
	}
	if sub.MenuMessageID > 0 && sub.MenuMessageID != currentMsgID {
		_ = s.client.DeleteMessage(ctx, chatID, sub.MenuMessageID)
	}
	if sub.MenuMessageID != currentMsgID {
		_ = s.repo.UpdateSubscriberMenuMessageID(ctx, chatID, currentMsgID)
	}
}

func (s *TelegramService) deleteCommandMessage(ctx context.Context, chatID int64, messageID int64) {
	if messageID <= 0 {
		return
	}
	_ = s.client.DeleteMessage(ctx, chatID, messageID)
}

// ─────────────────────────── Экраны бота (все с фото + кнопками) ───────────────────────────

func (s *TelegramService) buildWelcomeScreen(firstName string) botScreen {
	greeting := "Привет"
	if strings.TrimSpace(firstName) != "" {
		greeting = "Привет, " + html.EscapeString(firstName)
	}

	caption := fmt.Sprintf(
		"<b>%s! Добро пожаловать в FootballStatistics — АПЛ 🏴󠁧󠁢󠁥󠁮󠁧󠁿</b>\n\n"+
			"Я уведомляю о главных событиях Английской Премьер-лиги по уровням важности:\n"+
			"• 🔥🔥🔥 <b>Level 3</b> — Дерби и суперматчи АПЛ\n"+
			"• ⚡⚡ <b>Level 2</b> — Центральные матчи тура\n"+
			"• ⚽ <b>Level 1</b> — Рядовые матчи тура\n\n"+
			"📜 Прошедшие матчи и архивные прогнозы можно изучать прямо здесь.\n"+
			"🤖 А как только аналитик и ИИ подготовят <b>свежий прогноз</b> — я сразу пришлю сигнал со ссылкой на сайт!",
		greeting,
	)

	return botScreen{
		photoSlot: "welcome",
		caption:   caption,
		markup:    s.mainMenuMarkup(),
	}
}

func (s *TelegramService) buildUpcomingScreen(ctx context.Context) botScreen {
	items, _, err := s.matches.List(ctx, repository.MatchQuery{
		ListOptions:    repository.ListOptions{Limit: 10, Offset: 0},
		OnlyUpcoming:   true,
		SortByPriority: true,
	})
	if err != nil {
		return botScreen{
			photoSlot: "upcoming",
			caption:   "<b>📅 Ближайшие матчи АПЛ</b>\n\nНе удалось загрузить расписание матчей АПЛ. Попробуйте позже.",
			markup:    s.backToMenuMarkup(),
		}
	}

	if len(items) == 0 {
		caption := "<b>📅 Ближайшие матчи АПЛ</b>\n\nПока запланированных матчей нет. Как только оператор добавит новое событие на сайте, оно сразу появится здесь!"
		return botScreen{
			photoSlot: "upcoming",
			caption:   caption,
			markup:    s.buildSiteAndMenuMarkup("/predict", "📊 Переходи на сайт"),
		}
	}

	var b strings.Builder
	b.WriteString("<b>📅 Ближайшие матчи АПЛ (по приоритету)</b>\n\n")
	for _, m := range items {
		lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
		b.WriteString(fmt.Sprintf("%s <b>%s — %s</b>\n",
			model.MatchLevelEmoji(lvl), html.EscapeString(m.HomeTeam), html.EscapeString(m.AwayTeam)))
		if strings.TrimSpace(m.EventLabel) != "" {
			b.WriteString(fmt.Sprintf("   🏷 %s\n", html.EscapeString(m.EventLabel)))
		}
		status := "⏳ Аналитик готовит прогноз"
		if m.Prediction != nil {
			status = "✅ <b>Прогноз готов — смотрите на сайте!</b>"
		}
		b.WriteString(fmt.Sprintf("   🕒 %s · Level %d\n   %s\n\n",
			s.formatDate(m.MatchDate), lvl, status))
	}
	b.WriteString(s.siteHintText("/predict", "Переходи на сайт"))

	return botScreen{
		photoSlot: "upcoming",
		caption:   b.String(),
		markup:    s.buildSiteAndMenuMarkup("/predict", "📊 Переходи на сайт"),
	}
}

func (s *TelegramService) buildHistoryScreen(ctx context.Context) botScreen {
	items, _, err := s.matches.List(ctx, repository.MatchQuery{
		ListOptions:    repository.ListOptions{Limit: 8, Offset: 0},
		OnlyFinished:   true,
		SortByPriority: true,
	})
	if err != nil {
		return botScreen{
			photoSlot: "history",
			caption:   "<b>📜 История матчей и прогнозов АПЛ</b>\n\nНе удалось загрузить историю матчей АПЛ.",
			markup:    s.backToMenuMarkup(),
		}
	}

	if len(items) == 0 {
		caption := "<b>📜 История матчей и прогнозов АПЛ</b>\n\nПрошедших матчей пока нет. После завершения ближайших туров здесь появится полный архив событий и прогнозов ИИ."
		return botScreen{
			photoSlot: "history",
			caption:   caption,
			markup:    s.backToMenuMarkup(),
		}
	}

	var b strings.Builder
	b.WriteString("<b>📜 История матчей и прогнозов АПЛ</b>\n")
	b.WriteString("Выберите прошедший матч ниже, чтобы посмотреть архивный прогноз ИИ прямо в боте:\n\n")

	rows := make([][]telegram.InlineKeyboardButton, 0, len(items)+1)
	for _, m := range items {
		lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
		predIcon := "—"
		if m.Prediction != nil {
			predIcon = "🤖 прогноз есть"
		}
		b.WriteString(fmt.Sprintf("%s <b>%s — %s</b> (%s) · %s\n",
			model.MatchLevelEmoji(lvl),
			html.EscapeString(m.HomeTeam),
			html.EscapeString(m.AwayTeam),
			s.formatShortDate(m.MatchDate),
			predIcon,
		))
		btnLabel := fmt.Sprintf("%s %s — %s (%s)",
			model.MatchLevelEmoji(lvl), m.HomeTeam, m.AwayTeam, s.formatShortDate(m.MatchDate))
		rows = append(rows, []telegram.InlineKeyboardButton{
			{Text: truncateButton(btnLabel), CallbackData: fmt.Sprintf("hist:%d", m.ID)},
		})
	}
	rows = append(rows, []telegram.InlineKeyboardButton{
		{Text: "🏠 Главное меню", CallbackData: "menu:home"},
	})

	return botScreen{
		photoSlot: "history",
		caption:   b.String(),
		markup:    &telegram.InlineKeyboardMarkup{InlineKeyboard: rows},
	}
}

func (s *TelegramService) buildHistoryMatchDetailScreen(ctx context.Context, matchID uint) botScreen {
	m, err := s.matches.GetByID(ctx, matchID)
	if err != nil {
		return botScreen{
			photoSlot: "history",
			caption:   "<b>📜 Карточка матча</b>\n\nЭтот матч больше не найден (возможно, он был удалён на сайте).",
			markup: &telegram.InlineKeyboardMarkup{
				InlineKeyboard: [][]telegram.InlineKeyboardButton{
					{
						{Text: "⬅️ К истории матчей", CallbackData: "menu:history"},
						{Text: "🏠 Меню", CallbackData: "menu:home"},
					},
				},
			},
		}
	}

	lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
	var b strings.Builder
	b.WriteString(fmt.Sprintf("%s <b>%s — %s</b>\n",
		model.MatchLevelEmoji(lvl), html.EscapeString(m.HomeTeam), html.EscapeString(m.AwayTeam)))
	b.WriteString(fmt.Sprintf("🏆 АПЛ · %s\n", model.MatchLevelName(lvl)))
	if strings.TrimSpace(m.EventLabel) != "" {
		b.WriteString(fmt.Sprintf("🏷 %s\n", html.EscapeString(m.EventLabel)))
	}
	b.WriteString(fmt.Sprintf("🕒 Дата: %s\n\n", s.formatDate(m.MatchDate)))

	// Бизнес-логика: если матч ещё не прошёл, актуальный прогноз смотрим только на сайте!
	if !m.MatchDate.Before(s.now()) {
		if m.Prediction != nil {
			b.WriteString("🤖 <b>Актуальный прогноз ИИ уже готов!</b>\n")
			b.WriteString(s.siteHintText("/predict", "Переходи на сайт"))
		} else {
			b.WriteString("⏳ Матч ещё не начался, аналитик готовит прогноз.")
		}
		return botScreen{
			photoSlot: photoSlotForLevel(lvl),
			caption:   b.String(),
			markup:    s.buildSiteAndMenuMarkup("/predict", "📊 Переходи на сайт"),
		}
	}

	// Прошедший матч — показываем полный архивный прогноз прямо в боте!
	if m.Prediction == nil {
		b.WriteString("ℹ️ Для этого прошедшего матча прогноз ИИ не рассчитывался.")
	} else {
		p := m.Prediction
		hw := int(p.HomeWinProb + 0.5)
		dw := int(p.DrawProb + 0.5)
		aw := int(p.AwayWinProb + 0.5)
		b.WriteString("<b>🤖 Архивный прогноз ИИ:</b>\n")
		b.WriteString(fmt.Sprintf("🏠 Победа %s: <b>%d%%</b>\n", html.EscapeString(m.HomeTeam), hw))
		b.WriteString(fmt.Sprintf("🤝 Ничья: <b>%d%%</b>\n", dw))
		b.WriteString(fmt.Sprintf("✈️ Победа %s: <b>%d%%</b>\n\n", html.EscapeString(m.AwayTeam), aw))
		b.WriteString(fmt.Sprintf("📌 Вердикт модели: <b>%s</b>\n", verdictText(m.HomeTeam, m.AwayTeam, hw, dw, aw)))
		if strings.TrimSpace(p.ModelVersion) != "" {
			b.WriteString(fmt.Sprintf("⚙️ Версия модели: <code>%s</code>", html.EscapeString(p.ModelVersion)))
		}
	}

	markup := &telegram.InlineKeyboardMarkup{
		InlineKeyboard: [][]telegram.InlineKeyboardButton{
			{
				{Text: "⬅️ К истории матчей", CallbackData: "menu:history"},
				{Text: "🏠 Меню", CallbackData: "menu:home"},
			},
		},
	}
	return botScreen{
		photoSlot: photoSlotForLevel(lvl),
		caption:   b.String(),
		markup:    markup,
	}
}

func (s *TelegramService) buildPersonalDigestScreen(ctx context.Context) botScreen {
	upcoming, _, err := s.matches.List(ctx, repository.MatchQuery{
		ListOptions:    repository.ListOptions{Limit: 100, Offset: 0},
		OnlyUpcoming:   true,
		SortByPriority: true,
	})
	if err != nil {
		return botScreen{
			photoSlot: "digest",
			caption:   "<b>🔥 Дайджест АПЛ</b>\n\nНе удалось собрать дайджест АПЛ. Попробуйте позже.",
			markup:    s.backToMenuMarkup(),
		}
	}

	selected, topLevel := SelectDigestMatches(upcoming, s.now())
	if len(selected) == 0 {
		caption := "<b>🔥 Дайджест АПЛ</b>\n\nПредстоящих матчей АПЛ пока нет. Подписка активна — как только появится громкий матч, я сразу напишу!"
		return botScreen{
			photoSlot: "digest",
			caption:   caption,
			markup:    s.backToMenuMarkup(),
		}
	}

	caption := s.formatDigestCaption(selected, topLevel)
	return botScreen{
		photoSlot: photoSlotForLevel(topLevel),
		caption:   caption,
		markup:    s.buildSiteAndMenuMarkup("/predict", "📊 Открыть прогнозы на сайте"),
	}
}

func (s *TelegramService) buildLatestNewsScreen(ctx context.Context) botScreen {
	if s.news == nil {
		return botScreen{
			photoSlot: "digest",
			caption:   "<b>📰 Новости АПЛ</b>\n\nНовостной агрегатор АПЛ временно недоступен.",
			markup:    s.backToMenuMarkup(),
		}
	}

	items, _, err := s.news.List(ctx, repository.NewsQuery{
		ListOptions: repository.ListOptions{Limit: 5, Offset: 0},
	})
	if err != nil {
		return botScreen{
			photoSlot: "digest",
			caption:   "<b>📰 Новости АПЛ</b>\n\nНе удалось загрузить ленту новостей АПЛ. Попробуйте позже.",
			markup:    s.backToMenuMarkup(),
		}
	}
	if len(items) == 0 {
		caption := "<b>📰 Новости АПЛ</b>\n\nСвежих публикаций пока нет — фоновый RSS-агрегатор скоро обновит ленту.\n\n" +
			s.siteHintText("/news", "Переходи на сайт")
		return botScreen{
			photoSlot: "digest",
			caption:   caption,
			markup:    s.buildSiteAndMenuMarkup("/news", "📰 Открыть новости АПЛ"),
		}
	}

	caption := s.formatNewsListCaption("📰 Свежие новости АПЛ", items, len(items))
	markup := s.buildSiteAndMenuMarkup("/news", "📰 Все новости на сайте")
	return botScreen{
		photoSlot: "digest",
		caption:   caption,
		markup:    markup,
	}
}

func (s *TelegramService) broadcastNewsBatch(ctx context.Context, items []model.News) (int, error) {
	selected, alertLevel := SelectPriorityNews(items, 5)
	if len(selected) == 0 {
		return 0, nil
	}

	subs, err := s.repo.ListActiveSubscribersForLevel(ctx, alertLevel)
	if err != nil {
		return 0, err
	}
	if len(subs) == 0 {
		return 0, nil
	}

	heading := "📰 Новые события АПЛ"
	if alertLevel >= model.MatchLevelTop {
		heading = "🚨 Важные новости АПЛ (травмы / трансферы)"
	}
	caption := s.formatNewsListCaption(heading, selected, len(items))
	markup := s.buildPushMarkup("/news", "📰 Читать полную ленту на сайте")

	sent := 0
	for _, sub := range subs {
		if _, err := s.client.SendPhoto(ctx, sub.ChatID, "digest", caption, markup); err == nil {
			sent++
		}
	}
	return sent, nil
}

// SelectPriorityNews выбирает до maxItems наиболее важных новых публикаций АПЛ
// и определяет уровень значимости оповещения для фильтра подписчиков:
//   - Level 2 (топ): закреплённые заметки, травмы (injury), дисквалификации (suspension), трансферы (transfer);
//   - Level 1 (базовый): остальные новости туров и общие обзоры.
func SelectPriorityNews(items []model.News, maxItems int) ([]model.News, int) {
	if len(items) == 0 || maxItems <= 0 {
		return nil, model.MatchLevelRegular
	}
	var priority, regular []model.News
	for _, n := range items {
		if isHighPriorityNews(n) {
			priority = append(priority, n)
		} else {
			regular = append(regular, n)
		}
	}

	level := model.MatchLevelRegular
	ordered := make([]model.News, 0, len(items))
	if len(priority) > 0 {
		level = model.MatchLevelTop
		ordered = append(ordered, priority...)
	}
	ordered = append(ordered, regular...)

	if len(ordered) > maxItems {
		ordered = ordered[:maxItems]
	}
	return ordered, level
}

func isHighPriorityNews(n model.News) bool {
	if n.IsPinned {
		return true
	}
	for _, t := range n.Tags {
		switch strings.ToLower(strings.TrimSpace(t)) {
		case "injury", "suspension", "transfer":
			return true
		}
	}
	return false
}

func (s *TelegramService) formatNewsListCaption(heading string, items []model.News, totalCount int) string {
	var b strings.Builder
	b.WriteString(fmt.Sprintf("<b>%s</b>\n\n", html.EscapeString(heading)))
	for _, n := range items {
		prefix := newsTagEmoji(n)
		if n.IsPinned {
			prefix = "📌 " + prefix
		}
		title := truncateButton(n.Title)
		b.WriteString(fmt.Sprintf("%s <b>%s</b>\n", prefix, html.EscapeString(title)))
		meta := html.EscapeString(n.Source)
		if !n.PublishedAt.IsZero() {
			meta += " · " + s.formatShortDate(n.PublishedAt)
		}
		if len(n.Teams) > 0 {
			meta += " · " + html.EscapeString(strings.Join(n.Teams, ", "))
		}
		b.WriteString(fmt.Sprintf("<i>%s</i>\n\n", meta))
	}
	if totalCount > len(items) {
		b.WriteString(fmt.Sprintf("…и ещё %d материалов в новостной ленте АПЛ.\n\n", totalCount-len(items)))
	}
	b.WriteString(s.siteHintText("/news", "Переходи на сайт"))
	return b.String()
}

func newsTagEmoji(n model.News) string {
	for _, t := range n.Tags {
		switch strings.ToLower(strings.TrimSpace(t)) {
		case "injury":
			return "🚑"
		case "suspension":
			return "🟥"
		case "transfer":
			return "🔁"
		case "match":
			return "⚽"
		}
	}
	return "📰"
}

func (s *TelegramService) buildSettingsScreen(ctx context.Context, chatID int64) botScreen {
	sub, err := s.repo.GetSubscriberByChatID(ctx, chatID)
	minLevel := model.MatchLevelRegular
	isActive := true
	linked := false
	if err == nil && sub != nil {
		minLevel = model.NormalizeMatchLevel(sub.MinLevel)
		isActive = sub.IsActive
		linked = sub.UserID != nil
	}

	stateText := "🔔 Включены"
	toggleBtn := "🔕 Поставить на паузу"
	if !isActive {
		stateText = "🔕 На паузе"
		toggleBtn = "🔔 Включить уведомления"
	}
	linkText := "Не привязан"
	if linked {
		linkText = "✅ Привязан к сайту"
	}

	caption := fmt.Sprintf(
		"<b>⚙️ Настройки уведомлений АПЛ</b>\n\n"+
			"Статус рассылки: <b>%s</b>\n"+
			"Минимальный уровень: <b>%s</b>\n"+
			"Аккаунт сайта: <b>%s</b>\n\n"+
			"Выберите, какие матчи АПЛ вы хотите получать в уведомлениях:",
		stateText, model.MatchLevelName(minLevel), linkText,
	)

	mark := func(lvl int, label string) string {
		if minLevel == lvl {
			return "✅ " + label
		}
		return label
	}

	markup := &telegram.InlineKeyboardMarkup{
		InlineKeyboard: [][]telegram.InlineKeyboardButton{
			{{Text: mark(1, "⚽ Level 1+ (все матчи АПЛ)"), CallbackData: "set_level:1"}},
			{{Text: mark(2, "⚡ Level 2+ (топ-матчи и дерби)"), CallbackData: "set_level:2"}},
			{{Text: mark(3, "🔥 Только Level 3 (дерби и суперматчи)"), CallbackData: "set_level:3"}},
			{{Text: toggleBtn, CallbackData: "toggle_active"}},
			{{Text: "🏠 Главное меню", CallbackData: "menu:home"}},
		},
	}

	return botScreen{
		photoSlot: "settings",
		caption:   caption,
		markup:    markup,
	}
}

func (s *TelegramService) buildLinkHelpScreen() botScreen {
	caption := fmt.Sprintf(
		"<b>🔗 Привязка аккаунта FootballStatistics</b>\n\n"+
			"1. Откройте %s.\n"+
			"2. Нажмите «Подключить Telegram» и скопируйте одноразовый код.\n"+
			"3. Отправьте сюда команду <code>/link ВАШ_КОД</code> (или просто перейдите по ссылке с сайта).",
		s.inlineLinkHTML("/dashboard", "панель управления на сайте"),
	)
	return botScreen{
		photoSlot: "settings",
		caption:   caption,
		markup: &telegram.InlineKeyboardMarkup{
			InlineKeyboard: [][]telegram.InlineKeyboardButton{
				{
					{Text: "⚙️ Настройки", CallbackData: "menu:settings"},
					{Text: "🏠 Главное меню", CallbackData: "menu:home"},
				},
			},
		},
	}
}

func (s *TelegramService) buildLinkCodeScreen(ctx context.Context, chatID int64, rawCode string) botScreen {
	code := strings.ToUpper(strings.TrimSpace(rawCode))
	tok, err := s.repo.ConsumeLinkToken(ctx, code, s.now())
	if err != nil {
		msg := "❌ Код привязки не найден, уже использован или истёк. Сгенерируйте новый код в панели управления на сайте."
		return botScreen{
			photoSlot: "settings",
			caption:   msg,
			markup:    s.mainMenuMarkup(),
		}
	}

	if err := s.repo.LinkSubscriberToUser(ctx, chatID, tok.UserID); err != nil {
		return botScreen{
			photoSlot: "settings",
			caption:   "Не удалось привязать аккаунт. Попробуйте снова.",
			markup:    s.mainMenuMarkup(),
		}
	}

	if s.audit != nil {
		_ = s.audit.Log(ctx, AuditEntry{
			Actor:    dto.Actor{ID: tok.UserID, Username: fmt.Sprintf("tg:%d", chatID)},
			Action:   ActionTelegramLink,
			Entity:   EntityTelegram,
			EntityID: tok.UserID,
			Detail:   fmt.Sprintf("chat_id=%d", chatID),
			Success:  true,
		})
	}

	caption := "✅ <b>Аккаунт FootballStatistics успешно привязан!</b>\n\nТеперь ваши настройки уведомлений АПЛ синхронизированы с профилем на сайте."
	return botScreen{
		photoSlot: "welcome",
		caption:   caption,
		markup:    s.mainMenuMarkup(),
	}
}

// ─────────────────────────── Массовые рассылки ───────────────────────────

func (s *TelegramService) broadcastMatchAnnouncement(
	ctx context.Context,
	match *model.Match,
	eventType string,
	force bool,
) (dto.TelegramBroadcastResponse, error) {
	lvl := model.NormalizeMatchLevel(match.ImportanceLevel)
	subs, err := s.repo.ListActiveSubscribersForLevel(ctx, lvl)
	if err != nil {
		return dto.TelegramBroadcastResponse{}, err
	}

	resp := dto.TelegramBroadcastResponse{
		EventType:       eventType,
		SelectedLevel:   lvl,
		MatchesIncluded: 1,
		Subscribers:     len(subs),
	}
	if len(subs) == 0 {
		resp.Message = "Нет активных подписчиков Telegram для этого уровня матча."
		return resp, nil
	}

	caption := s.formatMatchAnnouncementCaption(match)
	photoSlot := photoSlotForLevel(lvl)
	markup := s.buildPushMarkup("/predict", "📊 Перейти к матчу на сайте")

	for _, sub := range subs {
		if !force {
			alreadySent, err := s.repo.HasNotification(ctx, match.ID, sub.ChatID, eventType, time.Time{})
			if err == nil && alreadySent {
				continue
			}
		}
		_, err := s.client.SendPhoto(ctx, sub.ChatID, photoSlot, caption, markup)
		s.recordNotification(ctx, match.ID, sub.ChatID, eventType, err)
		if err != nil {
			resp.Failed++
		} else {
			resp.Sent++
		}
	}

	resp.Message = fmt.Sprintf("Анонс матча %s — %s отправлен %d из %d подписчикам.",
		match.HomeTeam, match.AwayTeam, resp.Sent, resp.Subscribers)
	return resp, nil
}

func (s *TelegramService) broadcastPredictionReady(
	ctx context.Context,
	match *model.Match,
	prediction *model.Prediction,
) (dto.TelegramBroadcastResponse, error) {
	lvl := model.NormalizeMatchLevel(match.ImportanceLevel)
	subs, err := s.repo.ListActiveSubscribersForLevel(ctx, lvl)
	if err != nil {
		return dto.TelegramBroadcastResponse{}, err
	}

	resp := dto.TelegramBroadcastResponse{
		EventType:       model.NotifyPredictionReady,
		SelectedLevel:   lvl,
		MatchesIncluded: 1,
		Subscribers:     len(subs),
	}
	if len(subs) == 0 {
		return resp, nil
	}

	caption := s.formatPredictionReadyCaption(match, prediction)
	markup := s.buildPushMarkup("/predict", "📊 Смотреть прогноз на сайте")

	for _, sub := range subs {
		alreadySent, err := s.repo.HasNotification(ctx, match.ID, sub.ChatID, model.NotifyPredictionReady, time.Time{})
		if err == nil && alreadySent {
			continue
		}
		_, err = s.client.SendPhoto(ctx, sub.ChatID, "prediction_ready", caption, markup)
		s.recordNotification(ctx, match.ID, sub.ChatID, model.NotifyPredictionReady, err)
		if err != nil {
			resp.Failed++
		} else {
			resp.Sent++
		}
	}
	return resp, nil
}

func (s *TelegramService) recordNotification(ctx context.Context, matchID uint, chatID int64, eventType string, sendErr error) {
	if s.repo == nil {
		return
	}
	entry := &model.NotificationLog{
		MatchID:   matchID,
		ChatID:    chatID,
		EventType: eventType,
		SentAt:    s.now(),
		Success:   sendErr == nil,
	}
	if sendErr != nil {
		entry.ErrorText = truncate(sendErr.Error(), 255)
	}
	_ = s.repo.LogNotification(ctx, entry)
}

// ─────────────────────────── Форматирование сообщений и кнопок ───────────────────────────

func (s *TelegramService) formatMatchAnnouncementCaption(m *model.Match) string {
	lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
	header := "⚽ <b>Новое событие АПЛ!</b>"
	if lvl == model.MatchLevelDerby {
		header = "🔥🔥🔥 <b>ГЛАВНОЕ СОБЫТИЕ АПЛ — LEVEL 3!</b>"
	} else if lvl == model.MatchLevelTop {
		header = "⚡⚡ <b>ЦЕНТРАЛЬНЫЙ МАТЧ ТУРА АПЛ — LEVEL 2!</b>"
	}

	var b strings.Builder
	b.WriteString(header + "\n\n")
	b.WriteString(fmt.Sprintf("🏟 <b>%s — %s</b>\n", html.EscapeString(m.HomeTeam), html.EscapeString(m.AwayTeam)))
	if strings.TrimSpace(m.EventLabel) != "" {
		b.WriteString(fmt.Sprintf("🏷 <i>%s</i>\n", html.EscapeString(m.EventLabel)))
	}
	b.WriteString(fmt.Sprintf("🕒 %s\n\n", s.formatDate(m.MatchDate)))
	if m.Prediction != nil {
		b.WriteString("🤖 Прогноз ИИ уже опубликован — заходите изучить вероятности и разбор составов!\n")
	} else {
		b.WriteString("⏳ Аналитик уже готовит предматчевый разбор. Как только прогноз ИИ будет готов — я сразу пришлю уведомление!\n")
	}
	b.WriteString("\n" + s.siteHintText("/predict", "Переходи на сайт"))
	return b.String()
}

func (s *TelegramService) formatDigestCaption(matches []model.Match, topLevel int) string {
	var header string
	switch topLevel {
	case model.MatchLevelDerby:
		header = "🔥🔥🔥 <b>ГЛАВНЫЙ ДАЙДЖЕСТ АПЛ — ДЕРБИ И СУПЕРМАТЧИ!</b>"
	case model.MatchLevelTop:
		header = "⚡⚡ <b>ДАЙДЖЕСТ АПЛ — ЦЕНТРАЛЬНЫЕ МАТЧИ ТУРА</b>"
	default:
		header = "⚽ <b>ДАЙДЖЕСТ АПЛ — БЛИЖАЙШИЕ МАТЧИ ТУРА</b>"
	}

	var b strings.Builder
	b.WriteString(header + "\n\n")
	for _, m := range matches {
		b.WriteString(fmt.Sprintf("🏟 <b>%s — %s</b>\n", html.EscapeString(m.HomeTeam), html.EscapeString(m.AwayTeam)))
		if strings.TrimSpace(m.EventLabel) != "" {
			b.WriteString(fmt.Sprintf("   🏷 <i>%s</i>\n", html.EscapeString(m.EventLabel)))
		}
		status := "⏳ Ожидаем прогноз аналитика"
		if m.Prediction != nil {
			status = "✅ Прогноз ИИ готов!"
		}
		b.WriteString(fmt.Sprintf("   🕒 %s\n   %s\n\n", s.formatDate(m.MatchDate), status))
	}
	b.WriteString(s.siteHintText("/predict", "Переходи на сайт"))
	return b.String()
}

func (s *TelegramService) formatPredictionReadyCaption(m *model.Match, p *model.Prediction) string {
	lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
	var b strings.Builder
	b.WriteString("🤖 <b>ПРОГНОЗ ИИ ГОТОВ!</b>\n\n")
	b.WriteString(fmt.Sprintf("%s <b>%s — %s</b>\n",
		model.MatchLevelEmoji(lvl), html.EscapeString(m.HomeTeam), html.EscapeString(m.AwayTeam)))
	b.WriteString(fmt.Sprintf("🏆 Английская Премьер-лига · Level %d\n", lvl))
	if strings.TrimSpace(m.EventLabel) != "" {
		b.WriteString(fmt.Sprintf("🏷 <i>%s</i>\n", html.EscapeString(m.EventLabel)))
	}
	b.WriteString(fmt.Sprintf("🕒 Матч: %s\n", s.formatDate(m.MatchDate)))
	if p != nil && strings.TrimSpace(p.ModelVersion) != "" {
		b.WriteString(fmt.Sprintf("⚙️ Модель: <code>%s</code>\n", html.EscapeString(p.ModelVersion)))
	}
	b.WriteString("\n📊 Аналитик провёл предматчевый разбор и загрузил свежий прогноз. Вероятности исходов и разбор составов уже ждут тебя!\n\n")
	b.WriteString(s.siteHintText("/predict", "Переходи на сайт"))
	return b.String()
}

func (s *TelegramService) formatKickoffCaption(m *model.Match) string {
	lvl := model.NormalizeMatchLevel(m.ImportanceLevel)
	var b strings.Builder
	b.WriteString("🏟 <b>МАТЧ НАЧИНАЕТСЯ — СТАРТОВЫЙ СВИСТОК!</b>\n\n")
	b.WriteString(fmt.Sprintf("%s <b>%s — %s</b>\n",
		model.MatchLevelEmoji(lvl), html.EscapeString(m.HomeTeam), html.EscapeString(m.AwayTeam)))
	b.WriteString(fmt.Sprintf("🏆 Английская Премьер-лига · Level %d\n", lvl))
	if strings.TrimSpace(m.EventLabel) != "" {
		b.WriteString(fmt.Sprintf("🏷 <i>%s</i>\n", html.EscapeString(m.EventLabel)))
	}
	b.WriteString(fmt.Sprintf("🕒 Начало: %s\n\n", s.formatDate(m.MatchDate)))
	if m.Prediction != nil {
		b.WriteString("🍿 Присаживайтесь поудобнее, включайте трансляцию и успейте заглянуть на наш AI-прогноз перед первым голом!\n\n")
	} else {
		b.WriteString("🍿 Присаживайтесь поудобнее, включайте трансляцию и следите за матчем вместе с FootballStatistics!\n\n")
	}
	b.WriteString(s.siteHintText("/predict", "Переходи на сайт"))
	return b.String()
}

func (s *TelegramService) mainMenuMarkup() *telegram.InlineKeyboardMarkup {
	return &telegram.InlineKeyboardMarkup{
		InlineKeyboard: [][]telegram.InlineKeyboardButton{
			{
				{Text: "📅 Ближайшие матчи АПЛ", CallbackData: "menu:upcoming"},
				{Text: "📰 Новости АПЛ", CallbackData: "menu:news"},
			},
			{
				{Text: "📜 История и прогнозы", CallbackData: "menu:history"},
				{Text: "🔥 Дайджест", CallbackData: "menu:digest"},
			},
			{
				{Text: "⚙️ Фильтр уровней", CallbackData: "menu:settings"},
				{Text: "🔗 Привязать сайт", CallbackData: "menu:link"},
			},
		},
	}
}

func (s *TelegramService) backToMenuMarkup() *telegram.InlineKeyboardMarkup {
	return &telegram.InlineKeyboardMarkup{
		InlineKeyboard: [][]telegram.InlineKeyboardButton{
			{{Text: "🏠 Главное меню", CallbackData: "menu:home"}},
		},
	}
}

func (s *TelegramService) buildSiteAndMenuMarkup(path string, siteButtonText string) *telegram.InlineKeyboardMarkup {
	rows := make([][]telegram.InlineKeyboardButton, 0, 3)
	if publicURL := s.publicButtonURL(path); publicURL != "" {
		rows = append(rows, []telegram.InlineKeyboardButton{
			{Text: siteButtonText, URL: publicURL},
		})
	}
	rows = append(rows,
		[]telegram.InlineKeyboardButton{
			{Text: "📅 Ближайшие матчи", CallbackData: "menu:upcoming"},
			{Text: "📜 История", CallbackData: "menu:history"},
		},
		[]telegram.InlineKeyboardButton{
			{Text: "⚙️ Фильтр уровней", CallbackData: "menu:settings"},
			{Text: "🏠 Меню", CallbackData: "menu:home"},
		},
	)
	return &telegram.InlineKeyboardMarkup{InlineKeyboard: rows}
}

// buildPushMarkup формирует кнопки под push-уведомлениями и дайджестами.
// Префикс "push:" гарантирует, что нажатие откроет единое меню-окно ниже,
// оставив само уведомление о событии или прогнозе нетронутым в истории чата.
func (s *TelegramService) buildPushMarkup(path string, siteButtonText string) *telegram.InlineKeyboardMarkup {
	rows := make([][]telegram.InlineKeyboardButton, 0, 3)
	if publicURL := s.publicButtonURL(path); publicURL != "" {
		rows = append(rows, []telegram.InlineKeyboardButton{
			{Text: siteButtonText, URL: publicURL},
		})
	}
	rows = append(rows,
		[]telegram.InlineKeyboardButton{
			{Text: "📅 Ближайшие матчи", CallbackData: "push:upcoming"},
			{Text: "📜 История", CallbackData: "push:history"},
		},
		[]telegram.InlineKeyboardButton{
			{Text: "⚙️ Фильтр уровней", CallbackData: "push:settings"},
			{Text: "🏠 Меню", CallbackData: "push:home"},
		},
	)
	return &telegram.InlineKeyboardMarkup{InlineKeyboard: rows}
}

// publicButtonURL возвращает URL для inline-кнопки Telegram, только если это публичный HTTPS-адрес.
// Telegram Bot API отклоняет http://localhost в inline-кнопках с ошибкой 400.
func (s *TelegramService) publicButtonURL(path string) string {
	base := strings.TrimRight(strings.TrimSpace(s.cfg.PublicWebURL), "/")
	if base == "" {
		return ""
	}
	u, err := url.Parse(base)
	if err != nil {
		return ""
	}
	host := strings.ToLower(u.Hostname())
	if u.Scheme != "https" || host == "" || host == "localhost" || host == "127.0.0.1" {
		return ""
	}
	return base + path
}

// clickableWebURL возвращает URL для HTML-ссылки <a href="...">.
// В Telegram-клиентах ссылки с буквальным хостом "localhost" часто теряют кликабельность,
// поэтому в href заменяем localhost на 127.0.0.1 — визуально пользователь видит только
// чистый текст «Переходи на сайт».
func (s *TelegramService) clickableWebURL(path string) string {
	base := strings.TrimRight(strings.TrimSpace(s.cfg.PublicWebURL), "/")
	if base == "" {
		base = "http://127.0.0.1:8080"
	}
	if u, err := url.Parse(base); err == nil && strings.EqualFold(u.Hostname(), "localhost") {
		port := u.Port()
		if port != "" {
			u.Host = "127.0.0.1:" + port
		} else {
			u.Host = "127.0.0.1"
		}
		base = strings.TrimRight(u.String(), "/")
	}
	return base + path
}

func (s *TelegramService) inlineLinkHTML(path string, label string) string {
	href := s.clickableWebURL(path)
	return fmt.Sprintf(`<a href="%s"><b>%s</b></a>`, html.EscapeString(href), html.EscapeString(label))
}

func (s *TelegramService) siteHintText(path string, label string) string {
	return "👉 " + s.inlineLinkHTML(path, label)
}

func (s *TelegramService) formatDate(t time.Time) string {
	return t.In(s.loc).Format("02.01.2006 15:04 МСК")
}

func (s *TelegramService) formatShortDate(t time.Time) string {
	return t.In(s.loc).Format("02.01")
}

func photoSlotForLevel(level int) string {
	switch model.NormalizeMatchLevel(level) {
	case model.MatchLevelDerby:
		return "level3"
	case model.MatchLevelTop:
		return "level2"
	default:
		return "level1"
	}
}

func verdictText(home, away string, hw, dw, aw int) string {
	switch {
	case hw > dw && hw > aw:
		return "Победа " + html.EscapeString(home)
	case aw > dw && aw > hw:
		return "Победа " + html.EscapeString(away)
	default:
		return "Ничья"
	}
}

func truncateButton(s string) string {
	runes := []rune(s)
	if len(runes) <= 58 {
		return s
	}
	return string(runes[:57]) + "…"
}

// VerifyNotFound helper prevents unused import if errors package is checked.
var _ = stderrors.Is
