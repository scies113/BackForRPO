package service

import (
	"context"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

// newsRepoStub — хранилище новостей в памяти для юнит-тестов сервиса и воркера.
type newsRepoStub struct {
	items     map[uint]*model.News
	urls      map[string]uint
	nextID    uint
	listItems []model.News
	listTotal int64
	lastQuery repository.NewsQuery
	lastTeams []string
	lastLimit int
	createErr error
	batchErr  error
	getErr    error
	listErr   error
	pinErr    error
	deleteErr error
	countErr  error
}

func newNewsRepoStub(seed ...*model.News) *newsRepoStub {
	s := &newsRepoStub{
		items: map[uint]*model.News{},
		urls:  map[string]uint{},
	}
	for _, n := range seed {
		cp := *n
		if cp.ID == 0 {
			s.nextID++
			cp.ID = s.nextID
		} else if cp.ID > s.nextID {
			s.nextID = cp.ID
		}
		s.items[cp.ID] = &cp
		if cp.URL != nil && *cp.URL != "" {
			s.urls[*cp.URL] = cp.ID
		}
		s.listItems = append(s.listItems, cp)
	}
	s.listTotal = int64(len(s.listItems))
	return s
}

func (s *newsRepoStub) Create(ctx context.Context, item *model.News) error {
	if s.createErr != nil {
		return s.createErr
	}
	if item.URL != nil && *item.URL != "" {
		if _, exists := s.urls[*item.URL]; exists {
			return repository.ErrDuplicate
		}
	}
	s.nextID++
	item.ID = s.nextID
	cp := *item
	s.items[item.ID] = &cp
	if cp.URL != nil && *cp.URL != "" {
		s.urls[*cp.URL] = cp.ID
	}
	return nil
}

func (s *newsRepoStub) CreateBatchIgnoreConflict(ctx context.Context, items []model.News) ([]model.News, error) {
	if s.batchErr != nil {
		return nil, s.batchErr
	}
	inserted := make([]model.News, 0, len(items))
	for _, it := range items {
		if it.URL != nil && *it.URL != "" {
			if _, exists := s.urls[*it.URL]; exists {
				continue
			}
		}
		s.nextID++
		it.ID = s.nextID
		cp := it
		s.items[it.ID] = &cp
		if cp.URL != nil && *cp.URL != "" {
			s.urls[*cp.URL] = cp.ID
		}
		inserted = append(inserted, cp)
	}
	return inserted, nil
}

func (s *newsRepoStub) GetByID(ctx context.Context, id uint) (*model.News, error) {
	if s.getErr != nil {
		return nil, s.getErr
	}
	n, ok := s.items[id]
	if !ok {
		return nil, repository.ErrNotFound
	}
	cp := *n
	return &cp, nil
}

func (s *newsRepoStub) List(ctx context.Context, q repository.NewsQuery) ([]model.News, int64, error) {
	s.lastQuery = q
	if s.listErr != nil {
		return nil, 0, s.listErr
	}
	return s.listItems, s.listTotal, nil
}

func (s *newsRepoStub) ListByTeams(ctx context.Context, teams []string, limit int) ([]model.News, error) {
	s.lastTeams = append([]string(nil), teams...)
	s.lastLimit = limit
	if s.listErr != nil {
		return nil, s.listErr
	}
	return s.listItems, nil
}

func (s *newsRepoStub) SetPinned(ctx context.Context, id uint, pinned bool) (*model.News, error) {
	if s.pinErr != nil {
		return nil, s.pinErr
	}
	n, ok := s.items[id]
	if !ok {
		return nil, repository.ErrNotFound
	}
	n.IsPinned = pinned
	cp := *n
	return &cp, nil
}

func (s *newsRepoStub) Delete(ctx context.Context, id uint) error {
	if s.deleteErr != nil {
		return s.deleteErr
	}
	n, ok := s.items[id]
	if !ok {
		return repository.ErrNotFound
	}
	if n.URL != nil {
		delete(s.urls, *n.URL)
	}
	delete(s.items, id)
	return nil
}

func (s *newsRepoStub) Count(ctx context.Context) (int64, error) {
	if s.countErr != nil {
		return 0, s.countErr
	}
	return int64(len(s.items)), nil
}

// --- XML-фикстуры (без выхода в интернет) -----------------------------------

const sampleRSSFixture = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>Чемпионат — Футбол</title>
    <item>
      <title>Сака получил травму перед матчем «Арсенала» с «Челси»</title>
      <link>https://www.championat.com/football/news-1001.html</link>
      <description><![CDATA[<p>Вингер <b>Арсенала</b> выбыл из-за повреждения подколенного сухожилия перед дерби с Челси.</p>]]></description>
      <pubDate>Sat, 12 Dec 2026 14:30:00 +0300</pubDate>
      <category>АПЛ</category>
      <enclosure url="https://img.championat.com/saka.jpg" type="image/jpeg"/>
    </item>
    <item>
      <title>«Зенит» обыграл «Спартак» в центральном матче РПЛ</title>
      <link>https://www.championat.com/football/news-1002.html</link>
      <description>Петербургский клуб одержал победу в туре Российской Премьер-лиги.</description>
      <pubDate>Sat, 12 Dec 2026 13:00:00 +0300</pubDate>
      <category>РПЛ</category>
    </item>
    <item>
      <title>Тульский «Арсенал» подписал нового защитника</title>
      <link>https://www.championat.com/football/news-1003.html</link>
      <description>Тульский клуб усилился игроком обороны из Первой лиги.</description>
      <pubDate>Sat, 12 Dec 2026 12:00:00 +0300</pubDate>
    </item>
    <item>
      <title>«Манчестер Сити» ведёт переговоры о трансфере полузащитника</title>
      <link>https://www.championat.com/football/news-1004.html</link>
      <description><![CDATA[<img src="https://img.championat.com/mci.png"/>Клуб Пепа Гвардиолы готовит зимний переход.]]></description>
      <pubDate>Sat, 12 Dec 2026 11:00:00 +0300</pubDate>
    </item>
    <item>
      <title>Игрок «Ливерпуля» получил красную карточку и дисквалификацию</title>
      <link>https://www.championat.com/football/news-1005.html</link>
      <description>Защитник пропустит два тура чемпионата Англии.</description>
      <pubDate>Sat, 12 Dec 2026 10:00:00 +0300</pubDate>
      <media:thumbnail url="https://img.championat.com/liv.jpg"/>
    </item>
  </channel>
</rss>`

const sampleAtomFixture = `<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>BBC Sport Football</title>
  <entry>
    <title>Tottenham beat Newcastle in Premier League clash</title>
    <link href="https://www.bbc.co.uk/sport/football/9001" rel="alternate"/>
    <published>2026-12-12T10:00:00Z</published>
    <summary>Spurs claimed a dramatic win against Newcastle at home.</summary>
    <category term="Premier League"/>
  </entry>
  <entry>
    <title>Barcelona win La Liga thriller</title>
    <link href="https://www.bbc.co.uk/sport/football/9002" rel="alternate"/>
    <published>2026-12-12T09:00:00Z</published>
    <summary>Spanish giants top the table.</summary>
  </entry>
</feed>`

func TestParseFeedXML_RSSAndAtom(t *testing.T) {
	now := time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC)

	t.Run("RSS 2.0 парсится корректно с очисткой HTML и картинками", func(t *testing.T) {
		items, err := ParseFeedXML([]byte(sampleRSSFixture), "https://www.championat.com/rss/news/football/", now)
		if err != nil {
			t.Fatalf("ParseFeedXML вернул ошибку: %v", err)
		}
		if len(items) != 5 {
			t.Fatalf("ожидалось 5 элементов RSS, получено %d", len(items))
		}
		if items[0].Source != "Чемпионат" {
			t.Errorf("ожидался источник 'Чемпионат', получено %q", items[0].Source)
		}
		if items[0].ImageURL != "https://img.championat.com/saka.jpg" {
			t.Errorf("enclosure image не извлечён: %q", items[0].ImageURL)
		}
		if items[0].Summary != "Вингер Арсенала выбыл из-за повреждения подколенного сухожилия перед дерби с Челси." {
			t.Errorf("HTML-теги не очищены: %q", items[0].Summary)
		}
		if items[3].ImageURL != "https://img.championat.com/mci.png" {
			t.Errorf("картинка из <img src> не извлечена: %q", items[3].ImageURL)
		}
		if items[4].ImageURL != "https://img.championat.com/liv.jpg" {
			t.Errorf("картинка из media:thumbnail не извлечена: %q", items[4].ImageURL)
		}
	})

	t.Run("Atom парсится корректно", func(t *testing.T) {
		items, err := ParseFeedXML([]byte(sampleAtomFixture), "https://feeds.bbci.co.uk/sport/football/rss.xml", now)
		if err != nil {
			t.Fatalf("ParseFeedXML Atom вернул ошибку: %v", err)
		}
		if len(items) != 2 {
			t.Fatalf("ожидалось 2 записи Atom, получено %d", len(items))
		}
		if items[0].Source != "BBC Sport" {
			t.Errorf("ожидался источник 'BBC Sport', получено %q", items[0].Source)
		}
		if items[0].URL != "https://www.bbc.co.uk/sport/football/9001" {
			t.Errorf("неверная ссылка Atom: %q", items[0].URL)
		}
	})

	t.Run("пустой и битый XML возвращает ошибку", func(t *testing.T) {
		if _, err := ParseFeedXML([]byte(""), "https://example.com/rss", now); err == nil {
			t.Error("ожидалась ошибка на пустой XML")
		}
		if _, err := ParseFeedXML([]byte("<html><body>not a feed</body></html>"), "https://example.com/rss", now); err == nil {
			t.Error("ожидалась ошибка на неподдерживаемый корневой тег")
		}
	})
}

func TestBuildNewsItems_FiltersEPLAndAutoTags(t *testing.T) {
	now := time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC)

	parsed, err := ParseFeedXML([]byte(sampleRSSFixture), "https://www.championat.com/rss/news/football/", now)
	if err != nil {
		t.Fatalf("ParseFeedXML: %v", err)
	}

	epl := BuildNewsItems(parsed)
	// Из 5 записей должны остаться только 3 (Зенит-Спартак и Тульский Арсенал отсеяны).
	if len(epl) != 3 {
		t.Fatalf("ожидалось 3 новости АПЛ, получено %d: %+v", len(epl), epl)
	}

	// 1-я новость: Arsenal + Chelsea, теги injury + match.
	if !reflect.DeepEqual([]string(epl[0].Teams), []string{"Arsenal", "Chelsea"}) {
		t.Errorf("неверные команды у новости #0: %v", epl[0].Teams)
	}
	if !reflect.DeepEqual([]string(epl[0].Tags), []string{"injury", "match"}) {
		t.Errorf("неверные теги у новости #0: %v", epl[0].Tags)
	}

	// 2-я новость: Man City, тег transfer.
	if !reflect.DeepEqual([]string(epl[1].Teams), []string{"Man City"}) {
		t.Errorf("неверные команды у новости #1: %v", epl[1].Teams)
	}
	if !reflect.DeepEqual([]string(epl[1].Tags), []string{"transfer"}) {
		t.Errorf("неверные теги у новости #1: %v", epl[1].Tags)
	}

	// 3-я новость: Liverpool, теги suspension + match.
	if !reflect.DeepEqual([]string(epl[2].Teams), []string{"Liverpool"}) {
		t.Errorf("неверные команды у новости #2: %v", epl[2].Teams)
	}
	if !reflect.DeepEqual([]string(epl[2].Tags), []string{"suspension", "match"}) {
		t.Errorf("неверные теги у новости #2: %v", epl[2].Tags)
	}
}

func TestExtractTeamsAndTags_EdgeCases(t *testing.T) {
	t.Run("короткая аббревиатура МЮ проверяется по границе слова", func(t *testing.T) {
		if got := ExtractTeams("Футболист ел мюсли на завтрак"); len(got) != 0 {
			t.Errorf("ложное срабатывание на слове 'мюсли': %v", got)
		}
		if got := ExtractTeams("МЮ интересуется форвардом"); !reflect.DeepEqual(got, []string{"Man United"}) {
			t.Errorf("ожидался Man United для 'МЮ', получено %v", got)
		}
	})

	t.Run("тульский Арсенал не считается лондонским", func(t *testing.T) {
		if got := ExtractTeams("Тульский Арсенал провёл контрольный матч"); len(got) != 0 {
			t.Errorf("тульский Арсенал не должен попадать в команды АПЛ: %v", got)
		}
	})

	t.Run("тег general ставится, если специфичных ключевых слов нет", func(t *testing.T) {
		if got := ExtractTags("Новый календарь телевизионных трансляций АПЛ"); !reflect.DeepEqual(got, []string{"general"}) {
			t.Errorf("ожидался [general], получено %v", got)
		}
	})

	t.Run("Atom-фикстура отсеивает Ла Лигу и оставляет АПЛ", func(t *testing.T) {
		parsed, err := ParseFeedXML([]byte(sampleAtomFixture), "https://feeds.bbci.co.uk/sport/football/rss.xml", time.Now())
		if err != nil {
			t.Fatalf("ParseFeedXML: %v", err)
		}
		epl := BuildNewsItems(parsed)
		if len(epl) != 1 {
			t.Fatalf("ожидалась 1 новость АПЛ из Atom, получено %d", len(epl))
		}
		if !reflect.DeepEqual([]string(epl[0].Teams), []string{"Newcastle", "Tottenham"}) {
			t.Errorf("неверные команды из Atom: %v", epl[0].Teams)
		}
	})
}

func TestNewsWorker_SyncOnce_DeduplicationAndTelegramHook(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/rss+xml; charset=utf-8")
		_, _ = w.Write([]byte(sampleRSSFixture))
	}))
	defer srv.Close()

	repo := newNewsRepoStub()
	worker := NewNewsWorker(config.NewsConfig{
		RSSFeeds:     []string{srv.URL},
		SyncInterval: time.Minute,
		FetchTimeout: 3 * time.Second,
	}, repo)

	var hookCalls int
	var hookItems []model.News
	worker.SetOnNewNews(func(_ context.Context, items []model.News) {
		hookCalls++
		hookItems = append([]model.News(nil), items...)
	})

	// Первый прогон: добавляются 3 новости АПЛ из 5 проверенных, хук вызывается с 3 новыми.
	inserted, checked, err := worker.SyncOnce(context.Background())
	if err != nil {
		t.Fatalf("SyncOnce #1: %v", err)
	}
	if checked != 5 || len(inserted) != 3 {
		t.Fatalf("ожидалось checked=5, inserted=3; получено checked=%d, inserted=%d", checked, len(inserted))
	}
	if hookCalls != 1 || len(hookItems) != 3 {
		t.Errorf("Telegram-хук должен получить ровно 3 новых новости, calls=%d len=%d", hookCalls, len(hookItems))
	}

	// Второй прогон с той же лентой: дубликаты отброшены, новых 0, хук не вызывается повторно.
	inserted2, checked2, err := worker.SyncOnce(context.Background())
	if err != nil {
		t.Fatalf("SyncOnce #2: %v", err)
	}
	if checked2 != 5 || len(inserted2) != 0 {
		t.Fatalf("при повторной синхронизации ожидалось checked=5, inserted=0; получено checked=%d, inserted=%d", checked2, len(inserted2))
	}
	if hookCalls != 1 {
		t.Errorf("хук не должен вызываться при отсутствии новых новостей, calls=%d", hookCalls)
	}
}

func TestNewsWorker_FallbackSeedWhenOfflineAndEmpty(t *testing.T) {
	// Закрытый тестовый сервер гарантирует сетевую ошибку без выхода в интернет.
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	srv.Close()

	repo := newNewsRepoStub()
	worker := NewNewsWorker(config.NewsConfig{
		RSSFeeds:     []string{srv.URL},
		SyncInterval: time.Minute,
		FetchTimeout: time.Second,
	}, repo)

	inserted, _, err := worker.SyncOnce(context.Background())
	if err != nil {
		t.Fatalf("SyncOnce fallback: %v", err)
	}
	if len(inserted) < 10 || len(inserted) > 15 {
		t.Fatalf("ожидалось 10–15 новостей из резервного сида, получено %d", len(inserted))
	}

	// Повторный прогон при непустой таблице не должен дублировать сид.
	inserted2, _, err := worker.SyncOnce(context.Background())
	if err != nil {
		t.Fatalf("SyncOnce #2: %v", err)
	}
	if len(inserted2) != 0 {
		t.Errorf("сид не должен вставляться повторно, добавлено %d", len(inserted2))
	}
}
