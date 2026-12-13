package service

import (
	"context"
	stderrors "errors"
	"fmt"
	"strings"
	"time"

	"BackendFootball/internal/apperrors"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

const (
	defaultMatchNewsLimit = 8
	maxMatchNewsLimit     = 20
	defaultManualSource   = "Редакция"
)

// NewsSyncer описывает контракт RSS-воркера, используемый NewsService для ручной синхронизации.
type NewsSyncer interface {
	FetchAndParse(ctx context.Context) (candidates []model.News, checked int, failedFeeds int)
	SeedFallbackIfEmpty(ctx context.Context) ([]model.News, error)
}

// NewsService — бизнес-логика новостного агрегатора АПЛ.
type NewsService struct {
	news    repository.NewsRepository
	matches repository.MatchRepository
	audit   *AuditService
	tx      repository.TxManager
	syncer  NewsSyncer
	now     func() time.Time
}

// NewNewsService создаёт сервис новостей.
func NewNewsService(
	news repository.NewsRepository,
	matches repository.MatchRepository,
	audit *AuditService,
	tx repository.TxManager,
	syncer NewsSyncer,
) *NewsService {
	return &NewsService{
		news:    news,
		matches: matches,
		audit:   audit,
		tx:      tx,
		syncer:  syncer,
		now:     time.Now,
	}
}

// List возвращает страницу новостей с фильтрами по команде, тегу и поисковому запросу.
func (s *NewsService) List(ctx context.Context, f dto.NewsFilter) (dto.NewsListResponse, error) {
	f.Normalize()

	tag := strings.ToLower(strings.TrimSpace(f.Tag))
	if tag != "" && !AllowedTags[tag] {
		return dto.NewsListResponse{}, apperrors.ErrInvalidInput.WithDetails("недопустимый тег: ожидается injury, suspension, transfer, match или general")
	}

	items, total, err := s.news.List(ctx, repository.NewsQuery{
		ListOptions: repository.ListOptions{Limit: f.Limit, Offset: f.Offset()},
		Team:        NormalizeTeamName(f.Team),
		Tag:         tag,
		Search:      strings.TrimSpace(f.Search),
	})
	if err != nil {
		return dto.NewsListResponse{}, err
	}
	return dto.NewNewsListResponse(items, total, f), nil
}

// Get возвращает новость по идентификатору.
func (s *NewsService) Get(ctx context.Context, id uint) (*model.News, error) {
	item, err := s.news.GetByID(ctx, id)
	if err != nil {
		return nil, mapNewsError(err)
	}
	return item, nil
}

// ListForMatch возвращает последние новости по командам указанного матча.
func (s *NewsService) ListForMatch(ctx context.Context, matchID uint, limit int) ([]model.News, error) {
	match, err := s.matches.GetByID(ctx, matchID)
	if err != nil {
		return nil, mapMatchError(err)
	}

	if limit <= 0 {
		limit = defaultMatchNewsLimit
	}
	if limit > maxMatchNewsLimit {
		limit = maxMatchNewsLimit
	}

	items, err := s.news.ListByTeams(ctx, []string{match.HomeTeam, match.AwayTeam}, limit)
	if err != nil {
		return nil, err
	}
	return items, nil
}

// CreateManual создаёт ручную аналитическую заметку и пишет запись аудита в одной транзакции.
func (s *NewsService) CreateManual(ctx context.Context, req dto.CreateNewsRequest, actor dto.Actor) (*model.News, error) {
	title := strings.TrimSpace(req.Title)
	summary := strings.TrimSpace(req.Summary)
	if title == "" || summary == "" {
		return nil, apperrors.ErrInvalidInput.WithDetails("заголовок и краткое содержание обязательны")
	}

	var linkPtr *string
	if rawURL := strings.TrimSpace(req.URL); rawURL != "" {
		if !isHTTPURL(rawURL) {
			return nil, apperrors.ErrInvalidInput.WithDetails("url должен начинаться с http:// или https://")
		}
		linkPtr = &rawURL
	}

	imageURL := strings.TrimSpace(req.ImageURL)
	if imageURL != "" && !isHTTPURL(imageURL) {
		return nil, apperrors.ErrInvalidInput.WithDetails("image_url должен начинаться с http:// или https://")
	}

	source := strings.TrimSpace(req.Source)
	if source == "" {
		source = defaultManualSource
	}

	publishedAt := s.now().UTC()
	if req.PublishedAt != nil && !req.PublishedAt.IsZero() {
		publishedAt = req.PublishedAt.UTC()
	}

	teams := normalizeTeamList(req.Teams)
	if len(teams) == 0 {
		teams = ExtractTeams(title + " " + summary)
	}

	tags, err := validateAndNormalizeTags(req.Tags)
	if err != nil {
		return nil, err
	}
	if len(tags) == 0 {
		tags = ExtractTags(title + " " + summary)
	}

	var createdBy *uint
	if actor.ID > 0 {
		uid := actor.ID
		createdBy = &uid
	}

	item := &model.News{
		Title:       title,
		Summary:     summary,
		URL:         linkPtr,
		ImageURL:    imageURL,
		Source:      truncateRunes(source, 100),
		PublishedAt: publishedAt,
		Teams:       model.StringSlice(teams),
		Tags:        model.StringSlice(tags),
		IsPinned:    req.IsPinned,
		IsManual:    true,
		CreatedBy:   createdBy,
	}

	err = s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.news.Create(ctx, item); err != nil {
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionCreate,
			Entity:   EntityNews,
			EntityID: item.ID,
			Detail:   item.Title,
			Success:  true,
		})
	})
	if err != nil {
		return nil, mapNewsError(err)
	}

	// Закреплённые редакционные заметки мгновенно отправляются в Telegram-бот
	// через общую точку стыковки OnNewNews после успешного коммита транзакции.
	if item.IsPinned {
		if w, ok := s.syncer.(*NewsWorker); ok {
			w.notifyNewNews(ctx, []model.News{*item})
		}
	}

	return item, nil
}

