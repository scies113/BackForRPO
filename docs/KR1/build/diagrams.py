"""
Генерация диаграмм для отчёта по КР1.

Рисуем вручную через Pillow в масштабе 2x: векторные схемы и графики
получаются чёткими, без внешних зависимостей вроде graphviz/matplotlib.
Запуск: python diagrams.py
"""

from __future__ import annotations

import os
from PIL import Image, ImageDraw, ImageFont

SCALE = 2
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")

FONT_REG = "C:/Windows/Fonts/segoeui.ttf"
FONT_BOLD = "C:/Windows/Fonts/segoeuib.ttf"
FONT_MONO = "C:/Windows/Fonts/consola.ttf"

# Палитра
INK = "#0F172A"
MUTED = "#64748B"
LINE = "#CBD5E1"
SOFT = "#F1F5F9"
WHITE = "#FFFFFF"
GREEN = "#059669"
GREEN_SOFT = "#D1FAE5"
RED = "#DC2626"
RED_SOFT = "#FEE2E2"
BLUE = "#2563EB"
BLUE_SOFT = "#DBEAFE"
AMBER = "#B45309"
AMBER_SOFT = "#FEF3C7"
VIOLET = "#7C3AED"
VIOLET_SOFT = "#EDE9FE"


def _font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_MONO if mono else (FONT_BOLD if bold else FONT_REG)
    return ImageFont.truetype(path, size * SCALE)


class Canvas:
    def __init__(self, width: int, height: int, bg: str = WHITE):
        self.w, self.h = width, height
        self.img = Image.new("RGB", (width * SCALE, height * SCALE), bg)
        self.d = ImageDraw.Draw(self.img)

    # --- примитивы ---
    def _s(self, *vals):
        return tuple(int(v * SCALE) for v in vals)

    def rect(self, x, y, w, h, fill=WHITE, outline=LINE, radius=10, width=1):
        self.d.rounded_rectangle(self._s(x, y, x + w, y + h), radius=radius * SCALE,
                                 fill=fill, outline=outline, width=max(1, int(width * SCALE)))

    def text(self, x, y, s, size=13, bold=False, color=INK, anchor="la", mono=False):
        self.d.text(self._s(x, y), s, font=_font(size, bold, mono), fill=color, anchor=anchor)

    def text_center(self, cx, cy, s, size=13, bold=False, color=INK):
        self.d.text(self._s(cx, cy), s, font=_font(size, bold), fill=color, anchor="mm")

    def line(self, x1, y1, x2, y2, color=LINE, width=1.5, dash=None):
        w = max(1, int(width * SCALE))
        if not dash:
            self.d.line(self._s(x1, y1, x2, y2), fill=color, width=w)
            return
        # пунктир
        import math
        length = math.hypot(x2 - x1, y2 - y1)
        if length == 0:
            return
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        pos = 0.0
        on = True
        while pos < length:
            seg = min(dash, length - pos)
            if on:
                self.d.line(self._s(x1 + ux * pos, y1 + uy * pos,
                                    x1 + ux * (pos + seg), y1 + uy * (pos + seg)), fill=color, width=w)
            pos += seg
            on = not on

    def arrow(self, x1, y1, x2, y2, color=MUTED, width=1.6, dash=None, head=7):
        self.line(x1, y1, x2, y2, color=color, width=width, dash=dash)
        import math
        ang = math.atan2(y2 - y1, x2 - x1)
        for sign in (+1, -1):
            a = ang + sign * math.radians(26)
            self.d.line(self._s(x2, y2, x2 - head * math.cos(a), y2 - head * math.sin(a)),
                        fill=color, width=max(1, int(width * SCALE)))

    def badge(self, x, y, label, fill=SOFT, color=INK, size=10, pad_x=8, pad_y=4):
        f = _font(size, True)
        tw = self.d.textlength(label, font=f) / SCALE
        self.rect(x, y, tw + pad_x * 2, size + pad_y * 2, fill=fill, outline=fill, radius=6, width=0)
        self.text(x + pad_x, y + pad_y, label, size=size, bold=True, color=color)

    def box(self, x, y, w, h, title, subtitle=None, fill=WHITE, outline=LINE,
            title_color=INK, radius=10, size=13, subtitle_size=10, mono_sub=False):
        self.rect(x, y, w, h, fill=fill, outline=outline, radius=radius, width=1.4)
        if subtitle:
            self.text_center(x + w / 2, y + h / 2 - 8, title, size=size, bold=True, color=title_color)
            self.text_center(x + w / 2, y + h / 2 + 10, subtitle, size=subtitle_size,
                             color=MUTED)
        else:
            self.text_center(x + w / 2, y + h / 2, title, size=size, bold=True, color=title_color)

    def save(self, name: str):
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, name)
        self.img.save(path, "PNG")
        return path


