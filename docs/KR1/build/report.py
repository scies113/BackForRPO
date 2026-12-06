"""Reproducible KR1 report. One content model for DOCX and HTML.

Run summarize_review.py first. Raw measurements remain in ../metrics.
"""
from pathlib import Path
import html
import json
import re

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
M = json.loads((ROOT / "metrics/review-summary.json").read_text(encoding="utf-8"))
LIVE = json.loads((ROOT / "metrics/review-live.json").read_text(encoding="utf-8"))
TITLE = "Оптимизация ядра бэкенда GoBackendFootball"
SUBTITLE = "Отчёт по первой контрольной работе"
BLACK = RGBColor(0, 0, 0)


def median(name, metric):
    return M["benchmarks"][name][metric]["median"]


def num(value, digits=1):
    return f"{value:.{digits}f}".replace(".", ",")


ML_OLD = "BenchmarkPredict_PerRequestClient-4"
ML_NEW = "BenchmarkPredict_SharedClient-4"
RATE_OLD = "BenchmarkRateLimiterSaturated/Legacy-4"
RATE_NEW = "BenchmarkRateLimiterSaturated/Fixed-4"
COV = num(M["coverage_total"])
SQL = M["sql_ms"]

# Each page has one purpose. Explicit page breaks keep tables, evidence and
# explanations together across Word and LibreOffice.
PAGES = [
[
("title", TITLE),
("subtitle", SUBTITLE),
("meta", [("Дисциплина", "Создание программного обеспечения"), ("Группа", "ЭФБО-12-24"),
           ("Выполнил", "____________________________"), ("Дата проверки", "13 ноября 2026 года")]),
("h1", "Результат работы"),
("p", "Выполнена оптимизация серверного ядра сервиса статистики и прогнозирования футбольных матчей. "
       "Переработаны зависимости между слоями, ограничено потребление ресурсов, улучшены запросы к PostgreSQL "
       "и HTTP-взаимодействие с сервисом прогнозирования. Корректность подтверждена модульными, интеграционными "
       "и живыми HTTP-проверками. Обучение XGBoost и качество прогнозов относятся ко второй контрольной работе."),
("table", (["Измерение", "До", "После"], [
    ["ML-клиент при параллельной нагрузке", num(median(ML_OLD,"ns/op")/1000)+" мкс/оп", num(median(ML_NEW,"ns/op")/1000)+" мкс/оп"],
    ["Список матчей на 100 000 строк", num(SQL["matches_before"]["median"],3)+" мс", num(SQL["matches_after"]["median"],3)+" мс"],
    ["Аудит по пользователю на 100 000 строк", num(SQL["audit_before"]["median"],3)+" мс", num(SQL["audit_after"]["median"],3)+" мс"],
    ["Покрытие internal с интеграционными тестами", "74,4%", COV+"%"],
], [9.0,3.8,3.8])),
("p", "В таблице приведены медианы локальных измерений. Для ML сравниваются два варианта транспорта с одинаковой "
       "сериализацией и проверкой ответа; для SQL — один запрос и один набор синтетических данных до и после "
       "добавления индекса. Покрытие 74,4% относится к предыдущему состоянию КР1, а не к исходному проекту прошлого семестра."),
("p", "Главный результат — измеримые улучшения отдельных участков ядра при сохранении проверяемого поведения API. "
       "Предельная пропускная способность всей системы и задержки p95 под пользовательской нагрузкой в этой работе не определялись."),
],
[
("h1", "1 Объект и методика проверки"),
("p", "Объект проверки — Go-бэкенд, его обращения к PostgreSQL и клиент Python-сервиса. Стек стенда: "
       "Go 1.25.1, Windows amd64, Intel Core i5-13420H, PostgreSQL 15 в Docker. Схема после изменений — версия 8. "
       "Живой прогон выполнен на отдельной базе football_kr1_review; SQL-эксперимент использовал временные таблицы и ROLLBACK."),
("h2", "1 1 Три состояния проекта"),
("p", "Для оценки различаются исходный проект прошлого семестра, ранее подготовленная версия КР1 и версия после "
       "проверки 13 ноября. Отделение слоёв, DTO, серверные сессии, пагинация и основная инфраструктура тестов уже "
       "были реализованы до этой проверки. Новые измерения не выдаются за полный нагрузочный тест старой и новой версии приложения."),
("table", (["Область", "Подтверждено кодом", "Уточнение после проверки"], [
 ["Архитектура", "handler → service → repository; DI в cmd/api", "Разделение улучшает тестируемость; само по себе не доказывает ускорение"],
 ["Транзакции", "Матчи и прогнозы записываются вместе с аудитом", "Регистрация, вход и выход также объединены с сессиями в транзакцию"],
 ["Ограничитель", "Token bucket и периодическая очистка", "Исправлены сканирование при заполнении и отсутствие жёсткой границы карты"],
 ["Индексы", "Миграции 000006 и 000007", "Миграция 000008 учитывает второй ключ сортировки и мягкое удаление"],
 ["ML-клиент", "Общий Transport, повторы, таймаут", "Единый бюджет времени и более строгая проверка ответа"],
 ["Проверки", "Unit и integration тесты", "Заданный DSN с недоступной БД теперь приводит к ошибке, а не пропуску"],
], [3.0,6.4,7.2])),
("h2", "1 2 Критерии оптимизации"),
("p", "Улучшение производительности принимается, если сравниваются одинаковые операции и сохранён исходный протокол. "
       "Изменение ресурсов оценивается по аллокациям, TCP-соединениям и размеру карты. Надёжность оценивается отдельно: "
       "откат операции при сбое аудита, отмена по контексту, предсказуемые коды ошибок. Эти свойства не подменяют измерение скорости."),
],
[
("h1", "2 Архитектура и целостность данных"),
("p", "HTTP-обработчик проверяет запрос через DTO и вызывает сервис. Сервис содержит бизнес-правила и получает "
       "хранилища, менеджер транзакций и ML-клиент через конструктор. Реализация репозитория использует "
       "repository.Conn(ctx, db), поэтому внутри транзакции выбирается соединение из контекста. Сервисный слой не импортирует GORM."),
("image", ("review-architecture.png", "Рисунок 1 — Зависимости серверного ядра")),
("h2", "2 1 Транзакционная граница"),
("p", "Создание, изменение и удаление матча, а также сохранение нового прогноза выполняются вместе с аудитом. "
       "Проверка выявила неполную границу в аутентификации: регистрация фиксировала пользователя до создания сессии, "
       "а вход и выход использовали LogSafe после изменения сессии. Ошибка аудита могла быть проигнорирована."),
("p", "После исправления регистрация объединяет пользователя, запись CREATE и сессию; вход объединяет сессию "
       "и LOGIN; выход объединяет отзыв сессии и LOGOUT. Ошибка любой записи возвращается вызывающему коду и "
       "откатывает всю операцию. Проверка пароля и вычисление его хеша остаются за пределами транзакции, чтобы не "
       "удерживать соединение БД во время затратной CPU-операции."),
("code", "tx.WithTx(ctx, func(ctx context.Context) error {\n    // изменение данных через repository.Conn\n    // запись аудита через то же соединение\n    // ошибка любого шага отменяет всю операцию\n})"),
("h2", "2 2 Что подтверждают тесты"),
("p", "Unit-тесты проверяют возврат ошибки аудита. Интеграционный тест атомарности сессий "
       "дополнительно проверяет реальный откат PostgreSQL: пользователь после неудачной регистрации отсутствует, "
       "после неудачного входа нет новой сессии, после неудачного выхода исходная сессия остаётся активной. "
       "Для неудачных попыток входа и отказов в доступе сохранён best-effort аудит: отказ в доступе действует и при недоступности журнала."),
],
[
("h1", "3 Ограничение времени и памяти middleware"),
("p", "Ограничитель запросов хранит token bucket для IP. В прежнем условии очистка запускалась либо по времени, "
       "либо при размере карты от 50 000 элементов. Если записи были активными, очистка ничего не удаляла, "
       "но снова проходила всю карту на следующем запросе под общей блокировкой. Новые адреса при этом продолжали добавляться."),
("h2", "3 1 Изменение алгоритма"),
("p", "Очистка выполняется не чаще одного раза в минуту. Размер карты ограничен 50 000 ключами. "
       "Если свободного места нет, новый ключ получает отказ до очередной очистки; существующие ключи продолжают "
       "использовать свои токены. Удаляются только записи старше десяти минут, чей запас токенов уже полностью "
       "восстановился. Это исключает сброс очень медленного лимита из-за удаления записи."),
("table", (["Характеристика", "Ранее", "После изменения"], [
 ["Очистка при заполненной карте", "O(N) на каждый вызов", "O(N) не чаще раза в минуту"],
 ["Обычный вызов между очистками", "Зависел от заполнения", "Ожидаемое O(1)"],
 ["Количество записей", "Могло превысить 50 000", "Не более 50 000"],
 ["Вытеснение активных IP", "Не ограничивало рост", "Не используется; новый ключ получает 429"],
], [6.4,5.1,5.1])),
("h2", "3 2 Эксперимент при насыщении"),
("p", "Бенчмарк фиксирует одинаковые 50 000 активных ключей и неизменное время. Legacy воспроизводит прежний "
       "проход карты, Fixed вызывает текущий Allow. Пять запусков по одной секунде, GOMAXPROCS=4. "
       "Медиана прежнего пути — "+num(median(RATE_OLD,"ns/op")/1e6,3)+" мс/оп, нового — "+num(median(RATE_NEW,"ns/op"),2)+
       " нс/оп; оба варианта не выделяют память на операцию. Это стоимость конкретного вызова при насыщении, "
       "а не ускорение всего HTTP-запроса. Минутная очистка по-прежнему выполняет линейный проход под блокировкой."),
("h2", "3 3 Доверие к адресу клиента"),
("p", "Gin больше не доверяет произвольному X-Forwarded-For: для прямого подключения установлено "
       "SetTrustedProxies(nil). Регрессионный тест меняет этот заголовок и подтверждает, что лимит не сбрасывается. "
       "При размещении за reverse proxy требуется явно настроить доверенные адреса прокси, иначе клиенты будут "
       "учитываться по адресу самого прокси. Распределённый лимит между инстансами относится к КР3."),
],
[
("h1", "4 Оптимизация SQL запросов"),
("p", "Ранее добавленные индексы по дате матча и паре «пользователь, время аудита» полезны, но не полностью "
       "соответствуют ORDER BY: приложение сортирует ещё и по id. Кроме того, запросы GORM исключают строки "
       "с deleted_at, а обычный индекс продолжает их хранить. Миграция 000008 добавляет два частичных составных индекса."),
("code", "CREATE INDEX idx_matches_active_date_id\n  ON matches(match_date, id) WHERE deleted_at IS NULL;\nCREATE INDEX idx_audit_active_user_time_id\n  ON audit_logs(user_id, timestamp DESC, id DESC)\n  WHERE deleted_at IS NULL;"),
("h2", "4 1 Условия эксперимента"),
("p", "Скрипт query-plan-experiment.sql создаёт по 100 000 строк во временных копиях таблиц, 20% строк помечены "
       "удалёнными. Для матчей даты повторяются блоками по 1000 строк; для аудита используются 100 пользователей "
       "и повторяющиеся отметки времени. В обеих фазах выполняется SELECT * с LIMIT 50 и тем же ORDER BY, "
       "что в репозиториях. Планировщик не принуждается к использованию индекса. После каждой индексации вызывается ANALYZE."),
("table", (["Запрос и показатель", "До", "После"], [
 ["Матчи, медиана 3 запусков", num(SQL["matches_before"]["median"],3)+" мс", num(SQL["matches_after"]["median"],3)+" мс"],
 ["Матчи, строки из Index Scan", "801", "50"],
 ["Матчи, локальные буферы после прогрева", "11", "4"],
 ["Аудит user_id=42, медиана", num(SQL["audit_before"]["median"],3)+" мс", num(SQL["audit_after"]["median"],3)+" мс"],
 ["Дополнительная сортировка", "Incremental Sort", "Отсутствует"],
], [9.0,3.8,3.8])),
("p", "Из плана исчезает Incremental Sort; для списка матчей уменьшается число прочитанных строк. "
       "Время EXPLAIN ANALYZE включает инструментирование и не включает сетевой обмен API. Полученные величины "
       "характеризуют выбранное распределение данных; на маленькой таблице PostgreSQL может предпочесть последовательное чтение."),
("h2", "4 2 Цена и границы улучшения"),
("p", "Новые индексы занимают место и увеличивают стоимость вставок и обновлений. Старые индексы сохранены: "
       "их удаление требует отдельного анализа нагрузки. Эксперимент не измеряет COUNT, загрузку прогнозов через Preload, "
       "глубокий OFFSET и общий журнал без фильтра по пользователю. Для отката добавлена парная down-миграция 000008; "
       "данные и поля API миграция не меняет."),
],
[
("h1", "5 Оптимизация обращения к ML сервису"),
("p", "КР1 изменяет транспортный клиент Go, сохраняя модель и её признаки. Общий http.Client использует "
       "собственный Transport с MaxIdleConnsPerHost=20. В исходном варианте клиент создавался на вызов, но "
       "http.DefaultTransport уже переиспользовал TCP-соединения; поэтому утверждать, что соединения прежде "
       "не переиспользовались вообще, было бы неверно."),
("h2", "5 1 Сопоставимый бенчмарк"),
("p", "Старый бенчмарк выполнял в вариантах разную обработку ответа. Теперь оба вызывают один Predict: "
       "одинаковые JSON-сериализация, чтение и валидация. Первый создаёт http.Client на операцию с общим "
       "транспортом по умолчанию, второй использует общий настроенный клиент. Тестовый сервер имитирует "
       "задержку 200 мкс. Выполнены пять запусков по одной секунде, GOMAXPROCS=4 и SetParallelism(2), то есть восемь работников."),
("table", (["Медиана 5 запусков", "На каждый вызов", "Общий клиент"], [
 ["Время, мкс/оп", num(median(ML_OLD,"ns/op")/1000),num(median(ML_NEW,"ns/op")/1000)],
 ["Байт/оп", str(int(median(ML_OLD,"B/op"))),str(int(median(ML_NEW,"B/op")))],
 ["Аллокаций/оп", str(int(median(ML_OLD,"allocs/op"))),str(int(median(ML_NEW,"allocs/op")))],
 ["TCP-соединений/оп",num(median(ML_OLD,"tcp-conns/op"),5),num(median(ML_NEW,"tcp-conns/op"),5)],
], [8.2,4.2,4.2])),
("p", "Медиана времени ниже на "+num((1-median(ML_NEW,"ns/op")/median(ML_OLD,"ns/op"))*100)+
       "%. Память на операцию ниже на "+num((1-median(ML_NEW,"B/op")/median(ML_OLD,"B/op"))*100)+
       "%. Диапазон времени общего клиента — "+num(M["benchmarks"][ML_NEW]["ns/op"]["min"]/1000)+"–"+
       num(M["benchmarks"][ML_NEW]["ns/op"]["max"]/1000)+" мкс. Разброс показывает влияние стенда; статистическая "
       "значимость и работа при сотнях одновременных обращений отдельно не проверялись."),
("h2", "5 2 Контролируемая деградация"),
("p", "ML_TIMEOUT теперь ограничивает весь Predict, включая попытки и задержки между ними. При отмене "
       "контекста работа прекращается. HTTP 400 и 422 означают ошибку входных данных; 429 и 5xx допускают "
       "повтор, остальные 4xx считаются ошибкой протокола. Ответ ограничен 64 KiB, все три вероятности обязательны "
       "и не могут быть null. Проверяются диапазон [0,1], конечность чисел и сумма в пределах [0,95; 1,05] "
       "с учётом округления. Допуск сохранён из предыдущей реализации."),
("p", "Бюджет времени подтверждён тестом с быстрым 503 и длинным backoff: второй запрос не отправляется "
       "после истечения общего срока. Живой API при недоступном ML возвращает 502 с безопасным сообщением."),
],
[
("h1", "6 Регрессионные и интеграционные проверки"),
("p", "Проверка выполнена командой go test ./internal/... -tags=integration -count=1 с заданным TEST_DB_DSN. "
       "Общее покрытие рассчитано по числу операторов, а не средним арифметическим процентов пакетов. "
       "Из "+str(M["coverage_statements"])+" операторов покрыто "+str(M["coverage_covered"])+", итог — "+COV+"%."),
("table", (["Пакет", "Покрытие", "Предмет проверки"], [
 [p, num(M["coverage"][p])+"%", text] for p,text in [
 ("router","Маршруты, RBAC, прокси-заголовки, /readyz"), ("dto","Преобразования и пагинация"),
 ("ml","Контракт ответа, повторы и общий таймаут"), ("apperrors","Коды и безопасные сообщения"),
 ("service","Правила, аудит, откат сессий"), ("token","Подпись и обязательные claims"),
 ("config","Валидация окружения"), ("repository","CRUD и ограничения на PostgreSQL"),
 ("middleware","Авторизация и ограничитель"), ("handler","HTTP-ответы и cookie"),
 ("database","Пакет не покрыт данным профилем"), ("logger","Пакет не покрыт данным профилем"),
 ("model","Методы модели не покрыты этим профилем"),
 ]], [3.8,2.6,10.2])),
("h2", "6 1 Изменение инфраструктуры тестов"),
("p", "Интеграционные тесты репозитория больше не вызывают AutoMigrate. Они требуют чистую версию схемы "
       "не ниже 7, подготовленную миграциями, и закрывают пул в t.Cleanup. Если TEST_DB_DSN отсутствует, тесты "
       "пропускаются; если задан, ошибка подключения завершает тест неуспешно. Поэтому зелёный прогон с "
       "неработающей настроенной БД больше невозможен."),
("h2", "6 2 Итоги проверок"),
("p", "Сборка go build ./... и статический анализ go vet ./... завершились без замечаний; gofmt -l internal cmd "
       "не вывел файлов. Тесты с PostgreSQL завершились успешно. Порог предыдущей версии КР1 74,4% сохранён. "
       "Профиль покрытия, вывод тестов и протокол HTTP-прогона сохранены в docs/KR1/metrics. "
       "Проверка -race в текущем Windows-окружении не выполнялась; её перенос на Linux CI остаётся задачей КР3."),
],
[
("h1", "7 Живой прогон API и безопасность"),
("p", "На отдельной базе с миграциями 000001–000008 запущен собранный Go API на порту 18081. "
       "ML намеренно недоступен. Прогон завершён: "+str(sum(bool(r["pass"]) for r in LIVE))+" из "+str(len(LIVE))+
       " проверок успешны. Проверены не только коды HTTP, но и игнорирование клиентского id, запись отказа "
       "с success=false и недействительность отозванного токена."),
("table", (["Сценарии", "Ожидаемое поведение"], [
 ["/healthz и /readyz", "200; готовность подтверждает доступность PostgreSQL"],
 ["Вход администратора и регистрация", "200 и 201; выдача серверной сессии"],
 ["Создание, чтение, изменение, список матчей", "201 / 200; служебный id из JSON проигнорирован"],
 ["Запрос прогноза при недоступном ML", "502; понятное сообщение без внутренней ошибки"],
 ["Запись матча ролью user", "403; ACCESS_DENIED и success=false в аудите"],
 ["Неверный пароль и отсутствие токена", "401; доступ не предоставляется"],
 ["Удаление и повторное чтение матча", "200, затем 404"],
 ["Выход и повторное использование JWT", "200, затем 401 для отозванной сессии"],
], [8.2,8.4])),
("h2", "7 1 Сохранённые защитные механизмы"),
("p", "JSON биндится в DTO, а не в gorm-модели. JWT проверяется с ограничением алгоритма HS256, "
       "издателя и jti; состояние сессии проверяется в БД на каждом защищённом запросе. Сохраняются лимит "
       "тела, защитные заголовки, ограничение частоты и экранирование данных в интерфейсе. Проверка БД в "
       "/readyz больше не возвращает err.Error(): подробности доступны только серверному логу с request_id."),
("h2", "7 2 Как трактовать прежний протокол"),
("p", "В архивном live-run-protocol.txt от 25 октября зафиксирован ACCESS_DENIED с success=true. "
       "Это подтверждение обнаруженного тогда дефекта, а не доказательство его исправления. В прежнем "
       "тексте также были фрагменты ответов с JWT. Они удалены из протокола; новый review-live.json "
       "вообще не сохраняет тела аутентификационных ответов и токены. Исправленное поведение подтверждает новый прогон."),
],
[
("h1", "8 Ограничения и дальнейшая оптимизация"),
("p", "Проверка подтверждает улучшения выбранных операций, но не исключает дальнейших дефектов и узких мест. "
       "Приоритет следующих шагов определяется корректностью и профилем нагрузки."),
("table", (["Приоритет", "Следующий шаг", "Проверка результата"], [
 ["Высокий", "Инвалидировать прогноз при смене команд и не отдавать его для удалённого матча", "Регрессионные сценарии update → predict и delete → predict; сейчас кэш читается до матча"],
 ["Средний", "Сократить одинаковые одновременные вызовы ML при холодном кэше", "Один вызов модели на группу запросов; независимая отмена клиентов; отдельный параллельный тест"],
 ["Средний", "Измерить COUNT и глубокие страницы; при необходимости ввести cursor pagination", "EXPLAIN и HTTP p95 на 100 тыс. и 1 млн строк с одинаковыми фильтрами"],
 ["Средний", "Удалять истёкшие сессии и определить срок хранения аудита", "Регламент хранения, ограниченный batch, контроль времени блокировок"],
 ["По нагрузке", "Проверить contention общей блокировки rate limiter", "Профиль mutex и p95 во время минутной очистки; затем рассмотреть сегментацию"],
 ["КР3", "Linux CI, -race, HTTPS, refresh, распределённый лимит", "Зелёный CI и воспроизводимый стенд развёртывания"],
], [2.1,7.1,7.4])),
("h2", "8 1 Почему не добавлен произвольный кэш"),
("p", "Проверка сессии в БД обеспечивает немедленный отзыв JWT. Кэширование этого чтения без механизма "
       "инвалидации ослабило бы гарантию выхода. Сохранение прогноза в PostgreSQL уже даёт кэш результатов, "
       "но ON CONFLICT предотвращает повторную запись, а не повторный расчёт ML. Эти свойства нужно учитывать "
       "до добавления Redis или объединения запросов."),
("h2", "8 2 Граница контрольных работ"),
("p", "В КР2 планируются новые признаки, Elo без утечки будущих результатов, калибровка вероятностей, "
       "базовая модель для сравнения, версии моделей и экран аналитики. В КР1 accuracy и Brier не измерялись: "
       "транспортное ускорение Go не является улучшением качества прогноза. Полный нагрузочный прогон API "
       "с p50/p95/p99, частотой ошибок и профилями CPU/heap остаётся отдельным следующим экспериментом."),
],
[
("h1", "9 Воспроизведение и выводы"),
("h2", "9 1 Команды проверки"),
("p", "Все команды выполняются из корня проекта. Перед интеграционными тестами нужно поднять PostgreSQL, "
       "применить миграции и задать TEST_DB_DSN через окружение. В PowerShell аргументы с путями профилей "
       "рекомендуется заключать в кавычки. DSN, пароли и JWT не должны попадать в вывод и файлы отчёта."),
("code", "go run ./cmd/migrate -direction=up\ngo build ./...\ngo vet ./...\ngofmt -l internal cmd\ngo test ./internal/... -tags=integration -count=1 `\n  '-coverprofile=docs/KR1/metrics/review-coverage.out'\ngo tool cover '-func=docs/KR1/metrics/review-coverage.out'\ngo test ./internal/ml ./internal/middleware -run '^$' `\n  -bench 'BenchmarkPredict|BenchmarkRateLimiterSaturated' `\n  -benchmem -benchtime=1s -count=5 -cpu=4"),
("h2", "9 2 Подтверждающие материалы"),
("table", (["Материал в docs/KR1", "Назначение"], [
 ["metrics/review-benchmarks.txt", "Пять повторов Go-бенчмарков, память и TCP"],
 ["metrics/query-plan-experiment.sql и query-plans.txt", "Набор данных и планы EXPLAIN ANALYZE BUFFERS"],
 ["metrics/review-tests.txt и review-coverage.out", "Результаты тестов и исходный профиль покрытия"],
 ["metrics/review-live.json", "18 живых проверок без токенов и паролей"],
 ["metrics/review-summary.json", "Медианы и покрытие для сборки отчёта"],
 ["build/summarize_review.py и report.py", "Воспроизводимая сборка чисел и DOCX/HTML"],
], [9.4,7.2])),
("h2", "9 3 Вывод"),
("p", "Ядро сервиса оптимизировано в трёх измеримых направлениях: устранён повторный линейный проход "
       "карты ограничителя при насыщении, SQL-индексы согласованы с фактической сортировкой, уменьшены "
       "время и выделения памяти транспортного ML-клиента на локальном стенде. Дополнительно исправлены "
       "транзакционные границы сессий и ограничено общее время ожидания модели."),
("p", "Проверки подтверждают сохранение основных сценариев API, покрытие "+COV+"% и успешный живой прогон. "
       "Для защиты КР1 эти результаты дают воспроизводимую связь «проблема → изменение → измерение». "
       "Вывод о готовности к промышленной нагрузке требует отдельного нагрузочного теста и работ КР3."),
],
]


