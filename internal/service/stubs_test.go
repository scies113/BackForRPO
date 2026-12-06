package service

import (
	"context"
	stderrors "errors"
	"time"

	"BackendFootball/internal/config"
	"BackendFootball/internal/dto"
	"BackendFootball/internal/ml"
	"BackendFootball/internal/model"
	"BackendFootball/internal/repository"
)

// --- Подставные репозитории -------------------------------------------------
//
// Тесты сервисов не требуют PostgreSQL: зависимости объявлены интерфейсами,
// поэтому вместо GORM подставляются структуры в памяти. Именно это свойство
// (тестируемость без инфраструктуры) отсутствовало в исходной версии, где
// сервисы обращались к глобальному database.DB.

type matchRepoStub struct {
	items     map[uint]*model.Match
	nextID    uint
	listItems []model.Match
	total     int64
	createErr error
	getErr    error
	listErr   error
	updateErr error
	deleteErr error
	lastQuery repository.MatchQuery
	createCnt int
	deleteCnt int
}

func newMatchRepo(items ...*model.Match) *matchRepoStub {
	s := &matchRepoStub{items: map[uint]*model.Match{}, nextID: 100}
	for _, m := range items {
		s.items[m.ID] = m
	}
	s.listItems = nil
	for _, m := range items {
		s.listItems = append(s.listItems, *m)
	}
	s.total = int64(len(items))
	return s
}

func (s *matchRepoStub) Create(ctx context.Context, m *model.Match) error {
	if s.createErr != nil {
		return s.createErr
	}
	s.createCnt++
	s.nextID++
	m.ID = s.nextID
	s.items[m.ID] = m
	return nil
}

func (s *matchRepoStub) GetByID(ctx context.Context, id uint) (*model.Match, error) {
	if s.getErr != nil {
		return nil, s.getErr
	}
	m, ok := s.items[id]
	if !ok {
		return nil, repository.ErrNotFound
	}
	return m, nil
}

func (s *matchRepoStub) List(ctx context.Context, q repository.MatchQuery) ([]model.Match, int64, error) {
	if s.listErr != nil {
		return nil, 0, s.listErr
	}
	s.lastQuery = q
	return s.listItems, s.total, nil
}

func (s *matchRepoStub) Update(ctx context.Context, m *model.Match) error {
	if s.updateErr != nil {
		return s.updateErr
	}
	s.items[m.ID] = m
	return nil
}

func (s *matchRepoStub) Delete(ctx context.Context, id uint) error {
	if s.deleteErr != nil {
		return s.deleteErr
	}
	if _, ok := s.items[id]; !ok {
		return repository.ErrNotFound
	}
	s.deleteCnt++
	delete(s.items, id)
	return nil
}

type userRepoStub struct {
	users     map[string]*model.User
	byID      map[uint]*model.User
	roles     map[string]*model.Role
	nextID    uint
	createErr error
	getErr    error
}

func newUserRepo(roles ...string) *userRepoStub {
	s := &userRepoStub{
		users:  map[string]*model.User{},
		byID:   map[uint]*model.User{},
		roles:  map[string]*model.Role{},
		nextID: 0,
	}
	for i, r := range roles {
		s.roles[r] = &model.Role{ID: uint(i + 1), Name: r}
	}
	return s
}

func (s *userRepoStub) Create(ctx context.Context, user *model.User) error {
	if s.createErr != nil {
		return s.createErr
	}
	if _, exists := s.users[user.Email]; exists {
		return repository.ErrDuplicate
	}
	s.nextID++
	user.ID = s.nextID
	s.users[user.Email] = user
	s.byID[user.ID] = user
	return nil
}

func (s *userRepoStub) GetByEmail(ctx context.Context, email string) (*model.User, error) {
	if s.getErr != nil {
		return nil, s.getErr
	}
	u, ok := s.users[email]
	if !ok {
		return nil, repository.ErrNotFound
	}
	return u, nil
}

func (s *userRepoStub) GetByID(ctx context.Context, id uint) (*model.User, error) {
	u, ok := s.byID[id]
	if !ok {
		return nil, repository.ErrNotFound
	}
	return u, nil
}

