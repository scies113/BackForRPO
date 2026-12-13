package service

import (
	"bytes"
	"context"
	_ "embed"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"html"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode"

	"BackendFootball/internal/config"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

//go:embed news_seed.json
var embeddedNewsSeed []byte

const (
	maxRSSBodyBytes = 4 << 20 // 4 MiB на одну ленту
	maxSummaryRunes = 600
	maxTitleRunes   = 300
)

// ParsedFeedItem — промежуточное представление элемента RSS/Atom до фильтрации и сохранения.
type ParsedFeedItem struct {
	Title       string
	Summary     string
	URL         string
	ImageURL    string
	Source      string
	PublishedAt time.Time
	Categories  []string
}

// NewsWorker отвечает за периодический опрос RSS-лент, фильтрацию АПЛ,
// авто-тегирование и загрузку резервного сида при отсутствии сети.
type NewsWorker struct {
	cfg        config.NewsConfig
	repo       repository.NewsRepository
	httpClient *http.Client
	now        func() time.Time

	mu        sync.RWMutex
	onNewNews func(ctx context.Context, items []model.News)
}

// NewNewsWorker создаёт воркер агрегатора новостей.
func NewNewsWorker(cfg config.NewsConfig, repo repository.NewsRepository) *NewsWorker {
	timeout := cfg.FetchTimeout
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	return &NewsWorker{
		cfg:  cfg,
		repo: repo,
		httpClient: &http.Client{
			Timeout: timeout,
		},
		now: time.Now,
	}
}

// SetOnNewNews регистрирует обработчик новых вставленных новостей.
// Используется как точка стыковки с Telegram-ботом для рассылки уведомлений.
func (w *NewsWorker) SetOnNewNews(fn func(ctx context.Context, items []model.News)) {
	w.mu.Lock()
	defer w.mu.Unlock()
	w.onNewNews = fn
}

// Start запускает фоновый цикл синхронизации в отдельной горутине (не блокируя старт HTTP).
// Первый прогон выполняется немедленно, далее — каждые cfg.SyncInterval до отмены ctx.
func (w *NewsWorker) Start(ctx context.Context) {
	interval := w.cfg.SyncInterval
	if interval <= 0 {
		interval = 15 * time.Minute
	}

	go func() {
		w.runBackgroundTick(ctx, true)

		ticker := time.NewTicker(interval)
		defer ticker.Stop()

		for {
			select {
			case <-ctx.Done():
				slog.Info("RSS-воркер новостей остановлен")
				return
			case <-ticker.C:
				w.runBackgroundTick(ctx, false)
			}
		}
	}()
}

func (w *NewsWorker) runBackgroundTick(ctx context.Context, isStartup bool) {
	inserted, checked, err := w.SyncOnce(ctx)
	if err != nil {
		slog.Warn("ошибка фоновой синхронизации новостей",
			"startup", isStartup,
			"error", err,
		)
		return
	}
	slog.Info("синхронизация новостей завершена",
		"startup", isStartup,
		"checked", checked,
		"added", len(inserted),
	)
}

// FetchAndParse загружает все настроенные RSS-ленты, фильтрует новости АПЛ и
// проставляет теги и команды. Не обращается к БД.
func (w *NewsWorker) FetchAndParse(ctx context.Context) (candidates []model.News, checked int, failedFeeds int) {
	seenURLs := make(map[string]struct{})
	now := w.now()

	for _, feedURL := range w.cfg.RSSFeeds {
		data, err := w.fetchFeed(ctx, feedURL)
		if err != nil {
			failedFeeds++
			slog.Warn("не удалось загрузить RSS-ленту", "feed", feedURL, "error", err)
			continue
		}

		parsed, err := ParseFeedXML(data, feedURL, now)
		if err != nil {
			failedFeeds++
			slog.Warn("не удалось разобрать RSS-ленту", "feed", feedURL, "error", err)
			continue
		}

		checked += len(parsed)
		for _, item := range BuildNewsItems(parsed) {
			if item.URL != nil && *item.URL != "" {
				if _, dup := seenURLs[*item.URL]; dup {
					continue
				}
				seenURLs[*item.URL] = struct{}{}
			}
			candidates = append(candidates, item)
		}
	}

	return candidates, checked, failedFeeds
}

// SyncOnce выполняет полный цикл синхронизации: загрузка RSS → фильтрация АПЛ →
// вставка с ON CONFLICT (url) DO NOTHING → (если БД пуста и нет сети) резервный JSON-сид.
// Возвращает слайс ТОЛЬКО новых вставленных новостей (точка стыковки с Telegram-ботом).
func (w *NewsWorker) SyncOnce(ctx context.Context) ([]model.News, int, error) {
	candidates, checked, failedFeeds := w.FetchAndParse(ctx)

	var inserted []model.News
	if len(candidates) > 0 {
		var err error
		inserted, err = w.repo.CreateBatchIgnoreConflict(ctx, candidates)
		if err != nil {
			return nil, checked, fmt.Errorf("сохранение новостей RSS: %w", err)
		}
	}

	// Если при старте (или при пустой таблице) сеть недоступна / ленты не ответили —
	// подгружаем резервный локальный JSON-сид на русском языке.
	if len(inserted) == 0 && (checked == 0 || failedFeeds == len(w.cfg.RSSFeeds)) {
		seeded, err := w.SeedFallbackIfEmpty(ctx)
		if err != nil {
			return nil, checked, err
		}
		if len(seeded) > 0 {
			inserted = append(inserted, seeded...)
			if checked == 0 {
				checked = len(seeded)
			}
		}
	}

	w.notifyNewNews(ctx, inserted)
	return inserted, checked, nil
}

// SeedFallbackIfEmpty загружает встроенный JSON-сид, только если таблица news пуста.
func (w *NewsWorker) SeedFallbackIfEmpty(ctx context.Context) ([]model.News, error) {
	count, err := w.repo.Count(ctx)
	if err != nil {
		return nil, fmt.Errorf("проверка количества новостей: %w", err)
	}
	if count > 0 {
		return nil, nil
	}

	items, err := LoadFallbackSeed(w.now())
	if err != nil {
		return nil, fmt.Errorf("чтение резервного сида новостей: %w", err)
	}
	inserted, err := w.repo.CreateBatchIgnoreConflict(ctx, items)
	if err != nil {
		return nil, fmt.Errorf("вставка резервного сида новостей: %w", err)
	}
	slog.Info("загружен резервный JSON-сид новостей АПЛ", "added", len(inserted))
	return inserted, nil
}

func (w *NewsWorker) notifyNewNews(ctx context.Context, inserted []model.News) {
	if len(inserted) == 0 {
		return
	}
	w.mu.RLock()
	fn := w.onNewNews
	w.mu.RUnlock()
	if fn != nil {
		fn(ctx, inserted)
	}
}

func (w *NewsWorker) fetchFeed(ctx context.Context, feedURL string) ([]byte, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, feedURL, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", "FootballStatisticsNewsBot/1.0 (+https://localhost)")
	req.Header.Set("Accept", "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8")

	resp, err := w.httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("HTTP %d", resp.StatusCode)
	}

	body, err := io.ReadAll(io.LimitReader(resp.Body, maxRSSBodyBytes))
	if err != nil {
		return nil, err
	}
	return body, nil
}

// --- Резервный локальный JSON-сид -------------------------------------------

type seedNewsRecord struct {
	Title    string   `json:"title"`
	Summary  string   `json:"summary"`
	URL      string   `json:"url"`
	ImageURL string   `json:"image_url"`
	Source   string   `json:"source"`
	HoursAgo int      `json:"hours_ago"`
	Teams    []string `json:"teams"`
	Tags     []string `json:"tags"`
	IsPinned bool     `json:"is_pinned"`
}

// LoadFallbackSeed декодирует встроенный JSON-сид новостей АПЛ.
func LoadFallbackSeed(now time.Time) ([]model.News, error) {
	var records []seedNewsRecord
	if err := json.Unmarshal(embeddedNewsSeed, &records); err != nil {
		return nil, err
	}

	items := make([]model.News, 0, len(records))
	for _, r := range records {
		var link *string
		if u := strings.TrimSpace(r.URL); u != "" {
			link = &u
		}
		teams := r.Teams
		if len(teams) == 0 {
			teams = ExtractTeams(r.Title + " " + r.Summary)
		}
		tags := r.Tags
		if len(tags) == 0 {
			tags = ExtractTags(r.Title + " " + r.Summary)
		}
		items = append(items, model.News{
			Title:       strings.TrimSpace(r.Title),
			Summary:     strings.TrimSpace(r.Summary),
			URL:         link,
			ImageURL:    strings.TrimSpace(r.ImageURL),
			Source:      truncateRunes(strings.TrimSpace(r.Source), 100),
			PublishedAt: now.Add(-time.Duration(r.HoursAgo) * time.Hour).UTC(),
			Teams:       model.StringSlice(teams),
			Tags:        model.StringSlice(tags),
			IsPinned:    r.IsPinned,
			IsManual:    false,
		})
	}
	return items, nil
}

// --- XML-парсер (RSS 2.0 + Atom) --------------------------------------------

type rssDocument struct {
	Channel rssChannel `xml:"channel"`
}

type rssChannel struct {
	Title string    `xml:"title"`
	Items []rssItem `xml:"item"`
}

type rssItem struct {
	Title          string         `xml:"title"`
	Link           string         `xml:"link"`
	GUID           string         `xml:"guid"`
	Description    string         `xml:"description"`
	ContentEncoded string         `xml:"encoded"`
	PubDate        string         `xml:"pubDate"`
	DCDate         string         `xml:"date"`
	Categories     []string       `xml:"category"`
	Enclosures     []rssEnclosure `xml:"enclosure"`
	MediaContents  []mediaAsset   `xml:"content"`
	MediaThumbs    []mediaAsset   `xml:"thumbnail"`
}

type rssEnclosure struct {
	URL  string `xml:"url,attr"`
	Type string `xml:"type,attr"`
}

type mediaAsset struct {
	URL    string `xml:"url,attr"`
	Medium string `xml:"medium,attr"`
	Type   string `xml:"type,attr"`
}

type atomFeed struct {
	Title   string      `xml:"title"`
	Entries []atomEntry `xml:"entry"`
}

type atomEntry struct {
	Title      string         `xml:"title"`
	Summary    string         `xml:"summary"`
	Content    string         `xml:"content"`
	Published  string         `xml:"published"`
	Updated    string         `xml:"updated"`
	Links      []atomLink     `xml:"link"`
	Categories []atomCategory `xml:"category"`
}

type atomLink struct {
	Href string `xml:"href,attr"`
	Rel  string `xml:"rel,attr"`
	Type string `xml:"type,attr"`
}

type atomCategory struct {
	Term  string `xml:"term,attr"`
	Label string `xml:"label,attr"`
}

// ParseFeedXML разбирает XML в формате RSS 2.0 или Atom без внешних зависимостей.
func ParseFeedXML(data []byte, feedURL string, now time.Time) ([]ParsedFeedItem, error) {
	trimmed := bytes.TrimSpace(data)
	if len(trimmed) == 0 {
		return nil, fmt.Errorf("пустой XML-документ")
	}

	rootName, err := detectXMLRoot(trimmed)
	if err != nil {
		return nil, fmt.Errorf("некорректный XML: %w", err)
	}

	switch strings.ToLower(rootName) {
	case "rss", "rdf":
		var doc rssDocument
		if err := xml.Unmarshal(trimmed, &doc); err != nil {
			return nil, fmt.Errorf("разбор RSS: %w", err)
		}
		source := resolveSourceName(feedURL, doc.Channel.Title)
		out := make([]ParsedFeedItem, 0, len(doc.Channel.Items))
		for _, it := range doc.Channel.Items {
			title := cleanText(it.Title)
			if title == "" {
				continue
			}
			rawSummary := it.Description
			if strings.TrimSpace(rawSummary) == "" {
				rawSummary = it.ContentEncoded
			}
			summary := truncateRunes(cleanText(rawSummary), maxSummaryRunes)
			if summary == "" {
				summary = title
			}
			link := strings.TrimSpace(it.Link)
			if link == "" && isHTTPURL(strings.TrimSpace(it.GUID)) {
				link = strings.TrimSpace(it.GUID)
			}
			img := extractRSSImage(it, rawSummary)
			pubDateStr := strings.TrimSpace(it.PubDate)
			if pubDateStr == "" {
				pubDateStr = strings.TrimSpace(it.DCDate)
			}
			pubTime := parseFeedTime(pubDateStr, now)

			cats := make([]string, 0, len(it.Categories))
			for _, c := range it.Categories {
				if c = cleanText(c); c != "" {
					cats = append(cats, c)
				}
			}

			out = append(out, ParsedFeedItem{
				Title:       truncateRunes(title, maxTitleRunes),
				Summary:     summary,
				URL:         link,
				ImageURL:    img,
				Source:      source,
				PublishedAt: pubTime,
				Categories:  cats,
			})
		}
		return out, nil

	case "feed":
		var feed atomFeed
		if err := xml.Unmarshal(trimmed, &feed); err != nil {
			return nil, fmt.Errorf("разбор Atom: %w", err)
		}
		source := resolveSourceName(feedURL, feed.Title)
		out := make([]ParsedFeedItem, 0, len(feed.Entries))
		for _, e := range feed.Entries {
			title := cleanText(e.Title)
			if title == "" {
				continue
			}
			rawSummary := e.Summary
			if strings.TrimSpace(rawSummary) == "" {
				rawSummary = e.Content
			}
			summary := truncateRunes(cleanText(rawSummary), maxSummaryRunes)
			if summary == "" {
				summary = title
			}
			var link, img string
			for _, l := range e.Links {
				href := strings.TrimSpace(l.Href)
				if href == "" {
					continue
				}
				if l.Rel == "enclosure" && strings.HasPrefix(strings.ToLower(l.Type), "image/") {
					if img == "" && isHTTPURL(href) {
						img = href
					}
					continue
				}
				if link == "" && (l.Rel == "" || l.Rel == "alternate") {
					link = href
				}
			}
			if img == "" {
				img = extractImgSrc(rawSummary)
			}
			dateStr := strings.TrimSpace(e.Published)
			if dateStr == "" {
				dateStr = strings.TrimSpace(e.Updated)
			}
			pubTime := parseFeedTime(dateStr, now)

			cats := make([]string, 0, len(e.Categories))
			for _, c := range e.Categories {
				if v := cleanText(c.Label); v != "" {
					cats = append(cats, v)
				} else if v := cleanText(c.Term); v != "" {
					cats = append(cats, v)
				}
			}

			out = append(out, ParsedFeedItem{
				Title:       truncateRunes(title, maxTitleRunes),
				Summary:     summary,
				URL:         link,
				ImageURL:    img,
				Source:      source,
				PublishedAt: pubTime,
				Categories:  cats,
			})
		}
		return out, nil

	default:
		return nil, fmt.Errorf("неподдерживаемый формат ленты <%s>", rootName)
	}
}

func detectXMLRoot(data []byte) (string, error) {
	dec := xml.NewDecoder(bytes.NewReader(data))
	for {
		tok, err := dec.Token()
		if err != nil {
			return "", err
		}
		if start, ok := tok.(xml.StartElement); ok {
			return start.Name.Local, nil
		}
	}
}

// BuildNewsItems фильтрует только новости АПЛ, авто-тегирует teams и tags и
// собирает доменные модели News.
func BuildNewsItems(parsed []ParsedFeedItem) []model.News {
	out := make([]model.News, 0, len(parsed))
	for _, p := range parsed {
		combined := p.Title + " " + p.Summary + " " + strings.Join(p.Categories, " ")
		teams := ExtractTeams(combined)
		if !IsEPLNews(p.Title, p.Summary, p.Categories, teams) {
			continue
		}
		tags := ExtractTags(combined)

		var link *string
		if u := strings.TrimSpace(p.URL); u != "" {
			link = &u
		}

		out = append(out, model.News{
			Title:       p.Title,
			Summary:     p.Summary,
			URL:         link,
			ImageURL:    p.ImageURL,
			Source:      truncateRunes(p.Source, 100),
			PublishedAt: p.PublishedAt.UTC(),
			Teams:       model.StringSlice(teams),
			Tags:        model.StringSlice(tags),
			IsPinned:    false,
			IsManual:    false,
		})
	}
	return out
}

// --- Фильтр АПЛ и авто-теггер команд/тегов ----------------------------------

type teamMatcher struct {
	canonical string
	keywords  []string
	// exactWordKeywords проверяются только как отдельные слова (чтобы короткие
	// аббревиатуры вроде "мю" не срабатывали внутри обычных слов).
	exactWordKeywords []string
}

// eplTeamMatchers сопоставляет русские/английские названия клубов с каноническими
// именами команд из БД и ML-модели (см. frontend/matches.html и frontend/foto/logos/).
var eplTeamMatchers = []teamMatcher{
	{canonical: "Arsenal", keywords: []string{"arsenal", "арсенал", "канонир", "gunners", "артет", "arteta"}},
	{canonical: "Aston Villa", keywords: []string{"aston villa", "астон вилл", "вилланы", "villans"}},
	{canonical: "Bournemouth", keywords: []string{"bournemouth", "борнмут"}},
	{canonical: "Brentford", keywords: []string{"brentford", "брентфорд"}},
	{canonical: "Brighton", keywords: []string{"brighton", "брайтон", "seagulls"}},
	{canonical: "Burnley", keywords: []string{"burnley", "бернли"}},
	{canonical: "Chelsea", keywords: []string{"chelsea", "челси", "стэмфорд бридж", "stamford bridge"}},
	{canonical: "Crystal Palace", keywords: []string{"crystal palace", "кристал пэлас", "кристал палас"}},
	{canonical: "Everton", keywords: []string{"everton", "эвертон", "toffees"}},
	{canonical: "Fulham", keywords: []string{"fulham", "фулхэм", "фулэм"}},
	{canonical: "Ipswich", keywords: []string{"ipswich", "ипсвич"}},
	{canonical: "Leeds", keywords: []string{"leeds united", "лидс юнайтед", "лидс"}},
	{canonical: "Leicester", keywords: []string{"leicester", "лестер"}},
	{canonical: "Liverpool", keywords: []string{"liverpool", "ливерпул", "энфилд", "anfield", "мерсисайд"}},
	{canonical: "Man City", keywords: []string{"manchester city", "man city", "манчестер сити", "ман сити", "горожане", "гвардиол", "guardiola", "этихад", "etihad"}},
	{canonical: "Man United", keywords: []string{"manchester united", "man united", "man utd", "манчестер юнайтед", "ман юнайтед", "олд траффорд", "old trafford", "красные дьяволы"}, exactWordKeywords: []string{"мю"}},
	{canonical: "Newcastle", keywords: []string{"newcastle", "ньюкасл", "magpies"}},
	{canonical: "Nott'm Forest", keywords: []string{"nottingham forest", "nott'm forest", "ноттингем форест", "ноттингем"}},
	{canonical: "Sheffield United", keywords: []string{"sheffield united", "шеффилд юнайтед"}},
	{canonical: "Southampton", keywords: []string{"southampton", "саутгемптон"}},
	{canonical: "Sunderland", keywords: []string{"sunderland", "сандерленд"}},
	{canonical: "Tottenham", keywords: []string{"tottenham", "тоттенхэм", "тоттенхем", "шпоры"}, exactWordKeywords: []string{"spurs"}},
	{canonical: "West Ham", keywords: []string{"west ham", "вест хэм", "вест хем", "молотобойцы"}},
	{canonical: "Wolves", keywords: []string{"wolverhampton", "вулверхэмптон", "вулвз"}, exactWordKeywords: []string{"wolves"}},
}

// AllowedTags — поддерживаемые теги новостей.
var AllowedTags = map[string]bool{
	"injury":     true,
	"suspension": true,
	"transfer":   true,
	"match":      true,
	"general":    true,
}

var tagKeywords = []struct {
	tag      string
	keywords []string
}{
	{
		tag: "injury",
		keywords: []string{
			"травм", "поврежден", "лазарет", "выбыл", "операц", "восстанов",
			"рецидив", "ушиб", "растяжен", "разрыв", "медобследован", "мрт",
			"injury", "injured", "hamstring", "knee", "ankle", "sidelined", "ruled out", "fitness doubt",
		},
	},
	{
		tag: "suspension",
		keywords: []string{
			"дисквалификац", "красная карточк", "красную карточк", "удален", "удалён",
			"перебор желт", "перебор жёлт", "отстранен", "отстранён",
			"suspended", "suspension", "red card", "sent off", "banned", "ban ",
		},
	},
	{
		tag: "transfer",
		keywords: []string{
			"трансфер", "переход", "подписал", "контракт", "аренд", "выкуп",
			"интересуется", "интерес к", "переговор", "шорт-лист", "продл",
			"transfer", "signing", "signed", "loan", "bid", "contract", "fee", "deal",
		},
	},
	{
		tag: "match",
		keywords: []string{
			"матч", "побед", "поражен", "ничь", "гол", "хет-трик", "дубл",
			"дерби", "тур", "обыграл", "разгромил", "сыграл", "превью", "обзор", "очной битв",
			"match", "win", "defeat", "draw", "goal", "derby", "clash", "fixture", "preview", "beat",
		},
	},
}

var eplLeagueKeywords = []string{
	"апл",
	"английской премьер",
	"английская премьер",
	"английскую премьер",
	"чемпионат англии",
	"чемпионата англии",
	"чемпионате англии",
	"премьер-лиг",
	"премьер лиг",
	"premier league",
	"english premier",
	"epl",
}

var nonEPLIndicators = []string{
	"рпл",
	"российской премьер",
	"российская премьер",
	"тульский арсенал",
	"тульского арсенала",
	"арсенал тула",
	"арсенал (тула)",
	"арсенал-тула",
	"арсенал киев",
	"арсенал дзержинск",
}

// ExtractTeams определяет упомянутые клубы АПЛ и возвращает их канонические
// имена в отсортированном списке без дубликатов.
func ExtractTeams(text string) []string {
	lower := strings.ToLower(text)
	isTulaArsenal := strings.Contains(lower, "тульск") ||
		strings.Contains(lower, "арсенал тула") ||
		strings.Contains(lower, "арсенал (тула)") ||
		strings.Contains(lower, "арсенал-тула") ||
		strings.Contains(lower, "арсенал дзержинск") ||
		strings.Contains(lower, "арсенал киев")

	tokens := tokenizeWords(lower)
	var teams []string
	for _, m := range eplTeamMatchers {
		if m.canonical == "Arsenal" && isTulaArsenal {
			continue
		}
		matched := false
		for _, kw := range m.keywords {
			if strings.Contains(lower, kw) {
				matched = true
				break
			}
		}
		if !matched && len(m.exactWordKeywords) > 0 {
			for _, kw := range m.exactWordKeywords {
				if _, ok := tokens[kw]; ok {
					matched = true
					break
				}
			}
		}
		if matched {
			teams = append(teams, m.canonical)
		}
	}
	sort.Strings(teams)
	return teams
}

// ExtractTags определяет тематические теги новости (injury, suspension, transfer, match)
// или возвращает ["general"], если ни одна категория не подошла.
func ExtractTags(text string) []string {
	lower := strings.ToLower(text)
	var tags []string
	for _, rule := range tagKeywords {
		for _, kw := range rule.keywords {
			if strings.Contains(lower, kw) {
				tags = append(tags, rule.tag)
				break
			}
		}
	}
	if len(tags) == 0 {
		return []string{"general"}
	}
	return tags
}

// IsEPLNews проверяет, относится ли новость к Английской Премьер-лиге.
func IsEPLNews(title, summary string, categories []string, teams []string) bool {
	if len(teams) > 0 {
		return true
	}
	combined := strings.ToLower(title + " " + summary + " " + strings.Join(categories, " "))

	for _, bad := range nonEPLIndicators {
		if strings.Contains(combined, bad) {
			// Если явно указано, что это РПЛ или тульский «Арсенал», и нет явных
			// маркеров АПЛ — отфильтровываем.
			if !strings.Contains(combined, "апл") && !strings.Contains(combined, "premier league") && !strings.Contains(combined, "английск") {
				return false
			}
		}
	}

	tokens := tokenizeWords(combined)
	for _, kw := range eplLeagueKeywords {
		if len([]rune(kw)) <= 3 {
			if _, ok := tokens[kw]; ok {
				return true
			}
			continue
		}
		if strings.Contains(combined, kw) {
			return true
		}
	}
	return false
}

// NormalizeTeamName пытается сопоставить переданное имя команды с каноническим
// названием АПЛ (например, "Арсенал" → "Arsenal"), иначе возвращает обрезанный ввод.
func NormalizeTeamName(raw string) string {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		return ""
	}
	for _, m := range eplTeamMatchers {
		if strings.EqualFold(m.canonical, trimmed) {
			return m.canonical
		}
	}
	if detected := ExtractTeams(trimmed); len(detected) == 1 {
		return detected[0]
	}
	return trimmed
}