def architecture():
    image = Image.new("RGB", (1600, 560), "white")
    draw = ImageDraw.Draw(image)
    def font(size, bold=False):
        return ImageFont.truetype("C:/Windows/Fonts/"+("segoeuib.ttf" if bold else "segoeui.ttf"), size)
    boxes = [(30,40,450,205,"HTTP и middleware","DTO  Auth  RBAC  RateLimit"),
             (580,40,1000,205,"Сервисы","Правила  транзакции  аудит"),
             (1130,40,1550,205,"ML клиент","Общий пул  бюджет времени"),
             (580,340,1000,510,"Репозитории","Conn из контекста → PostgreSQL")]
    for x1,y1,x2,y2,title,detail in boxes:
        draw.rounded_rectangle((x1,y1,x2,y2), radius=14, fill="#F1F5F9", outline="#94A3B8", width=2)
        draw.text(((x1+x2)/2,y1+42),title,font=font(34,True),fill="#0F172A",anchor="mm")
        draw.text(((x1+x2)/2,y1+110),detail,font=font(24),fill="#334155",anchor="mm")
    for start,end in [((450,120),(580,120)), ((1000,120),(1130,120)), ((790,205),(790,340))]:
        draw.line((start,end),fill="#475569",width=4)
        x,y=end
        if start[1]==end[1]: draw.polygon([(x,y),(x-16,y-9),(x-16,y+9)],fill="#475569")
        else: draw.polygon([(x,y),(x-9,y-16),(x+9,y-16)],fill="#475569")
    image.save(ROOT / "assets/review-architecture.png")


