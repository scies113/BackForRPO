"""
Генератор итогового отчёта по КТ №4 «Модернизация» (объединённое решение:
Направление 1 — подсистема приоритетных уведомлений АПЛ и Telegram-бот;
Направление 2 — фоновый новостной агрегатор и аналитическая лента АПЛ;
сквозная интеграция подсистем в едином релизе GoBackendFootball)
строго по ГОСТу на базе эталонных стилей и титульного листа из docs/KR3/Отчет_КТ3_СИБ.docx.

Запуск:
    py docs/KR4/build/diagrams.py
    py docs/KR4/build/report.py
"""

from __future__ import annotations

from pathlib import Path
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[3]
REFERENCE_DOCX = ROOT / "docs" / "KR3" / "Отчет_КТ3_СИБ.docx"
ASSETS_DIR = ROOT / "docs" / "KR4" / "assets"

UNIFIED_ARCH_PATH = ASSETS_DIR / "kr4_unified_architecture.png"
TG_ARCH_PATH = ASSETS_DIR / "telegram_architecture.png"
TG_LIFECYCLE_PATH = ASSETS_DIR / "notification_lifecycle.png"
NEWS_ARCH_PATH = ASSETS_DIR / "news_architecture.png"
NEWS_PIPELINE_PATH = ASSETS_DIR / "news_pipeline.png"

OUTPUT_DOCX = ROOT / "docs" / "KR4" / "Отчет_КТ4_Модернизация_Итоговый.docx"

TITLE = (
    "Комплексная модернизация программного комплекса прогнозирования\n"
    "исходов футбольных матчей АПЛ: подсистема приоритетных уведомлений,\n"
    "Telegram-бот и фоновый новостной агрегатор"
)


def set_run_font(font, rpr, name: str = "Times New Roman", size_pt: float = 14.0) -> None:
    font.name = name
    font.size = Pt(size_pt)
    font.color.rgb = RGBColor(0, 0, 0)
    fonts = rpr.get_or_add_rFonts()
    for attr in tuple(fonts.attrib):
        if attr.lower().endswith("theme"):
            del fonts.attrib[attr]
    for key in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn("w:" + key), name)
    sz_cs = rpr.find(qn("w:szCs"))
    if sz_cs is None:
        sz_cs = OxmlElement("w:szCs")
        rpr.append(sz_cs)
    sz_cs.set(qn("w:val"), str(int(size_pt * 2)))


def configure_style(
    doc: Document,
    name: str,
    *,
    bold: bool = False,
    indent: float = 0.0,
    align=WD_ALIGN_PARAGRAPH.LEFT,
    before: float = 0.0,
    after: float = 0.0,
    keep: bool = False,
    size_pt: float = 14.0,
    line_spacing: float = 1.5,
):
    st = doc.styles[name] if name in doc.styles else doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    set_run_font(st.font, st._element.get_or_add_rPr(), size_pt=size_pt)
    st.font.bold = bold
    st.font.italic = False
    st.font.underline = False
    pf = st.paragraph_format
    pf.first_line_indent = Cm(indent)
    pf.left_indent = Cm(0)
    pf.right_indent = Cm(0)
    pf.alignment = align
    pf.line_spacing = line_spacing
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.keep_with_next = keep
    pf.keep_together = keep
    pf.page_break_before = False
    pf.widow_control = True
    for node in st._element.xpath("./w:pPr/w:pBdr"):
        node.getparent().remove(node)
    return st


class ReportBuilder:
    def __init__(self, reference_path: Path):
        self.doc = Document(str(reference_path))
        section = self.doc.sections[0]
        section.different_first_page_header_footer = True
        section.page_width = Cm(21.0)
        section.page_height = Cm(29.7)
        section.left_margin = Cm(3.0)
        section.right_margin = Cm(1.5)
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)

        self._init_styles()
        self._clean_reference_body()
        self._ensure_footer_page_number(section)

    def _init_styles(self) -> None:
        configure_style(self.doc, "Normal", indent=1.25, align=WD_ALIGN_PARAGRAPH.JUSTIFY, after=3)
        configure_style(self.doc, "Title", bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, keep=True)
        configure_style(self.doc, "Heading 1", bold=True, before=12, after=8, keep=True)
        configure_style(self.doc, "Heading 2", bold=True, before=9, after=4, keep=True)
        configure_style(self.doc, "Титульный лист", align=WD_ALIGN_PARAGRAPH.CENTER)
        configure_style(self.doc, "Подписи на титульном листе")
        configure_style(self.doc, "Таблица отчёта", size_pt=10.5, line_spacing=1.15)
        configure_style(self.doc, "Подпись таблицы", before=8, after=5, keep=True)
        configure_style(self.doc, "Источники", align=WD_ALIGN_PARAGRAPH.JUSTIFY, after=3)
        configure_style(self.doc, "Страница отчёта", align=WD_ALIGN_PARAGRAPH.CENTER)

    def _clean_reference_body(self) -> None:
        # Сохраняем Table[0] — официальную шапку МИНОБРНАУКИ РОССИИ / РТУ МИРЭА с гербом
        hero = self.doc.tables[0]
        for row in hero.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.style = "Титульный лист"
                    pf = p.paragraph_format
                    pf.space_before = Pt(0)
                    pf.space_after = Pt(0)
                    pf.first_line_indent = Cm(0)
                    pf.line_spacing = 1.5
                    for r in p.runs:
                        set_run_font(r.font, r._element.get_or_add_rPr(), size_pt=14.0)
                        if "\uf02d" in r.text:
                            r.text = r.text.replace("\uf02d", "–")

        for tbl in list(self.doc.tables[1:]):
            tbl._element.getparent().remove(tbl._element)
        for p in list(self.doc.paragraphs):
            p._element.getparent().remove(p._element)

    def _ensure_footer_page_number(self, section) -> None:
        footer = section.footer.paragraphs[0]
        footer.text = ""
        footer.style = "Страница отчёта"
        for child in list(footer._p):
            if child.tag != qn("w:pPr"):
                footer._p.remove(child)
        fld = OxmlElement("w:fldSimple")
        fld.set(qn("w:instr"), " PAGE ")
        footer._p.append(fld)

    def para(
        self,
        text: str = "",
        style_name: str = "Normal",
        *,
        before: float | None = None,
        after: float | None = None,
        left_indent_cm: float | None = None,
        align=None,
        page_break: bool = False,
        bold: bool = False,
        keep_with_next: bool = False,
    ):
        p = self.doc.add_paragraph(style=style_name)
        if text:
            run = p.add_run(text)
            if bold:
                run.bold = True
        pf = p.paragraph_format
        if before is not None:
            pf.space_before = Pt(before)
        if after is not None:
            pf.space_after = Pt(after)
        if left_indent_cm is not None:
            pf.left_indent = Cm(left_indent_cm)
        if align is not None:
            pf.alignment = align
        if page_break:
            pf.page_break_before = True
        if keep_with_next:
            pf.keep_with_next = True
        return p

    def bullet(self, lead: str, body: str) -> None:
        p = self.doc.add_paragraph(style="Normal")
        p.paragraph_format.first_line_indent = Cm(0.75)
        p.paragraph_format.left_indent = Cm(0.75)
        p.paragraph_format.space_after = Pt(2)
        p.add_run("– ")
        r_lead = p.add_run(lead)
        r_lead.bold = True
        p.add_run(body)

    def add_title_page(self) -> None:
        self.para("КОНТРОЛЬНАЯ РАБОТА № 4", "Title", before=36)
        self.para("по дисциплине «Создание программного обеспечения»", "Титульный лист", after=14)
        self.para(TITLE, "Титульный лист", bold=True)

        self.para("Выполнили студенты ЭФБО‑12‑24", "Подписи на титульном листе", before=30, left_indent_cm=7.5)
        for student in ("Золотов М. Д.", "Побереев М. С.", "Панчева А. А.", "Цепелев А. М."):
            self.para(student, "Подписи на титульном листе", left_indent_cm=7.5)

        self.para("Проверил ", "Подписи на титульном листе", before=12, left_indent_cm=7.5)
        self.para("Щербаков Кирилл Владимирович", "Подписи на титульном листе", left_indent_cm=7.5)
        self.para("Москва\n2026", "Титульный лист", before=30)

    def add_table(
        self,
        caption: str,
        headers: list[str],
        rows: list[list[str]],
        widths_cm: list[float],
        center_cols: set[int] | None = None,
    ) -> None:
        self.para(caption, "Подпись таблицы", keep_with_next=True)
        t = self.doc.add_table(rows=1, cols=len(headers))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False

        for col, width in zip(t.columns, widths_cm):
            col.width = Cm(width)

        props = t._tbl.tblPr
        borders = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            b = OxmlElement("w:" + side)
            b.set(qn("w:val"), "single")
            b.set(qn("w:sz"), "6")
            b.set(qn("w:space"), "0")
            b.set(qn("w:color"), "D9D9D9")
            borders.append(b)
        props.append(borders)

        margins = OxmlElement("w:tblCellMar")
        for side, val in (("top", "45"), ("bottom", "45"), ("left", "90"), ("right", "90")):
            m = OxmlElement("w:" + side)
            m.set(qn("w:w"), val)
            m.set(qn("w:type"), "dxa")
            margins.append(m)
        props.append(margins)

        center_cols = center_cols or set()
        for r_idx, items in enumerate([headers, *rows]):
            row = t.rows[0] if r_idx == 0 else t.add_row()
            trpr = row._tr.get_or_add_trPr()
            trpr.append(OxmlElement("w:cantSplit"))
            if r_idx == 0:
                trpr.append(OxmlElement("w:tblHeader"))
            for c_idx, (value, width, cell) in enumerate(zip(items, widths_cm, row.cells)):
                cell.width = Cm(width)
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                p = cell.paragraphs[0]
                p.style = "Таблица отчёта"
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER if c_idx in center_cols else WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.keep_with_next = r_idx < len(rows)
                run = p.add_run(value)
                set_run_font(run.font, run._element.get_or_add_rPr(), size_pt=10.5)
                if r_idx == 0:
                    run.bold = True
                    shade = OxmlElement("w:shd")
                    shade.set(qn("w:val"), "clear")
                    shade.set(qn("w:color"), "auto")
                    shade.set(qn("w:fill"), "EDEDED")
                    cell._tc.get_or_add_tcPr().append(shade)

        self.para("", "Normal", before=0, after=2)

    def add_listing(self, caption: str, code: str) -> None:
        self.para(caption, "Подпись таблицы", keep_with_next=True)
        t = self.doc.add_table(rows=1, cols=1)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        t.columns[0].width = Cm(16.3)

        props = t._tbl.tblPr
        borders = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right"):
            b = OxmlElement("w:" + side)
            b.set(qn("w:val"), "single")
            b.set(qn("w:sz"), "6")
            b.set(qn("w:space"), "0")
            b.set(qn("w:color"), "CBD5E1")
            borders.append(b)
        props.append(borders)

        margins = OxmlElement("w:tblCellMar")
        for side, val in (("top", "80"), ("bottom", "80"), ("left", "120"), ("right", "120")):
            m = OxmlElement("w:" + side)
            m.set(qn("w:w"), val)
            m.set(qn("w:type"), "dxa")
            margins.append(m)
        props.append(margins)

        row = t.rows[0]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        cell = row.cells[0]
        cell.width = Cm(16.3)
        shade = OxmlElement("w:shd")
        shade.set(qn("w:val"), "clear")
        shade.set(qn("w:color"), "auto")
        shade.set(qn("w:fill"), "F8FAFC")
        cell._tc.get_or_add_tcPr().append(shade)

        p = cell.paragraphs[0]
        p.style = "Normal"
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf = p.paragraph_format
        pf.first_line_indent = Cm(0)
        pf.line_spacing = 1.08
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        run = p.add_run(code.strip("\n"))
        set_run_font(run.font, run._element.get_or_add_rPr(), name="Consolas", size_pt=8.4)

        self.para("", "Normal", before=0, after=3)

    def add_figure(self, image_path: Path, caption: str, width_cm: float = 16.3) -> None:
        p_img = self.para("", "Normal", before=6, after=4, align=WD_ALIGN_PARAGRAPH.CENTER, keep_with_next=True)
        p_img.paragraph_format.first_line_indent = Cm(0)
        p_img.add_run().add_picture(str(image_path), width=Cm(width_cm))

        p_cap = self.para(caption, "Normal", before=0, after=8, align=WD_ALIGN_PARAGRAPH.CENTER)
        p_cap.paragraph_format.first_line_indent = Cm(0)

    def save(self, out_path: Path) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.core_properties.title = (
            "Комплексная модернизация GoBackendFootball: Telegram-бот, приоритетные уведомления и новостной агрегатор АПЛ"
        )
        self.doc.core_properties.subject = (
            "Контрольная работа № 4 по дисциплине «Создание программного обеспечения»"
        )
        self.doc.core_properties.author = "Золотов М. Д., Побереев М. С., Панчева А. А., Цепелев А. М."
        self.doc.core_properties.last_modified_by = ""
        self.doc.core_properties.keywords = (
            "GoBackendFootball, КТ4, модернизация, АПЛ, Telegram Bot API, приоритетные уведомления, "
            "новостной агрегатор, RSS, PostgreSQL JSONB, GIN, Go, Docker"
        )
        self.doc.save(str(out_path))


