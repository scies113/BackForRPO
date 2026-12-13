"""
Генерация деловых архитектурных схем для отчёта по КТ №4 «Модернизация»
(Часть 1: подсистема приоритетных уведомлений АПЛ и Telegram-бот).
Стиль согласован со схемами КТ №2 и КТ №3 (Pillow 2x).
"""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

SCALE = 2
OUT_DIR = Path(__file__).resolve().parents[1] / "assets"

FONT_REG = "C:/Windows/Fonts/segoeui.ttf"
FONT_BOLD = "C:/Windows/Fonts/segoeuib.ttf"
FONT_MONO = "C:/Windows/Fonts/consola.ttf"

# Единая палитра с КТ №2 и КТ №3
BG = "#FFFFFF"
PANEL_BG = "#F8FAFC"
PANEL_BORDER = "#94A3B8"
NAVY = "#0F172A"
SLATE = "#334155"
MUTED = "#475569"
LINE = "#CBD5E1"
BLUE = "#1D4ED8"
BLUE_SOFT = "#DBEAFE"
SKY = "#0284C7"
SKY_SOFT = "#E0F2FE"
GREEN = "#047857"
GREEN_SOFT = "#D1FAE5"
AMBER = "#B45309"
AMBER_SOFT = "#FEF3C7"
RED = "#B91C1C"
RED_SOFT = "#FEE2E2"
VIOLET = "#6D28D9"
VIOLET_SOFT = "#EDE9FE"
WHITE = "#FFFFFF"


def font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_MONO if mono else (FONT_BOLD if bold else FONT_REG)
    return ImageFont.truetype(path, int(round(size * SCALE)))


class Diagram:
    def __init__(self, width: int, height: int):
        self.w = width
        self.h = height
        self.img = Image.new("RGB", (width * SCALE, height * SCALE), BG)
        self.d = ImageDraw.Draw(self.img)

    def _s(self, *vals):
        return tuple(int(round(v * SCALE)) for v in vals)

    def rect(self, x, y, w, h, fill=WHITE, outline=LINE, radius=10, width=1.5):
        self.d.rounded_rectangle(
            self._s(x, y, x + w, y + h),
            radius=int(radius * SCALE),
            fill=fill,
            outline=outline,
            width=max(1, int(round(width * SCALE))),
        )

    def text(self, x, y, s, size=12, bold=False, color=NAVY, anchor="la", mono=False):
        self.d.text(self._s(x, y), s, font=font(size, bold, mono), fill=color, anchor=anchor)

    def line(self, x1, y1, x2, y2, color=SLATE, width=1.8, dash=None):
        w = max(1, int(round(width * SCALE)))
        if not dash:
            self.d.line(self._s(x1, y1, x2, y2), fill=color, width=w)
            return
        length = math.hypot(x2 - x1, y2 - y1)
        if length == 0:
            return
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        pos = 0.0
        on = True
        while pos < length:
            seg = min(dash, length - pos)
            if on:
                self.d.line(
                    self._s(x1 + ux * pos, y1 + uy * pos, x1 + ux * (pos + seg), y1 + uy * (pos + seg)),
                    fill=color,
                    width=w,
                )
            pos += seg
            on = not on

    def arrow(self, x1, y1, x2, y2, color=SLATE, width=1.8, dash=None, head=8):
        self.line(x1, y1, x2, y2, color=color, width=width, dash=dash)
        ang = math.atan2(y2 - y1, x2 - x1)
        for sign in (+1, -1):
            a = ang + sign * math.radians(25)
            self.d.line(
                self._s(x2, y2, x2 - head * math.cos(a), y2 - head * math.sin(a)),
                fill=color,
                width=max(1, int(round(width * SCALE))),
            )

    def polyline(self, pts, color=SLATE, width=1.8, dash=None):
        for (x1, y1), (x2, y2) in zip(pts[:-1], pts[1:]):
            self.line(x1, y1, x2, y2, color=color, width=width, dash=dash)

    def polyline_arrow(self, pts, color=SLATE, width=1.8, dash=None, head=8):
        self.polyline(pts[:-1], color=color, width=width, dash=dash)
        self.arrow(pts[-2][0], pts[-2][1], pts[-1][0], pts[-1][1], color=color, width=width, dash=dash, head=head)

    def label_pill(self, cx, cy, text, fill=WHITE, outline=BLUE, color=BLUE, size=9.2):
        f = font(size, bold=True)
        tw = self.d.textlength(text, font=f) / SCALE
        pw, ph = tw + 14, size + 10
        self.rect(cx - pw / 2, cy - ph / 2, pw, ph, fill=fill, outline=outline, radius=6, width=1.2)
        self.text(cx, cy, text, size=size, bold=True, color=color, anchor="mm")

    def card(self, x, y, w, h, title, lines, header_fill=NAVY, border=PANEL_BORDER, body_fill=WHITE, badge=None):
        self.rect(x, y, w, h, fill=body_fill, outline=border, radius=10, width=1.5)
        hh = 34
        self.d.rounded_rectangle(
            self._s(x, y, x + w, y + hh),
            radius=int(10 * SCALE),
            fill=header_fill,
        )
        self.d.rectangle(self._s(x, y + hh - 10, x + w, y + hh), fill=header_fill)
        self.text(x + 12, y + hh / 2, title, size=11.2, bold=True, color=WHITE, anchor="lm")
        if badge:
            bf = font(8.8, bold=True)
            btw = self.d.textlength(badge, font=bf) / SCALE
            bw = btw + 12
            self.rect(x + w - bw - 8, y + 7, bw, 20, fill=WHITE, outline=WHITE, radius=5, width=0)
            self.text(x + w - bw / 2 - 8, y + 17, badge, size=8.8, bold=True, color=header_fill, anchor="mm")

        cy = y + hh + 14
        for ln in lines:
            col = SLATE
            txt = ln
            if ln.startswith("!"):
                col = RED
                txt = ln[1:]
            elif ln.startswith("+"):
                col = GREEN
                txt = ln[1:]
            self.text(x + 12, cy, txt, size=10.0, color=col, mono=False)
            cy += 18

    def save(self, filename: str) -> Path:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / filename
        self.img.save(path, "PNG")
        return path