# ---------------------------------------------------------------- 1. Архитектура «до»
def arch_before():
    c = Canvas(900, 470)
    c.text(30, 24, "Архитектура «до»: связность через глобальное состояние", size=16, bold=True)

    c.box(300, 80, 300, 56, "HTTP-слой (gin)", "handler: биндинг в gorm-модель", fill=RED_SOFT, outline=RED)
    c.arrow(450, 136, 450, 176, color=RED)

    c.box(300, 176, 300, 56, "Бизнес-логика", "service: валидация, аудит", fill=RED_SOFT, outline=RED)
    c.arrow(450, 232, 450, 272, color=RED)

    c.box(280, 272, 340, 60, "database.DB  (глобальная переменная)", "вызов из любого сервиса напрямую",
          fill=AMBER_SOFT, outline=AMBER, size=12)
    c.arrow(450, 332, 450, 372, color=RED)

    c.rect(360, 372, 180, 58, fill=SOFT, outline=MUTED, radius=14)
    c.text_center(450, 401, "PostgreSQL", size=13, bold=True)

    # тесты
    c.box(40, 250, 200, 96, "Тесты", "не могут подставить БД", fill=WHITE, outline=RED, size=12)
    c.arrow(240, 298, 276, 298, color=RED, dash=6)
    c.text(40, 360, "покрытие бизнес-логики 0%", size=11, bold=True, color=RED)

    # пояснение
    c.badge(660, 88, "тесно связано", fill=RED_SOFT, color=RED)
    c.badge(660, 184, "нет интерфейсов", fill=RED_SOFT, color=RED)
    c.badge(660, 280, "скрытая зависимость", fill=RED_SOFT, color=RED)

    c.text(30, 440, "Следствия: бизнес-логику нельзя протестировать без PostgreSQL; транзакции не используются; "
                    "ошибки аудита игнорируются.", size=10, color=MUTED)
    return c.save("arch_before.png")


