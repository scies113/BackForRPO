"""
Генерация строгих деловых архитектурных схем для отчёта по КТ №4
(направление 2: Новостной агрегатор АПЛ).
Рисуем через Pillow в масштабе 2x для максимальной чёткости линий и шрифтов.
Запуск: python docs/KR4/build/diagrams.py
"""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

SCALE = 2
OUT_DIR = Path(__file__).resolve().parents[1] / "assets"

FONT_REG_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
FONT_BOLD_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONT_MONO_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]


def _pick_font(candidates: list[str]) -> str:
    for p in candidates:
        if Path(p).exists():
            return p
    return candidates[0]


FONT_REG = _pick_font(FONT_REG_CANDIDATES)
FONT_BOLD = _pick_font(FONT_BOLD_CANDIDATES)
FONT_MONO = _pick_font(FONT_MONO_CANDIDATES)

# Палитра (согласована со схемами КТ №3 и КТ №4)
BG = "#FFFFFF"
PANEL_BG = "#F8FAFC"
PANEL_BORDER = "#94A3B8"
NAVY = "#0F172A"
SLATE = "#334155"
MUTED = "#475569"
LINE = "#CBD5E1"
BLUE = "#1D4ED8"
BLUE_SOFT = "#EFF6FF"
BLUE_BORDER = "#93C5FD"
GREEN = "#047857"
GREEN_SOFT = "#ECFDF5"
GREEN_BORDER = "#6EE7B7"
AMBER = "#B45309"
AMBER_SOFT = "#FFFBEB"
AMBER_BORDER = "#FCD34D"
RED = "#B91C1C"
RED_SOFT = "#FEF2F2"
RED_BORDER = "#FCA5A5"
TEAL = "#0F766E"
TEAL_SOFT = "#F0FDFA"
TEAL_BORDER = "#5EEAD4"
VIOLET = "#6D28D9"
VIOLET_SOFT = "#F5F3FF"
VIOLET_BORDER = "#C4B5FD"
WHITE = "#FFFFFF"