def field(paragraph, instruction):
    f = OxmlElement("w:fldSimple")
    f.set(qn("w:instr"), instruction)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    f.append(r)
    paragraph._p.append(f)


def text(paragraph, value):
    # Preserve inline code without long unbreakable table paths.
    for i, part in enumerate(re.split(r"`([^`]+)`", value)):
        r = paragraph.add_run(part)
        if i % 2:
            r.font.name = "Consolas"
            r.font.size = Pt(9)


def build_docx():
    doc = Document()
    sec = doc.sections[0]
    sec.page_width,sec.page_height=Cm(21),Cm(29.7)
    sec.top_margin,sec.bottom_margin=Cm(1.9),Cm(1.8)
    sec.left_margin,sec.right_margin=Cm(2.4),Cm(2.0)
    sec.footer_distance=Cm(.8)
    for name,size in [("Normal",11.5),("Title",22),("Subtitle",13),("Heading 1",16),("Heading 2",12.5)]:
        s=doc.styles[name]
        s.font.name="Times New Roman"
        s.font.size=Pt(size)
        s.font.color.rgb=BLACK
        rpr=s.element.get_or_add_rPr()
        fonts=rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts=OxmlElement("w:rFonts")
            rpr.append(fonts)
        for key in list(fonts.attrib):
            if "Theme" in key: del fonts.attrib[key]
        for key in ("ascii","hAnsi","eastAsia","cs"):
            fonts.set(qn("w:"+key),"Times New Roman")
        for border in list(s.element.iter(qn("w:pBdr"))):
            border.getparent().remove(border)
        s.paragraph_format.line_spacing=1.12
        s.paragraph_format.space_after=Pt(7)
        if name.startswith("Heading"):
            s.font.bold=True
            s.paragraph_format.space_before=Pt(11)
            s.paragraph_format.keep_with_next=True
    footer=sec.footer.paragraphs[0]
    footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("GoBackendFootball  ·  КР1  ·  ").font.size=Pt(9)
    field(footer,"PAGE")
    for page_index,blocks in enumerate(PAGES):
        if page_index: doc.add_page_break()
        for kind,payload in blocks:
            if kind in ("title","subtitle"):
                p=doc.add_paragraph(payload,style="Title" if kind=="title" else "Subtitle")
                p.alignment=WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_before=Pt(20 if kind=="title" else 8)
                p.paragraph_format.space_after=Pt(16)
                for border in list(p._p.iter(qn("w:pBdr"))):
                    border.getparent().remove(border)
            elif kind in ("h1","h2"):
                doc.add_heading(payload,level=1 if kind=="h1" else 2)
            elif kind=="p":
                p=doc.add_paragraph()
                p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
                text(p,payload)
            elif kind=="meta":
                for key,value in payload:
                    p=doc.add_paragraph()
                    p.paragraph_format.space_after=Pt(4)
                    p.add_run(key+": ").bold=True
                    p.add_run(value)
            elif kind=="code":
                p=doc.add_paragraph()
                p.paragraph_format.space_before=Pt(6)
                p.paragraph_format.space_after=Pt(9)
                p.paragraph_format.line_spacing=1.0
                r=p.add_run(payload)
                r.font.name="Consolas"
                r.font.size=Pt(9)
            elif kind=="image":
                p=doc.add_paragraph()
                p.paragraph_format.keep_with_next=True
                p.add_run().add_picture(str(ROOT/"assets"/payload[0]),width=Cm(16.6))
                p=doc.add_paragraph(payload[1])
                p.alignment=WD_ALIGN_PARAGRAPH.CENTER
                p.runs[0].italic=True
                p.runs[0].font.size=Pt(9)
            elif kind=="table":
                headers,rows,widths=payload
                table=doc.add_table(rows=1,cols=len(headers))
                table.autofit=False
                for col,width in zip(table.columns,widths): col.width=Cm(width)
                borders=OxmlElement("w:tblBorders")
                for edge in ("top","left","bottom","right","insideH","insideV"):
                    e=OxmlElement("w:"+edge)
                    for k,v in {"val":"single","sz":"4","color":"D9D9D9"}.items(): e.set(qn("w:"+k),v)
                    borders.append(e)
                table._tbl.tblPr.append(borders)
                for index,values in enumerate([headers]+rows):
                    row=table.rows[0] if index==0 else table.add_row()
                    pr=row._tr.get_or_add_trPr()
                    pr.append(OxmlElement("w:cantSplit"))
                    if index==0: pr.append(OxmlElement("w:tblHeader"))
                    for j,(cell,value,width) in enumerate(zip(row.cells,values,widths)):
                        cell.width=Cm(width)
                        cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
                        tcpr=cell._tc.get_or_add_tcPr()
                        margins=OxmlElement("w:tcMar")
                        for side in ("top","bottom","left","right"):
                            item=OxmlElement("w:"+side)
                            item.set(qn("w:w"),"80")
                            item.set(qn("w:type"),"dxa")
                            margins.append(item)
                        tcpr.append(margins)
                        shade=OxmlElement("w:shd")
                        shade.set(qn("w:fill"),"243746" if index==0 else ("F2F5F7" if index%2==0 else "FFFFFF"))
                        tcpr.append(shade)
                        p=cell.paragraphs[0]
                        p.paragraph_format.line_spacing=1.05
                        p.paragraph_format.space_after=Pt(2)
                        p.paragraph_format.space_before=Pt(2)
                        p.alignment=WD_ALIGN_PARAGRAPH.LEFT
                        r=p.add_run(str(value))
                        r.font.size=Pt(9.5)
                        r.bold=index==0
                        r.font.color.rgb=RGBColor(255,255,255) if index==0 else BLACK
                doc.add_paragraph().paragraph_format.space_after=Pt(1)
    doc.core_properties.title=TITLE
    doc.core_properties.subject="Контрольная работа 1 по дисциплине Создание программного обеспечения"
    doc.core_properties.author=""
    doc.save(ROOT/"ОТЧЁТ_КР1.docx")