// --- Вспомогательные функции парсинга ---------------------------------------

var (
	htmlTagRe = regexp.MustCompile(`(?s)<[^>]*>`)
	imgSrcRe  = regexp.MustCompile(`(?i)<img[^>]+src=["']([^"']+)["']`)
	spaceRe   = regexp.MustCompile(`\s+`)
)

func cleanText(raw string) string {
	noTags := htmlTagRe.ReplaceAllString(raw, " ")
	unescaped := html.UnescapeString(noTags)
	normalized := spaceRe.ReplaceAllString(strings.TrimSpace(unescaped), " ")
	return normalized
}

func extractRSSImage(it rssItem, rawHTML string) string {
	for _, enc := range it.Enclosures {
		u := strings.TrimSpace(enc.URL)
		if u == "" || !isHTTPURL(u) {
			continue
		}
		if enc.Type == "" || strings.HasPrefix(strings.ToLower(enc.Type), "image/") {
			return u
		}
	}
	for _, mc := range it.MediaContents {
		u := strings.TrimSpace(mc.URL)
		if u == "" || !isHTTPURL(u) {
			continue
		}
		if mc.Medium == "" || strings.EqualFold(mc.Medium, "image") || strings.HasPrefix(strings.ToLower(mc.Type), "image/") {
			return u
		}
	}
	for _, mt := range it.MediaThumbs {
		u := strings.TrimSpace(mt.URL)
		if isHTTPURL(u) {
			return u
		}
	}
	return extractImgSrc(rawHTML)
}