def font(size: float, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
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

    def label_pill(self, cx, cy, text, fill=WHITE, outline=BLUE, color=BLUE, size=9.5):
        f = font(size, bold=True)
        tw = self.d.textlength(text, font=f) / SCALE
        pw, ph = tw + 14, size + 10
        self.rect(cx - pw / 2, cy - ph / 2, pw, ph, fill=fill, outline=outline, radius=6, width=1.2)
        self.text(cx, cy, text, size=size, bold=True, color=color, anchor="mm")

    def card(
        self,
        x,
        y,
        w,
        h,
        title,
        lines,
        header_fill=NAVY,
        border=PANEL_BORDER,
        body_fill=WHITE,
        badge=None,
        line_size=10.5,
        line_gap=17,
    ):
        self.rect(x, y, w, h, fill=body_fill, outline=border, radius=10, width=1.6)
        hh = 32
        self.d.rounded_rectangle(
            self._s(x, y, x + w, y + hh),
            radius=int(10 * SCALE),
            fill=header_fill,
        )
        self.d.rectangle(self._s(x, y + hh - 10, x + w, y + hh), fill=header_fill)
        self.text(x + 12, y + hh / 2, title, size=11.5, bold=True, color=WHITE, anchor="lm")
        if badge:
            f = font(9.0, bold=True)
            bw = self.d.textlength(badge, font=f) / SCALE + 14
            self.rect(x + w - bw - 10, y + 6, bw, 20, fill=WHITE, outline=WHITE, radius=5, width=1)
            self.text(x + w - bw / 2 - 10, y + 16, badge, size=9.0, bold=True, color=header_fill, anchor="mm")

        cy = y + hh + 12
        for line_item in lines:
            if isinstance(line_item, tuple):
                txt, col, is_bold = line_item
            else:
                txt, col, is_bold = line_item, SLATE, False
            self.text(x + 12, cy, txt, size=line_size, bold=is_bold, color=col, anchor="la")
            cy += line_gap

    def panel(self, x, y, w, h, title, fill=PANEL_BG, outline=PANEL_BORDER, title_color=NAVY):
        self.rect(x, y, w, h, fill=fill, outline=outline, radius=12, width=1.8)
        self.text(x + w / 2, y + 20, title, size=13, bold=True, color=title_color, anchor="mm")

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.img.save(str(path), format="PNG", optimize=True)


def build_architecture_diagram() -> Path:
    W, H = 1600, 910
    d = Diagram(W, H)

    # Заголовок
    d.text(
        W / 2,
        28,
        "Архитектура подсистемы новостного агрегатора АПЛ GoBackendFootball",
        size=19,
        bold=True,
        color=NAVY,
        anchor="mm",
    )
    d.text(
        W / 2,
        54,
        "КТ №4 (Модернизация, направление 2): фоновый RSS-воркер (encoding/xml), PostgreSQL 15 JSONB+GIN и точка стыковки с Telegram-ботом",
        size=11.5,
        color=MUTED,
        anchor="mm",
    )

    # 3 внешние колонки
    col1_x, col1_w = 24, 425
    col2_x, col2_w = 485, 625
    col3_x, col3_w = 1146, 430
    top_y, col_h = 80, 745

    d.panel(col1_x, top_y, col1_w, col_h, "Веб-интерфейс и ролевое управление", fill="#FFFDF9", outline=AMBER_BORDER)
    d.panel(col2_x, top_y, col2_w, col_h, "Серверное ядро Go (football-app) и PostgreSQL 15", fill="#F4F9FF", outline=BLUE_BORDER)
    d.panel(col3_x, top_y, col3_w, col_h, "Внешние RSS-ленты, сид и стык с ботом", fill="#F3FBF8", outline=TEAL_BORDER)

    # Колонка 1: Веб-интерфейс
    c1_in_x, c1_in_w = col1_x + 16, col1_w - 32
    d.card(
        c1_in_x,
        122,
        c1_in_w,
        165,
        "Лента новостей (/news)",
        [
            "• Карточки с SVG-логотипами клубов АПЛ",
            "• Цветные бейджи тегов (Травма / Трансфер / Бан)",
            "• Фильтры: команда, чипы тегов, поиск, пагинация",
            "• Закреплённые новости всегда вверху ленты",
            ("• Защита от XSS: escapeHtml + safeHttpUrl", GREEN, True),
            "• CSP img-src расширен для безопасных https-фото",
        ],
        header_fill=AMBER,
        border=AMBER_BORDER,
        body_fill=AMBER_SOFT,
        badge="Vanilla JS",
    )

    d.card(
        c1_in_x,
        308,
        c1_in_w,
        165,
        "Ролевые действия на /news",
        [
            "• admin / operator / analyst (writers):",
            "  – Модалка «Добавить заметку» (POST /api/news)",
            "  – Закрепить / открепить (PATCH /api/news/:id/pin)",
            "• admin / operator (newsManagers):",
            "  – Удаление записи (DELETE /api/news/:id)",
            "  – Кнопка «Обновить RSS» (POST /api/news/sync)",
        ],
        header_fill=BLUE,
        border=BLUE_BORDER,
        body_fill=BLUE_SOFT,
        badge="RBAC",
    )

    d.card(
        c1_in_x,
        494,
        c1_in_w,
        145,
        "Контекст матча (/predict и /dashboard)",
        [
            "• Блок «Последние новости команд» в карточке матча",
            "• Ленивая загрузка GET /api/matches/:id/news?limit=8",
            "• Связка новостей травм/банов с AI-прогнозом ML v3",
            "• Навигация «Новости» во всех страницах и дашборде",
            "• Фильтр SYNC добавлен в журнал аудита (/audit)",
        ],
        header_fill=GREEN,
        border=GREEN_BORDER,
        body_fill=GREEN_SOFT,
        badge="UX + ML v3",
    )

    d.card(
        c1_in_x,
        660,
        c1_in_w,
        145,
        "OpenAPI / Swagger документация",
        [
            "• Перегенерация swag init -g cmd/api/main.go",
            "• Все 7 маршрутов /api/news* и /matches/{id}/news",
            "• Схемы DTO: CreateNewsRequest, PinNewsRequest,",
            "  NewsResponse, NewsListResponse, NewsSyncResponse",
            ("• Доступ к /swagger ограничен ролью admin (СИБ)", NAVY, True),
        ],
        header_fill=NAVY,
        border=PANEL_BORDER,
        body_fill=WHITE,
        badge="Swagger",
    )

    # Колонка 2: Серверное ядро Go + PostgreSQL
    c2_in_x, c2_in_w = col2_x + 18, col2_w - 36
    d.card(
        c2_in_x,
        122,
        c2_in_w,
        130,
        "HTTP API (Gin Router + Auth + RBAC + Audit)",
        [
            "• GET /api/news?team=&tag=&search=&page=&limit=  |  GET /api/news/:id",
            "• GET /api/matches/:id/news  — последние 5–10 новостей по клубам матча",
            "• POST /api/news, PATCH /api/news/:id/pin  (admin, operator, analyst)",
            "• DELETE /api/news/:id, POST /api/news/sync  (admin, operator)",
        ],
        header_fill=BLUE,
        border=BLUE_BORDER,
        body_fill=WHITE,
        badge="Go 1.25",
    )

    d.card(
        c2_in_x,
        274,
        c2_in_w,
        232,
        "NewsService + NewsWorker (internal/service/)",
        [
            "• Неблокирующий старт: горутина при запуске сервера + тикер 15 мин",
            "• Graceful shutdown по отмене workerCtx при SIGTERM / SIGINT",
            "• Парсинг RSS 2.0 и Atom на стандартном encoding/xml (без лишних SDK)",
            "• Фильтр АПЛ: отсечение РПЛ, Ла Лиги и омонимов («тульский Арсенал»)",
            "• Авто-тегирование: 24 клуба АПЛ (канонические имена БД) + 5 тегов",
            "• Сетевой I/O выполняется ДО транзакции БД (нет блокировок пула)",
            "• Запись данных и аудит (CREATE / UPDATE / DELETE / SYNC) — атомарно",
            "  в одной транзакции TxManager (fail-closed политика аудита)",
            ("• Точка стыковки: SyncOnce/SyncNow возвращают []model.News + OnNewNews", BLUE, True),
        ],
        header_fill=BLUE,
        border=BLUE_BORDER,
        body_fill=BLUE_SOFT,
        badge="Worker + Tx",
    )

    d.card(
        c2_in_x,
        528,
        c2_in_w,
        277,
        "PostgreSQL 15 — Хранилище новостей (Миграция 000010)",
        [
            "• Таблица news (BIGSERIAL PK, title, summary, url UNIQUE, image_url,",
            "  source, published_at, teams JSONB, tags JSONB, is_pinned, is_manual,",
            "  created_by REFERENCES users(id) ON DELETE SET NULL, created_at)",
            "• Ограничение uni_news_url UNIQUE (url): NULL разрешён для заметок,",
            "  RSS-дубликаты отбрасываются на уровне БД: ON CONFLICT (url) DO NOTHING",
            "• Индексы производительности:",
            "  – idx_news_published_at_desc (published_at DESC)",
            "  – idx_news_pinned_published_at (is_pinned DESC, published_at DESC)",
            "  – idx_news_teams_gin USING GIN (teams)  — быстрый поиск teams @> jsonb",
            "  – idx_news_tags_gin USING GIN (tags)    — быстрый поиск tags @> jsonb",
            ("• Последовательно работает с миграцией 000011 Telegram-бота (0 конфликтов)", GREEN, True),
        ],
        header_fill=GREEN,
        border=GREEN_BORDER,
        body_fill=GREEN_SOFT,
        badge="Migration 000010",
    )

    # Колонка 3: RSS-ленты, офлайн-сид и стык с Telegram-ботом
    c3_in_x, c3_in_w = col3_x + 16, col3_w - 32
    d.card(
        c3_in_x,
        122,
        c3_in_w,
        172,
        "Внешние RSS / Atom ленты",
        [
            "• Настройка через NEWS_RSS_FEEDS в .env",
            "• Чемпионат (championat.com/rss/news/football/)",
            "• Sports.ru (sports.ru/rss/rubric.xml?s=208)",
            "• BBC Sport (feeds.bbci.co.uk/sport/football/)",
            "• Лимит тела 4 МБ + таймаут NEWS_FETCH_TIMEOUT",
            "• Извлечение фото: enclosure, media:*, <img>",
        ],
        header_fill=TEAL,
        border=TEAL_BORDER,
        body_fill=TEAL_SOFT,
        badge="XML Feeds",
    )

    d.card(
        c3_in_x,
        320,
        c3_in_w,
        168,
        "Резервный офлайн JSON-сид",
        [
            "• Встроен в бинарник через //go:embed",
            "  (internal/service/news_seed.json)",
            "• 14 реалистичных новостей АПЛ на русском",
            "• Срабатывает при старте, если таблица news",
            "  пуста и внешние ленты недоступны (нет сети)",
            ("• Идемпотентная вставка: не перезаписывает БД", VIOLET, True),
        ],
        header_fill=VIOLET,
        border=VIOLET_BORDER,
        body_fill=VIOLET_SOFT,
        badge="Fallback Seed",
    )

    d.card(
        c3_in_x,
        514,
        c3_in_w,
        291,
        "Точка стыковки с Telegram-ботом",
        [
            "• Контракт NewsWorker.SetOnNewNews(fn)",
            "• SyncOnce() и SyncNow() возвращают слайс",
            "  ТОЛЬКО вновь вставленных записей []model.News",
            "• Дубликаты (RowsAffected == 0) не попадают",
            "  в слайс → исключены повторные пуши в бот",
            "• Подключено в cmd/api/main.go без переработки",
            "  ядра — сквозной канал событий RSS -> Telegram:",
            ("  newsWorker.SetOnNewNews(tgSvc.OnNewNews)", TEAL, True),
            ("  tgSvc.SetNewsRepository(newsRepo) -> /news", TEAL, True),
            "• Приоритетная рассылка (Level 2: травмы/трансферы,",
            "  Level 1: обзоры) поверх telegram_subscribers",
        ],
        header_fill=TEAL,
        border=TEAL_BORDER,
        body_fill=WHITE,
        badge="KT4 Merge Hook",
    )

    # Стрелки между колонками
    # UI -> HTTP API
    d.arrow(c1_in_x + c1_in_w, 190, c2_in_x, 175, color=AMBER, width=2.2)
    d.arrow(c1_in_x + c1_in_w, 375, c2_in_x, 210, color=BLUE, width=2.2)
    d.arrow(c1_in_x + c1_in_w, 555, c2_in_x, 232, color=GREEN, width=2.0)

    # HTTP API <-> NewsService <-> PostgreSQL
    d.arrow(col2_x + col2_w / 2 - 40, 252, col2_x + col2_w / 2 - 40, 274, color=BLUE, width=2.0)
    d.arrow(col2_x + col2_w / 2 + 40, 274, col2_x + col2_w / 2 + 40, 252, color=BLUE, width=2.0)
    d.arrow(col2_x + col2_w / 2 - 40, 506, col2_x + col2_w / 2 - 40, 528, color=GREEN, width=2.0)
    d.arrow(col2_x + col2_w / 2 + 40, 528, col2_x + col2_w / 2 + 40, 506, color=GREEN, width=2.0)

    # RSS Feeds -> NewsWorker
    d.arrow(c3_in_x, 208, c2_in_x + c2_in_w, 320, color=TEAL, width=2.2)
    d.label_pill(1128, 255, "HTTP GET", fill=WHITE, outline=TEAL, color=TEAL, size=8.5)

    # Fallback Seed -> NewsWorker (dashed)
    d.arrow(c3_in_x, 400, c2_in_x + c2_in_w, 392, color=VIOLET, width=2.0, dash=6)
    d.label_pill(1128, 396, "Offline", fill=WHITE, outline=VIOLET, color=VIOLET, size=8.5)

    # NewsWorker -> Telegram Hook (dashed)
    d.arrow(c2_in_x + c2_in_w, 468, c3_in_x, 595, color=TEAL, width=2.2, dash=6)
    d.label_pill(1128, 535, "[]News", fill=WHITE, outline=TEAL, color=TEAL, size=8.5)

    # Нижняя легенда
    d.rect(24, 842, W - 48, 48, fill=PANEL_BG, outline=LINE, radius=8, width=1.2)
    d.text(44, 866, "Условные обозначения:", size=10.5, bold=True, color=NAVY, anchor="lm")
    d.arrow(235, 866, 295, 866, color=BLUE, width=2.2)
    d.text(306, 866, "Синхронные HTTP/REST и SQL-запросы", size=10.2, color=SLATE, anchor="lm")
    d.arrow(620, 866, 680, 866, color=TEAL, width=2.2)
    d.text(691, 866, "Фоновый опрос внешних RSS/Atom-лент", size=10.2, color=SLATE, anchor="lm")
    d.arrow(1015, 866, 1075, 866, color=VIOLET, width=2.0, dash=6)
    d.text(1086, 866, "Резервный офлайн-сид и событийный хук OnNewNews", size=10.2, color=SLATE, anchor="lm")

    out = OUT_DIR / "news_architecture.png"
    d.save(out)
    return out


def build_pipeline_diagram() -> Path:
    W, H = 1600, 620
    d = Diagram(W, H)

    d.text(
        W / 2,
        28,
        "Конвейер обработки новостей АПЛ, дедупликации и контекстной интеграции",
        size=19,
        bold=True,
        color=NAVY,
        anchor="mm",
    )
    d.text(
        W / 2,
        54,
        "От сырого XML-потока и ручной заметки аналитика до фильтрации в /news, карточки матча в /predict и событийного пуша в бот",
        size=11.5,
        color=MUTED,
        anchor="mm",
    )

    box_w = 355
    box_h = 345
    gap = 36
    start_x = (W - (4 * box_w + 3 * gap)) / 2
    y0 = 86

    steps = [
        (
            "Этап 1. Сбор и разбор XML",
            "RSS / Atom",
            RED,
            RED_BORDER,
            RED_SOFT,
            [
                ("Источники:", NAVY, True),
                "• Чемпионат, Sports.ru, BBC Sport",
                "• Ручные заметки (POST /api/news)",
                ("Парсинг (encoding/xml):", NAVY, True),
                "• Поддержка RSS 2.0 и Atom",
                "• Очистка HTML-тегов и сущностей",
                "• Разбор 13 форматов даты (UTC)",
                "• Извлечение фото (enclosure / img)",
                ("Отказоустойчивость:", RED, True),
                "• Ограничение ответа 4 МБ + таймаут",
                "• Ошибка одной ленты не роняет цикл",
            ],
        ),
        (
            "Этап 2. Фильтр АПЛ и теги",
            "Auto-Tagger",
            BLUE,
            BLUE_BORDER,
            BLUE_SOFT,
            [
                ("Фильтрация лиги (IsEPLNews):", NAVY, True),
                "• Словарь 24 клубов АПЛ (RU + EN)",
                "• Маркеры «АПЛ», «Premier League»",
                "• Отсечение РПЛ, Ла Лиги, Серии А",
                "• Защита от омонимов: «тульский",
                "  Арсенал» и «мюсли» исключены",
                ("Авто-тегирование (ExtractTags):", NAVY, True),
                "• injury (травма)  |  suspension (бан)",
                "• transfer (трансфер)  |  match (тур)",
                "• general — по умолчанию",
                ("Итог: канонические имена БД", BLUE, True),
            ],
        ),
        (
            "Этап 3. Запись и офлайн-сид",
            "PostgreSQL",
            AMBER,
            AMBER_BORDER,
            AMBER_SOFT,
            [
                ("Идемпотентная вставка:", NAVY, True),
                "• ON CONFLICT (url) DO NOTHING",
                "• Ручные заметки: url = NULL",
                "  (уникальность не конфликтует)",
                "• Возвращаются ТОЛЬКО строки с",
                "  RowsAffected > 0 (без дублей)",
                ("Офлайн-режим при старте:", NAVY, True),
                "• Если news пуста и нет сети →",
                "  загрузка 14 новостей из JSON-сида",
                ("Аудит (fail-closed):", AMBER, True),
                "• CREATE / UPDATE / DELETE / SYNC",
            ],
        ),
        (
            "Этап 4. Выдача и события",
            "UI + Hook",
            GREEN,
            GREEN_BORDER,
            GREEN_SOFT,
            [
                ("Страница /news:", NAVY, True),
                "• Закреплённые новости первыми",
                "• Фильтры: команда, теги, поиск",
                "• SVG-логотипы и цветные бейджи",
                ("Карточка матча /predict:", NAVY, True),
                "• Блок «Последние новости команд»",
                "• Запрос GET /matches/:id/news",
                "  по командам home_team / away_team",
                ("Стык с Telegram-ботом:", GREEN, True),
                "• Коллбэк OnNewNews([]model.News)",
                "• Отправка пушей только по новинкам",
            ],
        ),
    ]

    for idx, (title, badge, hfill, border, bfill, lines) in enumerate(steps):
        x = start_x + idx * (box_w + gap)
        d.card(
            x,
            y0,
            box_w,
            box_h,
            title,
            lines,
            header_fill=hfill,
            border=border,
            body_fill=bfill,
            badge=badge,
            line_size=10.8,
            line_gap=24,
        )
        if idx < 3:
            ax1 = x + box_w + 3
            ax2 = x + box_w + gap - 3
            ay = y0 + box_h / 2
            d.arrow(ax1, ay, ax2, ay, color=NAVY, width=2.4, head=9)

    # Нижний блок аналитической ценности
    foot_y = 468
    d.rect(start_x, foot_y, 4 * box_w + 3 * gap, 126, fill=BLUE_SOFT, outline=BLUE_BORDER, radius=12, width=1.8)
    d.label_pill(start_x + 255, foot_y, "Аналитическая связка «Новости АПЛ → Прогноз ML v3 → Telegram-бот»", fill=BLUE, outline=BLUE, color=WHITE, size=10.5)
    d.text(
        start_x + 22,
        foot_y + 34,
        "• Аналитик на /predict раскрывает «Последние новости команд» рядом с вероятностями ML v3 и учитывает свежие травмы/дисквалификации в конструкторе составов (V3-C).",
        size=11.0,
        color=NAVY,
    )
    d.text(
        start_x + 22,
        foot_y + 62,
        "• Редакция (admin / operator / analyst) закрепляет ключевые аналитические заметки (is_pinned=true) поверх автоматического потока RSS на странице /news.",
        size=11.0,
        color=NAVY,
    )
    d.text(
        start_x + 22,
        foot_y + 90,
        "• Коллбэк OnNewNews в реальном времени передаёт строго новые новости АПЛ и закреплённые заметки в TelegramService (Level 1 / Level 2), а команда /news читает PostgreSQL.",
        size=11.0,
        color=GREEN,
        bold=True,
    )

    out = OUT_DIR / "news_pipeline.png"
    d.save(out)
    return out


if __name__ == "__main__":
    p1 = build_architecture_diagram()
    p2 = build_pipeline_diagram()
    print(f"Generated:\n  {p1}\n  {p2}")
