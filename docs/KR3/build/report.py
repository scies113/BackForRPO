"""
Генератор отчёта по КТ №3 «Безопасность (СИБ)» строго по ГОСТу
на базе эталонных стилей и титульного листа из docs/KR1/КР1 — Оптимизация модели и предматчевая аналитика.docx.
Запуск: python docs/KR3/build/report.py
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
DIAGRAM_PATH = ROOT / "docs" / "KR3" / "assets" / "sib_architecture.png"
OUTPUT_DOCX = ROOT / "docs" / "KR3" / "Отчет_КТ3_СИБ.docx"

TITLE = (
    "Проектирование и реализация системы информационной безопасности\n"
    "сервиса прогнозирования исходов футбольных матчей"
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
        steps = configure_style(self.doc, "Шаг анализа", align=WD_ALIGN_PARAGRAPH.JUSTIFY, after=6)
        steps.paragraph_format.left_indent = Cm(0.65)
        steps.paragraph_format.first_line_indent = Cm(-0.65)
        steps.paragraph_format.tab_stops.add_tab_stop(Cm(0.65))

    def _clean_reference_body(self) -> None:
        # Оставляем Table[0] — шапку МИНОБРНАУКИ РОССИИ / РТУ МИРЭА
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

        # Удаляем все старые таблицы (кроме Table[0]) и все параграфы тела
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
        r_mark = p.add_run("– ")
        r_lead = p.add_run(lead)
        r_lead.bold = True
        p.add_run(body)

    def add_title_page(self) -> None:
        self.para("КОНТРОЛЬНАЯ РАБОТА № 3", "Title", before=43)
        self.para("по дисциплине «Создание программного обеспечения»", "Титульный лист", after=17)
        self.para(TITLE, "Титульный лист", bold=True)

        p = self.para("Выполнили студенты ЭФБО‑12‑24", "Подписи на титульном листе", before=37, left_indent_cm=7.5)
        for student in ("Золотов М. Д.", "Побереев М. С.", "Панчева А. А.", "Цепелев А. М."):
            self.para(student, "Подписи на титульном листе", left_indent_cm=7.5)

        self.para("Проверил ", "Подписи на титульном листе", before=12, left_indent_cm=7.5)
        self.para("Щербаков Кирилл Владимирович", "Подписи на титульном листе", left_indent_cm=7.5)
        self.para("Москва\n2026", "Титульный лист", before=37)

    def add_table(self, caption: str, headers: list[str], rows: list[list[str]], widths_cm: list[float], center_cols: set[int] | None = None) -> None:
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
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER if (r_idx == 0 and c_idx in center_cols) or (r_idx > 0 and c_idx in center_cols) else WD_ALIGN_PARAGRAPH.LEFT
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

        # Небольшой отступ после таблицы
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
        set_run_font(run.font, run._element.get_or_add_rPr(), name="Consolas", size_pt=8.8)

        self.para("", "Normal", before=0, after=3)

    def add_figure(self, image_path: Path, caption: str, width_cm: float = 16.3) -> None:
        p_img = self.para("", "Normal", before=6, after=4, align=WD_ALIGN_PARAGRAPH.CENTER, keep_with_next=True)
        p_img.paragraph_format.first_line_indent = Cm(0)
        p_img.add_run().add_picture(str(image_path), width=Cm(width_cm))

        p_cap = self.para(caption, "Normal", before=0, after=8, align=WD_ALIGN_PARAGRAPH.CENTER)
        p_cap.paragraph_format.first_line_indent = Cm(0)

    def save(self, out_path: Path) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.core_properties.title = "Проектирование и реализация СИБ сервиса GoBackendFootball"
        self.doc.core_properties.subject = "Контрольная работа № 3 по дисциплине «Создание программного обеспечения»"
        self.doc.core_properties.author = "Золотов М. Д., Побереев М. С., Панчева А. А., Цепелев А. М."
        self.doc.core_properties.last_modified_by = ""
        self.doc.core_properties.keywords = "GoBackendFootball, СИБ, информационная безопасность, FastAPI, ML v3, Defense in Depth"
        self.doc.save(str(out_path))


def build_report() -> Path:
    rb = ReportBuilder(REFERENCE_DOCX)
    rb.add_title_page()

    # =========================================================================
    # ВВЕДЕНИЕ
    # =========================================================================
    rb.para("Введение", "Heading 1", page_break=True)
    rb.para(
        "На предыдущих этапах развития программного комплекса GoBackendFootball была выполнена оптимизация "
        "серверного ядра и прогностической модели ML v3 (контрольная работа № 1) [10], а также спроектирована "
        "архитектура гибридного интеграционного взаимодействия с внешними поставщиками спортивных и метеоданных, "
        "букмекерскими компаниями и спортивными медиа-платформами (контрольная работа № 2) [11]. Переход от локального "
        "исследовательского прототипа к распределённому B2B-сервису прогнозирования исходов футбольных матчей "
        "принципиально меняет профиль угроз: программные интерфейсы становятся доступными из внешних сетей, "
        "а выходные вероятности начинают использоваться в финансовых и риск-процессах контрагентов."
    )
    rb.para(
        "Для сервисов машинного обучения (ML API) критическую актуальность приобретают специфические классы атак, "
        "выходящие за рамки классической защиты веб-приложений: извлечение логики и границ решений модели через "
        "массовый перебор запросов (Model Extraction), отравление входного вектора признаков физически невозможными "
        "или противоречивыми значениями (Data Poisoning / Input Manipulation), несанкционированный вызов внутренних "
        "эндпоинтов инференса в обход оркестратора, а также компрометация исходящих уведомлений (Webhook Spoofing)."
    )
    rb.para(
        "Целью настоящей работы (контрольная работа № 3 — «Безопасность (СИБ)») является проведение аудита "
        "информационной безопасности кодовой базы GoBackendFootball, формирование модели угроз, практическая "
        "реализация базового неразрушающего прикладного эшелона защиты в сервисе инференса (Python FastAPI) и "
        "Go-клиенте, а также проектирование криптографических и сетевых механизмов промышленного B2B-контура."
    )
    rb.para("Для достижения поставленной цели решены следующие задачи:")
    rb.bullet("Задача 1: ", "выполнен аудит защищённости существующего кода Go-бэкенда и Python ML-сервиса с фиксацией сильных сторон и уязвимостей прототипа;")
    rb.bullet("Задача 2: ", "построена модель нарушителя и матрица актуальных угроз на базе методики ФСТЭК России и стандарта OWASP API Security Top 10 (2023);")
    rb.bullet("Задача 3: ", "спроектирована архитектура эшелонированной защиты (Defense in Depth), связывающая локальный прикладной контур и промышленный B2B-шлюз из КТ № 2;")
    rb.bullet("Задача 4: ", "реализован и подключён изолированный модуль безопасности ml_model/security.py (X-API-Key, Rate Limiting, аудит) и строгая валидация признаков в ml_model/app.py с поддержкой ключа в Go-клиенте;")
    rb.bullet("Задача 5: ", "проведена автоматизированная верификация механизмов СИБ через FastAPI TestClient и модульные тесты Go, а также спроектированы меры криптографической защиты промышленного контура.")

    # =========================================================================
    # РАЗДЕЛ 1. АУДИТ И МОДЕЛЬ УГРОЗ
    # =========================================================================
    rb.para("1 Аудит текущего состояния и модель угроз информационной безопасности", "Heading 1")
    rb.para("1.1 Объект защиты и результаты аудита базового контура", "Heading 2")
    rb.para(
        "Объектом защиты является двухуровневый программный комплекс GoBackendFootball, включающий серверное ядро "
        "на языке Go 1.25 (пакеты cmd/api, internal/handler, internal/service, internal/repository, internal/middleware, "
        "internal/ml) и микросервис машинного обучения на Python 3.11 / FastAPI (каталог ml_model: app.py, "
        "v3_runtime.py). К критическим защищаемым активам системы относятся:"
    )
    rb.bullet("Интеллектуальная собственность ML-ядра: ", "обученные ансамблевые модели V3-B (230 признаков) и V3-C (312 признаков), витрина командных профилей v3_state_store.pkl и алгоритмы расчёта признаков в v3_runtime.py;")
    rb.bullet("Целостность входных признаков: ", "стартовые составы (до 11 игроков), списки травмированных и дисквалифицированных, рейтинги Elo/xG-Elo, погодные параметры и рыночные метрики FPL;")
    rb.bullet("Достоверность и неотказуемость результатов: ", "калиброванные вероятности исходов [P(A), P(D), P(H)] и метаданные версии модели, передаваемые партнёрам;")
    rb.bullet("Идентификационные и аудиторские данные: ", "учётные записи пользователей, сессии JWT в PostgreSQL 15, секреты конфигурации (.env) и журналы аудита.")

    rb.para(
        "Анализ исходного кода выявил сформированный первый (базовый) эшелон защиты. В Go-оркестраторе уже "
        "реализованы fail-fast валидация конфигурации из переменных окружения (internal/config/config.go: контроль "
        "длины JWT_SECRET ≥ 32 символов, запрет небезопасного флага COOKIE_SECURE=false в production), аутентификация "
        "на базе JWT HS256 с идентификатором сессии jti и отзывом токена при выходе, ролевая модель RBAC, "
        "ограничитель частоты Token Bucket на 50 000 ключей, строгий CORS allowlist без wildcard «*» в production, "
        "защитные заголовки HTTP (X-Frame-Options: DENY, X-Content-Type-Options: nosniff, CSP, NoCache), "
        "ограничение размера тела запроса (1 МБ), параметризованные ORM-запросы без сырого SQL и транзакционный "
        "аудит в PostgreSQL (TxManager, fail-closed). В HTTP-клиенте Go (internal/ml/client.go) ответ ML-модели "
        "дополнительно проверяется на конечность чисел, диапазон [0; 1], сумму вероятностей в интервале [0,95; 1,05] "
        "и максимальный размер тела ответа 64 КиБ."
    )
    rb.para(
        "Непосредственно в Python ML-сервисе (ml_model/app.py) к сильным сторонам базового кода относятся "
        "использование типизированных контрактов Pydantic (MatchRequest, AnalysisRequest, MatchResponse), "
        "контролируемая обработка исключений ValueError с возвратом HTTP 400/404/500 без утечки трассировки стека, "
        "отсутствие динамического выполнения кода (eval, exec) и сырых SQL-запросов, а также встроенные ограничения "
        "диапазонов для сценарного эндпоинта POST /analysis/compare (11 идентификаторов игроков, температура, осадки)."
    )
    rb.para(
        "Вместе с тем аудит прототипа ML-сервиса обнаружил пять существенных уязвимостей, препятствующих безопасному "
        "переходу к интеграционному контуру КТ № 2:"
    )
    rb.bullet("Отсутствие аутентификации на ML API: ", "все маршруты ml_model/app.py (/predict, /teams, /teams/{name}/profile, /analysis/lineups, /analysis/compare) открыты без проверки API-ключа, при том что в docker-compose.yml порт 8000 проброшен на хост;")
    rb.bullet("Отсутствие защиты от парсинга и DoS в FastAPI: ", "ограничитель RateLimiter существовал только на стороне Go-шлюза, что позволяло злоумышленнику при прямом обращении к ML-порту выполнять неограниченный перебор признаков для извлечения модели;")
    rb.bullet("Недостаточная валидация основной схемы MatchRequest: ", "эндпоинт POST /predict принимал неограниченные значения float и list[str] — допускались температуры -999 °C, значения NaN/Inf, нереалистичные Elo, невалидные схемы и длинные списки игроков, создающие риск Data Poisoning и деградации CPU;")
    rb.bullet("Отсутствие собственного журнала безопасности ML-сервиса: ", "FastAPI ограничивался одиночным выводом print() при запуске, не фиксируя попытки неавторизованного доступа, блокировки и аномальные запросы;")
    rb.bullet("Десериализация pickle в рабочем приложении: ", "файлы v3_model_b.pkl и v3_model_c.pkl загружаются в app.py через pickle.load без проверки контрольной суммы SHA-256 (в отличие от прототипа ml_model/team_api.py, уже переведённого на нативный формат XGBoost .ubj и манифест model_meta.json).")

    rb.para("1.2 Модель нарушителя и актуальные угрозы", "Heading 2")
    rb.para(
        "С опорой на Методику оценки угроз безопасности информации ФСТЭК России [2] и классификацию OWASP API "
        "Security Top 10 (2023) [4] в контуре сервиса выделяются три категории нарушителей: внешний неавторизованный "
        "нарушитель с низким/базовым потенциалом (автоматизированные сканеры и парсеры в сети), внешний авторизованный "
        "нарушитель (недобросовестный партнёр-потребитель B2B API, пытающийся превысить квоту или восстановить модель), "
        "а также скомпрометированный внешний поставщик данных, передающий искажённые фичи. В таблице 1 систематизированы "
        "ключевые угрозы и меры их нейтрализации в разрезе прототипа и промышленного контура."
    )

    rb.add_table(
        "Таблица 1 - Сводная матрица угроз информационной безопасности и мер противодействия",
        ["Угроза", "Категория\n(OWASP / ФСТЭК)", "Потенциальный ущерб", "Мера нейтрализации\n(Прототип / Пром. контур)"],
        [
            [
                "Прямой вызов ML API в обход шлюза (НСД к /predict и /teams)",
                "OWASP API2:2023 (Broken Authentication);\nУБИ ФСТЭК (НСД к API)",
                "Бесплатная эксплуатация вычислительных ресурсов, доступ к внутренним профилям игроков и рейтингу Elo",
                "Прототип: заголовок X-API-Key и constant-time сверка.\nПром: mTLS, IP allowlist, хэши ключей SHA-256 в Vault"
            ],
            [
                "Кража ML-модели через массовый парсинг прогнозов (Model Extraction)",
                "OWASP API4:2023 (Unrestricted Resource Consumption);\nAutomated Threats",
                "Обучение суррогатной модели конкурента по парам вход-выход, утрата интеллектуальной собственности, DoS",
                "Прототип: InMemoryRateLimiter (30 req/min на IP+ключ, HTTP 429).\nПром: распределённый Redis-лимитер, квоты B2B-тарифов"
            ],
            [
                "Отравление и подмена входных признаков (Data Poisoning / Injection)",
                "OWASP API8:2023;\nНарушение целостности входных данных",
                "Смещение вероятностей 1X2 (неверные коэффициенты букмекера), падение инференса на NaN/Inf, Log Injection",
                "Прототип: Pydantic v2 Sanity Checks (temp [-60;60], Elo [500;3000], allow_inf_nan=False), очистка CR/LF.\nПром: подпись и сверка схем от провайдеров"
            ],
            [
                "Перехват и подмена прогнозов при доставке партнёрам (MITM / Webhook Spoofing)",
                "OWASP API10:2023;\nПерехват и модификация трафика",
                "Подмена коэффициентов на стороне букмекера, финансовый ущерб, атака повторного воспроизведения (replay)",
                "Прототип: изоляция во внутренней Docker-сети, проверка суммы [0,95;1,05] в Go.\nПром: принудительный TLS 1.3 и подпись HMAC-SHA256 (ts ± 300 с)"
            ],
        ],
        [3.9, 3.5, 4.1, 4.8],
    )

    # =========================================================================
    # РАЗДЕЛ 2. АРХИТЕКТУРА СИБ
    # =========================================================================
    rb.para("2 Архитектура системы информационной безопасности", "Heading 1")
    rb.para(
        "В основу построения СИБ заложена концепция эшелонированной защиты (Defense in Depth) [1, 9], при которой "
        "компрометация или отказ одного рубежа не приводят к отказу всей системы защиты. Архитектура логически "
        "согласована со схемой гибридного интеграционного взаимодействия из отчёта КТ № 2 [11] и разделена на два "
        "взаимосвязанных уровня: практически реализованный прикладной контур прототипа (Python FastAPI + Go-клиент) "
        "и спроектированный криптографический контур промышленного B2B-взаимодействия."
    )
    rb.para(
        "На уровне прикладного контура прототипа каждый входящий HTTP-запрос (за исключением служебной пробы "
        "GET /health, необходимой для Docker HEALTHCHECK без передачи секретов) последовательно проходит четыре "
        "контрольных эшелона: проверку аутентификационного заголовка X-API-Key (отказ HTTP 403 при несовпадении), "
        "проверку квоты частоты обращений в InMemoryRateLimiter (отказ HTTP 429 с заголовком Retry-After), "
        "санитизацию и доменную валидацию признаков в схемах Pydantic v2 (отказ HTTP 422 при выходе за физические "
        "границы) и, наконец, изолированное вычисление вероятностей в ядре v3_runtime.py с установкой защитных "
        "HTTP-заголовков. Результат обработки каждого запроса независимо от исхода (200, 403, 422, 429) "
        "фиксируется подсистемой SecurityAuditLogger в файле security_audit.log."
    )
    rb.para(
        "Внешний промышленный B2B-контур (рисунок 1, левый блок) надстраивает над этим ядром граничный терминатор "
        "Caddy с принудительным TLS 1.3 и опциональной двусторонней аутентификацией mTLS для букмекерских платформ, "
        "Go API Gateway с JWT/RBAC и fail-closed аудитом в PostgreSQL 15, диспетчер исходящих вебхуков с подписью "
        "HMAC-SHA256, а также централизованное хранилище секретов HashiCorp Vault."
    )

    rb.add_figure(
        DIAGRAM_PATH,
        "Рисунок 1 - Архитектура системы информационной безопасности (Defense in Depth) платформы GoBackendFootball",
        width_cm=16.3,
    )

    # =========================================================================
    # РАЗДЕЛ 3. ПРАКТИЧЕСКАЯ РЕАЛИЗАЦИЯ
    # =========================================================================
    rb.para("3 Практическая реализация базовых механизмов защиты в программном коде", "Heading 1")
    rb.para("3.1 Изолированный модуль безопасности ml_model/security.py и интеграция с Go", "Heading 2")
    rb.para(
        "Для внедрения СИБ без нарушения архитектуры ML-модели создан изолированный модуль ml_model/security.py, "
        "подключаемый к экземпляру FastAPI одной функцией install_security(app). Все параметры считываются из "
        "переменных окружения через SecurityConfig.from_env() со значениями по умолчанию для немедленного запуска "
        "локального стенда: ML_API_KEY (дефолт dev-ml-api-key-local, поддержка списка ключей ML_API_KEYS для "
        "бесшовной ротации), ML_RATE_LIMIT_REQUESTS (30 запросов), ML_RATE_LIMIT_WINDOW_SEC (60 секунд) и "
        "ML_AUDIT_LOG_PATH (файл security_audit.log). Для исключения атак по сторонним каналам времени (timing attacks) "
        "сравнение заголовка X-API-Key выполняется функцией hmac.compare_digest()."
    )
    rb.para(
        "Защита от автоматизированного парсинга и извлечения модели (Anti-Extraction) построена на классе "
        "InMemoryRateLimiter, реализующем алгоритм скользящего окна (Sliding Window) на базе collections.deque и "
        "монотонных часов time.monotonic() под защитой мьютекса threading.Lock. В качестве ключа учёта используется "
        "комбинация IP-адреса и необратимого отпечатка ключа (client_ip:key_id), а размер карты ограничен 10 000 "
        "клиентами с периодической очисткой устаревших записей. При превышении порога 30 запросов в минуту "
        "возвращается HTTP 429 Too Many Requests и корректный заголовок Retry-After."
    )
    rb.para(
        "Подсистема аудита SecurityAuditLogger записывает события в формате JSON Lines (одна JSON-строка на событие), "
        "фиксируя метку времени UTC, код события (отказ аутентификации AUTH_FAILED, превышение лимита "
        "RATE_LIMIT_EXCEEDED, ошибка валидации VALIDATION_FAILED и успешный запрос REQUEST_PROCESSED), "
        "IP-адрес клиента, HTTP-метод, маршрут, статус ответа и длительность обработки. Секретный ключ "
        "никогда не попадает в журнал: вместо него сохраняется 12-символьный префикс SHA-256 (key_fingerprint), "
        "а все строковые значения очищаются от символов CR/LF регулярным выражением для защиты от Log Injection. "
        "Одновременно в Go-бэкенде (internal/config/config.go и internal/ml/client.go), файле .env.example и "
        "docker-compose.yml добавлена передача параметра ML_API_KEY в заголовке X-API-Key, что сохранило полную "
        "работоспособность связки Go → Python ML."
    )

    rb.add_listing(
        "Листинг 1 - Фрагмент модуля ml_model/security.py (проверка X-API-Key, Rate Limiting и аудит)",
        """def verify_api_key(provided_key: Optional[str], valid_keys: Iterable[str]) -> bool:
    if not provided_key:
        return False
    matched = False
    for expected in valid_keys:
        if expected and hmac.compare_digest(provided_key, expected):
            matched = True
    return matched