func extractImgSrc(rawHTML string) string {
	m := imgSrcRe.FindStringSubmatch(rawHTML)
	if len(m) >= 2 && isHTTPURL(strings.TrimSpace(m[1])) {
		return strings.TrimSpace(m[1])
	}
	return ""
}

func isHTTPURL(raw string) bool {
	u, err := url.ParseRequestURI(raw)
	if err != nil {
		return false
	}
	return (u.Scheme == "http" || u.Scheme == "https") && u.Host != ""
}

func resolveSourceName(feedURL, channelTitle string) string {
	lower := strings.ToLower(feedURL + " " + channelTitle)
	switch {
	case strings.Contains(lower, "championat"):
		return "Чемпионат"
	case strings.Contains(lower, "sports.ru"):
		return "Sports.ru"
	case strings.Contains(lower, "bbci.co.uk"), strings.Contains(lower, "bbc.co.uk"), strings.Contains(lower, "bbc sport"):
		return "BBC Sport"
	case strings.Contains(lower, "skysports"):
		return "Sky Sports"
	case strings.Contains(lower, "theguardian"):
		return "The Guardian"
	case strings.Contains(lower, "sport-express"):
		return "Спорт-Экспресс"
	}
	if clean := cleanText(channelTitle); clean != "" {
		return truncateRunes(clean, 100)
	}
	if u, err := url.Parse(feedURL); err == nil && u.Hostname() != "" {
		return truncateRunes(u.Hostname(), 100)
	}
	return "RSS"
}