func (s *userRepoStub) RoleByName(ctx context.Context, name string) (*model.Role, error) {
	r, ok := s.roles[name]
	if !ok {
		return nil, repository.ErrNotFound
	}
	return r, nil
}

type predictionRepoStub struct {
	byMatch   map[uint]*model.Prediction
	upsertErr error
	getErr    error
	upserts   int
}

func newPredictionRepo() *predictionRepoStub {
	return &predictionRepoStub{byMatch: map[uint]*model.Prediction{}}
}

func (s *predictionRepoStub) GetByMatchID(ctx context.Context, matchID uint) (*model.Prediction, error) {
	if s.getErr != nil {
		return nil, s.getErr
	}
	p, ok := s.byMatch[matchID]
	if !ok {
		return nil, repository.ErrNotFound
	}
	return p, nil
}

func (s *predictionRepoStub) Upsert(ctx context.Context, p *model.Prediction) error {
	if s.upsertErr != nil {
		return s.upsertErr
	}
	if _, exists := s.byMatch[p.MatchID]; exists {
		return repository.ErrDuplicate
	}
	s.upserts++
	p.ID = 1
	s.byMatch[p.MatchID] = p
	return nil
}

type auditRepoStub struct {
	entries []*model.AuditLog
	err     error
	items   []model.AuditLog
	total   int64
	query   repository.AuditQuery
}

func (s *auditRepoStub) Create(ctx context.Context, e *model.AuditLog) error {
	if s.err != nil {
		return s.err
	}
	s.entries = append(s.entries, e)
	return nil
}

func (s *auditRepoStub) List(ctx context.Context, q repository.AuditQuery) ([]model.AuditLog, int64, error) {
	s.query = q
	return s.items, s.total, nil
}

type sessionRepoStub struct {
	byToken map[string]*model.Session
	created []*model.Session
	revoked []string
	err     error
}

func newSessionRepo() *sessionRepoStub {
	return &sessionRepoStub{byToken: map[string]*model.Session{}}
}

func (s *sessionRepoStub) Create(ctx context.Context, session *model.Session) error {
	if s.err != nil {
		return s.err
	}
	s.byToken[session.TokenID] = session
	s.created = append(s.created, session)
	return nil
}

func (s *sessionRepoStub) GetByTokenID(ctx context.Context, tokenID string) (*model.Session, error) {
	session, ok := s.byToken[tokenID]
	if !ok {
		return nil, repository.ErrNotFound
	}
	return session, nil
}

func (s *sessionRepoStub) Revoke(ctx context.Context, tokenID string, at time.Time) error {
	s.revoked = append(s.revoked, tokenID)
	if session, ok := s.byToken[tokenID]; ok {
		session.RevokedAt = &at
	}
	return nil
}

func (s *sessionRepoStub) RevokeAllForUser(ctx context.Context, userID uint, at time.Time) error {
	return nil
}

// txStub выполняет функцию без реальной транзакции и считает вызовы.
type txStub struct {
	calls int
	err   error
}

func (t *txStub) WithTx(ctx context.Context, fn func(ctx context.Context) error) error {
	t.calls++
	if t.err != nil {
		return t.err
	}
	return fn(ctx)
}

// mlClientStub — подставной модуль ИИ.
type mlClientStub struct {
	probs ml.Probabilities
	err   error
	calls int
	home  string
	away  string
}

func (m *mlClientStub) Predict(ctx context.Context, home, away string) (ml.Probabilities, error) {
	m.calls++
	m.home, m.away = home, away
	if m.err != nil {
		return ml.Probabilities{}, m.err
	}
	return m.probs, nil
}

// --- Общие помощники --------------------------------------------------------

func testJWTConfig() config.JWTConfig {
	return config.JWTConfig{
		Secret: "test-secret-key-that-is-long-enough-1234567890",
		TTL:    time.Hour,
		Issuer: "football-stats-test",
	}
}

func testActor() dto.Actor {
	return dto.Actor{
		ID:        7,
		Username:  "operator1",
		Role:      "operator",
		IP:        "192.0.2.10",
		UserAgent: "Mozilla/5.0 (test)",
		RequestID: "req-1",
	}
}

func hasError(err error, target error) bool { return stderrors.Is(err, target) }