def build_telegram_architecture() -> Path:
    d = Diagram(1560, 900)

    d.text(
        780, 26,
        "Архитектура подсистемы приоритетных уведомлений АПЛ и Telegram-бота GoBackendFootball",
        size=16.5, bold=True, color=NAVY, anchor="mm",
    )
    d.text(
        780, 50,
        "КТ №4 (Модернизация, направление 1): единый источник правды PostgreSQL, событийная модель MatchEventNotifier и асинхронный бот",
        size=11.2, color=MUTED, anchor="mm",
    )

    # =========================================================================
    # ЛЕВЫЙ КОНТУР: Веб-интерфейс и роли (RBAC)
    # =========================================================================
    d.rect(20, 74, 380, 724, fill=PANEL_BG, outline=NAVY, radius=12, width=1.6)
    d.rect(36, 86, 348, 32, fill=NAVY, outline=NAVY, radius=7, width=0)
    d.text(210, 102, "Веб-интерфейс и ролевое управление", size=11.2, bold=True, color=WHITE, anchor="mm")

    d.card(
        36, 134, 348, 174,
        "Оператор / Админ (/matches)",
        [
            "• Создание/правка матчей АПЛ с уровнем:",
            "  Level 1 (тур) / Level 2 (топ) / Level 3 (дерби)",
            "• Пометка события (event_label)",
            "• Кнопка «Дайджест в Telegram» (/digest)",
            "• Точечный анонс матча (/announce/:id)",
            "• Удаление матча -> автоудаление из бота",
        ],
        header_fill=AMBER, border=AMBER, badge="RBAC",
    )

    d.card(
        36, 336, 348, 162,
        "Аналитик (/predict + ML v3)",
        [
            "• Предматчевый конструктор (V3-B / V3-C)",
            "• Нажатие «Получить прогноз»",
            "  POST /api/predict/:id -> Python ML API",
            "• Сохранение прогноза в PostgreSQL",
            "+ Триггер OnPredictionReady -> Telegram",
        ],
        header_fill=BLUE, border=BLUE, badge="ML v3",
    )

    d.card(
        36, 526, 348, 146,
        "Пользователь (/dashboard)",
        [
            "• Просмотр статуса Telegram-бота",
            "• Генерация одноразового кода привязки",
            "  POST /api/telegram/link-token (TTL 10 м)",
            "• Переход по deep-link ?start=link_CODE",
            "• Изучение актуальных прогнозов на сайте",
        ],
        header_fill=GREEN, border=GREEN, badge="Web UI",
    )

    d.card(
        36, 694, 348, 88,
        "Стык с направлением 2 (КТ №4)",
        [
            "• Миграция 000010 зарезервирована под",
            "  новостной агрегатор АПЛ (feat/news)",
        ],
        header_fill=SLATE, border=SLATE, badge="000010",
    )

    # =========================================================================
    # ЦЕНТРАЛЬНЫЙ КОНТУР: Серверное ядро Go (football-app) + PostgreSQL
    # =========================================================================
    d.rect(458, 74, 640, 724, fill=PANEL_BG, outline=BLUE, radius=12, width=2.0)
    d.rect(474, 86, 608, 32, fill=BLUE, outline=BLUE, radius=7, width=0)
    d.text(778, 102, "Серверное ядро Go (football-app) и хранилище PostgreSQL 15", size=11.2, bold=True, color=WHITE, anchor="mm")

    d.card(
        476, 134, 604, 134,
        "HTTP API (Gin Router + RBAC + Audit)",
        [
            "• /api/matches (importance_level, event_label) -> MatchService",
            "• /api/predict/:id -> PredictService -> Python ML v3 (X-API-Key)",
            "• /api/telegram/status, /link-token, /digest, /announce/:id",
            "• Транзакционный аудит (TxManager): CREATE, PREDICT, TG_DIGEST, TG_LINK",
        ],
        header_fill=NAVY, border=BLUE, badge="Go 1.25",
    )

    d.card(
        476, 298, 604, 212,
        "TelegramService (internal/service/telegram_service.go)",
        [
            "• Реализует слабый интерфейс MatchEventNotifier (не блокирует HTTP):",
            "  1) OnMatchCreated: Level 3 -> мгновенный анонс в фоне",
            "  2) OnPredictionReady: свежий прогноз -> тизер с переходом на сайт",
            "  3) OnMatchDeleted: очистка notification_logs удалённого матча",
            "• Приоритетный отбор SelectDigestMatches (Level 3 > Level 2 > Level 1)",
            "• Фоновый тикер runKickoffTicker (каждые 30 с): авто-пуш за 15 мин до старта",
            "• Горутина StartPolling: команды /start, /upcoming, /history, /digest, /settings",
            "• Graceful shutdown (context.Cancel + WaitGroup)",
        ],
        header_fill=SKY, border=SKY, badge="3 горутины",
    )

    d.card(
        476, 540, 604, 242,
        "PostgreSQL 15 — Единый источник правды (Миграция 000011)",
        [
            "• matches (+ importance_level SMALLINT CHECK 1..3, + event_label VARCHAR(150))",
            "  индекс idx_matches_importance_date (importance_level DESC, match_date ASC)",
            "• predictions (1:1 с matches) — архив прогнозов для истории в боте",
            "• telegram_subscribers (chat_id, user_id, min_level 1..3, is_active)",
            "• telegram_link_tokens (token UNIQUE, user_id, expires_at, used_at)",
            "• notification_logs (match_id, chat_id, event_type, sent_at, success)",
            "  -> строгая дедупликация (Level 3 / прогноз / стартовый свисток по 1 разу)",
            "+ Удаление матча в БД мгновенно убирает его из всех меню Telegram-бота",
        ],
        header_fill=GREEN, border=GREEN, badge="SSOT",
    )

    # Внутренние стрелки центрального блока
    d.arrow(778, 268, 778, 298, color=BLUE, width=2.2)
    d.arrow(730, 510, 730, 540, color=GREEN, width=2.0)
    d.arrow(826, 540, 826, 510, color=GREEN, width=2.0)
    d.label_pill(905, 525, "CRUD / History", fill=GREEN_SOFT, outline=GREEN, color=GREEN, size=8.5)

    # Стрелки из левого контура в Go API (чистый коридор x=400..458)
    d.polyline_arrow([(384, 200), (428, 200), (428, 175), (476, 175)], color=AMBER, width=2.0)
    d.polyline_arrow([(384, 410), (428, 410), (428, 200), (476, 200)], color=BLUE, width=2.0)
    d.polyline_arrow([(384, 595), (442, 595), (442, 230), (476, 230)], color=GREEN, width=1.8, dash=5)

    # =========================================================================
    # ПРАВЫЙ КОНТУР: Клиент Telegram Bot API, медиа-слой и пользователь
    # =========================================================================
    d.rect(1156, 74, 384, 724, fill=PANEL_BG, outline=SKY, radius=12, width=1.6)
    d.rect(1172, 86, 352, 32, fill=SKY, outline=SKY, radius=7, width=0)
    d.text(1348, 102, "Клиент Telegram API и медиа-слой", size=11.2, bold=True, color=WHITE, anchor="mm")

    d.card(
        1172, 134, 352, 200,
        "HTTPClient (internal/telegram/client.go)",
        [
            "• Чистый net/http + multipart/form-data",
            "  (без сторонних библиотек в go.mod)",
            "• Методы: getMe, getUpdates, sendPhoto,",
            "  sendMessage, answerCallbackQuery",
            "• Поддержка HTTP/HTTPS/SOCKS5 прокси",
            "  и кастомного TELEGRAM_API_BASE_URL",
            "• Кэш file_id с автосбросом при смене фото",
            "• Откат на sendMessage при отсутствии фото",
        ],
        header_fill=SKY, border=SKY, badge="TLS + Proxy",
    )

    d.card(
        1172, 362, 352, 182,
        "Медиа-слой (Docker volume :ro)",
        [
            "• Каталог: frontend/foto/telegram/",
            "• 10 независимых слотов обложек:",
            "  welcome, level1, level2, level3,",
            "  prediction_ready, kickoff, digest,",
            "  upcoming, history, settings",
            "• Форматы: .jpg / .jpeg / .png / .webp",
            "+ Замена картинок БЕЗ пересборки Docker",
        ],
        header_fill=VIOLET, border=VIOLET, badge="10 слотов",
    )

    d.card(
        1172, 572, 352, 210,
        "Telegram (@footballstatisticsSPO_bot)",
        [
            "• Уведомления с фото + inline-кнопки",
            "• Ссылка «Переходи на сайт» (HTML href,",
            "  без видимого localhost в тексте)",
            "• Фильтр по уровням (Level 1+ / 2+ / 3)",
            "• Пауза / возобновление подписки",
            "• Архив прошедших матчей и прогнозов",
            "  доступен прямо внутри чата бота",
            "+ Актуальный прогноз ведёт на сайт",
        ],
        header_fill=NAVY, border=NAVY, badge="User App",
    )

    # Стрелки центр <-> правый контур (коридор x=1098..1156, без наложения на подписи)
    d.polyline_arrow([(1080, 355), (1126, 355), (1126, 200), (1172, 200)], color=SKY, width=2.2)
    d.polyline_arrow([(1172, 275), (1136, 275), (1136, 445), (1080, 445)], color=BLUE, width=1.8, dash=5)
    d.label_pill(1126, 232, "SendPhoto", fill=SKY_SOFT, outline=SKY, color=SKY, size=8.5)
    d.label_pill(1136, 404, "Updates", fill=BLUE_SOFT, outline=BLUE, color=BLUE, size=8.5)

    # Внутренние связи правого контура
    d.arrow(1348, 362, 1348, 334, color=VIOLET, width=1.8, dash=4)
    d.arrow(1348, 544, 1348, 572, color=SKY, width=2.2)

    # =========================================================================
    # ЛЕГЕНДА ВНИЗУ
    # =========================================================================
    d.rect(20, 816, 1520, 64, fill=PANEL_BG, outline=LINE, radius=10, width=1.2)
    d.text(40, 848, "Условные обозначения:", size=11, bold=True, color=NAVY, anchor="lm")

    d.arrow(220, 848, 280, 848, color=SKY, width=2.2)
    d.text(290, 848, "Исходящие фото-уведомления (SendPhoto + кэш file_id)", size=10.3, color=SLATE, anchor="lm")

    d.arrow(725, 848, 785, 848, color=BLUE, width=1.8, dash=5)
    d.text(795, 848, "Входящие команды / кнопки (Long Polling)", size=10.3, color=SLATE, anchor="lm")

    d.arrow(1135, 848, 1195, 848, color=GREEN, width=2.0)
    d.text(1205, 848, "Чтение/запись в единой БД PostgreSQL", size=10.3, color=SLATE, anchor="lm")

    return d.save("telegram_architecture.png")