var feedTimeLayouts = []string{
	time.RFC1123Z,
	time.RFC1123,
	time.RFC3339,
	time.RFC3339Nano,
	time.RFC822Z,
	time.RFC822,
	"Mon, 2 Jan 2006 15:04:05 -0700",
	"Mon, 2 Jan 2006 15:04:05 MST",
	"Mon, 02 Jan 2006 15:04:05 +0000",
	"2 Jan 2006 15:04:05 -0700",
	"2006-01-02 15:04:05 -0700",
	"2006-01-02 15:04:05",
	"2006-01-02",
}

func parseFeedTime(raw string, fallback time.Time) time.Time {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return fallback.UTC()
	}
	for _, layout := range feedTimeLayouts {
		if t, err := time.Parse(layout, raw); err == nil {
			return t.UTC()
		}
	}
	return fallback.UTC()
}

func tokenizeWords(s string) map[string]struct{} {
	words := strings.FieldsFunc(s, func(r rune) bool {
		return !unicode.IsLetter(r) && !unicode.IsDigit(r)
	})
	set := make(map[string]struct{}, len(words))
	for _, w := range words {
		set[w] = struct{}{}
	}
	return set
}

func truncateRunes(s string, max int) string {
	runes := []rune(s)
	if len(runes) <= max {
		return s
	}
	if max <= 1 {
		return string(runes[:max])
	}
	return strings.TrimSpace(string(runes[:max-1])) + "…"
}
