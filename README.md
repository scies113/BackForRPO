# GoBackendFootball — сервис статистики и прогнозирования футбольных матчей

Бэкенд на Go + ML-микросервис на Python (FastAPI/XGBoost) + PostgreSQL.
Веб-интерфейс — статический (vanilla JS), раздаётся тем же сервером.

**Версия:** 5.1.1 — КР1 «Оптимизация ядра», проверка 13 ноября 2026
**Отчёт по КР1:** [ОТЧЁТ_КР1.html](docs/KR1/ОТЧЁТ_КР1.html) · [ОТЧЁТ_КР1.docx](docs/KR1/ОТЧЁТ_КР1.docx)
**Roadmap для агентов:** [AGENTS.md](AGENTS.md)

---

## Что изменилось в КР1

| Область | Было | Стало |
|---|---|---|
| Архитектура | handler → service → глобальный `database.DB` | слои + DI: handler → service (интерфейсы) → repository (интерфейсы) → БД |
| Тесты | прежние проверки не подтверждали бизнес-логику | покрытие **75.6%** (unit + integration; repository 80.2% на PostgreSQL) |
| Транзакции | матч и аудит писались раздельно | одна транзакция на операцию (`TxManager`), аудит fail-closed |
| Сессии | logout удалял только cookie | серверные сессии (`jti`), отзыв токена при выходе |
| Аудит | 6 полей, только успешные операции | + IP, User-Agent, `request_id`, `detail`, признак успеха; фиксация отказов и неудачных входов |
| Валидация | биндинг в gorm-модель (mass-assignment) | DTO + декларативная валидация + понятные сообщения на русском |
| Защита | нет ограничений | rate limit, security headers (CSP/HSTS/X-Frame-Options), request-id, лимит тела |
| Надёжность | `r.Run()`, без таймаутов | `http.Server` с таймаутами + graceful shutdown |
| Конфиг | `os.Getenv` в 6 местах | `internal/config` с валидацией и fail-fast |

Проверка КР1 дополнила реализацию: карта rate limiter ограничена 50 000 IP,
очистка больше не запускается на каждом запросе при заполнении. Регистрация,
вход и выход объединяют изменения сессии с аудитом в транзакции. Миграция
`000008` добавляет частичные составные индексы для сортировки матчей и аудита.

Повторные измерения на локальном стенде: ML-клиент **264,4 → 179,2 мкс/оп**,
**117 → 100 аллокаций/оп**; SELECT страницы матчей на 100 000 строк
**0,511 → 0,113 мс** (медианы). Это измерения отдельных операций, а не
нагрузочный тест всего API. Методика и исходные протоколы:
[результаты проверки](docs/KR1/REVIEW.md).

`ML_TIMEOUT` ограничивает **весь вызов Predict**, включая повторы и задержки.
HTTP 429/5xx допускают повтор; 400/422 означают ошибку входных данных,
остальные 4xx — ошибку протокола. `/readyz` при отказе БД отвечает
`503 {"status":"not ready"}` без внутренних подробностей.

По умолчанию прокси-заголовки не считаются доверенными
(`SetTrustedProxies(nil)`). Перед размещением за reverse proxy необходимо
явно настроить его доверенные адреса, чтобы rate limit и аудит видели IP клиентов.

---

## Архитектура

```
┌────────────┐   HTTP    ┌──────────────────────────────────────────────────────┐
│  Браузер   │ ────────► │  middleware: RequestID → Recovery → AccessLog →      │
│  (SPA/JS)  │           │  SecurityHeaders → CORS → BodyLimit → RateLimit →    │
└────────────┘           │  Auth (JWT + сессия) → RequireRoles (RBAC)           │
                         ├──────────────────────────────────────────────────────┤
                         │  handler   — разбор DTO, коды ответов                │
                         │      │                                               │
                         │  service   — бизнес-правила, транзакции, аудит       │
                         │      │                        │                      │
                         │  repository (интерфейсы)   ml.Client (HTTP)          │
                         └──────┼────────────────────────┼──────────────────────┘
                                │                        │
                         ┌──────▼──────┐          ┌──────▼──────┐
                         │ PostgreSQL  │          │  FastAPI    │
                         │ matches,    │          │  XGBoost    │
                         │ audit_logs, │          │  /predict   │
                         │ sessions... │          └─────────────┘
                         └─────────────┘
```