def build_report() -> Path:
    rb = ReportBuilder(REFERENCE_DOCX)
    rb.add_title_page()

    # =========================================================================
    # ВВЕДЕНИЕ
    # =========================================================================
    rb.para("Введение", "Heading 1", page_break=True)
    rb.para(
        "В рамках предыдущих этапов разработки программного комплекса GoBackendFootball (аналитическая платформа "
        "прогнозирования исходов матчей Английской Премьер-лиги — АПЛ) были последовательно выполнены оптимизация "
        "серверного ядра и прогностической модели машинного обучения ML v3 (контрольная работа № 1) [8], "
        "проектирование гибридного интеграционного взаимодействия с внешними поставщиками данных и партнёрами "
        "(контрольная работа № 2) [9], а также внедрение эшелонированной системы информационной безопасности "
        "(контрольная работа № 3) [10]. В результате сформирован защищённый веб-сервис на стеке "
        "Go 1.25 + PostgreSQL 15 + Python 3.11 / FastAPI, полностью контейнеризированный в Docker Compose."
    )
    rb.para(
        "В отличие от этапа оптимизации, направленного на улучшение существующих алгоритмов, этап модернизации "
        "программного обеспечения (контрольная работа № 4) переводит платформу на качественно новый функциональный "
        "и продуктовый уровень за счёт внедрения принципиально новых подсистем и пользовательских сценариев. "
        "Командная разработка модернизации велась параллельно в двух профильных направлениях с последующим полным "
        "объединением в единый релиз: первое направление — событийно-ориентированная подсистема приоритетных "
        "уведомлений АПЛ и Telegram-бот @footballstatisticsSPO_bot (миграция 000011); второе направление — фоновый "
        "новостной агрегатор и аналитическая лента событий АПЛ (миграция 000010)."
    )
    rb.para(
        "Настоящий итоговый отчёт описывает проектирование, программную реализацию, сквозную интеграцию обеих "
        "подсистем в единый программный комплекс и результаты комплексной верификации. В объединённом решении "
        "две подсистемы не просто сосуществуют в одном репозитории, а взаимодействуют в реальном времени поверх "
        "единого источника правды PostgreSQL 15: новые публикации RSS-воркера и закреплённые заметки аналитиков "
        "автоматически транслируются в Telegram-бот через контракт OnNewNews с приоритетной фильтрацией, "
        "а подписчики бота могут в любой момент запросить свежую ленту командой /news и перейти к анализу на сайте."
    )
    rb.para("Для достижения цели комплексной модернизации решены следующие задачи:")
    rb.bullet(
        "Задача 1: ",
        "сформировать единую продуктовую модель «Новости АПЛ → Предматчевый прогноз ML v3 → Telegram-бот → Веб-сайт», "
        "усиливающую аналитическую точность прогнозов и регулярную вовлечённость пользователей;",
    )
    rb.bullet(
        "Задача 2: ",
        "реализовать трёхуровневую классификацию значимости матчей АПЛ (Level 1 / Level 2 / Level 3), трёхэтапный "
        "жизненный цикл автоматических уведомлений, автономный HTTP-клиент Telegram Bot API с кэшем file_id "
        "и 10 сменными графическими слотами, а также 4 защищённых REST-эндпоинта управления ботом;",
    )
    rb.bullet(
        "Задача 3: ",
        "разработать фоновый RSS/Atom-агрегатор АПЛ (NewsWorker) на стандартной библиотеке Go с доменным фильтром "
        "24 клубов АПЛ, защитой от омонимов, авто-тегированием по 5 категориям, дедупликацией ON CONFLICT (url), "
        "встроенным офлайн JSON-сидом (//go:embed) и 7 защищёнными REST-эндпоинтами;",
    )
    rb.bullet(
        "Задача 4: ",
        "расширить схему PostgreSQL 15 двумя согласованными парными миграциями 000010_create_news и "
        "000011_telegram_and_match_priority (.up.sql / .down.sql) с JSONB, GIN-индексами и каскадной целостностью;",
    )
    rb.bullet(
        "Задача 5: ",
        "соединить подсистемы в единое целое в cmd/api/main.go (push-мост NewsWorker.SetOnNewNews → "
        "TelegramService.OnNewNews, pull-команда /news поверх NewsRepository, общий graceful shutdown), "
        "обновить все экраны веб-интерфейса (/dashboard, /matches, /predict, /news, /audit) и спецификацию Swagger;",
    )
    rb.bullet(
        "Задача 6: ",
        "провести комплексную верификацию объединённого кода: статический анализ, модульное и RBAC-тестирование "
        "всех 13 пакетов Go, проверку интеграционного контура, синтаксиса JS и работы стека Docker Compose.",
    )

    # =========================================================================
    # РАЗДЕЛ 1. ПОСТАНОВКА ЗАДАЧИ И ЕДИНАЯ АРХИТЕКТУРА
    # =========================================================================
    rb.para("1 Постановка задачи комплексной модернизации и единая архитектура", "Heading 1")

    rb.para("1.1 Ограничения базовой версии и продуктовая модель «Новости → Прогноз → Telegram → Сайт»", "Heading 2")
    rb.para(
        "В базовой версии GoBackendFootball (ветка KR3-CS) платформа работала исключительно по пассивной "
        "pull-модели и без внешнего событийного контекста. Пользователь был вынужден самостоятельно проверять "
        "веб-сайт в ожидании новых матчей и прогнозов, все игры тура АПЛ отображались в неранжированном списке "
        "без выделения центральных дерби, а аналитик на странице /predict видел только расчётные вероятности "
        "модели ML v3 — без оперативной информации о травмах ключевых футболистов, дисквалификациях и трансферах."
    )
    rb.para(
        "Комплексная модернизация КТ № 4 устраняет оба системных ограничения одновременно, объединяя "
        "проактивную доставку событий (Telegram-бот) и оперативную новостную аналитику (RSS-агрегатор) в единый "
        "замкнутый продуктовый контур:"
    )
    rb.bullet(
        "Контекст для аналитика («Новости → Прогноз»): ",
        "фоновый агрегатор собирает и тегирует новости АПЛ, редакция закрепляет критичные сводки на /news, "
        "а на странице /predict внутри каждой карточки матча доступен раскрываемый блок «Последние новости команд» "
        "рядом с бейджем значимости Level 1–3 и конструктором составов V3-C;",
    )
    rb.bullet(
        "Проактивная доставка и воронка возврата («Бот → Сайт»): ",
        "Telegram-бот @footballstatisticsSPO_bot уведомляет подписчиков о дерби Level 3, готовности прогноза ИИ, "
        "стартовом свистке и свежих новостях АПЛ (травмы / трансферы / закреплённые заметки). Архив прошедших "
        "матчей открыт прямо в чате для формирования доверия, тогда как актуальные прогнозы и полная лента новостей "
        "доступны по кликабельному переходу «Переходи на сайт» (/predict и /news), возвращая аудиторию на портал.",
    )

    rb.para("1.2 Единая архитектура модернизированного комплекса и межмодульный стык", "Heading 2")
    rb.para(
        "Объединённая архитектура строго сохраняет все инженерные инварианты серверного ядра GoBackendFootball "
        "[7, 8]: слоистая структура handler → service → repository, объявление интерфейсов на стороне потребителя, "
        "отсутствие глобального состояния, транзакционный fail-closed аудит через repository.TxManager и "
        "repository.Conn(ctx, db), fail-fast валидация конфигурации в internal/config и отказ от сторонних "
        "библиотек в go.mod (используется исключительно стандартная библиотека Go и уже присутствующий пакет "
        "golang.org/x/net/proxy)."
    )
    rb.para(
        "Единой точкой сборки (composition root) выступает cmd/api/main.go (листинг 1). Обе подсистемы опираются "
        "на общую базу данных PostgreSQL 15 (Single Source of Truth), разделяют единый роутер Gin с JWT-сессиями "
        "и RBAC, а фоновые циклы NewsWorker и TelegramService управляются общим контекстом отмены bgCtx для "
        "согласованного graceful shutdown. Общая архитектура модернизированного комплекса показана на рисунке 1."
    )

    rb.add_figure(
        UNIFIED_ARCH_PATH,
        "Рисунок 1 - Единая архитектура комплексной модернизации программного комплекса GoBackendFootball (КТ № 4)",
        width_cm=16.3,
    )

    rb.add_listing(
        "Листинг 1 - Сборка подсистем и подключение интеграционного моста в cmd/api/main.go",
        """// Сборка репозиториев и сервисов в едином composition root (cmd/api/main.go)
newsRepo := repository.NewNewsRepository(db)
telegramRepo := repository.NewTelegramRepository(db)

newsWorker := service.NewNewsWorker(cfg.News, newsRepo)
newsService := service.NewNewsService(newsRepo, matchesRepo, auditService, txManager, newsWorker)

telegramService := service.NewTelegramService(cfg.Telegram, tgClient, telegramRepo, matchesRepo, auditService)
telegramService.SetNewsRepository(newsRepo)          // Pull-связка: команда /news читает PostgreSQL
matchService.SetNotifier(telegramService)            // События матчей (Level 3, удаление)
predictService.SetNotifier(telegramService)          // Событие готовности AI-прогноза
newsWorker.SetOnNewNews(telegramService.OnNewNews)   // Push-связка: свежие новости -> Telegram

// Единый управляемый контекст для фоновых подсистем и graceful shutdown
bgCtx, cancelBg := context.WithCancel(context.Background())
defer cancelBg()
newsWorker.Start(bgCtx)
go telegramService.StartPolling(bgCtx)""",
    )

    # =========================================================================
    # РАЗДЕЛ 2. НАПРАВЛЕНИЕ 1: TELEGRAM-БОТ И ПРИОРИТЕТНЫЕ УВЕДОМЛЕНИЯ
    # =========================================================================
    rb.para("2 Направление 1: подсистема приоритетных уведомлений АПЛ и Telegram-бот", "Heading 1")

    rb.para("2.1 Система уровней значимости АПЛ и трёхэтапный жизненный цикл уведомлений", "Heading 2")
    rb.para(
        "При создании или редактировании матча АПЛ оператор назначает событию уровень значимости importance_level "
        "от 1 до 3 и необязательную пометку event_label (например, «Манчестерское дерби» или «Битва за топ-4»). "
        "Каждый подписчик Telegram-бота самостоятельно настраивает персональный порог фильтрации min_level "
        "(Level 1+, Level 2+ или только Level 3). Правила классификации сведены в таблице 1."
    )

    rb.add_table(
        "Таблица 1 - Классификация матчей АПЛ по уровням значимости (importance_level)",
        ["Уровень", "Категория матча АПЛ", "Поведение при создании", "Приоритет в дайджесте и фильтрация"],
        [
            [
                "Level 1\n(базовый)",
                "Рядовой матч тура АПЛ",
                "Сохраняется в БД без мгновенного push-уведомления (защита от спама)",
                "Попадает в дайджест в последнюю очередь — если нет Level 2/3; виден подписчикам с min_level = 1",
            ],
            [
                "Level 2\n(высокий)",
                "Центральный / топовый матч тура АПЛ (борьба за еврокубки)",
                "Сохраняется в БД; выводится в топе расписания бота сразу после Level 3",
                "Имеет приоритет над Level 1 в сводном дайджесте; доставляется подписчикам с min_level ≤ 2",
            ],
            [
                "Level 3\n(высший)",
                "Главное дерби или суперматч АПЛ (Манчестерское, Северолондонское дерби)",
                "Мгновенный фоновый анонс в Telegram (фото level3.jpg)",
                "Наивысший приоритет в дайджесте и расписании; доставляется всем активным подписчикам (min_level ≤ 3)",
            ],
        ],
        [2.3, 4.1, 4.5, 5.4],
        center_cols={0},
    )

    rb.para(
        "Для исключения дублирования и информационного шума спроектирован строгий трёхэтапный жизненный цикл "
        "уведомлений (таблица 2 и рисунок 3): сводный дайджест отбирает только предстоящие матчи без готового "
        "прогноза, публикация прогноза ИИ отправляет тизер с переходом на сайт, а за 15 минут до начала игры "
        "автоматический планировщик рассылает «Стартовый свисток»."
    )

    rb.add_table(
        "Таблица 2 - Трёхэтапный жизненный цикл уведомлений матча АПЛ в Telegram",
        ["Этап", "Событие (event_type)", "Условие срабатывания", "Содержание сообщения и медиа-слот"],
        [
            [
                "Этап 1\n(Анонс)",
                "match_level3 /\ndaily_digest /\nmatch_manual",
                "Мгновенно при создании Level 3; либо сводным дайджестом для нерассчитанных матчей (Level 3 > 2 > 1)",
                "Анонс вывески АПЛ, дата (МСК), статус «Аналитик готовит разбор», ссылка «Переходи на сайт». Фото: level1..3.jpg",
            ],
            [
                "Этап 2\n(Прогноз)",
                "prediction_ready",
                "Автоматически 1 раз при первом сохранении AI-прогноза аналитиком (POST /api/predict/:id)",
                "Тизер готовности прогноза ИИ и версии модели без раскрытия % 1X2 + ссылка «Переходи на сайт». Фото: prediction_ready.jpg",
            ],
            [
                "Этап 3\n(Старт)",
                "match_kickoff",
                "Автоматически фоновым воркером (каждые 30 с) за 15 мин до матча в окне [now−5м; now+15м]",
                "«Матч начинается — стартовый свисток!», призыв включить трансляцию и открыть прогноз. Фото: kickoff.jpg",
            ],
        ],
        [2.1, 3.0, 5.2, 6.0],
        center_cols={0},
    )

    rb.para("2.2 Архитектура Telegram-подсистемы и схема данных (миграция 000011)", "Heading 2")
    rb.para(
        "Взаимодействие доменных сервисов (MatchService, PredictService) с Telegram-ботом реализовано через "
        "слабосвязанный интерфейс MatchEventNotifier (OnMatchCreated, OnMatchDeleted, OnPredictionReady). "
        "Все сетевые вызовы Telegram Bot API исполняются в фоновых горутинах под контролем sync.WaitGroup, "
        "благодаря чему внешние сетевые задержки не влияют на время ответа HTTP API. Внутри сервиса работают "
        "три фоновых цикла: Long Polling (StartPolling), событийный диспетчер и планировщик кикоффа "
        "(runKickoffTicker). Детальная схема подсистемы приведена на рисунке 2, а жизненный цикл — на рисунке 3."
    )

    rb.add_figure(
        TG_ARCH_PATH,
        "Рисунок 2 - Архитектура подсистемы приоритетных уведомлений АПЛ и Telegram-бота",
        width_cm=16.3,
    )
    rb.add_figure(
        TG_LIFECYCLE_PATH,
        "Рисунок 3 - Трёхэтапный жизненный цикл уведомлений матча АПЛ и воронка возврата «Бот → Сайт»",
        width_cm=16.3,
    )

    rb.para(
        "Для хранения приоритетов матчей, подписчиков, одноразовых кодов привязки и дедупликации рассылок "
        "разработана парная миграция migrations/000011_telegram_and_match_priority (.up.sql / .down.sql), "
        "согласованная с миграцией 000010 новостного агрегатора (таблица 3)."
    )

    rb.add_table(
        "Таблица 3 - Изменения схемы PostgreSQL для Telegram-подсистемы (миграция 000011)",
        ["Таблица / объект", "Ключевые столбцы и ограничения", "Назначение в системе"],
        [
            [
                "matches\n(расширение)",
                "importance_level SMALLINT NOT NULL DEFAULT 1 CHECK (1..3);\nevent_label VARCHAR(150) DEFAULT '';\nиндекс idx_matches_importance_date",
                "Хранение уровня значимости матча АПЛ и подписи события; приоритетная сортировка (importance_level DESC, match_date ASC)",
            ],
            [
                "telegram_subscribers\n(новая)",
                "id, chat_id BIGINT UNIQUE, username, first_name, user_id REFERENCES users(id) ON DELETE SET NULL, min_level (1..3), is_active",
                "Реестр подписчиков бота, их персонального фильтра уровней (Level 1+/2+/3), активности и связи с аккаунтом сайта",
            ],
            [
                "telegram_link_tokens\n(новая)",
                "id, token VARCHAR(32) UNIQUE, user_id REFERENCES users(id) ON DELETE CASCADE, expires_at, used_at",
                "Одноразовые 8-символьные коды привязки (TTL 10 минут) для связывания веб-профиля через deep-link",
            ],
            [
                "notification_logs\n(новая)",
                "id, match_id REFERENCES matches(id) ON DELETE CASCADE, chat_id, event_type, sent_at, success, error_text",
                "Журнал доставленных уведомлений: строгая дедупликация рассылок и автоматическая очистка при удалении матча",
            ],
        ],
        [3.6, 6.2, 6.5],
    )

    rb.para("2.3 Программная реализация клиента Telegram API, приоритетов и медиа-слотов", "Heading 2")
    rb.para(
        "HTTP-клиент internal/telegram/client.go построен на стандартной библиотеке Go (net/http, mime/multipart, "
        "encoding/json) и golang.org/x/net/proxy [2, 3], поддерживает HTTP/HTTPS/SOCKS5 прокси "
        "(TELEGRAM_PROXY_URL), переопределение шлюза и потокобезопасное кэширование file_id по сигнатуре файла "
        "(путь, mtime, размер). При замене картинки на диске кэш сбрасывается автоматически, а при отсутствии "
        "файла выполняется безопасный откат на текстовый sendMessage (листинг 2). Логика приоритетного отбора "
        "и фонового кикоффа представлена в листинге 3, а реестр из 10 графических слотов (смонтированных через "
        "read-only Docker volume для горячей замены без пересборки образа) — в таблице 4."
    )

    rb.add_listing(
        "Листинг 2 - Отправка графической обложки с кэшем file_id и откатом (internal/telegram/client.go)",
        """func (c *HTTPClient) SendPhoto(ctx context.Context, chatID int64, photoSlot string,
    caption string, markup *InlineKeyboardMarkup) error {
    photoPath, sig, ok := c.resolvePhoto(photoSlot) // ищет .jpg / .jpeg / .png / .webp
    if !ok {
        return c.SendMessage(ctx, chatID, caption, markup)
    }
    safeCaption := truncateRunes(caption, maxCaptionRunes)
    if cachedID := c.getCachedFileID(photoSlot, sig); cachedID != "" {
        payload := map[string]any{"chat_id": chatID, "photo": cachedID, "caption": safeCaption, "parse_mode": "HTML"}
        if markup != nil { payload["reply_markup"] = markup }
        if err := c.callJSON(ctx, c.httpClient, "sendPhoto", payload, nil); err == nil { return nil }
        c.clearCachedFileID(photoSlot)
    }
    if err := c.uploadPhotoMultipart(ctx, chatID, photoSlot, photoPath, sig, safeCaption, markup); err != nil {
        return c.SendMessage(ctx, chatID, caption, markup)
    }
    return nil
}""",
    )

    rb.add_listing(
        "Листинг 3 - Приоритетный отбор матчей и авто-воркер кикоффа (internal/service/telegram_service.go)",
        """func SelectDigestMatches(upcoming []model.Match, now time.Time) ([]model.Match, int) {
    dayEnd := now.Add(24 * time.Hour)
    var pool []model.Match
    for _, m := range upcoming {
        if !m.MatchDate.Before(now) && !m.MatchDate.After(dayEnd) { pool = append(pool, m) }
    }
    if len(pool) == 0 {
        for _, m := range upcoming {
            if !m.MatchDate.Before(now) { pool = append(pool, m) }
        }
    }
    topLevel := model.MatchLevelRegular
    for _, m := range pool {
        if lvl := model.NormalizeMatchLevel(m.ImportanceLevel); lvl > topLevel { topLevel = lvl }
    }
    var selected []model.Match
    for _, m := range pool {
        if model.NormalizeMatchLevel(m.ImportanceLevel) == topLevel { selected = append(selected, m) }
    }
    return selected, topLevel
}

func (s *TelegramService) ProcessKickoffNotifications(ctx context.Context) (int, error) {
    windowFrom, windowTo := s.now().Add(-5*time.Minute), s.now().Add(s.cfg.KickoffLead)
    items, _, err := s.matches.List(ctx, repository.MatchQuery{
        ListOptions: repository.ListOptions{Limit: 50}, DateFrom: &windowFrom, DateTo: &windowTo, SortByPriority: true,
    })
    // Рассылка по активным подписчикам (min_level <= importance_level) с дедупликацией HasNotification
    ...
}""",
    )

    rb.add_table(
        "Таблица 4 - Реестр графических слотов сообщений Telegram-бота (frontend/foto/telegram/)",
        ["Файл слота", "Тип сценария", "Точки срабатывания в Telegram-боте"],
        [
            ["level1.jpg / level2.jpg", "Уведомление / архив", "Дайджест, ручной анонс и карточка матчей Level 1 (тур) и Level 2 (топ-матч АПЛ)"],
            ["level3.jpg", "Мгновенный анонс", "Автоматический анонс при создании дерби / суперматча Level 3 и его карточка"],
            ["prediction_ready.jpg", "Авто-уведомление (Этап 2)", "Публикация свежего AI-прогноза аналитиком (POST /api/predict/:id)"],
            ["kickoff.jpg", "Авто-уведомление (Этап 3)", "Автоматический «Стартовый свисток» за 15 минут до начала матча"],
            ["welcome.jpg", "Меню бота", "Команда /start, возврат в главное меню, подтверждение привязки аккаунта"],
            ["upcoming.jpg / history.jpg", "Меню бота", "Экраны «Ближайшие матчи АПЛ» (/upcoming) и «История и прогнозы» (/history)"],
            ["digest.jpg", "Дайджест и новости", "Дайджест при пустом расписании, экран команды /news и сводки свежих новостей АПЛ"],
            ["settings.jpg", "Настройки", "Раздел «Фильтр уровней» (/settings) и экран привязки веб-аккаунта (/link)"],
        ],
        [4.2, 4.0, 8.1],
    )

    # =========================================================================
    # РАЗДЕЛ 3. НАПРАВЛЕНИЕ 2: НОВОСТНОЙ АГРЕГАТОР АПЛ
    # =========================================================================
    rb.para("3 Направление 2: фоновый новостной агрегатор и аналитическая лента АПЛ", "Heading 1")

    rb.para("3.1 Тематическая таксономия, доменная фильтрация АПЛ и конвейер обработки", "Heading 2")
    rb.para(
        "Общие футбольные RSS-потоки содержат материалы по множеству мировых турниров (РПЛ, Ла Лига, Серия А, "
        "Бундеслига). В модуле internal/service/news_worker.go реализована точная доменная фильтрация строго по "
        "Английской Премьер-лиге на базе словаря 24 канонических клубов АПЛ (имена полностью синхронизированы с "
        "таблицей matches, ML v3 и SVG-логотипами в frontend/foto/logos/), поддерживающего русские и английские "
        "наименования, прозвища и названия стадионов. Предусмотрена защита от ложных срабатываний: отсекается "
        "«тульский Арсенал», а короткие сокращения («МЮ», «Spurs») проверяются строго по границам слов. "
        "Классификация 5 автоматических тегов приведена в таблице 5, а 4-этапный конвейер — в таблице 6."
    )

    rb.add_table(
        "Таблица 5 - Тематическая таксономия и правила авто-тегирования новостей АПЛ",
        ["Код тега", "Бейдж в UI", "Ключевые маркеры (RU / EN)", "Аналитическое значение"],
        [
            [
                "injury",
                "Травма\n(красный)",
                "травм, поврежден, лазарет, выбыл, операц, мрт, injury, hamstring, knee, ruled out",
                "Сигнал для корректировки стартового XI и флажка травмы в конструкторе V3-C; Level 2 в Telegram",
            ],
            [
                "suspension",
                "Дисквалификация\n(янтарный)",
                "дисквалификац, красная карточк, удален, перебор жёлт, suspended, red card, ban",
                "Влияет на параметры home_red_suspensions / away_red_suspensions; Level 2 в Telegram",
            ],
            [
                "transfer",
                "Трансфер\n(синий)",
                "трансфер, переход, подписал, контракт, аренд, выкуп, transfer, signing, loan, deal",
                "Фиксирует усиление и ротацию состава клуба АПЛ; Level 2 в Telegram",
            ],
            [
                "match",
                "Матч\n(зелёный)",
                "матч, побед, поражен, ничь, гол, хет-трик, дерби, тур, превью, match, derby, clash",
                "Отражает текущую форму, результаты очных встреч и предматчевые расклады тура",
            ],
            [
                "general",
                "Аналитика\n(нейтральный)",
                "Назначается автоматически при отсутствии совпадений со специализированными категориями",
                "Общие обзоры АПЛ, тактическая статистика и календарные материалы",
            ],
        ],
        [2.3, 2.8, 5.4, 5.8],
        center_cols={0, 1},
    )

    rb.add_table(
        "Таблица 6 - Четырёхэтапный конвейер сбора, фильтрации и доставки новостей АПЛ",
        ["Этап", "Компонент", "Выполняемые операции", "Гарантия надёжности"],
        [
            [
                "Этап 1\n(Сбор XML)",
                "NewsWorker.fetchFeed\nParseFeedXML",
                "HTTP GET по NEWS_RSS_FEEDS; разбор RSS 2.0 и Atom (encoding/xml); очистка HTML; 13 форматов дат; извлечение фото",
                "Лимит тела 4 МБ (io.LimitReader), таймаут NEWS_FETCH_TIMEOUT; сбой одной ленты не останавливает остальные",
            ],
            [
                "Этап 2\n(Фильтр АПЛ)",
                "BuildNewsItems\nExtractTeams / ExtractTags",
                "Отбор материалов АПЛ (IsEPLNews); сопоставление с 24 клубами БД; авто-назначение тегов",
                "Отсечение сторонних лиг и омонимов; детерминированная сортировка teams и tags",
            ],
            [
                "Этап 3\n(Хранение)",
                "CreateBatchIgnoreConflict\nSeedFallbackIfEmpty",
                "Вставка в PostgreSQL с ON CONFLICT (url) DO NOTHING; при пустой БД и отсутствии сети — встроенный JSON-сид (14 записей)",
                "Сеть выполняется до транзакции БД; возвращаются только строки с RowsAffected > 0; сид идемпотентен",
            ],
            [
                "Этап 4\n(Выдача и Push)",
                "NewsHandler\nSetOnNewNews",
                "Выдача в /news, /predict и /news бота с приоритетом закреплённых; вызов OnNewNews после коммита",
                "Дубликаты не уходят в Telegram; аудит ручных правок и SYNC работает в режиме fail-closed",
            ],
        ],
        [2.2, 3.6, 5.6, 4.9],
        center_cols={0},
    )

    rb.para("3.2 Архитектура агрегатора и схема данных PostgreSQL (миграция 000010)", "Heading 2")
    rb.para(
        "Фоновый воркер NewsWorker стартует в cmd/api/main.go без блокировки HTTP-сервера: первый опрос "
        "выполняется сразу, последующие — каждые NEWS_SYNC_INTERVAL (по умолчанию 15 минут). Архитектура "
        "подсистемы представлена на рисунке 4, а сквозной конвейер обработки и интеграции — на рисунке 5."
    )

    rb.add_figure(
        NEWS_ARCH_PATH,
        "Рисунок 4 - Архитектура фонового новостного агрегатора АПЛ",
        width_cm=16.3,
    )
    rb.add_figure(
        NEWS_PIPELINE_PATH,
        "Рисунок 5 - Конвейер обработки RSS/Atom, авто-тегирования и контекстной интеграции",
        width_cm=16.3,
    )

    rb.para(
        "Схема базы данных расширена парной миграцией migrations/000010_create_news (.up.sql / .down.sql). "
        "Для колонок teams и tags применён тип JSONB с пользовательским Go-типом model.StringSlice (driver.Valuer / "
        "sql.Scanner) и GIN-индексами для быстрого поиска оператором @> [5]. Ограничение уникальности названо "
        "uni_news_url по конвенции GORM: множественные NULL допускаются для редакционных заметок без внешней "
        "ссылки, а совпадающие RSS-URL отбрасываются на уровне СУБД. Булевы поля IsPinned и IsManual не имеют "
        "GORM-тега default, чтобы явная запись false (открепление) всегда фиксировалась в БД (таблица 7)."
    )

    rb.add_table(
        "Таблица 7 - Структура таблицы news и индексов PostgreSQL (миграция 000010)",
        ["Объект / столбец", "Тип и ограничения", "Назначение в агрегаторе АПЛ"],
        [
            ["id", "BIGSERIAL PRIMARY KEY", "Уникальный идентификатор новости или редакционной заметки"],
            ["title / summary", "TEXT NOT NULL", "Очищенный заголовок и краткое содержание публикации"],
            ["url", "TEXT NULL,\nCONSTRAINT uni_news_url UNIQUE (url)", "Ссылка на первоисточник (NULL для ручных заметок); ключ дедупликации ON CONFLICT (url) DO NOTHING"],
            ["image_url / source", "TEXT NOT NULL DEFAULT '';\nVARCHAR(100) NOT NULL", "Валидированный HTTP(S)-URL обложки и название источника («Чемпионат», «Sports.ru», «BBC Sport», «Редакция»)"],
            ["published_at / created_at", "TIMESTAMPTZ NOT NULL;\nTIMESTAMPTZ NOT NULL DEFAULT NOW()", "Время публикации в UTC для хронологической сортировки и время сохранения в БД"],
            ["teams / tags", "JSONB NOT NULL DEFAULT '[]'::jsonb", "Массивы канонических команд АПЛ ([\"Arsenal\", \"Chelsea\"]) и тематических тегов ([\"injury\"])"],
            ["is_pinned / is_manual", "BOOLEAN NOT NULL DEFAULT FALSE", "Флаг закрепления поверх ленты и признак ручной заметки аналитика"],
            ["created_by", "BIGINT NULL REFERENCES users(id)\nON DELETE SET NULL", "Автор редакционной заметки (NULL для RSS); сохранение материала при удалении пользователя"],
            [
                "Индексы (4 шт.)",
                "idx_news_published_at_desc;\nidx_news_pinned_published_at;\nidx_news_teams_gin (GIN);\nidx_news_tags_gin (GIN)",
                "Ускорение сортировки (is_pinned DESC, published_at DESC) и индексной фильтрации teams @> ?::jsonb / tags @> ?::jsonb",
            ],
        ],
        [3.3, 5.2, 7.8],
    )

    rb.para("3.3 Программная реализация RSS/Atom-воркера, авто-теггера и идемпотентной вставки", "Heading 2")
    rb.para(
        "Парсер RSS 2.0 / Atom (internal/service/news_worker.go) реализован исключительно на стандартной "
        "библиотеке Go (encoding/xml, net/http, html, regexp, embed) [2, 4]. Резервный набор из 14 новостей АПЛ "
        "(internal/service/news_seed.json) встроен в бинарный файл через //go:embed. Метод репозитория "
        "CreateBatchIgnoreConflict (листинг 4) выполняет построчную вставку с проверкой RowsAffected > 0, "
        "что исключает попадание дубликатов в коллбэк OnNewNews. В листинге 5 показаны защита от омонимов в "
        "ExtractTeams и разделение сетевого I/O и транзакции аудита в NewsService.SyncNow."
    )

    rb.add_listing(
        "Листинг 4 - Идемпотентная вставка новостей и цикл синхронизации с хуком OnNewNews",
        """// internal/repository/news_repository.go
func (r *newsRepository) CreateBatchIgnoreConflict(ctx context.Context, items []model.News) ([]model.News, error) {
    inserted := make([]model.News, 0, len(items))
    db := Conn(ctx, r.db)
    for i := range items {
        item := items[i]
        res := db.Clauses(clause.OnConflict{
            Columns: []clause.Column{{Name: "url"}}, DoNothing: true,
        }).Create(&item)
        if res.Error != nil { return nil, mapError(res.Error) }
        if res.RowsAffected > 0 { inserted = append(inserted, item) }
    }
    return inserted, nil
}

// internal/service/news_worker.go
func (w *NewsWorker) SyncOnce(ctx context.Context) ([]model.News, int, error) {
    candidates, checked, failedFeeds := w.FetchAndParse(ctx)
    var inserted []model.News
    if len(candidates) > 0 {
        var err error
        if inserted, err = w.repo.CreateBatchIgnoreConflict(ctx, candidates); err != nil {
            return nil, checked, err
        }
    }
    if len(inserted) == 0 && (checked == 0 || failedFeeds == len(w.cfg.RSSFeeds)) {
        if seeded, err := w.SeedFallbackIfEmpty(ctx); err != nil { return nil, checked, err }
        else if len(seeded) > 0 { inserted = append(inserted, seeded...); if checked == 0 { checked = len(seeded) } }
    }
    w.notifyNewNews(ctx, inserted) // передаёт строго новые записи в TelegramService.OnNewNews
    return inserted, checked, nil
}""",
    )

    rb.add_listing(
        "Листинг 5 - Авто-тегирование клубов АПЛ и транзакционная ручная синхронизация с аудитом",
        """// internal/service/news_worker.go — защита от омонимов («тульский Арсенал», «мюсли»)
func ExtractTeams(text string) []string {
    lower := strings.ToLower(text)
    isTulaArsenal := strings.Contains(lower, "тульск") || strings.Contains(lower, "арсенал тула")
    tokens := tokenizeWords(lower)
    var teams []string
    for _, m := range eplTeamMatchers {
        if m.canonical == "Arsenal" && isTulaArsenal { continue }
        if containsAny(lower, m.keywords) || hasExactWord(tokens, m.exactWordKeywords) {
            teams = append(teams, m.canonical)
        }
    }
    sort.Strings(teams)
    return teams
}

// internal/service/news_service.go — сеть до транзакции, аудит fail-closed в транзакции
func (s *NewsService) SyncNow(ctx context.Context, actor dto.Actor) (dto.NewsSyncResponse, []model.News, error) {
    candidates, checked, _ := s.syncer.FetchAndParse(ctx)
    var inserted []model.News
    err := s.tx.WithTx(ctx, func(ctx context.Context) error {
        if len(candidates) > 0 {
            var err error
            if inserted, err = s.news.CreateBatchIgnoreConflict(ctx, candidates); err != nil { return err }
        }
        return s.audit.Log(ctx, AuditEntry{
            Actor: actor, Action: ActionSync, Entity: EntityNews,
            Detail: fmt.Sprintf("added=%d checked=%d", len(inserted), checked), Success: true,
        })
    })
    if err != nil { return dto.NewsSyncResponse{}, nil, err }
    if w, ok := s.syncer.(*NewsWorker); ok { w.notifyNewNews(ctx, inserted) }
    return dto.NewsSyncResponse{Added: len(inserted), Checked: checked}, inserted, nil
}""",
    )

    # =========================================================================
    # РАЗДЕЛ 4. СКВОЗНАЯ ИНТЕГРАЦИЯ, ЕДИНЫЙ API, UI И ИНФРАСТРУКТУРА
    # =========================================================================
    rb.para("4 Сквозная интеграция подсистем, единый REST API, веб-интерфейс и инфраструктура", "Heading 1")

    rb.para("4.1 Интеграционный мост «Новостной агрегатор ↔ Telegram-бот»", "Heading 2")
    rb.para(
        "При объединении двух направлений КТ № 4 реализована полноценная двунаправленная связка между новостным "
        "агрегатором и Telegram-ботом без нарушения слабосвязанности сервисов и без добавления новых таблиц БД:"
    )
    rb.bullet(
        "Push-канал (RSS / Редакция → Telegram): ",
        "в cmd/api/main.go зарегистрирован обработчик newsWorker.SetOnNewNews(telegramService.OnNewNews). "
        "Он срабатывает автоматически после фонового опроса SyncOnce, ручной синхронизации POST /api/news/sync "
        "и публикации закреплённой редакционной заметки (CreateManual с is_pinned=true). Функция SelectPriorityNews "
        "(листинг 6) гармонизирует новости с системой уровней значимости АПЛ: травмы (injury), дисквалификации "
        "(suspension), трансферы (transfer) и закреплённые заметки получают уровень Level 2 (доставляются "
        "подписчикам с min_level ≤ 2), а общие обзоры — Level 1 (min_level = 1). Чтобы исключить спам, вся партия "
        "упаковывается в ровно одно компактное сообщение (до 5 ключевых заголовков с эмодзи-маркерами и ссылкой "
        "на /news) и рассылается асинхронно под контролем sync.WaitGroup;",
    )
    rb.bullet(
        "Pull-канал (Telegram → PostgreSQL news): ",
        "через telegramService.SetNewsRepository(newsRepo) бот получил прямой доступ на чтение к таблице news. "
        "В главное меню добавлена кнопка «📰 Новости АПЛ» (callback menu:news), а в список команд SetMyCommands — "
        "команда /news, мгновенно выводящая 5 свежих и закреплённых публикаций АПЛ со ссылкой на веб-ленту /news.",
    )

    rb.add_listing(
        "Листинг 6 - Приоритизация и антиспам-рассылка свежих новостей в Telegram (telegram_service.go)",
        """func (s *TelegramService) OnNewNews(_ context.Context, items []model.News) {
    if !s.IsEnabled() || len(items) == 0 { return }
    batch := append([]model.News(nil), items...)
    s.asyncWg.Add(1)
    go func() {
        defer s.asyncWg.Done()
        ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
        defer cancel()
        if _, err := s.broadcastNewsBatch(ctx, batch); err != nil {
            logger.Warn("ошибка рассылки свежих новостей АПЛ в Telegram", "count", len(batch), "error", err)
        }
    }()
}

// SelectPriorityNews поднимает травмы/дисквалификации/трансферы/pin до Level 2 и ограничивает сводку maxItems.
func SelectPriorityNews(items []model.News, maxItems int) ([]model.News, int) {
    var priority, regular []model.News
    for _, n := range items {
        if isHighPriorityNews(n) { priority = append(priority, n) } else { regular = append(regular, n) }
    }
    level := model.MatchLevelRegular
    ordered := make([]model.News, 0, len(items))
    if len(priority) > 0 { level = model.MatchLevelTop; ordered = append(ordered, priority...) }
    ordered = append(ordered, regular...)
    if len(ordered) > maxItems { ordered = ordered[:maxItems] }
    return ordered, level
}""",
    )

    rb.para("4.2 Объединённый REST API (11 новых эндпоинтов), матрица RBAC и Swagger", "Heading 2")
    rb.para(
        "В едином роутере internal/router/router.go подключены все 11 новых защищённых REST-эндпоинтов "
        "(4 эндпоинта Telegram-подсистемы и 7 эндпоинтов новостного агрегатора). Каждый маршрут защищён "
        "проверкой серверной JWT-сессии (middleware.Auth), матрицей ролей (middleware.RequireRoles) с фиксацией "
        "отказов ACCESS_DENIED и транзакционным аудитом изменений (таблица 8). Документация OpenAPI "
        "(docs/swagger.json, docs/swagger.yaml, docs/docs.go) обновлена для эндпоинтов новостного агрегатора "
        "и защищена ролью admin в соответствии с требованиями КТ № 3 [6, 10]."
    )

    rb.add_table(
        "Таблица 8 - Сводная матрица новых REST API эндпоинтов КТ № 4 и прав доступа (RBAC)",
        ["Метод и маршрут", "Подсистема", "Допустимые роли", "Аудит", "Функциональное назначение"],
        [
            ["GET /api/telegram/status", "Telegram", "все авторизованные", "—", "Статус бота, привязка аккаунта, min_level; для admin/operator — число подписчиков"],
            ["POST /api/telegram/link-token", "Telegram", "все авторизованные", "TG_LINK", "Генерация 8-символьного кода привязки (TTL 10 мин) и deep-link"],
            ["POST /api/telegram/digest", "Telegram", "admin, operator", "TG_DIGEST", "Приоритетный дайджест предстоящих матчей без готового прогноза (Level 3>2>1)"],
            ["POST /api/telegram/announce/:id", "Telegram", "admin, operator", "TG_ANNOUNCE", "Точечный анонс предстоящего матча АПЛ в Telegram с обложкой уровня"],
            ["GET /api/news", "Новости", "все авторизованные", "—", "Лента новостей (team, tag, search, page, limit); закреплённые сверху"],
            ["GET /api/news/:id", "Новости", "все авторизованные", "—", "Карточка одной новости АПЛ (404 NEWS_NOT_FOUND при отсутствии)"],
            ["GET /api/matches/:id/news", "Новости", "все авторизованные", "—", "Последние новости по командам хозяев и гостей матча (для /predict)"],
            ["POST /api/news", "Новости", "admin, operator, analyst", "CREATE / News", "Ручная заметка редакции (авто-тегирование; при is_pinned — push в Telegram)"],
            ["PATCH /api/news/:id/pin", "Новости", "admin, operator, analyst", "UPDATE / News", "Закрепление / открепление новости (явный флаг или переключение)"],
            ["DELETE /api/news/:id", "Новости", "admin, operator", "DELETE / News", "Удаление новости или редакционной заметки в транзакции"],
            ["POST /api/news/sync", "Новости", "admin, operator", "SYNC / News", "Принудительный опрос RSS; возвращает {added, checked} и триггерит OnNewNews"],
        ],
        [4.1, 1.9, 2.8, 2.3, 5.2],
        center_cols={1},
    )

    rb.para("4.3 Единый веб-интерфейс, безопасность CSP/XSS и контейнерная среда Docker", "Heading 2")
    rb.para(
        "Все страницы фронтенда приведены к единой тёмной стилистике и общей навигации (Главная, Панель, Матчи, "
        "Прогнозы, Новости, Аудит). Все динамические поля с сервера экранируются функциями escapeHtml и escapeAttr, "
        "а внешние ссылки и URL иллюстраций валидируются через safeHttpUrl (разрешены только http/https) для "
        "защиты от stored XSS. В заголовке Content-Security-Policy (internal/middleware/security.go) директива "
        "img-src расширена до 'self' data: https: для загрузки превью из внешних RSS-лент. Сводка изменений "
        "клиентской части представлена в таблице 9."
    )

    rb.add_table(
        "Таблица 9 - Объединённые экраны веб-интерфейса и клиентские модули КТ № 4",
        ["Страница / модуль", "Реализованные возможности обеих подсистем", "Ролевая видимость"],
        [
            [
                "frontend/dashboard.html",
                "Карточка перехода «Новости АПЛ» + интерактивная панель «Telegram-бот АПЛ» (статус, генерация кода привязки, кнопка запуска дайджеста)",
                "Карточка Новости и привязка Telegram: все;\nКнопка дайджеста: admin, operator",
            ],
            [
                "frontend/matches.html",
                "Выбор уровня важности АПЛ (Level 1/2/3) и event_label в модалке, колонка «Уровень АПЛ» с бейджами, кнопки точечного анонса и дайджеста в Telegram",
                "Просмотр: все;\nРедактирование и рассылки: admin, operator",
            ],
            [
                "frontend/predict.html",
                "Синергия двух модернизаций в карточке матча: бейдж уровня значимости Level 1–3 + раскрываемый блок <details> «Последние новости команд» (ленивый GET /api/matches/:id/news) + уведомление об отправке прогноза в Telegram",
                "Просмотр и новости команд: все;\nГенерация прогноза и анализ V3-C: admin, analyst",
            ],
            [
                "frontend/news.html\nfrontend/css/news.css",
                "Лента новостей АПЛ: SVG-логотипы клубов (клик фильтрует), чипы тегов, поиск с debounce, пагинация, модалка создания заметки, закрепление, удаление, «Обновить RSS»",
                "Чтение: все;\nЗаметки и закрепление: admin, operator, analyst;\nУдаление и RSS-синк: admin, operator",
            ],
            [
                "frontend/audit.html\nfrontend/js/api.js, app.js, auth.js",
                "Фильтр журнала аудита расширен действиями SYNC, TG_DIGEST, TG_ANNOUNCE, TG_LINK; добавлены API-методы Telegram и News (_patch), safeHttpUrl, canWriteNews / canManageNews",
                "Журнал аудита: только admin;\nJS-модули: все страницы",
            ],
        ],
        [4.0, 7.6, 4.7],
    )

    rb.para(
        "Инфраструктурная конфигурация (.env.example, docker-compose.yml, Dockerfile, internal/config/config.go) "
        "унифицирована: в контейнер football-app передаются как переменные Telegram (TELEGRAM_*), так и параметры "
        "новостного агрегатора (NEWS_RSS_FEEDS, NEWS_SYNC_INTERVAL, NEWS_FETCH_TIMEOUT) с fail-fast валидацией "
        "при старте. В финальный образ Alpine Linux включены пакеты ca-certificates (TLS для api.telegram.org и "
        "HTTPS RSS-лент) и tzdata (часовой пояс Europe/Moscow), а каталог frontend/foto/telegram проброшен через "
        "read-only Docker volume."
    )

    # =========================================================================
    # РАЗДЕЛ 5. ВЕРИФИКАЦИЯ И ТЕСТИРОВАНИЕ ОБЪЕДИНЁННОГО РЕЛИЗА
    # =========================================================================
    rb.para("5 Верификация, тестирование и контроль качества объединённого релиза", "Heading 1")
    rb.para(
        "После слияния обеих подсистем и подключения интеграционного моста выполнен полный регрессионный и "
        "интеграционный прогон объединённой кодовой базы: проверка форматирования gofmt -l ./internal ./cmd "
        "(0 замечаний), полная сборка go build ./..., статический анализ go vet ./... (0 предупреждений), "
        "автоматизированный прогон модульных и RBAC-тестов go test ./internal/... -count=1 -cover (успешно "
        "пройдены все 13 пакетов Go с тестами), проверка компиляции интеграционных тестов PostgreSQL "
        "(go test ./internal/repository -tags=integration -c), а также синтаксическая проверка клиентских "
        "JS-модулей через Node.js (node --check frontend/js/*.js)."
    )
    rb.para(
        "Дополнительно проверен сквозной пользовательский сценарий в живом контуре Docker Compose "
        "(football-db, football-ml, football-app) с реальным ботом @footballstatisticsSPO_bot, подтвердивший "
        "стабильное подключение к Telegram Bot API, горячую замену обложек и доставку уведомлений. Сводка "
        "результатов верификации объединённого релиза представлена в таблице 10."
    )

    rb.add_table(
        "Таблица 10 - Сводка результатов тестирования и верификации объединённого релиза КТ № 4",
        ["Объект и сценарий проверки", "Тест / инструмент", "Ожидаемое поведение", "Фактический результат"],
        [
            [
                "Клиент Telegram API: кэш file_id, смена фото, fallback",
                "TestHTTPClient_SendPhotoCachesFileIDAndFallsBack",
                "1-я отправка multipart, 2-я через file_id; после смены файла повторная загрузка; без файла — sendMessage",
                "PASSED; покрытие пакета internal/telegram — 63,1%",
            ],
            [
                "Приоритеты АПЛ, воронка «Архив / Сайт», кикофф и привязка",
                "TestSelectDigestMatches_PriorityRules;\nTestTelegramService_HistoryShowsProbs...;\nTestTelegramService_KickoffAutoNotification...;\nTestTelegramService_LinkAccountTokenFlow",
                "Level 3 > 2 > 1; архив показывает %, предстоящие ведут на сайт; кикофф уходит 1 раз без localhost; код привязки одноразовый",
                "PASSED (все 5 групп сценариев TelegramService)",
            ],
            [
                "Парсер RSS 2.0 / Atom, фильтр АПЛ, омонимы и офлайн-сид",
                "TestParseFeedXML_RSSAndAtom;\nTestBuildNewsItems_FiltersEPLAndAutoTags;\nTestNewsWorker_SyncOnce_Deduplication...;\nTestNewsWorker_FallbackSeedWhenOffline...",
                "Отсекаются РПЛ, Ла Лига, «тульский Арсенал» и «мюсли»; 2-й синк даёт 0 дублей; без сети загружаются 14 новостей сида",
                "PASSED; все XML/офлайн сценарии пройдены без внешней сети",
            ],
            [
                "Сервис заметок, закрепление, удаление, SyncNow и fail-closed аудит",
                "TestNewsService_CreateManual;\nTestNewsService_SetPinAndDelete;\nTestNewsService_SyncNow",
                "Заметка с url=NULL, авто-тегирование, транзакционный аудит; отказ аудита откатывает операцию",
                "PASSED; покрытие пакета internal/service — 65,9%",
            ],
            [
                "Сквозная интеграция «Новостной агрегатор ↔ Telegram-бот»",
                "TestTelegramService_NewsCommandAndOnNewNewsBridge",
                "Команда /news читает NewsRepository и ведёт на /news; OnNewNews с тегом injury (Level 2) доходит подписчикам min≤2, минуя min=3",
                "PASSED; подтверждена работа Push- и Pull-моста",
            ],
            [
                "Единая матрица RBAC роутера (11 новых эндпоинтов)",
                "TestRouter_NewsRBAC (16 кейсов);\nTestRouter_TelegramRBAC (7 кейсов)",
                "Строгое разделение user / analyst / operator / admin; все отказы 403 фиксируются в аудите ACCESS_DENIED",
                "PASSED (23 RBAC-сценария); покрытие internal/router — 98,7%",
            ],
            [
                "Валидация конфига, DTO, JSONB, сборка и синтаксис фронтенда",
                "gofmt; go build ./...; go vet ./...;\ngo test ./internal/... -count=1;\n-tags=integration -c; node --check",
                "0 ошибок форматирования/vet/сборки; конфиг 79,9%, DTO 96,6%, ML 93,1%, apperrors 90,9%; валидный JS и интеграционный бинарник",
                "PASSED (13/13 тестовых пакетов Go зелёные; JS синтаксис чист)",
            ],
        ],
        [3.9, 4.1, 4.4, 3.9],
    )

    # =========================================================================
    # ЗАКЛЮЧЕНИЕ
    # =========================================================================
    rb.para("Заключение", "Heading 1")
    rb.para(
        "В рамках контрольной работы № 4 выполнена комплексная модернизация программного комплекса "
        "GoBackendFootball, объединившая два параллельно разработанных функциональных направления в единую "
        "производственную систему аналитики Английской Премьер-лиги: подсистему приоритетных уведомлений и "
        "Telegram-бота @footballstatisticsSPO_bot (направление 1) и фоновый новостной агрегатор с аналитической "
        "лентой АПЛ (направление 2)."
    )
    rb.para(
        "Ключевым архитектурным достижением стала сквозная интеграция двух подсистем поверх единой базы данных "
        "PostgreSQL 15 (парные миграции 000010 и 000011 без единого конфликта) и общего composition root "
        "cmd/api/main.go. Новые RSS-публикации и закреплённые редакционные заметки автоматически передаются через "
        "коллбэк NewsWorker.SetOnNewNews в TelegramService.OnNewNews с интеллектуальной приоритизацией "
        "(травмы, дисквалификации, трансферы и закреплённые материалы — Level 2; общие обзоры — Level 1) "
        "и антиспам-агрегацией в одно компактное сообщение, а команда /news и кнопка «Новости АПЛ» в боте "
        "работают напрямую с NewsRepository."
    )
    rb.para(
        "В результате модернизации в систему добавлены 11 защищённых REST-эндпоинтов с полным покрытием RBAC "
        "и транзакционным fail-closed аудитом, 4 новые таблицы и расширение matches, обновлённая спецификация "
        "Swagger, новая веб-страница /news и обогащённые экраны /dashboard, /matches, /predict и /audit — при "
        "нулевом добавлении сторонних библиотек в go.mod. Корректность объединённого релиза подтверждена "
        "статическим анализом, синтаксической проверкой фронтенда, живым контуром Docker Compose и успешным "
        "прохождением всех 13 тестовых пакетов Go (покрытие роутера — 98,7%)."
    )

    # =========================================================================
    # СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ (ГОСТ Р 7.0.5-2008)
    # =========================================================================
    rb.para("Список использованных источников", "Heading 1")
    sources = [
        "[1] ГОСТ Р 7.0.5-2008. Система стандартов по информации, библиотечному и издательскому делу. "
        "Библиографическая ссылка. Общие требования и правила составления. – Введ. 2009-01-01. – "
        "Москва : Стандартинформ, 2008. – 23 с.",
        "[2] The Go Programming Language Standard Library Documentation (net/http, mime/multipart, encoding/xml, "
        "embed, context) [Электронный ресурс]. – URL: https://pkg.go.dev/std (дата обращения: 13.12.2026).",
        "[3] Telegram Bot API Documentation : Updates, sendPhoto, Formatting Options and Inline Keyboards "
        "[Электронный ресурс] / Telegram Messenger Inc. – URL: https://core.telegram.org/bots/api "
        "(дата обращения: 13.12.2026).",
        "[4] RSS 2.0 Specification & RFC 4287: The Atom Syndication Format [Электронный ресурс] / "
        "IETF Network Working Group. – URL: https://datatracker.ietf.org/doc/html/rfc4287 "
        "(дата обращения: 13.12.2026).",
        "[5] PostgreSQL 15 Documentation : JSONB Data Type, GIN Indexes, Constraints and ON CONFLICT Clause "
        "[Электронный ресурс] / The PostgreSQL Global Development Group. – "
        "URL: https://www.postgresql.org/docs/15/datatype-json.html (дата обращения: 13.12.2026).",
        "[6] Docker Compose Specification & Swaggo OpenAPI 2.0 Generator for Go [Электронный ресурс]. – "
        "URL: https://docs.docker.com/compose/ ; https://github.com/swaggo/swag (дата обращения: 13.12.2026).",
        "[7] Фаулер М. Архитектура корпоративных программных приложений : пер. с англ. / М. Фаулер. – "
        "Москва : Вильямс, 2021. – 544 с.",
        "[8] Отчёт по контрольной работе № 1 «Оптимизация модели прогнозирования футбольных матчей и развитие "
        "предматчевой аналитики» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[9] Отчёт по контрольной работе № 2 «Проектирование интеграционного взаимодействия системы прогнозирования "
        "исходов футбольных матчей» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[10] Отчёт по контрольной работе № 3 «Проектирование и реализация системы информационной безопасности "
        "сервиса прогнозирования исходов футбольных матчей» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[11] Исходный код объединённого релиза КТ № 4 проекта GoBackendFootball: ветки feat/telegram-bot и "
        "feat/news-aggregator (migrations/000010–000011, internal/telegram/, internal/service/telegram_service.go, "
        "internal/service/news_worker.go, internal/service/news_service.go, internal/handler/, internal/router/, "
        "cmd/api/main.go, frontend/news.html, frontend/predict.html, frontend/matches.html, frontend/dashboard.html).",
    ]
    for s in sources:
        rb.para(s, "Источники")

    rb.save(OUTPUT_DOCX)
    return OUTPUT_DOCX


if __name__ == "__main__":
    path = build_report()
    print("Generated:", path)
