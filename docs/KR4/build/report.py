"""
Генератор отчёта по КТ №4 (направление 2: «Новостной агрегатор АПЛ») строго по ГОСТу
на базе эталонных стилей и титульного листа из docs/KR1/КР1 — Оптимизация модели и предматчевая аналитика.docx.
Запуск: python docs/KR4/build/report.py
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
REFERENCE_DOCX = ROOT / "docs" / "KR1" / "КР1 — Оптимизация модели и предматчевая аналитика.docx"
ARCH_DIAGRAM = ROOT / "docs" / "KR4" / "assets" / "news_architecture.png"
PIPELINE_DIAGRAM = ROOT / "docs" / "KR4" / "assets" / "news_pipeline.png"
OUTPUT_DOCX = ROOT / "docs" / "KR4" / "Отчет_КТ4_Новостной_агрегатор.docx"

TITLE = (
    "Модернизация программного комплекса прогнозирования исходов\n"
    "футбольных матчей АПЛ: фоновый новостной агрегатор\n"
    "и аналитическая лента событий АПЛ"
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
        configure_style(self.doc, "Таблица отчёта", size_pt=11.0, line_spacing=1.15)
        configure_style(self.doc, "Подпись таблицы", before=8, after=5, keep=True)
        configure_style(self.doc, "Источники", align=WD_ALIGN_PARAGRAPH.JUSTIFY, after=3)
        configure_style(self.doc, "Страница отчёта", align=WD_ALIGN_PARAGRAPH.CENTER)

    def _clean_reference_body(self) -> None:
        # Оставляем Table[0] — официальную шапку МИНОБРНАУКИ РОССИИ / РТУ МИРЭА с гербом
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
        self.para("КОНТРОЛЬНАЯ РАБОТА № 4", "Title", before=43)
        self.para("по дисциплине «Создание программного обеспечения»", "Титульный лист", after=17)
        self.para(TITLE, "Титульный лист", bold=True)

        self.para("Выполнили студенты ЭФБО‑12‑24", "Подписи на титульном листе", before=35, left_indent_cm=7.5)
        for student in ("Золотов М. Д.", "Побереев М. С.", "Панчева А. А.", "Цепелев А. М."):
            self.para(student, "Подписи на титульном листе", left_indent_cm=7.5)

        self.para("Проверил ", "Подписи на титульном листе", before=12, left_indent_cm=7.5)
        self.para("Щербаков Кирилл Владимирович", "Подписи на титульном листе", left_indent_cm=7.5)
        self.para("Москва\n2026", "Титульный лист", before=35)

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
        for side, val in (("top", "45"), ("bottom", "45"), ("left", "95"), ("right", "95")):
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
                set_run_font(run.font, run._element.get_or_add_rPr(), size_pt=11.0)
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
        pf.line_spacing = 1.1
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        run = p.add_run(code.strip("\n"))
        set_run_font(run.font, run._element.get_or_add_rPr(), name="Consolas", size_pt=8.6)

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
            "Модернизация GoBackendFootball: новостной агрегатор и аналитическая лента АПЛ"
        )
        self.doc.core_properties.subject = (
            "Контрольная работа № 4 по дисциплине «Создание программного обеспечения»"
        )
        self.doc.core_properties.author = "Золотов М. Д., Побереев М. С., Панчева А. А., Цепелев А. М."
        self.doc.core_properties.last_modified_by = ""
        self.doc.core_properties.keywords = (
            "GoBackendFootball, КТ4, модернизация, новостной агрегатор, АПЛ, RSS, PostgreSQL JSONB, GIN, Swagger"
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
        "В рамках предыдущих этапов развития программного комплекса GoBackendFootball (аналитическая платформа "
        "прогнозирования исходов матчей Английской Премьер-лиги — АПЛ) были последовательно выполнены оптимизация "
        "серверного ядра и прогностической модели машинного обучения ML v3 (контрольная работа № 1) [7], "
        "проектирование гибридного интеграционного взаимодействия с внешними поставщиками данных и партнёрами "
        "(контрольная работа № 2) [8], а также внедрение эшелонированной системы информационной безопасности "
        "(контрольная работа № 3) [9]. В результате сформирован надёжный и защищённый веб-сервис на стеке "
        "Go 1.25 + PostgreSQL 15 + Python 3.11 / FastAPI с актуальной веткой KR3-CS."
    )
    rb.para(
        "Этап модернизации программного обеспечения (контрольная работа № 4) переводит платформу на качественно "
        "новый функциональный уровень за счёт внедрения принципиально новых пользовательских сценариев. В рамках "
        "комплексной модернизации платформы выделены два взаимодополняющих направления, реализуемые в отдельных "
        "ветках репозитория с зарезервированными номерами миграций для бесшовного слияния: первое — подсистема "
        "приоритетных уведомлений и Telegram-бот (ветка feat/telegram-bot, миграция 000011); второе — фоновый "
        "новостной агрегатор и аналитическая лента событий АПЛ (ветка feat/news-aggregator, миграция 000010)."
    )
    rb.para(
        "Настоящий отчёт посвящён проектированию, программной реализации и верификации второго направления "
        "модернизации — новостного агрегатора АПЛ, интегрированного с серверным ядром GoBackendFootball, "
        "хранилищем PostgreSQL 15, веб-страницами /news и /predict, а также оснащённого событийной точкой "
        "стыковки для последующей рассылки свежих новостей через Telegram-бота."
    )
    rb.para("Для достижения поставленной цели решены следующие задачи:")
    rb.bullet(
        "Задача 1: ",
        "обосновать аналитическую модель объединения внешних RSS-потоков АПЛ и редакционных заметок аналитиков "
        "с контекстной привязкой новостей к карточкам матчей на странице прогнозирования /predict;",
    )
    rb.bullet(
        "Задача 2: ",
        "спроектировать правила фильтрации новостей строго по Английской Премьер-лиге (с отсечением других "
        "чемпионатов и омонимов), авто-тегирования 24 клубов АПЛ и 5 тематических категорий (травмы, "
        "дисквалификации, трансферы, матчи, аналитика), а также механизм офлайн-отказоустойчивости;",
    )
    rb.bullet(
        "Задача 3: ",
        "расширить схему PostgreSQL 15 версионированной парной миграцией 000010_create_news (.up.sql / .down.sql) "
        "с JSONB-колонками, GIN-индексами и уникальным ограничением uni_news_url, оставив номер 000011 свободным "
        "для ветки Telegram-бота;",
    )
    rb.bullet(
        "Задача 4: ",
        "реализовать в Go-ядре фоновый воркер NewsWorker (RSS 2.0 / Atom на стандартном encoding/xml, дедупликация "
        "ON CONFLICT (url) DO NOTHING, встроенный JSON-сид, коллбэк OnNewNews), 7 защищённых REST-эндпоинтов "
        "с матрицей RBAC и транзакционным fail-closed аудитом, а также перегенерировать спецификацию Swagger;",
    )
    rb.bullet(
        "Задача 5: ",
        "разработать веб-страницу /news в едином стиле KR3-CS, интегрировать компактный блок «Последние новости "
        "команд» в карточки матчей на /predict, обновить навигацию и подтвердить работоспособность комплексом "
        "модульных, RBAC- и интеграционных тестов с проверкой детектором гонок (-race).",
    )

    # =========================================================================
    # РАЗДЕЛ 1
    # =========================================================================
    rb.para("1 Обоснование и постановка задачи второй модернизации", "Heading 1")

    rb.para("1.1 Ограничения базовой версии и аналитическая модель «Новости → Прогноз»", "Heading 2")
    rb.para(
        "В базовой версии GoBackendFootball (ветка KR3-CS) пользователь и аналитик на странице /predict видели "
        "исключительно расчётные вероятности 1X2 и исторические показатели клубов из модели ML v3. При этом "
        "критически важный оперативный контекст — сообщения о травмах ключевых игроков на разминке, "
        "дисквалификациях капитанов за перебор жёлтых карточек, срочных трансферах и предматчевых сводках — "
        "внутри платформы отсутствовал. Чтобы скорректировать стартовые составы в предматчевом конструкторе "
        "модели V3-C, аналитику приходилось вручную мониторить сторонние спортивные сайты."
    )
    rb.para(
        "Вторая модернизация устраняет этот разрыв, превращая GoBackendFootball в единую информационно-аналитическую "
        "среду АПЛ. В основу продуктовой логики положены три взаимосвязанных сценария:"
    )
    rb.bullet(
        "Единая новостная лента АПЛ (/news): ",
        "автоматический сбор и структурирование новостей из ведущих спортивных RSS-источников (Чемпионат, "
        "Sports.ru, BBC Sport) с фильтрацией по конкретной команде АПЛ, тематическим чипам тегов, текстовому "
        "поиску и постраничной навигацией;",
    )
    rb.bullet(
        "Редакционный слой аналитиков (ручные заметки и закрепление): ",
        "доверенные роли (admin, operator, analyst) могут публиковать собственные аналитические заметки без "
        "внешней ссылки (url = NULL, источник «Редакция») и закреплять ключевые материалы (is_pinned = true) "
        "поверх общего потока RSS;",
    )
    rb.bullet(
        "Контекстная связка с прогнозами (/predict): ",
        "внутри каждой карточки матча размещён компактный раскрываемый блок «Последние новости команд», "
        "подгружающий 5–10 самых свежих публикаций по хозяевам и гостям матча непосредственно рядом с "
        "вероятностями ML-модели и конструктором составов.",
    )

    rb.para("1.2 Тематическая таксономия, фильтрация АПЛ и отказоустойчивость агрегатора", "Heading 2")
    rb.para(
        "Поскольку общие футбольные RSS-ленты содержат новости сразу всех мировых турниров (РПЛ, Ла Лига, "
        "Серия А, Бундеслига), ключевой инженерной задачей стала точная предметная фильтрация исключительно "
        "Английской Премьер-лиги без привлечения тяжёлых внешних NLP-библиотек. В модуле "
        "internal/service/news_worker.go реализован словарь из 24 канонических клубов АПЛ (имена полностью "
        "совпадают с базой матчей, ML-моделью v3 и SVG-логотипами в frontend/foto/logos/), распознающий русские "
        "и английские наименования, прозвища и названия стадионов."
    )
    rb.para(
        "Особое внимание уделено защите от ложных срабатываний (false positives): упоминания «тульского Арсенала» "
        "или «Арсенала (Тула)» явно отсеиваются и не связываются с лондонским Arsenal, а короткие аббревиатуры "
        "вроде «МЮ» и «Spurs» проверяются строго по границам слов (слово «мюсли» не приводит к ложному "
        "определению Man United). Классификация автоматически назначаемых тегов приведена в таблице 1."
    )

    rb.add_table(
        "Таблица 1 - Классификация тематических тегов и правил авто-тегирования новостей АПЛ",
        ["Код тега", "Бейдж в UI и цвет", "Ключевые маркеры (RU / EN)", "Аналитическое значение для прогноза"],
        [
            [
                "injury",
                "Травма\n(красный)",
                "травм, поврежден, лазарет, выбыл, операц, восстанов, мрт, injury, hamstring, knee, ruled out",
                "Прямой сигнал для корректировки стартового состава и флажка «Травма» в предматчевом анализе V3-C",
            ],
            [
                "suspension",
                "Дисквалификация\n(янтарный)",
                "дисквалификац, красная карточк, удален, перебор жёлт, отстранен, suspended, red card, ban",
                "Влияет на поле home_red_suspensions / away_red_suspensions и исключение игрока из XI",
            ],
            [
                "transfer",
                "Трансфер\n(синий)",
                "трансфер, переход, подписал, контракт, аренд, выкуп, переговор, transfer, signing, loan, deal",
                "Фиксирует изменения глубины состава и ротации клуба в трансферное окно АПЛ",
            ],
            [
                "match",
                "Матч\n(зелёный)",
                "матч, побед, поражен, ничь, гол, хет-трик, дерби, тур, превью, обзор, match, derby, clash",
                "Отражает текущую игровую форму, результаты очных встреч и предматчевые расклады тура",
            ],
            [
                "general",
                "Аналитика\n(нейтральный)",
                "Назначается автоматически, если ни одна из специализированных категорий не совпала",
                "Общие обзоры АПЛ, тактическая статистика, календарные и редакционные материалы",
            ],
        ],
        [2.4, 3.0, 5.4, 5.5],
        center_cols={0, 1},
    )

    rb.para(
        "Для гарантированной работоспособности агрегатора как в боевой сети, так и на изолированном учебном "
        "стенде без доступа в интернет спроектирован четырёхэтапный конвейер обработки данных с идемпотентной "
        "вставкой и встроенным резервным сидом (таблица 2)."
    )

    rb.add_table(
        "Таблица 2 - Этапы конвейера обработки, дедупликации и доставки новостей АПЛ",
        ["Этап", "Компонент", "Выполняемые операции", "Гарантия надёжности"],
        [
            [
                "Этап 1\n(Сбор XML)",
                "NewsWorker.fetchFeed\nParseFeedXML",
                "HTTP GET по списку NEWS_RSS_FEEDS; разбор RSS 2.0 и Atom (encoding/xml); очистка HTML; парсинг 13 форматов дат; извлечение фото",
                "Ограничение тела 4 МБ (io.LimitReader), таймаут NEWS_FETCH_TIMEOUT; сбой одной ленты не прерывает остальные",
            ],
            [
                "Этап 2\n(Фильтр АПЛ)",
                "BuildNewsItems\nExtractTeams / ExtractTags",
                "Отбор публикаций АПЛ (IsEPLNews); сопоставление с 24 клубами БД; назначение тегов injury / suspension / transfer / match / general",
                "Отсечение РПЛ, Ла Лиги и омонимов; детерминированная сортировка массивов teams и tags",
            ],
            [
                "Этап 3\n(Хранение)",
                "CreateBatchIgnoreConflict\nSeedFallbackIfEmpty",
                "Вставка в PostgreSQL с ON CONFLICT (url) DO NOTHING; при пустой таблице и отсутствии сети — загрузка встроенного JSON-сида (14 новостей)",
                "Сетевой I/O выполняется до транзакции БД; возвращаются только строки с RowsAffected > 0; сид не дублируется",
            ],
            [
                "Этап 4\n(Выдача и хук)",
                "NewsHandler\nSetOnNewNews",
                "Отдача в /news и /predict с приоритетом закреплённых; вызов коллбэка OnNewNews([]model.News) после коммита",
                "Дубликаты не попадают в хук Telegram-бота; аудит ручных правок и SYNC работает в режиме fail-closed",
            ],
        ],
        [2.2, 3.6, 5.6, 4.9],
        center_cols={0},
    )

    # =========================================================================
    # РАЗДЕЛ 2
    # =========================================================================
    rb.para("2 Архитектура подсистемы новостного агрегатора и стык с Telegram-ботом", "Heading 1")
    rb.para(
        "Архитектура второго направления модернизации строго следует слоистой структуре и инвариантам ядра "
        "GoBackendFootball [6, 7]: зависимости собираются в composition root (cmd/api/main.go), интерфейсы "
        "объявляются на стороне потребителя (handler.NewsService, repository.NewsRepository, service.NewsSyncer), "
        "а доступ к базе данных осуществляется исключительно через repository.Conn(ctx, db), прозрачно "
        "поддерживающий открытую транзакцию из контекста."
    )
    rb.para(
        "При запуске сервера в cmd/api/main.go создаётся управляемый контекст workerCtx, после чего "
        "newsWorker.Start(workerCtx) стартует в отдельной фоновой горутине. Первый прогон синхронизации "
        "выполняется немедленно без блокировки запуска HTTP-сервера, а последующие — по таймеру каждые "
        "NEWS_SYNC_INTERVAL (по умолчанию 15 минут). При получении SIGINT/SIGTERM отмена workerCtx корректно "
        "завершает цикл опроса одновременно с graceful shutdown HTTP-сервера."
    )
    rb.para(
        "Особое архитектурное внимание уделено разделению сетевого ввода-вывода и транзакций СУБД при "
        "принудительной синхронизации (POST /api/news/sync): загрузка и XML-парсинг лент (FetchAndParse) "
        "выполняются до открытия транзакции PostgreSQL, после чего вставка новых записей и запись события SYNC "
        "в журнал аудита фиксируются атомарно внутри tx.WithTx. При сбое записи аудита операция откатывается "
        "(инвариант fail-closed). Взаимодействие всех компонентов представлено на рисунке 1, а сквозной конвейер "
        "обработки данных — на рисунке 2."
    )

    rb.add_figure(
        ARCH_DIAGRAM,
        "Рисунок 1 - Архитектура подсистемы новостного агрегатора АПЛ GoBackendFootball",
    )
    rb.add_figure(
        PIPELINE_DIAGRAM,
        "Рисунок 2 - Конвейер обработки новостей АПЛ, дедупликации и контекстной интеграции",
    )

    # =========================================================================
    # РАЗДЕЛ 3
    # =========================================================================
    rb.para("3 Проектирование схемы данных, программная реализация и интерфейс", "Heading 1")

    rb.para("3.1 Расширение схемы PostgreSQL (миграция 000010)", "Heading 2")
    rb.para(
        "Схема базы данных расширена парной версионированной миграцией migrations/000010_create_news.up.sql "
        "и migrations/000010_create_news.down.sql; доменная модель News также зарегистрирована в "
        "internal/database/postgres.go для режима разработки. Закрепление номера 000010 за новостным "
        "агрегатором (при зарезервированном номере 000011 под Telegram-бота) полностью исключает конфликт "
        "версий схемы при объединении веток КТ № 4."
    )
    rb.para(
        "Для колонок teams и tags выбран тип JSONB с собственным Go-типом model.StringSlice (реализует "
        "driver.Valuer и sql.Scanner), который всегда сериализует пустой срез в валидный JSON-массив [] и "
        "поддерживает быстрый индексный поиск вхождения оператором @> по GIN-индексам [4]. Ограничение "
        "уникальности названо uni_news_url в соответствии с конвенцией GORM; поскольку PostgreSQL допускает "
        "множественные значения NULL в UNIQUE-колонке, ручные заметки без внешней ссылки сохраняются без "
        "коллизий, а RSS-публикации с совпадающим URL автоматически отбрасываются. На булевых полях IsPinned "
        "и IsManual в GORM-модели намеренно не указан тег default, чтобы явная запись false (открепление новости) "
        "не подменялась значением по умолчанию. Сводка объектов схемы приведена в таблице 3."
    )

    rb.add_table(
        "Таблица 3 - Структура таблицы news и индексов PostgreSQL (миграция 000010)",
        ["Объект / столбец", "Тип и ограничения", "Назначение в агрегаторе АПЛ"],
        [
            ["id", "BIGSERIAL PRIMARY KEY", "Уникальный идентификатор новости или заметки"],
            ["title / summary", "TEXT NOT NULL", "Очищенный заголовок и краткое содержание публикации"],
            ["url", "TEXT NULL,\nCONSTRAINT uni_news_url UNIQUE (url)", "Ссылка на первоисточник (NULL для ручных заметок); ключ дедупликации ON CONFLICT (url) DO NOTHING"],
            ["image_url / source", "TEXT NOT NULL DEFAULT '';\nVARCHAR(100) NOT NULL", "Безопасный HTTPS-URL обложки и название источника («Чемпионат», «Sports.ru», «BBC Sport», «Редакция»)"],
            ["published_at / created_at", "TIMESTAMPTZ NOT NULL;\nTIMESTAMPTZ NOT NULL DEFAULT NOW()", "Дата публикации в UTC (для сортировки ленты) и время добавления записи в БД"],
            ["teams / tags", "JSONB NOT NULL DEFAULT '[]'::jsonb", "Списки канонических команд АПЛ ([\"Arsenal\", \"Chelsea\"]) и тематических тегов ([\"injury\"])"],
            ["is_pinned / is_manual", "BOOLEAN NOT NULL DEFAULT FALSE", "Флаг закрепления вверху ленты и признак ручной редакционной заметки"],
            ["created_by", "BIGINT NULL REFERENCES users(id)\nON DELETE SET NULL", "Автор ручной заметки (для RSS-записей — NULL); удаление пользователя сохраняет заметку"],
            [
                "Индексы (4 шт.)",
                "idx_news_published_at_desc;\nidx_news_pinned_published_at;\nidx_news_teams_gin (GIN);\nidx_news_tags_gin (GIN)",
                "Ускорение базовой сортировки (is_pinned DESC, published_at DESC) и фильтрации по массивам команд/тегов (teams @> ?::jsonb)",
            ],
        ],
        [3.3, 5.2, 7.8],
    )

    rb.para("3.2 Реализация фонового RSS-воркера, авто-теггера и REST API", "Heading 2")
    rb.para(
        "Парсер RSS 2.0 и Atom реализован в internal/service/news_worker.go исключительно на стандартной "
        "библиотеке Go (encoding/xml, net/http, html, regexp, embed) без добавления внешних зависимостей "
        "в go.mod [2, 3]. Встроенный резервный JSON-сид (internal/service/news_seed.json) подключается через "
        "директиву //go:embed, поэтому не требует внешних файлов при упаковке в Docker-контейнер и гарантирует "
        "наполнение ленты 14 актуальными новостями АПЛ при первом запуске без сети."
    )
    rb.para(
        "В репозитории internal/repository/news_repository.go метод CreateBatchIgnoreConflict выполняет "
        "построчную вставку с clause.OnConflict{Columns: [url], DoNothing: true}, проверяя res.RowsAffected > 0 "
        "для каждого элемента. Такое решение исключает известную проблему рассинхронизации идентификаторов GORM "
        "при пакетном RETURNING с пропущенными строками и гарантирует, что точка стыковки OnNewNews получит "
        "строго новые записи с заполненными ID (листинг 1)."
    )

    rb.add_listing(
        "Листинг 1 - Идемпотентная вставка новостей и фоновая синхронизация с точкой стыковки OnNewNews",
        """// internal/repository/news_repository.go