Ключевое: сервисы зависят от **интерфейсов**, объявленных на стороне потребителя
(`internal/repository/interfaces.go`, `internal/handler/interfaces.go`), а не от
`*gorm.DB`. Поэтому бизнес-логика тестируется без PostgreSQL — подставными
репозиториями в памяти.

---

## API

Все защищённые методы принимают `Authorization: Bearer <token>` или HttpOnly cookie `token`.

| Метод | Путь | Роли | Описание |
|---|---|---|---|
| POST | `/api/register` | все | регистрация, роль `user` |
| POST | `/api/login` | все | вход, выдаёт токен + cookie |
| POST | `/api/logout` | авторизованные | отзыв текущей сессии |
| GET | `/api/me` | авторизованные | профиль из токена |
| GET | `/api/matches` | авторизованные | список: `page`, `limit`, `team`, `date_from`, `date_to`, `upcoming` |
| GET | `/api/matches/:id` | авторизованные | матч по ID |
| POST | `/api/matches` | admin, operator, analyst | создание |
| PUT | `/api/matches/:id` | admin, operator, analyst | изменение |
| DELETE | `/api/matches/:id` | admin, operator, analyst | удаление |
| POST | `/api/predict/:id` | admin, analyst | прогноз (кэшируется) |
| GET | `/api/matches/:id/analysis` | admin, analyst | статистика модели и составы команд с номерами игроков |
| POST | `/api/matches/:id/analysis` | admin, analyst | сравнение V3-B и V3-C в процентах |
| GET | `/api/audit` | admin | журнал: `user_id`, `action`, `date_from`, `date_to`, `page`, `limit` |
| POST | `/api/admin/users` | admin | создание пользователя с ролью |
| GET | `/healthz`, `/readyz` | — | пробы для оркестратора |
| GET | `/swagger/index.html` | admin | Swagger UI |

### Формат ответов

```json
// GET /api/matches
{
  "data": [
    { "id": 1, "home_team": "Arsenal", "away_team": "Chelsea",
      "match_date": "2026-06-01T15:00:00Z", "prediction": null }
  ],
  "pagination": { "page": 1, "limit": 20, "total": 1, "total_pages": 1 }
}
```

```json
// ошибка
{ "code": "MATCH_NOT_FOUND", "message": "Матч не найден", "status": 404 }
```

> **Обратите внимание:** `GET /api/matches` и `GET /api/audit` теперь возвращают
> объект с `data` и `pagination` (раньше — массив). Создание пользователя
> перенесено с `POST /api/admin/register` на `POST /api/admin/users` и больше
> не подменяет сессию администратора.

---

## Матрица прав

| Эндпоинт | admin | operator | analyst | user |
|---|---|---|---|---|
| чтение матчей, `/api/me` | ✅ | ✅ | ✅ | ✅ |
| создание/изменение/удаление матчей | ✅ | ✅ | ✅ | ❌ |
| прогноз ИИ | ✅ | ❌ | ✅ | ❌ |
| журнал аудита, создание пользователей, Swagger | ✅ | ❌ | ❌ | ❌ |

Роль хранится в JWT и подтверждается серверной сессией. Отказы в доступе
пишутся в журнал аудита (`ACCESS_DENIED`) вместе с путём запроса.

---

## Тестирование