// SetPin закрепляет или открепляет новость (если pinned == nil, переключает текущее значение)
// и фиксирует операцию в журнале аудита в одной транзакции.
func (s *NewsService) SetPin(ctx context.Context, id uint, pinned *bool, actor dto.Actor) (*model.News, error) {
	var updated *model.News
	err := s.tx.WithTx(ctx, func(ctx context.Context) error {
		existing, err := s.news.GetByID(ctx, id)
		if err != nil {
			return err
		}
		target := !existing.IsPinned
		if pinned != nil {
			target = *pinned
		}

		updated, err = s.news.SetPinned(ctx, id, target)
		if err != nil {
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionUpdate,
			Entity:   EntityNews,
			EntityID: id,
			Detail:   fmt.Sprintf("is_pinned=%t", target),
			Success:  true,
		})
	})
	if err != nil {
		return nil, mapNewsError(err)
	}
	return updated, nil
}

// Delete удаляет новость и пишет событие в аудит в одной транзакции.
func (s *NewsService) Delete(ctx context.Context, id uint, actor dto.Actor) error {
	err := s.tx.WithTx(ctx, func(ctx context.Context) error {
		if err := s.news.Delete(ctx, id); err != nil {
			return err
		}
		return s.audit.Log(ctx, AuditEntry{
			Actor:    actor,
			Action:   ActionDelete,
			Entity:   EntityNews,
			EntityID: id,
			Success:  true,
		})
	})
	if err != nil {
		return mapNewsError(err)
	}
	return nil
}

// SyncNow запускает принудительную RSS-синхронизацию.
// Сетевые запросы выполняются до открытия транзакции БД, а сохранение новых
// новостей и запись аудита выполняются атомарно в одной транзакции.
// Возвращает статистику {added, checked} и слайс только новых вставленных новостей.
func (s *NewsService) SyncNow(ctx context.Context, actor dto.Actor) (dto.NewsSyncResponse, []model.News, error) {
	if s.syncer == nil {
		return dto.NewsSyncResponse{}, nil, apperrors.ErrInternalError.WithDetails("RSS-синхронизатор не настроен")
	}

	candidates, checked, _ := s.syncer.FetchAndParse(ctx)

	var inserted []model.News
	err := s.tx.WithTx(ctx, func(ctx context.Context) error {
		if len(candidates) > 0 {
			var err error
			inserted, err = s.news.CreateBatchIgnoreConflict(ctx, candidates)
			if err != nil {
				return err
			}
		}

		// Если все ленты оказались недоступны, а таблица пуста — подгружаем резервный сид.
		if len(inserted) == 0 && checked == 0 {
			seeded, err := s.syncer.SeedFallbackIfEmpty(ctx)
			if err != nil {
				return err
			}
			if len(seeded) > 0 {
				inserted = append(inserted, seeded...)
				checked = len(seeded)
			}
		}

		return s.audit.Log(ctx, AuditEntry{
			Actor:   actor,
			Action:  ActionSync,
			Entity:  EntityNews,
			Detail:  fmt.Sprintf("added=%d checked=%d", len(inserted), checked),
			Success: true,
		})
	})
	if err != nil {
		return dto.NewsSyncResponse{}, nil, err
	}

	// Уведомляем подписчиков (например, Telegram-бот) после успешного коммита.
	if w, ok := s.syncer.(*NewsWorker); ok {
		w.notifyNewNews(ctx, inserted)
	}

	return dto.NewsSyncResponse{
		Added:   len(inserted),
		Checked: checked,
	}, inserted, nil
}

func normalizeTeamList(raw []string) []string {
	seen := make(map[string]struct{}, len(raw))
	out := make([]string, 0, len(raw))
	for _, t := range raw {
		norm := NormalizeTeamName(t)
		if norm == "" {
			continue
		}
		if _, dup := seen[norm]; dup {
			continue
		}
		seen[norm] = struct{}{}
		out = append(out, norm)
	}
	return out
}

func validateAndNormalizeTags(raw []string) ([]string, error) {
	seen := make(map[string]struct{}, len(raw))
	out := make([]string, 0, len(raw))
	for _, t := range raw {
		norm := strings.ToLower(strings.TrimSpace(t))
		if norm == "" {
			continue
		}
		if !AllowedTags[norm] {
			return nil, apperrors.ErrInvalidInput.WithDetails(fmt.Sprintf("недопустимый тег %q: ожидается injury, suspension, transfer, match или general", t))
		}
		if _, dup := seen[norm]; dup {
			continue
		}
		seen[norm] = struct{}{}
		out = append(out, norm)
	}
	return out, nil
}

func mapNewsError(err error) error {
	switch {
	case err == nil:
		return nil
	case stderrors.Is(err, repository.ErrNotFound):
		return apperrors.ErrNewsNotFound
	case stderrors.Is(err, repository.ErrDuplicate):
		return apperrors.ErrNewsExists
	default:
		return err
	}
}