# ---------------------------------------------------------------- 2. Архитектура «после»
def arch_after():
    c = Canvas(980, 620)
    c.text(30, 22, "Архитектура «после»: слои, интерфейсы и внедрение зависимостей", size=16, bold=True)

    # middleware полоса
    c.rect(30, 64, 920, 54, fill=BLUE_SOFT, outline=BLUE, radius=10)
    c.text(46, 76, "middleware", size=11, bold=True, color=BLUE)
    c.text(46, 94, "RequestID · Recovery · AccessLog · SecurityHeaders · CORS · BodyLimit · RateLimit · Auth · RBAC",
           size=10, color=INK)

    # handler
    c.box(30, 138, 300, 58, "handler", "DTO · коды ответов · cookie", fill=WHITE, outline=BLUE)
    # service
    c.box(370, 138, 300, 58, "service", "бизнес-правила · транзакции · аудит", fill=GREEN_SOFT, outline=GREEN)
    # ml client
    c.box(710, 138, 240, 58, "ml.Client (интерфейс)", "ретраи · таймаут · контекст", fill=VIOLET_SOFT, outline=VIOLET)

    c.arrow(330, 167, 368, 167, color=MUTED)
    c.arrow(670, 167, 708, 167, color=MUTED)

    # repository
    c.box(370, 236, 300, 58, "repository (интерфейсы)", "Match · User · Prediction · Audit · Session",
          fill=GREEN_SOFT, outline=GREEN, size=12)
    c.arrow(520, 196, 520, 234, color=MUTED, dash=5)
    c.text(528, 208, "TxManager", size=9, color=MUTED)

    # infra
    c.rect(370, 336, 140, 56, fill=SOFT, outline=MUTED, radius=12)
    c.text_center(440, 364, "PostgreSQL", size=11, bold=True)
    c.rect(540, 336, 130, 56, fill=SOFT, outline=MUTED, radius=12)
    c.text_center(605, 364, "FastAPI", size=11, bold=True)
    c.text_center(605, 380, "XGBoost", size=9)

    c.arrow(470, 294, 445, 334, color=MUTED)
    c.arrow(700, 196, 640, 334, color=MUTED, dash=5)

    # контракты
    c.rect(30, 236, 300, 156, fill=WHITE, outline=GREEN, radius=10)
    c.text(46, 250, "Контракты объявлены", size=11, bold=True, color=GREEN)
    c.text(46, 268, "там, где используются:", size=11, bold=True, color=GREEN)
    c.text(46, 292, "handler → service", size=10, color=INK)
    c.text(46, 310, "service → repository", size=10, color=INK)
    c.text(46, 328, "service → ml.Client", size=10, color=INK)
    c.text(46, 352, "→ подмена в тестах", size=10, bold=True, color=GREEN)
    c.text(46, 370, "   без БД и без сети", size=10, color=MUTED)

    # тесты
    c.box(710, 236, 240, 110, "Тесты", "51 тест / 143 сценария\nпокрытие 65%",
          fill=GREEN_SOFT, outline=GREEN, size=12)
    c.arrow(830, 234, 830, 200, color=GREEN, dash=5)
    c.text(838, 214, "fake-репозитории", size=9, color=GREEN)

    # нижняя плашка
    c.rect(30, 420, 920, 76, fill=WHITE, outline=LINE, radius=10)
    c.text(46, 434, "Что это дало", size=11, bold=True, color=INK)
    c.text(46, 454, "• одна транзакция на операцию (матч + запись аудита)   • ошибка аудита откатывает операцию (fail-closed)",
           size=10, color=INK)
    c.text(46, 472, "• бизнес-логика тестируется без инфраструктуры   • зависимости собираются в одном месте (cmd/api/main.go)",
           size=10, color=INK)

    c.text(30, 516, "Конфигурация", size=11, bold=True, color=INK)
    c.text(30, 534, "internal/config: типизированные структуры, проверка при старте, падение при небезопасных значениях "
                    "(слабый JWT_SECRET, COOKIE_SECURE=false в production).", size=10, color=MUTED)
    c.text(30, 556, "Наблюдаемость", size=11, bold=True, color=INK)
    c.text(30, 574, "log/slog: один формат логов, request_id связывает access-лог, ошибку и запись журнала аудита.",
           size=10, color=MUTED)
    return c.save("arch_after.png")


# ---------------------------------------------------------------- 3. Поток запроса
def request_flow():
    c = Canvas(980, 430)
    c.text(30, 22, "Поток запроса: создание матча (после рефакторинга)", size=16, bold=True)

    stages = [
        ("Клиент", "POST /api/matches", BLUE_SOFT, BLUE),
        ("Middleware", "auth → RBAC → лимит", BLUE_SOFT, BLUE),
        ("Handler", "DTO + валидация", WHITE, LINE),
        ("Service", "правила + транзакция", GREEN_SOFT, GREEN),
        ("Repository", "SQL", GREEN_SOFT, GREEN),
    ]
    x = 30
    y = 80
    w, h, gap = 168, 74, 26
    for i, (title, sub, fill, outline) in enumerate(stages):
        c.box(x, y, w, h, title, sub, fill=fill, outline=outline, size=12)
        if i < len(stages) - 1:
            c.arrow(x + w + 3, y + h / 2, x + w + gap - 3, y + h / 2, color=MUTED)
        x += w + gap

    # транзакция
    c.rect(392, 190, 350, 96, fill=WHITE, outline=GREEN, radius=10)
    c.text(410, 202, "BEGIN", size=10, bold=True, color=GREEN, mono=True)
    c.text(410, 222, "INSERT INTO matches ...", size=10, mono=True)
    c.text(410, 242, "INSERT INTO audit_logs ...", size=10, mono=True)
    c.text(410, 262, "COMMIT", size=10, bold=True, color=GREEN, mono=True)
    c.arrow(560, 156, 560, 188, color=GREEN)
    c.text(568, 166, "TxManager.WithTx", size=9, color=GREEN)

    # аудит при отказе
    c.rect(30, 316, 700, 84, fill=RED_SOFT, outline=RED, radius=10)
    c.text(46, 328, "Если запись аудита не удалась", size=11, bold=True, color=RED)
    c.text(46, 348, "→ транзакция откатывается, матч не сохраняется, клиент получает 500.",
           size=10, color=INK)
    c.text(46, 368, "Журнал перестаёт быть «декоративным»: он либо есть вместе с операцией, либо операции нет.",
           size=10, color=MUTED)

    c.text(760, 316, "Ответ 201", size=12, bold=True, color=GREEN)
    c.text(760, 338, "id + DTO", size=10, color=MUTED)
    return c.save("request_flow.png")