```bash
go test ./internal/... -count=1 -cover

# интеграционные тесты репозиториев (нужна запущенная БД)
TEST_DB_DSN="host=localhost port=5433 user=postgres password=<pwd> dbname=football_stats sslmode=disable" \
  go test ./internal/repository -tags=integration -count=1 -cover

# покрытие целиком
go test -tags=integration ./internal/... -coverprofile=coverage.out
go tool cover -func=coverage.out | tail -1
```

| Пакет | Покрытие | Что проверяется |
|---|---|---|
| `internal/dto` | 96.8% | маппинг моделей и пагинация |
| `internal/router` | 98.2% | middleware, RBAC, прокси-заголовки, безопасная готовность |
| `internal/ml` | 94.0% | клиент ML: контракт ответа, повторы, общий таймаут |
| `internal/apperrors` | 90.9% | коды ошибок, `errors.Is`, отсутствие утечки деталей |
| `internal/service` | 89.4% | бизнес-правила, аудит, реальный откат сессий |
| `internal/token` | 87.5% | JWT: подпись, срок, alg=none, обязательный `jti` |
| `internal/config` | 87.3% | валидация окружения, fail-fast |
| `internal/repository` | 80.2% | интеграционные на PostgreSQL: CRUD, фильтры, ограничения |
| `internal/handler` | 65.2% | DTO, коды ответов, cookie, формат ошибок |
| `internal/middleware` | 67.7% | авторизация, RBAC, границы карты rate limiter |
| **итого** | **75.6%** | 810 из 1072 операторов; unit + integration |

Дополнительно: живой прогон на PostgreSQL (18 HTTP-проверок, протокол в
`docs/KR1/metrics/review-live.json`) и бенчмарк ML-клиента
(`go test ./internal/ml -bench BenchmarkPredict -benchmem`).

Подробный отчёт с диаграммами — в каталоге `docs/KR1/`.

---

## Конфигурация

Все переменные проверяются при старте (`internal/config`). Пример — `.env.example`.

| Переменная | По умолчанию | Примечание |
|---|---|---|
| `APP_ENV` | `development` | `production` отключает AutoMigrate и требует HTTPS-cookie |
| `DB_AUTO_MIGRATE` | `false` | автосоздание таблиц; только для dev, схема — миграциями |
| `JWT_SECRET` | — | **обязательна**, ≥32 символов |
| `JWT_TTL` | `24h` | срок жизни токена (`24h` или `24`) |
| `COOKIE_SECURE` | `false` | в `production` обязана быть `true` |
| `CORS_ALLOWED_ORIGINS` | пусто | список origin через запятую |
| `RATE_LIMIT_RPS` / `RATE_LIMIT_BURST` | `20` / `40` | лимит на IP |
| `ML_PREDICT_URL` / `ML_TIMEOUT` / `ML_RETRIES` | `localhost:8000/predict`, `8s`, `2` | клиент ML |
| `LOG_LEVEL` | `info` | `debug`/`info`/`warn`/`error` |

---

## Запуск

### Docker Compose

```bash
docker compose up -d --wait db
go run ./cmd/migrate -direction=up
docker compose up -d --build --wait ml app
```

- приложение: http://localhost:8080
- Swagger (admin): http://localhost:8080/swagger/index.html
- ML-сервис: `http://ml:8000` для Go в Compose, `http://localhost:8000/health` с хоста

`app` ждёт `service_healthy` от БД и ML и получает `stop_grace_period: 15s`,
поэтому `docker stop` не рвёт активные запросы.

### Локально

```bash
cp .env.example .env      # заполнить DB_* и JWT_SECRET (≥32 символов)
go run ./cmd/migrate -direction=up
go run ./cmd/api
```

Для прогнозов отдельно запустите ML-сервис на Python 3.11. Для Go его адрес
по умолчанию `http://localhost:8000/predict`.

```bash
python -m pip install -r ml_model/requirements.txt
python -m uvicorn app:app --app-dir ml_model --port 8000
```

### ML v3