func (r *newsRepository) CreateBatchIgnoreConflict(ctx context.Context, items []model.News) ([]model.News, error) {
    inserted := make([]model.News, 0, len(items))
    db := Conn(ctx, r.db)
    for i := range items {
        item := items[i]
        res := db.Clauses(clause.OnConflict{
            Columns:   []clause.Column{{Name: "url"}},
            DoNothing: true,
        }).Create(&item)
        if res.Error != nil {
            return nil, mapError(res.Error)
        }
        if res.RowsAffected > 0 {
            inserted = append(inserted, item)
        }
    }
    return inserted, nil
}

// internal/service/news_worker.go — точка стыковки с Telegram-ботом
func (w *NewsWorker) SyncOnce(ctx context.Context) ([]model.News, int, error) {
    candidates, checked, failedFeeds := w.FetchAndParse(ctx)
    var inserted []model.News
    if len(candidates) > 0 {
        var err error
        inserted, err = w.repo.CreateBatchIgnoreConflict(ctx, candidates)
        if err != nil {
            return nil, checked, err
        }
    }
    if len(inserted) == 0 && (checked == 0 || failedFeeds == len(w.cfg.RSSFeeds)) {
        if seeded, err := w.SeedFallbackIfEmpty(ctx); err != nil {
            return nil, checked, err
        } else if len(seeded) > 0 {
            inserted = append(inserted, seeded...)
            if checked == 0 { checked = len(seeded) }
        }
    }
    w.notifyNewNews(ctx, inserted) // передаёт только новые записи в подписчик (Telegram-бот)
    return inserted, checked, nil
}""",
    )

    rb.para(
        "Бизнес-логика ручного управления и синхронизации сосредоточена в internal/service/news_service.go. "
        "При создании аналитической заметки (CreateManual), если команды или теги не переданы явно, сервис "
        "автоматически определяет их по заголовку и тексту; ссылки проверяются на безопасные схемы http/https "
        "(защита от javascript:-инъекций). Операция закрепления SetPin поддерживает как явную передачу флага "
        "{\"is_pinned\": true/false}, так и переключение текущего состояния при пустом теле запроса. "
        "Ключевая логика авто-тегирования и транзакционной синхронизации показана в листинге 2."
    )

    rb.add_listing(
        "Листинг 2 - Авто-тегирование клубов АПЛ и транзакционная ручная синхронизация с аудитом",
        """// internal/service/news_worker.go
