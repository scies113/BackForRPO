"""
Генерация строгой деловой схемы эшелонированной архитектуры СИБ (Defense in Depth)
для отчёта по КТ №3 (Отчет_КТ3_СИБ.docx).
Рисуем через Pillow в масштабе 2x для максимальной чёткости линий и шрифтов.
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

# Палитра (согласована со схемой КТ №2)
BG = "#FFFFFF"
PANEL_BG = "#F8FAFC"
PANEL_BORDER = "#94A3B8"
NAVY = "#0F172A"
SLATE = "#334155"
MUTED = "#475569"
LINE = "#CBD5E1"
BLUE = "#1D4ED8"
BLUE_SOFT = "#DBEAFE"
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
    return ImageFont.truetype(path, size * SCALE)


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

    def card(self, x, y, w, h, title, lines, header_fill=NAVY, border=PANEL_BORDER, body_fill=WHITE, badge=None):
        self.rect(x, y, w, h, fill=body_fill, outline=border, radius=10, width=1.5)
        hh = 34
        self.d.rounded_rectangle(
            self._s(x, y, x + w, y + hh),
            radius=int(10 * SCALE),
            fill=header_fill,
        )
        self.d.rectangle(self._s(x, y + hh - 10, x + w, y + hh), fill=header_fill)
        self.text(x + 12, y + hh / 2, title, size=11.5, bold=True, color=WHITE, anchor="lm")
        if badge:
            bf = font(9, bold=True)
            btw = self.d.textlength(badge, font=bf) / SCALE
            bw = btw + 12
            self.rect(x + w - bw - 8, y + 7, bw, 20, fill=WHITE, outline=WHITE, radius=5, width=0)
            self.text(x + w - bw / 2 - 8, y + 17, badge, size=9, bold=True, color=header_fill, anchor="mm")

        cy = y + hh + 14
        for ln in lines:
            col = SLATE if not ln.startswith("!") else RED
            txt = ln[1:] if ln.startswith("!") else ln
            self.text(x + 12, cy, txt, size=10.2, color=col, mono=False)
            cy += 18

    def save(self, filename: str) -> Path:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / filename
        self.img.save(path, "PNG")
        return path


def build_sib_architecture() -> Path:
    d = Diagram(1560, 920)

    # Заголовок схемы
    d.text(780, 26, "Архитектура системы информационной безопасности (Defense in Depth) GoBackendFootball", size=17, bold=True, color=NAVY, anchor="mm")
    d.text(780, 50, "Разделение на реализованный прикладной контур прототипа (Python FastAPI + Go) и проектируемый криптографический B2B-контур (КТ №2 -> КТ №3)", size=11.5, color=MUTED, anchor="mm")

    # =========================================================================
    # ЛЕВЫЙ КОНТУР: Проектируемый промышленный B2B-контур (TLS 1.3, mTLS, Vault, HMAC)
    # =========================================================================
    d.rect(20, 74, 412, 742, fill=PANEL_BG, outline=VIOLET, radius=12, width=1.6)
    d.rect(36, 86, 380, 32, fill=VIOLET, outline=VIOLET, radius=7, width=0)
    d.text(226, 102, "B2B-контур интеграции (проект КТ №2–№3)", size=11.5, bold=True, color=WHITE, anchor="mm")

    # Карточки сдвинуты правее (x=66), чтобы слева был чистый канал обратной доставки Push HMAC
    d.card(
        66, 134, 350, 146,
        "Внешние клиенты и поставщики",
        [
            "• Букмекеры (BetBoom, Fonbet, Winline)",
            "• Медиа-порталы, API-Football, OpenWeatherMap",
            "• Запросы POST /api/v1/predictions/calculate",
            "• Передача X-API-Key и сертификата (mTLS)",
            "• Приём Push-вебхуков (POST callback_url)",
        ],
        header_fill=NAVY,
        border=SLATE,
    )

    d.card(
        66, 310, 350, 184,
        "Граничный шлюз Caddy + Go Gateway",
        [
            "• Принудительный HTTPS: TLS 1.3 (RFC 8446)",
            "• Заголовки: HSTS, X-Frame-Options: DENY, CSP",
            "• Двусторонняя аутентификация mTLS + IP allowlist",
            "• RBAC (admin / analyst / b2b_bookmaker) + JWT",
            "• RateLimiter (Token Bucket, 50 000 ключей)",
            "• BodyLimit (1 МБ), Fail-closed аудит в PostgreSQL",
        ],
        header_fill=VIOLET,
        border=VIOLET,
        badge="TLS 1.3",
    )

    d.card(
        66, 524, 350, 142,
        "Webhook Dispatcher (исходящий канал)",
        [
            "• Подпись payload: HMAC-SHA256(ts + '.' + body)",
            "• Заголовки X-Webhook-Signature, X-Idempotency-Key",
            "• Окно анти-replay: ±300 с; constant-time сверка",
            "• Гарантия целостности и неотказуемости прогноза",
        ],
        header_fill=VIOLET,
        border=VIOLET,
        badge="HMAC",
    )

    d.card(
        66, 694, 350, 106,
        "HashiCorp Vault (Управление секретами)",
        [
            "• Хранение и ротация API-ключей (SHA-256 хэши)",
            "• Выпуск TLS-сертификатов и HMAC-секретов",
            "• Исключение секретов из .env и репозитория",
        ],
        header_fill=SLATE,
        border=SLATE,
        badge="KMS / Vault",
    )

    # Стрелки в левом контуре (не пересекают карточки!)
    d.arrow(241, 280, 241, 310, color=VIOLET, width=2.0, dash=5)
    d.polyline_arrow([(66, 595), (38, 595), (38, 210), (66, 210)], color=VIOLET, width=1.8, dash=5)
    d.label_pill(42, 405, "HMAC", fill=VIOLET_SOFT, outline=VIOLET, color=VIOLET, size=8.5)
    d.arrow(241, 694, 241, 666, color=SLATE, width=1.6, dash=4)

    # =========================================================================
    # ЦЕНТРАЛЬНЫЙ КОНТУР: Реализованный прикладной контур СИБ (Python FastAPI ML v3)
    # =========================================================================
    d.rect(492, 74, 628, 742, fill=PANEL_BG, outline=BLUE, radius=12, width=2.0)
    d.rect(508, 86, 596, 32, fill=BLUE, outline=BLUE, radius=7, width=0)
    d.text(806, 102, "Реализованный прикладной контур СИБ — ML-сервис (ml_model/security.py + app.py)", size=11.5, bold=True, color=WHITE, anchor="mm")

    d.card(
        514, 136, 584, 122,
        "Эшелон 1. Аутентификация по API-ключу (X-API-Key)",
        [
            "• Проверка заголовка X-API-Key для /predict, /teams, /analysis/*",
            "• Constant-time сравнение через hmac.compare_digest() (защита от timing-атак)",
            "• Передача ключа из Go HTTPClient (ML_API_KEY); /health открыт для HEALTHCHECK",
            "! При отсутствии или неверном ключе -> немедленный отказ HTTP 403 Forbidden",
        ],
        header_fill=NAVY,
        border=BLUE,
        badge="AuthN",
    )

    d.card(
        514, 290, 584, 122,
        "Эшелон 2. Защита от парсинга модели (InMemoryRateLimiter)",
        [
            "• Алгоритм Sliding Window: не более 30 запросов за 60 с на пару (client_ip : key_id)",
            "• Потокобезопасность (threading.Lock), ограничение таблицы до 10 000 клиентов",
            "• Противодействие Model Extraction и автоматизированному перебору признаков",
            "! При превышении порога -> HTTP 429 Too Many Requests + заголовок Retry-After",
        ],
        header_fill=BLUE,
        border=BLUE,
        badge="Anti-Extraction",
    )

    d.card(
        514, 444, 584, 140,
        "Эшелон 3. Защита от отравления данных (Pydantic v2 Sanity Checks)",
        [
            "• MatchRequest & AnalysisRequest: allow_inf_nan=False (запрет NaN / Inf)",
            "• Физические границы: temp_c [-60; 60] C, wind [0; 250] км/ч, влажность [0; 100]%",
            "• Доменные границы: Elo [500; 3000], сумма схемы = 10, |XI| <= 11 без дублей",
            "• Проверка пересечения стартового XI и списка травм, запрет home_team == away_team",
            "! При нарушении инвариантов -> блокировка HTTP 422 Unprocessable Entity",
        ],
        header_fill=AMBER,
        border=AMBER,
        badge="Sanity Check",
    )

    d.card(
        514, 616, 584, 178,
        "Эшелон 4. Изолированное ML-ядро (v3_runtime.py + Ансамбль ML v3)",
        [
            "• Расчёт признаков V3-B (230 фич) / V3-C (312 фич) по витрине v3_state_store.pkl",
            "• Ансамбль L2 LogReg + Regularized XGBoost + HistGB + Temperature Scaling",
            "• Выходные вероятности [P(A), P(D), P(H)] и версия модели из артефакта",
            "• Защитные заголовки ответа: X-Content-Type-Options: nosniff, X-Frame-Options: DENY",
            "• Политика кэширования: Cache-Control: no-store; без утечки стектрейсов наружу",
            "• Успешный ответ клиенту / Go-оркестратору -> HTTP 200 OK",
        ],
        header_fill=GREEN,
        border=GREEN,
        badge="ML Core",
    )

    # Вертикальные стрелки между эшелонами
    d.arrow(806, 258, 806, 290, color=BLUE, width=2.2)
    d.arrow(806, 412, 806, 444, color=BLUE, width=2.2)
    d.arrow(806, 584, 806, 616, color=GREEN, width=2.2)

    # Связь Go Gateway -> ML-сервис (строго в коридоре x=432..492)
    d.polyline_arrow([(416, 390), (462, 390), (462, 195), (514, 195)], color=NAVY, width=2.2)
    d.label_pill(462, 292, "X-API-Key", fill=BLUE_SOFT, outline=BLUE, color=BLUE, size=9)

    # Связь ML-ядро -> Webhook Dispatcher
    d.polyline_arrow([(514, 705), (462, 705), (462, 595), (416, 595)], color=VIOLET, width=2.0, dash=5)
    d.label_pill(462, 650, "1X2", fill=VIOLET_SOFT, outline=VIOLET, color=VIOLET, size=9)

    # =========================================================================
    # ПРАВЫЙ КОНТУР: Подсистема аудита, мониторинга и целостности
    # =========================================================================
    d.rect(1180, 74, 360, 742, fill=PANEL_BG, outline=GREEN, radius=12, width=1.6)
    d.rect(1196, 86, 328, 32, fill=GREEN, outline=GREEN, radius=7, width=0)
    d.text(1360, 102, "Подсистема аудита и контроля", size=11.5, bold=True, color=WHITE, anchor="mm")

    d.card(
        1196, 136, 328, 258,
        "SecurityAuditLogger (JSON Lines)",
        [
            "• Файл: ml_model/security_audit.log",
            "• Потокобезопасная запись (Lock)",
            "• Фиксируемые поля события:",
            "  - timestamp (UTC ISO-8601)",
            "  - event (AUTH_FAILED, RATE_LIMIT...)",
            "  - client_ip, client_id (SHA-256[:12])",
            "  - method, endpoint, status_code",
            "  - duration_ms, detail",
            "• Секрет X-API-Key НЕ логируется!",
            "• Очистка CR/LF (анти-Log Injection)",
        ],
        header_fill=GREEN,
        border=GREEN,
        badge="Audit Log",
    )

    d.card(
        1196, 424, 328, 174,
        "Реакции и коды блокировки СИБ",
        [
            "! HTTP 403 -> AUTH_FAILED",
            "! HTTP 429 -> RATE_LIMIT_EXCEEDED",
            "! HTTP 422 -> VALIDATION_FAILED",
            "• HTTP 200 -> REQUEST_PROCESSED",
            "• Go HTTPClient: сумма P в [0,95; 1,05]",
            "• Go LimitReader: отсечка тела <= 64 KiB",
        ],
        header_fill=RED,
        border=RED,
        badge="Alerts / Codes",
    )

    d.card(
        1196, 628, 328, 166,
        "Аудит ядра Go (PostgreSQL 15)",
        [
            "• Таблица audit_logs через TxManager",
            "• Принцип fail-closed: сбой аудита",
            "  откатывает транзакцию в БД",
            "• Связывание по X-Request-ID",
            "• Контроль целостности артефактов",
            "  (SHA-256 и .ubj в целевой версии)",
        ],
        header_fill=NAVY,
        border=SLATE,
        badge="PostgreSQL",
    )

    # Ортогональные маршруты от эшелонов к SecurityAuditLogger (без пересечений!)
    d.arrow(1098, 195, 1196, 195, color=RED, width=1.8, dash=4)
    d.label_pill(1148, 180, "403", fill=RED_SOFT, outline=RED, color=RED, size=9)

    d.polyline_arrow([(1098, 345), (1136, 345), (1136, 255), (1196, 255)], color=RED, width=1.8, dash=4)
    d.label_pill(1148, 298, "429", fill=RED_SOFT, outline=RED, color=RED, size=9)

    d.polyline_arrow([(1098, 514), (1152, 514), (1152, 315), (1196, 315)], color=AMBER, width=1.8, dash=4)
    d.label_pill(1148, 415, "422", fill=AMBER_SOFT, outline=AMBER, color=AMBER, size=9)

    d.polyline_arrow([(1098, 705), (1168, 705), (1168, 370), (1196, 370)], color=GREEN, width=2.0)
    d.label_pill(1148, 560, "200", fill=GREEN_SOFT, outline=GREEN, color=GREEN, size=9)

    d.arrow(1360, 598, 1360, 628, color=SLATE, width=1.6, dash=4)

    # =========================================================================
    # ЛЕГЕНДА ВНИЗУ
    # =========================================================================
    d.rect(20, 834, 1520, 64, fill=PANEL_BG, outline=LINE, radius=10, width=1.2)
    d.text(40, 866, "Условные обозначения:", size=11, bold=True, color=NAVY, anchor="lm")

    d.arrow(220, 866, 280, 866, color=BLUE, width=2.2)
    d.text(290, 866, "Поток запроса через реализованный контур СИБ (Python FastAPI)", size=10.5, color=SLATE, anchor="lm")

    d.arrow(745, 866, 805, 866, color=VIOLET, width=2.0, dash=5)
    d.text(815, 866, "Проектируемый B2B-контур (TLS 1.3, mTLS, HMAC-SHA256, Vault)", size=10.5, color=SLATE, anchor="lm")

    d.arrow(1245, 866, 1305, 866, color=RED, width=1.8, dash=4)
    d.text(1315, 866, "Блокировка и аудит (403/429/422)", size=10.5, color=SLATE, anchor="lm")

    return d.save("sib_architecture.png")


if __name__ == "__main__":
    out = build_sib_architecture()
    print("Saved:", out)