Go вызывает FastAPI при первом `POST /api/predict/:id` для матча и сохраняет
вероятности в процентах вместе с `model_version` из ответа модели. Обычный
запрос по двум командам использует V3-B (`v3.0-b`). V3-C используется в сценариях
аналитика и доступен в FastAPI с `mode: "v3_c"`. Список команд доступен на
`GET /teams` ML-сервиса. Обученные артефакты уже входят в `ml_model/`.

Миграция `000009` добавляет версию к сохранённым прогнозам. Предыдущие прогнозы
сохраняют метку `v1.0`, а повторный запрос возвращает версию сохранённого прогноза.
Исходные эксперименты и экспорт артефактов описаны в [ветке `ml_v2`](https://github.com/scies113/BackForRPO/tree/2cf48d9652376fd5256b25e8b523315d2c0039f3/ml_model_v2).

На странице `/predict` кнопка «Анализ матча» открывает статистику модели,
стартовые составы на поле и сравнение вероятностей. Аналитик может выбрать
по 11 игроков, отметить травмы и задать погоду и дисквалификации. Сравнение
вычисляется по запросу. Сохранение обычного прогноза доступно в карточке матча.

`GET /api/matches/:id/analysis` возвращает дату среза, погоду по умолчанию,
показатели модели и массивы игроков хозяев и гостей. Для расчёта `POST` принимает
`home_xi` и `away_xi` с 11 разными `id` из заявки каждой команды. Поля
`home_injured` и `away_injured` принимают `id` травмированных из той же заявки.
Погода задаётся полями `weather_temp_c`, `weather_precip_mm`, `weather_wind_kmh`,
`weather_humidity_pct`. Число дисквалификаций задаётся `home_red_suspensions`
и `away_red_suspensions`. В ответе `baseline` и `scenario` содержат три
вероятности в процентах и `model_version` каждой модели.

Имена, схемы и номера относятся к историческим данным. Номера в
`ml_model/shirt_numbers.json` взяты из последней доступной заявки игрока за
клуб в сезоне к дате стартового состава. Источник — [OpenPlay v0.1.0, Noah Bair](https://github.com/nlbair/openplay).
Файл воспроизводится командой `python ml_model/tools/export_shirt_numbers.py path/to/lineups.parquet`
в окружении с DuckDB. Parquet для текущих артефактов хранится в [ветке `ml_v2`](https://github.com/scies113/BackForRPO/tree/2cf48d9652376fd5256b25e8b523315d2c0039f3/ml_model_v2/data/openplay).

### Миграции

```bash
go run ./cmd/migrate -direction=up
go run ./cmd/migrate -direction=down
go run ./cmd/migrate -direction=force -version=7
```

Схема меняется миграциями; `AutoMigrate` работает только при `APP_ENV != production`
и предназначен для локальной разработки.

---

## Структура проекта

```
cmd/
  api/main.go              точка входа: конфиг, DI, HTTP-сервер, graceful shutdown
  migrate/main.go          CLI миграций
internal/
  apperrors/               типизированные ошибки + единый формат ответа
  config/                  загрузка и валидация окружения (fail-fast)
  database/                пул соединений, AutoMigrate (dev), сиды
  dto/                     запросы/ответы, маппинг, пагинация
  handler/                 HTTP-слой (тонкий), интерфейсы сервисов
  logger/                  log/slog: JSON в prod, текст в dev
  middleware/              request id, recovery, access log, CORS, security
                           headers, rate limit, JWT, RBAC
  ml/                      HTTP-клиент к ML-сервису (ретраи, таймауты)
  model/                   gorm-модели
  repository/              интерфейсы + gorm-реализации + транзакции
  router/                  сборка маршрутов и middleware
  service/                 бизнес-логика
  token/                   выпуск/проверка JWT (HS256, jti)
frontend/                  статический интерфейс
ml_model/                  FastAPI + XGBoost
migrations/                SQL-миграции (up/down)
docs/KR1/                  отчёт по КР1, диаграммы, метрики, протокол прогона
AGENTS.md                  карта проекта и roadmap для агентов
```