func ExtractTeams(text string) []string {
    lower := strings.ToLower(text)
    isTulaArsenal := strings.Contains(lower, "тульск") || strings.Contains(lower, "арсенал тула")
    tokens := tokenizeWords(lower)
    var teams []string
    for _, m := range eplTeamMatchers {
        if m.canonical == "Arsenal" && isTulaArsenal { continue }
        matched := containsAny(lower, m.keywords) || hasExactWord(tokens, m.exactWordKeywords)
        if matched { teams = append(teams, m.canonical) }
    }
    sort.Strings(teams)
    return teams
}

// internal/service/news_service.go
func (s *NewsService) SyncNow(ctx context.Context, actor dto.Actor) (dto.NewsSyncResponse, []model.News, error) {
    candidates, checked, _ := s.syncer.FetchAndParse(ctx) // сеть до транзакции БД
    var inserted []model.News
    err := s.tx.WithTx(ctx, func(ctx context.Context) error {
        if len(candidates) > 0 {
            var err error
            if inserted, err = s.news.CreateBatchIgnoreConflict(ctx, candidates); err != nil {
                return err
            }
        }
        return s.audit.Log(ctx, AuditEntry{
            Actor: actor, Action: ActionSync, Entity: EntityNews,
            Detail: fmt.Sprintf("added=%d checked=%d", len(inserted), checked), Success: true,
        })
    })
    if err != nil { return dto.NewsSyncResponse{}, nil, err }
    return dto.NewsSyncResponse{Added: len(inserted), Checked: checked}, inserted, nil
}""",
    )

    rb.para(
        "В роутере internal/router/router.go и хендлере internal/handler/news_handler.go подключены все 7 "
        "защищённых REST-эндпоинтов с проверкой JWT-сессии (middleware.Auth), ролевым разграничением доступа "
        "(middleware.RequireRoles) и фиксацией отказов ACCESS_DENIED в журнале аудита (таблица 4)."
    )

    rb.add_table(
        "Таблица 4 - REST API эндпоинты новостного агрегатора и матрица прав доступа (RBAC)",
        ["Метод и маршрут", "Допустимые роли", "Запись в аудит", "Функциональное назначение"],
        [
            [
                "GET /api/news",
                "admin, operator,\nanalyst, user",
                "— (чтение)",
                "Постраничный список новостей (параметры team, tag, search, page, limit); закреплённые записи идут первыми, далее published_at DESC",
            ],
            [
                "GET /api/news/:id",
                "admin, operator,\nanalyst, user",
                "— (чтение)",
                "Детальная карточка одной новости АПЛ по идентификатору (404 NEWS_NOT_FOUND при отсутствии)",
            ],
            [
                "GET /api/matches/:id/news",
                "admin, operator,\nanalyst, user",
                "— (чтение)",
                "Последние 5–10 новостей (по умолчанию 8, параметр limit), в teams которых упоминаются хозяева или гости матча",
            ],
            [
                "POST /api/news",
                "admin, operator,\nanalyst",
                "CREATE / News\n(в транзакции)",
                "Ручное добавление аналитической заметки (источник по умолчанию «Редакция», авто-тегирование при пустых teams/tags)",
            ],
            [
                "PATCH /api/news/:id/pin",
                "admin, operator,\nanalyst",
                "UPDATE / News\n(в транзакции)",
                "Закрепление или открепление новости (явный флаг is_pinned или переключение при пустом теле)",
            ],
            [
                "DELETE /api/news/:id",
                "admin, operator",
                "DELETE / News\n(в транзакции)",
                "Удаление новости или редакционной заметки по идентификатору",
            ],
            [
                "POST /api/news/sync",
                "admin, operator",
                "SYNC / News\n(в транзакции)",
                "Принудительный запуск RSS-синхронизации; возвращает JSON {\"added\": N, \"checked\": M}",
            ],
        ],
        [3.7, 2.9, 2.8, 6.9],
    )

    rb.para("3.3 Модернизация веб-интерфейса и обновление документации OpenAPI (Swagger)", "Heading 2")
    rb.para(
        "Клиентская часть разработана на ванильном стеке HTML/CSS/JS без сторонних фреймворков в тёмной "
        "визуальной стилистике KR3-CS. Все динамические строки, приходящие с сервера, проходят обязательное "
        "экранирование функциями escapeHtml и escapeAttr, а внешние ссылки и URL изображений проверяются новой "
        "функцией safeHttpUrl (разрешены только схемы http/https), что предотвращает stored XSS. В заголовке "
        "Content-Security-Policy (internal/middleware/security.go) директива img-src расширена до "
        "'self' data: https: для корректного отображения превью-иллюстраций из внешних RSS-лент."
    )
    rb.para(
        "На новой странице /news (frontend/news.html + frontend/css/news.css) реализованы карточки новостей с "
        "SVG-логотипами клубов АПЛ (клик по бейджу команды мгновенно включает фильтр по этому клубу), цветными "
        "бейджами тегов, чипами фильтрации («Все», «Травмы», «Дисквалификации», «Трансферы», «Матчи»), "
        "выпадающим списком команд АПЛ, поиском с debounce и пагинацией. На странице /predict в каждую карточку "
        "матча интегрирован раскрываемый элемент <details> «Последние новости команд» с ленивой загрузкой "
        "GET /api/matches/:id/news при первом раскрытии (без лишней нагрузки при открытии страницы). "
        "Сводка изменений интерфейса представлена в таблице 5."
    )

    rb.add_table(
        "Таблица 5 - Обновлённые экраны веб-интерфейса и ролевая матрица элементов управления",
        ["Страница / модуль", "Реализованные элементы и поведение", "Видимость по ролям (RBAC)"],
        [
            [
                "frontend/news.html\nfrontend/css/news.css\n(маршрут /news)",
                "Карточки новостей (источник, дата, SVG-логотипы команд, цветные бейджи тегов, индикатор закрепления), чипы тегов, фильтр команд, поиск, пагинация, модалка добавления заметки",
                "Чтение и фильтры: все авторизованные;\n«Добавить заметку» и «Закрепить»: admin, operator, analyst;\n«Удалить» и «Обновить RSS»: admin, operator",
            ],
            [
                "frontend/predict.html",
                "Компактный раскрываемый блок «Последние новости команд» внутри каждой карточки матча (ленивый запрос GET /api/matches/:id/news?limit=8 + ссылка на /news)",
                "Все авторизованные роли (admin, operator, analyst, user)",
            ],
            [
                "frontend/dashboard.html\nfrontend/matches.html\nfrontend/audit.html\nfrontend/index.html",
                "Единая ссылка «Новости» в навбаре и футере всех страниц; карточка «Новости АПЛ» на дашборде; действие SYNC добавлено в фильтр журнала аудита",
                "Навбар и карточка «Новости»: все авторизованные;\nЖурнал аудита (/audit): только admin",
            ],
            [
                "frontend/js/api.js\nfrontend/js/app.js\nfrontend/js/auth.js",
                "Методы API (getNews, getNewsById, getMatchNews, createNews, pinNews, deleteNews, syncNews, _patch), валидатор safeHttpUrl, хелперы прав canWriteNews / canManageNews",
                "Используются на всех защищённых страницах",
            ],
        ],
        [4.0, 7.3, 5.0],
    )

    rb.para(
        "Для синхронизации контракта OpenAPI с кодом выполнены аннотации Swagger во всех методах "
        "internal/handler/news_handler.go и запущена полная перегенерация командой "
        "go run github.com/swaggo/swag/cmd/swag@v1.16.6 init -g cmd/api/main.go -o docs. Обновлённые файлы "
        "docs/docs.go, docs/swagger.json и docs/swagger.yaml содержат все 5 путей (/api/news, /api/news/{id}, "
        "/api/news/{id}/pin, /api/news/sync, /api/matches/{id}/news) и схемы новых DTO; доступ к /swagger по-прежнему "
        "защищён ролью admin в соответствии с требованиями СИБ КР3 [5, 9]."
    )

    # =========================================================================
    # РАЗДЕЛ 4
    # =========================================================================
    rb.para("4 Верификация, тестирование и контроль качества кода", "Heading 1")
    rb.para(
        "Для проверки всех слоёв второй модернизации разработан набор автоматизированных тестов без зависимости "
        "от внешнего интернета (XML-фикстуры и локальный httptest.NewServer): модульные тесты парсера и "
        "авто-теггера (internal/service/news_worker_test.go), тесты бизнес-логики и fail-closed аудита "
        "(internal/service/news_service_test.go), тесты HTTP-хендлеров (internal/handler/news_handler_test.go), "
        "сквозные тесты ролевой матрицы RBAC через Gin-роутер (TestRouter_NewsRBAC в "
        "internal/router/router_core_test.go), тесты модели StringSlice, DTO и конфигурации, а также "
        "интеграционный тест репозитория на PostgreSQL (TestNewsRepository в "
        "internal/repository/repository_integration_test.go)."
    )
    rb.para(
        "Перед публикацией ветки feat/news-aggregator выполнен полный цикл проверок качества: форматирование "
        "gofmt -l ./internal ./cmd (пустой вывод), сборка go build ./..., статический анализ go vet ./..., "
        "прогон всех модульных тестов с детектором состояний гонки go test -race ./internal/... -count=1, "
        "проверка компиляции интеграционных тестов под тегом -tags=integration и синтаксический контроль "
        "клиентского JavaScript через Node.js. Результаты верификации сведены в таблице 6."
    )

    rb.add_table(
        "Таблица 6 - Сводка результатов модульного, RBAC- и статического тестирования второй модернизации",
        ["Объект и сценарий проверки", "Тест / инструмент", "Ожидаемое поведение", "Фактический результат"],
        [
            [
                "Разбор RSS 2.0 / Atom XML и очистка HTML без интернета",
                "TestParseFeedXML_RSSAndAtom",
                "Извлекаются заголовки, чистый текст, ссылки, даты и фото (enclosure / media:thumbnail / <img>); битый XML отклоняется",
                "PASSED; все 3 подкейса (RSS, Atom, ошибки) пройдены без сети",
            ],
            [
                "Фильтр АПЛ, авто-теггер и защита от омонимов",
                "TestBuildNewsItems_FiltersEPLAndAutoTags;\nTestExtractTeamsAndTags_EdgeCases",
                "Отсекаются РПЛ, Ла Лига и «тульский Арсенал»; «мюсли» не матчатся как Man United; назначаются точные теги и general",
                "PASSED; из 5 записей фикстуры отобраны строго 3 новости АПЛ",
            ],
            [
                "Дедупликация ON CONFLICT, хук Telegram и офлайн-сид",
                "TestNewsWorker_SyncOnce_DeduplicationAndTelegramHook;\nTestNewsWorker_FallbackSeedWhenOfflineAndEmpty",
                "2-й прогон возвращает 0 новых и не вызывает OnNewNews; при недоступной сети и пустой БД загружается JSON-сид (14 записей)",
                "PASSED; дубликаты отброшены, хук вызван 1 раз, сид не дублируется",
            ],
            [
                "Сервис заметок, закрепление, удаление и fail-closed аудит",
                "TestNewsService_CreateManual;\nTestNewsService_SetPinAndDelete;\nTestNewsService_SyncNow",
                "Ручная заметка с url=NULL, авто-тегированием и записью в аудит в транзакции; сбой аудита прерывает операцию",
                "PASSED; покрытие пакета internal/service составило 80,6%",
            ],
            [
                "HTTP-хендлеры и полная RBAC-матрица роутера",
                "TestNewsHandler_Endpoints;\nTestRouter_NewsRBAC",
                "user получает 200 на GET и 403 (с записью в аудит) на POST/PATCH/DELETE и /sync; analyst — 403 на DELETE и /sync; operator/admin — 200",
                "PASSED (16 RBAC-сценариев); покрытие internal/router — 98,6%",
            ],
            [
                "Валидация конфига, DTO, JSONB и интеграционные тесты",
                "config_core_test, dto_core_test,\nnews_test, go test -tags=integration -c",
                "Отклоняется невалидный NEWS_RSS_FEEDS и отрицательный интервал; StringSlice корректно сканирует JSONB; интеграционный тест компилируется",
                "PASSED; config 86,8%, dto 96,5%, model 54,5%; интеграционный бинарник собран",
            ],
            [
                "Общая регрессия с -race, Swagger и синтаксис фронтенда",
                "gofmt; go vet ./...; go test -race ./internal/...;\nswag init; node --check",
                "0 замечаний gofmt/go vet, 0 гонок данных, актуальные docs/swagger.*, валидный JS в модулях и HTML-страницах",
                "PASSED (11/11 тестовых пакетов Go с -race); ветка залита в origin/feat/news-aggregator",
            ],
        ],
        [3.8, 4.1, 4.4, 4.0],
    )

    # =========================================================================
    # ЗАКЛЮЧЕНИЕ
    # =========================================================================
    rb.para("Заключение", "Heading 1")
    rb.para(
        "В рамках второго направления контрольной работы № 4 «Модернизация» программный комплекс GoBackendFootball "
        "дополнен полноценным новостным агрегатором Английской Премьер-лиги, объединяющим автоматический "
        "фоновый сбор RSS/Atom-потоков и редакционную публикацию аналитических заметок с непосредственной "
        "контекстной привязкой к карточкам матчей на странице прогнозирования."
    )
    rb.para(
        "Практическим результатом работы на ветке feat/news-aggregator (строго отпочкованной от origin/KR3-CS) "
        "стали версионированная миграция БД 000010_create_news с JSONB и GIN-индексами, фоновый воркер "
        "NewsWorker на стандартной библиотеке Go с доменным фильтром АПЛ, авто-теггером и встроенным офлайн "
        "JSON-сидом, 7 защищённых REST-эндпоинтов с RBAC и транзакционным fail-closed аудитом, перегенерированная "
        "OpenAPI-документация Swagger, страница /news и контекстный блок новостей команд на /predict. "
        "Все компоненты проверены автоматизированными тестами с детектором гонок (-race) и статическим анализом."
    )
    rb.para(
        "Архитектурная совместимость двух направлений КТ № 4 обеспечена заранее: миграция 000010 не конфликтует "
        "с миграцией 000011 ветки Telegram-бота, а метод синхронизации NewsWorker и коллбэк SetOnNewNews "
        "возвращают строго новые вставленные новости АПЛ, что позволяет при финальном слиянии веток подключить "
        "доставку свежих новостей подписчикам Telegram-бота без переработки ядра и схемы базы данных."
    )

    # =========================================================================
    # СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ
    # =========================================================================
    rb.para("Список использованных источников", "Heading 1")
    sources = [
        "[1] ГОСТ Р 7.0.5-2008. Система стандартов по информации, библиотечному и издательскому делу. "
        "Библиографическая ссылка. Общие требования и правила составления. – Введ. 2009-01-01. – "
        "Москва : Стандартинформ, 2008. – 23 с.",
        "[2] The Go Programming Language Standard Library Documentation (encoding/xml, net/http, embed, context) "
        "[Электронный ресурс]. – URL: https://pkg.go.dev/std (дата обращения: 13.12.2026).",
        "[3] RSS 2.0 Specification & RFC 4287: The Atom Syndication Format [Электронный ресурс] / "
        "IETF Network Working Group. – URL: https://datatracker.ietf.org/doc/html/rfc4287 (дата обращения: 13.12.2026).",
        "[4] PostgreSQL 15 Documentation : JSONB Data Type, GIN Indexes and ON CONFLICT Clause "
        "[Электронный ресурс] / The PostgreSQL Global Development Group. – "
        "URL: https://www.postgresql.org/docs/15/datatype-json.html (дата обращения: 13.12.2026).",
        "[5] Swaggo / Swag : Automatically Generate RESTful API Documentation with Swagger 2.0 for Go "
        "[Электронный ресурс]. – URL: https://github.com/swaggo/swag (дата обращения: 13.12.2026).",
        "[6] Фаулер М. Архитектура корпоративных программных приложений : пер. с англ. / М. Фаулер. – "
        "Москва : Вильямс, 2021. – 544 с.",
        "[7] Отчёт по контрольной работе № 1 «Оптимизация модели прогнозирования футбольных матчей и развитие "
        "предматчевой аналитики» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[8] Отчёт по контрольной работе № 2 «Проектирование интеграционного взаимодействия системы прогнозирования "
        "исходов футбольных матчей» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[9] Отчёт по контрольной работе № 3 «Проектирование и реализация системы информационной безопасности "
        "сервиса прогнозирования исходов футбольных матчей» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[10] Исходный код ветки feat/news-aggregator проекта GoBackendFootball "
        "(migrations/000010_create_news.up.sql, internal/model/news.go, internal/repository/news_repository.go, "
        "internal/service/news_worker.go, internal/service/news_service.go, internal/handler/news_handler.go, "
        "frontend/news.html, frontend/predict.html, docs/swagger.json).",
    ]
    for src in sources:
        rb.para(src, "Источники")

    rb.save(OUTPUT_DOCX)
    return OUTPUT_DOCX


if __name__ == "__main__":
    out = build_report()
    print(f"Report generated: {out}")