# ---------------------------------------------------------------- 4. Покрытие тестами
def coverage_chart():
    data = [
        ("dto", 0, 97),
        ("router", 0, 94),
        ("ml", 0, 94),
        ("apperrors", 0, 91),
        ("service", 0, 89),
        ("token", 0, 88),
        ("config", 0, 87),
        ("repository", 5, 80),
        ("handler", 0, 65),
        ("middleware", 39, 64),
    ]
    c = Canvas(900, 450)
    c.text(30, 22, "Покрытие тестами по пакетам, %", size=16, bold=True)

    left, top = 130, 70
    row_h = 32
    chart_w = 640
    for i, (name, before, after) in enumerate(data):
        y = top + i * row_h
        c.text(left - 14, y + 7, name, size=11, anchor="ra", color=INK)
        c.rect(left, y, chart_w, 18, fill=SOFT, outline=SOFT, radius=4, width=0)
        c.rect(left, y, chart_w * after / 100, 18, fill=GREEN, outline=GREEN, radius=4, width=0)
        c.text(left + chart_w * after / 100 + 8, y + 3, f"{after}%", size=10, bold=True, color=GREEN)
        # Метка «до» — красная риска поверх столбца: так видно и старт, и прирост.
        if before > 0:
            xb = left + chart_w * before / 100
            c.rect(xb - 2, y - 3, 4, 24, fill=RED, outline=RED, radius=1, width=0)

    legend_y = top + len(data) * row_h + 22
    c.rect(30, legend_y, 12, 12, fill=RED, outline=RED, radius=3, width=0)
    c.text(50, legend_y - 1, "до КР1", size=10, color=MUTED)
    c.rect(120, legend_y, 12, 12, fill=GREEN, outline=GREEN, radius=3, width=0)
    c.text(140, legend_y - 1, "после КР1", size=10, color=MUTED)

    c.text(30, legend_y + 34, "Итог по internal/: 0% → 74.4%. Репозитории покрыты интеграционными тестами "
                              "на реальном PostgreSQL (80.2%).", size=10, color=MUTED)
    return c.save("coverage.png")


# ---------------------------------------------------------------- 5. KPI
def kpi():
    items = [
        ("Покрытие\ninternal/", "0%", "74%"),
        ("Сценариев\nтестирования", "22*", "188"),
        ("Дефектов\nзакрыто", "0 из 11", "11"),
    ]
    c = Canvas(900, 220)
    c.text(30, 20, "Ключевые показатели КР1", size=16, bold=True)

    w, gap = 270, 20
    x = 30
    for title, before, after in items:
        c.rect(x, 62, w, 116, fill=WHITE, outline=LINE, radius=12)
        for j, line in enumerate(title.split("\n")):
            c.text(x + 16, 76 + j * 15, line, size=10, color=MUTED)
        c.text(x + 16, 118, before, size=20, bold=True, color=RED)
        c.arrow(x + 16 + c.d.textlength(before, font=_font(20, True)) / SCALE + 6, 128,
                x + 16 + c.d.textlength(before, font=_font(20, True)) / SCALE + 44, 128,
                color=MUTED, width=1.4)
        c.text(x + 16, 150, "→ " + after, size=20, bold=True, color=GREEN)
        x += w + gap

    c.text(30, 192, "* 22 теста существовали, но не вызывали тестируемый код: проверяли сами себя "
                    "(см. раздел «Исходное состояние»).", size=9, color=MUTED)
    return c.save("kpi.png")


if __name__ == "__main__":
    for fn in (arch_before, arch_after, request_flow, coverage_chart, kpi):
        print("saved:", fn())