@app.middleware("http")
async def sib_security_middleware(request: Request, call_next):
    started = time.perf_counter()
    path, method, client_ip = request.url.path, request.method, extract_client_ip(request)
    if path in cfg.exempt_paths:  # /health для Docker HEALTHCHECK
        response = await call_next(request)
        _apply_security_headers(response.headers)
        return response

    raw_key = request.headers.get(API_KEY_HEADER)
    if not verify_api_key(raw_key, cfg.api_keys):
        audit.log_event(
            event="AUTH_FAILED", client_ip=client_ip,
            client_id="anonymous" if not raw_key else "invalid_key",
            method=method, endpoint=path, status_code=403,
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail="missing_or_invalid_api_key",
        )
        return JSONResponse(status_code=403, content={"detail": "Доступ запрещён..."})

    client_id = key_fingerprint(raw_key)
    allowed, retry_after = limiter.allow(f"{client_ip}:{client_id}")
    if not allowed:
        audit.log_event(
            event="RATE_LIMIT_EXCEEDED", client_ip=client_ip, client_id=client_id,
            method=method, endpoint=path, status_code=429, detail=f"retry_after={retry_after}s",
        )
        return JSONResponse(status_code=429, headers={"Retry-After": str(retry_after)}, ...)""",
    )

    rb.para("3.2 Защита от отравления данных (Data Validation / Sanity Checks)", "Heading 2")
    rb.para(
        "В схеме MatchRequest (ml_model/app.py) внедрена строгая проверка всех числовых, строковых и списочных "
        "признаков на уровне Pydantic v2 до попадания в v3_runtime.py. В частности, установлен параметр "
        "allow_inf_nan=False для всех вещественных полей, заданы физические границы метеоданных "
        "(weather_temp_c ∈ [−60; 60] °C, weather_precip_mm ∈ [0; 200] мм, weather_wind_kmh ∈ [0; 250] км/ч, "
        "weather_humidity_pct ∈ [0; 100]%), доменные границы рейтингов Elo ([500; 3000]), тура (1..38), "
        "долей FPL ([0; 1]), ограничены длины списков стартового состава (≤ 11) и травм (≤ 26) с запретом "
        "дубликатов, проверена корректность тактической схемы (сумма цифр полевых игроков равна 10) и согласованность "
        "матча (запрет совпадения команд и пересечения одного игрока в XI и списке травмированных)."
    )

    rb.add_listing(
        "Листинг 2 - Ограничение физических и доменных границ признаков в MatchRequest (ml_model/app.py)",
        """class MatchRequest(BaseModel):
    home_team: str = Field(..., min_length=1, max_length=100)
    away_team: str = Field(..., min_length=1, max_length=100)
    mode: Optional[Literal["auto", "v3_b", "v3_c"]] = Field(default="auto")
    home_elo: Optional[float] = Field(default=None, ge=500.0, le=3000.0, allow_inf_nan=False)
    away_elo: Optional[float] = Field(default=None, ge=500.0, le=3000.0, allow_inf_nan=False)
    home_formation: Optional[str] = Field(default=None, max_length=16)
    home_xi: Optional[List[str]] = Field(default=None, max_length=11)
    home_injured: Optional[List[str]] = Field(default=None, max_length=26)
    weather_temp_c: Optional[float] = Field(default=None, ge=-60.0, le=60.0, allow_inf_nan=False)
    weather_precip_mm: Optional[float] = Field(default=None, ge=0.0, le=200.0, allow_inf_nan=False)
    weather_wind_kmh: Optional[float] = Field(default=None, ge=0.0, le=250.0, allow_inf_nan=False)
    weather_humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_match_consistency(self) -> "MatchRequest":
        if self.home_team.casefold() == self.away_team.casefold():
            raise ValueError("Домашняя и гостевая команды не могут совпадать")
        for side in ("home", "away"):
            xi = getattr(self, f"{side}_xi") or []
            injured = getattr(self, f"{side}_injured") or []
            if {p.casefold() for p in xi} & {p.casefold() for p in injured}:
                raise ValueError(f"Игрок не может быть одновременно в XI и в списке травм ({side})")
        return self""",
    )

    rb.add_listing(
        "Листинг 3 - Реальные записи журнала безопасности security_audit.log при прогоне проверок",
        """{"timestamp": "2026-12-06T12:46:01.510751+00:00", "event": "AUTH_FAILED", "client_ip": "testclient", "client_id": "anonymous", "method": "POST", "endpoint": "/predict", "status_code": 403, "duration_ms": 0.12, "detail": "missing_or_invalid_api_key"}
{"timestamp": "2026-12-06T12:46:01.526955+00:00", "event": "REQUEST_PROCESSED", "client_ip": "testclient", "client_id": "key:5f1f9d2aeeb8", "method": "POST", "endpoint": "/predict", "status_code": 200, "duration_ms": 7.12}
{"timestamp": "2026-12-06T12:46:01.537858+00:00", "event": "VALIDATION_FAILED", "client_ip": "testclient", "client_id": "key:5f1f9d2aeeb8", "method": "POST", "endpoint": "/predict", "status_code": 422, "duration_ms": 2.45}
{"timestamp": "2026-12-06T12:46:01.558884+00:00", "event": "RATE_LIMIT_EXCEEDED", "client_ip": "testclient", "client_id": "key:5f1f9d2aeeb8", "method": "GET", "endpoint": "/teams", "status_code": 429, "duration_ms": 0.09, "detail": "retry_after=60s"}""",
    )

    rb.para("3.3 Результаты функционального тестирования безопасности", "Heading 2")
    rb.para(
        "Для проверки реализованного контура СИБ разработан набор автоматизированных тестов ml_model/test_security.py "
        "на базе pytest и FastAPI TestClient, использующий реальную витрину команд v3_state_store.pkl и расчёт "
        "признаков v3_runtime.py. Все 14 тест-кейсов пройдены успешно за 6,64 с (Python 3.14.2). Дополнительно "
        "выполнены регрессионные модульные тесты Go (пакеты internal/config и internal/ml, включая проверку передачи "
        "заголовка X-API-Key из HTTPClient) и статический анализ go vet ./... — замечаний не выявлено. Сводка "
        "тестовых сценариев безопасности приведена в таблице 2."
    )

    rb.add_table(
        "Таблица 2 - Результаты функционального тестирования механизмов СИБ (ml_model/test_security.py)",
        ["Тест-сценарий", "Входные условия запроса", "Ожидаемый код\nответа", "Фактический результат и запись аудита"],
        [
            [
                "Служебная проба здоровья",
                "GET /health без заголовка X-API-Key",
                "200 OK",
                "PASSED; статус ok, выставлены заголовки nosniff и DENY"
            ],
            [
                "Запрос без API-ключа или с неверным ключом",
                "POST /predict (без X-API-Key или с ключом wrong-secret-key); GET /teams",
                "403 Forbidden",
                "PASSED (3 проверки); событие AUTH_FAILED в логе, секрет не записан"
            ],
            [
                "Штатный инференс V3-B, V3-C и сценарный анализ",
                "POST /predict (V3-B и V3-C с погодой/схемой), GET /teams, /analysis/* с валидным X-API-Key",
                "200 OK",
                "PASSED; вероятности в сумме = 1,0, событие REQUEST_PROCESSED (key:SHA256[:12])"
            ],
            [
                "Защита от отравления данных (Data Poisoning)",
                "9 кейсов: temp -75 / +65 °C, влажность 120%, Elo 9999, схема 5-5-5, |XI|=12, дубль команд, пересечение XI и травм",
                "422 Unprocessable\nEntity",
                "PASSED (9/9 параметризованных кейсов); событие VALIDATION_FAILED в журнале"
            ],
            [
                "Превышение частоты запросов (Anti-Extraction)",
                "Серия из 31 последовательного запроса GET /teams с валидным ключом в одном окне 60 с",
                "429 Too Many\nRequests",
                "PASSED; первые 30 -> 200 OK, 31-й -> 429 с Retry-After; событие: RATE_LIMIT_EXCEEDED"
            ],
            [
                "Защита от Log Injection",
                "Передача управляющих символов \\r\\n в строковых полях журнала",
                "Очистка строки",
                "PASSED; символы перевода строки удалены функцией sanitize_log_value"
            ],
        ],
        [3.8, 4.6, 2.8, 5.1],
        center_cols={2},
    )

    # =========================================================================
    # РАЗДЕЛ 4. ПРОЕКТИРОВАНИЕ ПРОМЫШЛЕННОГО B2B-КОНТУРА
    # =========================================================================
    rb.para("4 Проектирование криптографической и сетевой защиты для промышленного B2B-контура", "Heading 1")
    rb.para(
        "При масштабировании системы в соответствии с архитектурой КТ № 2 для подключения внешних букмекерских "
        "платформ и поставщиков данных прикладного контура прототипа недостаточно: открытый HTTP-трафик и хранение "
        "ключей в переменных окружения не отвечают требованиям промышленной эксплуатации и стандарта "
        "ГОСТ Р 57580.1-2017 [1]. Целевой B2B-контур предусматривает четыре взаимосвязанных уровня усиления."
    )
    rb.para(
        "Во-первых, весь межсетевой трафик терминируется на граничном обратном прокси (Caddy / Nginx) с принудительным "
        "использованием протокола TLS 1.3 (RFC 8446) [5], отключением устаревших версий TLS 1.0–1.2, передачей "
        "заголовка Strict-Transport-Security (HSTS) и фильтрацией входящих подключений букмекерских шлюзов по "
        "списку доверенных адресов (IP allowlist) с опциональной двусторонней аутентификацией по клиентским "
        "сертификатам (mTLS). Сервис Python FastAPI при этом изолируется во внутренней сети Docker без публикации "
        "порта 8000 на внешний сетевой интерфейс хоста."
    )
    rb.para(
        "Во-вторых, целостность, подлинность и неотказуемость исходящих webhook-уведомлений с вероятностями 1X2 "
        "обеспечиваются криптографической подписью по алгоритму HMAC-SHA256 (RFC 2104) [6]. Перед отправкой "
        "Webhook Dispatcher вычисляет MAC-код от конкатенации временной метки Unix и сырого JSON-тела "
        "(timestamp + '.' + raw_body) с использованием индивидуального секрета партнёра и передаёт значение в "
        "заголовке X-Webhook-Signature. Принимающая риск-система букмекера выполняет проверку подписи за постоянное "
        "время и отклоняет сообщения, чей возраст превышает ±300 секунд (защита от replay-атак), используя "
        "X-Idempotency-Key для безопасной дедупликации."
    )
    rb.para(
        "В-третьих, ролевая модель доступа (RBAC) расширяется сервисными B2B-ролями (b2b_bookmaker, b2b_media) "
        "с разграничением эндпоинтов и тарифных квот, причём в базе данных хранятся только криптографические хэши "
        "API-ключей (SHA-256) с поддержкой плановой ротации через одновременное действие старого и нового ключа "
        "в переходном окне. Централизованное управление ключами API, TLS-сертификатами, секретами HMAC и "
        "динамическими учётными записями PostgreSQL выносится в HashiCorp Vault (движки KV v2, PKI и Database) [8], "
        "что полностью исключает хранение боевых секретов в .env-файлах и переменных Docker Compose."
    )
    rb.para(
        "В-четвёртых, для устранения риска подмены ML-артефактов при деплое целевая схема переводит загрузку "
        "моделей в app.py на нативный бинарный формат XGBoost (.ubj) и JSON-описания весов с обязательной проверкой "
        "контрольных сумм SHA-256 из манифеста model_meta.json (механизм уже апробирован в модуле ml_model/team_api.py). "
        "Сопоставление реализованного контура прототипа и проектируемого промышленного контура приведено в таблице 3."
    )

    rb.add_table(
        "Таблица 3 - Сравнение реализованного контура прототипа и проектируемого B2B-контура",
        ["Механизм безопасности", "Реализовано в прототипе (КТ № 3)", "Целевой промышленный B2B-контур"],
        [
            [
                "Защита канала и сетевая изоляция",
                "Локальный HTTP; CORS allowlist; защитные заголовки nosniff/DENY/no-store",
                "Принудительный TLS 1.3 (RFC 8446), HSTS, mTLS и IP allowlist на шлюзе Caddy; порт ML закрыт извне"
            ],
            [
                "Аутентификация и авторизация",
                "Заголовок X-API-Key (constant-time сверка) в ML API + JWT (HS256, jti) и RBAC в Go-ядре",
                "Хранение SHA-256 хэшей B2B-ключей, роли b2b_bookmaker / b2b_media, плановая ротация без простоя"
            ],
            [
                "Защита от парсинга (Rate Limiting)",
                "In-memory Sliding Window (30 req/min на IP+ключ) в ML + Token Bucket (50 000 ключей) в Go",
                "Распределённый кластерный Rate Limiter на базе Redis + дифференцированные SLA-квоты по партнёрам"
            ],
            [
                "Целостность данных и вебхуков",
                "Строгая валидация Pydantic v2 (allow_inf_nan=False, границы фич), проверка суммы P в Go",
                "Подпись исходящих вебхуков HMAC-SHA256 (ts ± 300 с), X-Idempotency-Key, загрузка моделей .ubj + SHA-256"
            ],
            [
                "Управление секретами и аудит",
                "Переменные окружения (.env), журнал security_audit.log (JSONL) + таблица audit_logs (PostgreSQL)",
                "HashiCorp Vault (KV v2, PKI, динамические секреты БД), централизованный сбор логов и алертинг Prometheus/Grafana"
            ],
        ],
        [3.8, 6.0, 6.5],
    )

    # =========================================================================
    # ЗАКЛЮЧЕНИЕ
    # =========================================================================
    rb.para("Заключение", "Heading 1")
    rb.para(
        "В ходе выполнения контрольной точки № 3 «Безопасность (СИБ)» проведён комплексный аудит кодовой базы "
        "проекта GoBackendFootball, построена модель угроз с опорой на методику ФСТЭК России и OWASP API Security "
        "Top 10 (2023), а также реализован и протестирован базовый прикладной эшелон защиты ML-сервиса без "
        "нарушения существующей логики инференса и контрактов Go-оркестратора."
    )
    rb.para(
        "Практическим результатом работы стал изолированный модуль ml_model/security.py, обеспечивающий "
        "аутентификацию по заголовку X-API-Key, защиту от парсинга модели на базе скользящего окна (30 запросов "
        "в минуту), защиту от отравления данных на уровне схем Pydantic v2 в ml_model/app.py и структурированное "
        "журналирование событий безопасности в файл security_audit.log без утечки секретов. Сквозная интеграция "
        "подтверждена передачей ключа из Go-клиента (internal/ml/client.go), успешным прохождением 14 автоматических "
        "тестов безопасности на FastAPI TestClient и прохождением модульных тестов и статического анализа Go."
    )
    rb.para(
        "К остаточным рискам текущего локального прототипа относятся хранение счётчиков Rate Limiting в памяти "
        "одного процесса Python (требует переноса в Redis при горизонтальном масштабировании), использование формата "
        "pickle в рабочем сервисе app.py до полного перехода на .ubj с проверкой SHA-256, а также необходимость "
        "терминации TLS 1.3 и подключения HashiCorp Vault на этапе промышленного развёртывания. Спроектированная "
        "эшелонированная архитектура (Defense in Depth) полностью готова к внедрению на этапе промышленного "
        "деплоя и масштабированию B2B-интеграции КТ № 2."
    )

    # =========================================================================
    # СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ (ГОСТ Р 7.0.5-2008)
    # =========================================================================
    rb.para("Список использованных источников", "Heading 1")
    sources = [
        "[1] ГОСТ Р 57580.1-2017. Безопасность финансовых (банковских) операций. Защита информации финансовых организаций. Базовый состав организационных и технических мер. – Введ. 2018-01-01. – Москва : Стандартинформ, 2017. – 64 с.",
        "[2] Методика оценки угроз безопасности информации : методический документ [Электронный ресурс] / ФСТЭК России ; утв. 05.02.2021. – URL: https://fstec.ru/tekhnicheskaya-zashchita-informatsii/dokumenty/114-spetsialnye-normativnye-dokumenty/2170-metodika-otsenki-ugroz-bezopasnosti-informatsii-ot-5-fevralya-2021-g (дата обращения: 06.12.2026).",
        "[3] ГОСТ Р 7.0.5-2008. Система стандартов по информации, библиотечному и издательскому делу. Библиографическая ссылка. Общие требования и правила составления. – Введ. 2009-01-01. – Москва : Стандартинформ, 2008. – 23 с.",
        "[4] OWASP API Security Top 10 – 2023 [Электронный ресурс] / OWASP Foundation. – URL: https://owasp.org/API-Security/editions/2023/en/0x11-t10/ (дата обращения: 06.12.2026).",
        "[5] RFC 8446. The Transport Layer Security (TLS) Protocol Version 1.3 [Электронный ресурс] / E. Rescorla ; IETF. – 2018. – URL: https://datatracker.ietf.org/doc/html/rfc8446 (дата обращения: 06.12.2026).",
        "[6] RFC 2104. HMAC: Keyed-Hashing for Message Authentication [Электронный ресурс] / H. Krawczyk, M. Bellare, R. Canetti ; IETF. – 1997. – URL: https://datatracker.ietf.org/doc/html/rfc2104 (дата обращения: 06.12.2026).",
        "[7] FastAPI & Pydantic v2 Security and Validation Documentation [Электронный ресурс]. – URL: https://fastapi.tiangolo.com/tutorial/security/ (дата обращения: 06.12.2026).",
        "[8] HashiCorp Vault Documentation : Secrets Management and PKI [Электронный ресурс]. – URL: https://developer.hashicorp.com/vault/docs (дата обращения: 06.12.2026).",
        "[9] Олифер В. Г. Компьютерные сети. Принципы, технологии, протоколы : учебник для вузов / В. Г. Олифер, Н. А. Олифер. – 6-е изд. – Санкт-Петербург : Питер, 2022. – 1008 с.",
        "[10] Отчёт по контрольной работе № 1 «Оптимизация модели прогнозирования футбольных матчей и развитие предматчевой аналитики» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[11] Отчёт по контрольной работе № 2 «Проектирование интеграционного взаимодействия системы прогнозирования исходов футбольных матчей» : проект GoBackendFootball. – Москва : РТУ МИРЭА, 2026.",
        "[12] Исходный код проекта GoBackendFootball : модули безопасности и ядра (ml_model/security.py, ml_model/app.py, ml_model/v3_runtime.py, ml_model/test_security.py, internal/ml/client.go, internal/config/config.go, internal/middleware/ratelimit.go).",
    ]
    for s in sources:
        rb.para(s, "Источники")

    rb.save(OUTPUT_DOCX)
    return OUTPUT_DOCX


if __name__ == "__main__":
    path = build_report()
    print("Generated:", path)