def build_html():
    out=['<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
         '<title>'+TITLE+'</title><style>body{margin:0;background:#eef1f4;color:#000;font:17px/1.55 Georgia,serif}section{max-width:850px;margin:28px auto;padding:48px 58px;background:white}h1{font-size:27px;line-height:1.2}h2{font-size:21px}h3{font-size:18px}p{text-align:justify}table{width:100%;border-collapse:collapse;font:14px/1.4 Arial,sans-serif;margin:20px 0}td,th{border:1px solid #d9d9d9;padding:10px;text-align:left}th{background:#243746;color:white}tr:nth-child(odd) td{background:#f2f5f7}pre{white-space:pre-wrap;background:#f2f5f7;padding:16px;font-size:13px}img{width:100%}figcaption{text-align:center;font-size:14px}.sub{text-align:center}small{color:#555}@media print{body{background:white}section{page-break-after:always;margin:0;padding:0;max-width:none}table,tr{break-inside:avoid}@page{size:A4;margin:20mm}}@media(max-width:650px){section{padding:24px;margin:12px}table{font-size:12px}td,th{padding:5px}}</style>']
    for i,blocks in enumerate(PAGES):
        out.append('<section>')
        for kind,payload in blocks:
            if kind in ("title","subtitle","h1","h2","p"):
                tag={"title":"h1","subtitle":"p","h1":"h2","h2":"h3","p":"p"}[kind]
                out.append(f'<{tag}>{html.escape(payload)}</{tag}>')
            elif kind=="meta":
                out.extend('<p><b>'+html.escape(k)+': </b>'+html.escape(v)+'</p>' for k,v in payload)
            elif kind=="image":
                out.append('<figure><img src="assets/'+payload[0]+'" alt="'+html.escape(payload[1])+'"><figcaption>'+html.escape(payload[1])+'</figcaption></figure>')
            elif kind=="code": out.append('<pre>'+html.escape(payload)+'</pre>')
            elif kind=="table":
                heads,rows,_=payload
                out.append('<table><tr>'+''.join('<th>'+html.escape(str(v))+'</th>' for v in heads)+'</tr>')
                out.extend('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in row)+'</tr>' for row in rows)
                out.append('</table>')
        out.append(f'<small>GoBackendFootball · КР1 · {i+1}</small></section>')
    out.append('</html>')
    (ROOT/"ОТЧЁТ_КР1.html").write_text('\n'.join(out),encoding="utf-8")


if __name__=="__main__":
    architecture()
    build_docx()
    build_html()
    print("Report built: DOCX and HTML")