def build_notification_lifecycle() -> Path:
    d = Diagram(1560, 620)

    d.text(
        780, 26,
        "Трёхэтапный жизненный цикл уведомлений матча АПЛ и воронка возврата пользователей на сайт",
        size=16.5, bold=True, color=NAVY, anchor="mm",
    )
    d.text(
        780, 50,
        "Исключение дублирующих рассылок: каждое событие отвечает за свой этап матча, а актуальные вероятности открываются на веб-платформе",
        size=11.2, color=MUTED, anchor="mm",
    )

    # 4 карточки-этапа слева направо
    y_top = 86
    card_w = 344
    card_h = 342
    gap = 42
    xs = [24 + i * (card_w + gap) for i in range(4)]

    d.card(
        xs[0], y_top, card_w, card_h,
        "Этап 1. Анонс события АПЛ",
        [
            "Триггер:",
            "• Level 3 (дерби/суперматч) —",
            "  автоматически при создании матча",
            "• Level 2 / Level 1 — одним сводным",
            "  дайджестом (Level 3 > 2 > 1)",
            "",
            "Защита от шума:",
            "• Дайджест берёт только матчи,",
            "  где прогноз ещё не рассчитан",
            "• Учёт фильтра подписчика min_level",
            "",
            "Фото-слоты: level3 / level2 / level1",
            "Лог БД: match_level3 / daily_digest",
            "+ Сообщение: «Аналитик готовит разбор»",
        ],
        header_fill=RED, border=RED, badge="Анонс",
    )

    d.card(
        xs[1], y_top, card_w, card_h,
        "Этап 2. Прогноз ИИ готов",
        [
            "Триггер:",
            "• Аналитик запускает расчёт",
            "  POST /api/predict/:id (ML v3)",
            "• Срабатывает 1 раз при первом",
            "  сохранении прогноза в БД",
            "",
            "Бизнес-логика (Retention):",
            "• Проценты 1X2 в боте скрыты!",
            "• Бот отправляет тизер, модель",
            "  и кликабельную ссылку:",
            "  «Переходи на сайт»",
            "",
            "Фото-слот: prediction_ready.jpg",
            "Лог БД: prediction_ready (без дублей)",
        ],
        header_fill=BLUE, border=BLUE, badge="ML Ready",
    )

    d.card(
        xs[2], y_top, card_w, card_h,
        "Этап 3. Стартовый свисток",
        [
            "Триггер:",
            "• Фоновый тикер runKickoffTicker",
            "  проверяет БД каждые 30 секунд",
            "• Срабатывает автоматически за",
            "  15 минут до начала матча",
            "  (окно [now - 5м; now + 15м])",
            "",
            "Ценность для пользователя:",
            "• «Матч начинается! Включайте",
            "  трансляцию и успейте заглянуть",
            "  на наш AI-прогноз до свистка»",
            "",
            "Фото-слот: kickoff.jpg",
            "Лог БД: match_kickoff (ровно 1 раз)",
        ],
        header_fill=AMBER, border=AMBER, badge="Auto Timer",
    )

    d.card(
        xs[3], y_top, card_w, card_h,
        "Этап 4. Архив после матча",
        [
            "Условие перехода:",
            "• match_date < текущее время",
            "• Матч автоматически переходит",
            "  в раздел «История и прогнозы»",
            "",
            "Поведение в Telegram-боте:",
            "• Пользователь открывает матч",
            "  и видит ПОЛНЫЕ проценты 1X2,",
            "  вердикт и версию ML-модели",
            "  прямо внутри Telegram-чата",
            "",
            "Фото-слот: history / level1..3",
            "+ Доверие к точности платформы",
            "  без потери трафика актуальных игр",
        ],
        header_fill=GREEN, border=GREEN, badge="Архив",
    )

    # Стрелки между этапами
    for i in range(3):
        x1 = xs[i] + card_w
        x2 = xs[i + 1]
        ym = y_top + card_h // 2
        d.arrow(x1, ym, x2, ym, color=NAVY, width=2.4, head=9)

    # Нижняя полоса — воронка возврата на сайт
    d.rect(24, 462, 1512, 130, fill=SKY_SOFT, outline=SKY, radius=12, width=1.6)
    d.rect(40, 476, 360, 28, fill=SKY, outline=SKY, radius=6, width=0)
    d.text(220, 490, "Продуктовая воронка «Telegram-бот -> Сайт»", size=10.5, bold=True, color=WHITE, anchor="mm")

    d.text(
        40, 522,
        "• Предстоящие матчи (Этапы 1–3): бот информирует, приоритизирует по уровням АПЛ и переводит пользователя на веб-сайт («Переходи на сайт»)",
        size=10.8, bold=False, color=NAVY, anchor="lm",
    )
    d.text(
        40, 546,
        "  для просмотра актуальных вероятностей 1X2 и интерактивного предматчевого конструктора составов.",
        size=10.8, bold=False, color=NAVY, anchor="lm",
    )
    d.text(
        40, 572,
        "• Прошедшие матчи (Этап 4): архив прогнозов открыт прямо в боте — пользователь оценивает работу ИИ и сохраняет вовлечённость между турами.",
        size=10.8, bold=False, color=SLATE, anchor="lm",
    )

    # Стрелки из этапов 1–3 вниз в воронку
    for i in range(3):
        cx = xs[i] + card_w // 2
        d.arrow(cx, y_top + card_h, cx, 462, color=SKY, width=1.8, dash=4)

    return d.save("notification_lifecycle.png")


def build_unified_architecture() -> Path:
    d = Diagram(1600, 920)

    d.text(
        800, 26,
        "Единая архитектура комплексной модернизации GoBackendFootball (КТ №4)",
        size=16.5, bold=True, color=NAVY, anchor="mm",
    )
    d.text(
        800, 50,
        "Объединение подсистемы приоритетных уведомлений / Telegram-бота (000011) и фонового новостного агрегатора АПЛ (000010)",
        size=11.0, color=MUTED, anchor="mm",
    )

    # Левый столбец: Внешние каналы и источники
    d.rect(20, 74, 340, 742, fill=PANEL_BG, outline=NAVY, radius=12, width=1.6)
    d.rect(36, 86, 308, 32, fill=NAVY, outline=NAVY, radius=7, width=0)
    d.text(190, 102, "Внешние каналы и источники", size=11.0, bold=True, color=WHITE, anchor="mm")

    d.card(
        36, 134, 308, 224,
        "Telegram Bot API & Подписчики",
        [
            "• Бот @footballstatisticsSPO_bot",
            "• Команды: /start, /upcoming,",
            "  /history, /news, /digest, /settings",
            "• Персональный фильтр min_level",
            "• 10 фото-обложек (file_id кэш +",
            "  горячая замена Docker volume)",
            "• Прокси HTTP/HTTPS/SOCKS5",
            "+ Воронка возврата «Бот -> Сайт»",
        ],
        header_fill=SKY, border=SKY, body_fill=SKY_SOFT, badge="Канал 1",
    )

    d.card(
        36, 384, 308, 204,
        "Внешние RSS / Atom ленты АПЛ",
        [
            "• Чемпионат (football RSS)",
            "• Sports.ru (рубрика АПЛ)",
            "• BBC Sport Football",
            "• Лимит тела 4 МБ + таймаут 10 с",
            "• Офлайн JSON-сид (14 новостей)",
            "  через //go:embed при нет сети",
            "+ Без внешних Go-зависимостей",
        ],
        header_fill=GREEN, border=GREEN, body_fill=GREEN_SOFT, badge="Источник 2",
    )

    d.card(
        36, 612, 308, 186,
        "Веб-клиенты (4 роли RBAC)",
        [
            "• /dashboard: Новости + Telegram",
            "• /matches: Level 1..3 + дайджест",
            "• /predict: бейджи + блок новостей",
            "• /news: лента, чипы, заметки",
            "• /audit: SYNC, TG_DIGEST, TG_LINK",
            "• /swagger: OpenAPI (только admin)",
        ],
        header_fill=AMBER, border=AMBER, body_fill=AMBER_SOFT, badge="Web UI",
    )

    # Центральный столбец: Единое ядро GoBackendFootball
    d.rect(392, 74, 780, 742, fill=PANEL_BG, outline=BLUE, radius=12, width=1.8)
    d.rect(408, 86, 748, 32, fill=BLUE, outline=BLUE, radius=7, width=0)
    d.text(782, 102, "Серверное ядро GoBackendFootball (cmd/api/main.go — единый composition root)", size=11.0, bold=True, color=WHITE, anchor="mm")

    # Верхняя полоса: Gin Router + Security
    d.card(
        408, 132, 748, 118,
        "Gin HTTP Router + СИБ (JWT-сессии, RBAC, Fail-Closed Audit, CSP img-src https:)",
        [
            "• Матчи и ML v3: /api/matches, /api/predict/:id, /api/matches/:id/analysis",
            "• Telegram API (4 эндпоинта): GET /telegram/status, POST /telegram/link-token, /digest, /announce/:id",
            "• News API (7 эндпоинтов): GET /news, /news/:id, /matches/:id/news; POST /news, /news/sync; PATCH /pin; DELETE",
        ],
        header_fill=NAVY, border=NAVY, body_fill=WHITE, badge="11 новых API",
    )

    # Две подсистемы внутри ядра (зазор 64 px между карточками для чистой стрелки стыковки)
    d.card(
        408, 274, 342, 274,
        "Направление 1: TelegramService",
        [
            "• Контракт MatchEventNotifier:",
            "  OnMatchCreated (Level 3 instant)",
            "  OnPredictionReady (Этап 2 тизер)",
            "  OnMatchDeleted (очистка логов)",
            "• 3 фоновые горутины + WaitGroup:",
            "  Long Polling, Дайджест, Кикофф 30с",
            "• Приоритеты Level 3 > 2 > 1",
            "• Команда /news -> NewsRepository",
            "+ OnNewNews(ctx, items) -> Level 1/2",
        ],
        header_fill=SKY, border=SKY, body_fill=WHITE, badge="Telegram",
    )

    d.card(
        814, 274, 342, 274,
        "Направление 2: NewsService & Worker",
        [
            "• NewsWorker (фоновый тикер 15 мин)",
            "• Парсер RSS 2.0 / Atom (encoding/xml)",
            "• Словарь 24 клубов АПЛ (RU / EN)",
            "  защита от омонимов (Тула, мюсли)",
            "• Авто-теги: injury, suspension,",
            "  transfer, match, general",
            "• Ручные заметки + is_pinned",
            "• Дедупликация ON CONFLICT (url)",
            "+ Хук SetOnNewNews(tgSvc.OnNewNews)",
        ],
        header_fill=GREEN, border=GREEN, body_fill=WHITE, badge="Aggregator",
    )

    # Блок межмодульного моста внизу ядра
    d.rect(408, 588, 748, 212, fill=VIOLET_SOFT, outline=VIOLET, radius=10, width=1.8)
    d.rect(408, 588, 748, 34, fill=VIOLET, outline=VIOLET, radius=10, width=0)
    d.d.rectangle(d._s(408, 612, 1156, 622), fill=VIOLET)
    d.text(422, 605, "Сквозная интеграция двух подсистем (единое целое в cmd/api/main.go)", size=11.0, bold=True, color=WHITE, anchor="lm")

    bridge_lines = [
        ("1. Автодоставка новостей (Push): ", "NewsWorker.SyncOnce / SyncNow / закреплённая заметка -> OnNewNews ->"),
        ("", "   SelectPriorityNews (травмы, дисквалификации, трансферы, pin = Level 2; обзоры = Level 1) -> 1 сводка"),
        ("2. Чтение ленты в боте (Pull): ", "Команда /news и кнопка «Новости АПЛ» читают PostgreSQL (SetNewsRepository)"),
        ("3. Контекст для ML v3 (/predict): ", "Карточка матча объединяет бейдж уровня АПЛ (000011) и блок «Новости команд» (000010)"),
        ("4. Единый Graceful Shutdown: ", "Общий контекст bgCtx корректно останавливает NewsWorker, Telegram Polling и WaitGroup"),
    ]
    by = 636
    for lead, body in bridge_lines:
        if lead:
            d.text(422, by, lead, size=9.6, bold=True, color=VIOLET, anchor="la")
            lw = d.d.textlength(lead, font=font(9.6, bold=True)) / SCALE
            d.text(422 + lw, by, body, size=9.4, bold=False, color=NAVY, anchor="la")
        else:
            d.text(426, by, body, size=9.2, bold=False, color=SLATE, anchor="la")
        by += 31

    # Правый столбец: PostgreSQL 15 & ML v3 & Docker
    d.rect(1204, 74, 376, 742, fill=PANEL_BG, outline=GREEN, radius=12, width=1.6)
    d.rect(1220, 86, 344, 32, fill=GREEN, outline=GREEN, radius=7, width=0)
    d.text(1392, 102, "Единое хранилище и инфраструктура", size=11.0, bold=True, color=WHITE, anchor="mm")

    d.card(
        1220, 134, 344, 214,
        "PostgreSQL 15: Миграция 000010",
        [
            "• Таблица news (BIGSERIAL PK)",
            "• url TEXT UNIQUE (uni_news_url)",
            "  ON CONFLICT (url) DO NOTHING",
            "• teams JSONB + GIN индекс",
            "• tags JSONB + GIN индекс",
            "• is_pinned, is_manual, created_by",
            "+ Индекс (is_pinned DESC, date DESC)",
        ],
        header_fill=GREEN, border=GREEN, body_fill=WHITE, badge="000010",
    )

    d.card(
        1220, 372, 344, 216,
        "PostgreSQL 15: Миграция 000011",
        [
            "• matches + importance_level (1..3)",
            "  + event_label + приоритет-индекс",
            "• telegram_subscribers (min_level)",
            "• telegram_link_tokens (TTL 10 мин)",
            "• notification_logs (дедупликация,",
            "  ON DELETE CASCADE при удалении)",
            "+ Single Source of Truth для сайта и бота",
        ],
        header_fill=SKY, border=SKY, body_fill=WHITE, badge="000011",
    )

    d.card(
        1220, 612, 344, 186,
        "Docker Compose (3 контейнера)",
        [
            "• football-db (postgres:15-alpine)",
            "• football-ml (FastAPI + XGBoost v3)",
            "• football-app (Go 1.25 + Alpine,",
            "  ca-certificates, tzdata, volume фото)",
            "• Единые переменные .env: NEWS_* +",
            "  TELEGRAM_* с fail-fast валидацией",
        ],
        header_fill=NAVY, border=NAVY, body_fill=WHITE, badge="Runtime",
    )

    # Ортогональные стрелки интеграции (без пересечения текста карточек)
    # Telegram Bot API <-> TelegramService
    d.polyline_arrow([(344, 240), (382, 240), (382, 360), (408, 360)], color=SKY, width=2.2)
    d.polyline_arrow([(408, 392), (372, 392), (372, 272), (344, 272)], color=SKY, width=2.2)

    # RSS Feeds -> NewsWorker (проходит по чистому коридору y=566 между карточками и фиолетовым блоком)
    d.polyline_arrow([(344, 520), (376, 520), (376, 566), (985, 566), (985, 548)], color=GREEN, width=2.2, dash=5)

    # Web UI -> Gin Router
    d.polyline_arrow([(344, 680), (366, 680), (366, 190), (408, 190)], color=AMBER, width=2.2)

    # Стрелка стыковки между NewsWorker и TelegramService (в чистом зазоре 64 px)
    d.arrow(814, 412, 750, 412, color=VIOLET, width=3.0, head=10)
    d.label_pill(782, 382, "OnNewNews", fill=VIOLET, outline=VIOLET, color=WHITE, size=7.8)
    d.arrow(750, 452, 814, 452, color=SKY, width=2.0, dash=4, head=8)
    d.label_pill(782, 478, "/news", fill=SKY_SOFT, outline=SKY, color=SKY, size=7.8)

    # Стрелки к PostgreSQL (чистые ортогональные линии)
    d.polyline_arrow([(1156, 360), (1188, 360), (1188, 240), (1220, 240)], color=GREEN, width=2.2)
    d.polyline_arrow([(1156, 440), (1188, 440), (1188, 480), (1220, 480)], color=SKY, width=2.2)

    # Нижняя сводная полоса
    d.rect(20, 834, 1560, 64, fill=BLUE_SOFT, outline=BLUE, radius=10, width=1.4)
    d.text(
        800, 866,
        "Итог КТ №4: 11 новых защищённых эндпоинтов • 2 парные миграции (000010–000011) • 13/13 зелёных пакетов Go • 0 внешних Go-библиотек",
        size=11.5, bold=True, color=NAVY, anchor="mm",
    )

    return d.save("kr4_unified_architecture.png")


if __name__ == "__main__":
    import diagrams_news

    p0 = build_unified_architecture()
    p1 = build_telegram_architecture()
    p2 = build_notification_lifecycle()
    p3 = diagrams_news.build_architecture_diagram()
    p4 = diagrams_news.build_pipeline_diagram()
    print("Saved:", p0)
    print("Saved:", p1)
    print("Saved:", p2)
    print("Saved:", p3)
    print("Saved:", p4)
