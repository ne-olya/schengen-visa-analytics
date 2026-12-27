"""Веб-интерфейс «Визави» — аналитика по шенгенским визам.

Запуск из корня репозитория:
    streamlit run ui/app.py
"""
from __future__ import annotations

import html
import os
import re
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.demo_data import COUNTRY_REQUIREMENTS_CHECKLIST, MVP_CITIES, MVP_COUNTRIES
from ui.service import VisaAnalyticsService, build_service

# Текущий фокус MVP — только Франция (по решению команды к чекпоинту)
ACTIVE_COUNTRIES = ["Франция"]
DISABLED_COUNTRY_STEMS = ("итал", "italy", "vms", "almaviva", "испан", "spain", "bls")

COUNTRY_META = {
    "Франция": {
        "flag": "🇫🇷",
        "vc_short": "VFS Global",
        "vc": "VFS Global · 18 ВЦ",
        "fee": "36 € сбор ВЦ",
        "passport": "Биометрия 10 лет (с 14.04.2025)",
        "insurance": "От 30 000 €",
        "slot_short": "Слоты открываются волнами, быстрее разбирают Москву",
        "key_limit": "Только биометрический паспорт (кроме детей до 15 лет)",
        "refusal_reasons": [
            "Отменяемые или неподтверждённые брони отелей и маршрута",
            "Подача с небиометрическим 5-летним паспортом РФ (для взрослых)",
            "Неполный пакет подтверждений занятости и доходов",
        ],
        "official_site": ("france-visas.gouv.fr", "https://france-visas.gouv.fr/ru/russie"),
    },
    "Италия": {
        "flag": "🇮🇹",
        "vc_short": "VMS / Almaviva",
        "vc": "VMS / Almaviva · по регистрации",
        "fee": "Консульский + ВЦ",
        "passport": "Запас от 3 мес. после выезда",
        "insurance": "На весь срок поездки",
        "slot_short": "Запись регулярная, в сезон ожидание 2–4 недели",
        "key_limit": "Усиленная проверка остатка и движения средств за 3 мес.",
        "refusal_reasons": [
            "Недостаточный остаток на счёте относительно длительности поездки",
            "Отсутствие движения средств по банковской выписке за 3 месяца",
            "Нестыковки в билетах и сроках бронирования жилья",
        ],
        "official_site": ("consmosca.esteri.it", "https://consmosca.esteri.it/it/servizi-consolari-e-visti/servizi-per-il-cittadino-straniero/visti/dove-chiedere-un-visto/"),
    },
    "Испания": {
        "flag": "🇪🇸",
        "vc_short": "BLS",
        "vc": "BLS Москва",
        "fee": "Консульский + ВЦ",
        "passport": "До 10 лет, запас от 3 мес.",
        "insurance": "От 30 000 €",
        "slot_short": "Слоты выкладываются пакетами, плотная очередь",
        "key_limit": "Строгая сверка дат между анкетой, бронями и билетами",
        "refusal_reasons": [
            "Расхождение дат въезда/выезда в анкете, билетах и бронях отелей",
            "Фотографии старше 6 месяцев или не по формату 3,5 × 4,5 см",
            "Неполная финансовая документация или страховка ниже 30 000 €",
        ],
        "official_site": ("blsspainrussia.ru", "https://www.blsspainrussia.ru/moscow/assets/pdf/Tourism_Russian.pdf"),
    },
}

REQUIREMENT_ICONS = {
    "Загранпаспорт": "🪪",
    "Анкета": "📝",
    "Фотографии": "📸",
    "Проживание и маршрут": "🏨",
    "Проживание и билеты": "🏨",
    "Финансы и занятость": "💳",
    "Финансовые гарантии": "💳",
    "Медицинская страховка": "🩺",
    "Запись и сборы": "🗓️",
}

OUTCOME_RU = {
    "approved": ("Одобрено", "var(--dot-green)"),
    "refused": ("Отказ", "var(--dot-red)"),
    "withdrawn": ("Отозвано", "var(--dot-amber)"),
    None: ("В процессе", "var(--dot-blue)"),
}

EVENT_RU = {
    "search_started": "Поиск слота",
    "booked": "Запись",
    "submitted": "Подача",
    "approved": "Одобрено",
    "refused": "Отказ",
    "withdrawn": "Отозвано",
    "passport_ready": "Паспорт готов",
    "passport_received": "Получен",
}

FAQ_ITEMS = [
    ("Франция", "Можно ли податься во Францию с небиометрическим 5-летним паспортом РФ?"),
    ("Франция", "Сколько составляет сервисный сбор визового центра VFS Global для Франции в России?"),
    ("Франция", "Сколько дней можно находиться во Франции по краткосрочной шенгенской визе?"),
    ("Франция", "Сколько визовых центров Франции принимает заявления по записи в России?"),
    ("Франция", "Хочу оформить туристическую визу во Францию с ребёнком 10 лет, у ребёнка 5-летний паспорт. Пройдёт?"),
    ("Франция", "Какое минимальное покрытие медицинской страховки требуется для шенгенской визы во Францию?"),
]

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@500;600;700;800&display=swap');

:root {
    --font-sans: 'Manrope', -apple-system, BlinkMacSystemFont, sans-serif;
    --bg: #FFFFFF;
    --surface: #F5F5F7;
    --surface-hover: #ECEEF2;
    --surface-white: #FFFFFF;
    --divider: rgb(17 19 24 / 8%);
    --ink-92: rgb(17 19 24 / 92%);
    --ink-85: rgb(17 19 24 / 85%);
    --ink-72: rgb(17 19 24 / 72%);
    --btn-bg: #111318;
    --btn-ink: #FFFFFF;
    --accent: #2563EB;
    --bar-primary: #2563EB;
    --bar-secondary: #93C5FD;
    --bar-track: rgb(37 99 235 / 10%);
    --dot-green: #16A34A;
    --dot-red: #DC2626;
    --dot-amber: #D97706;
    --dot-blue: #2563EB;
    --radius-lg: 18px;
    --radius-md: 12px;
    --radius-sm: 8px;
}

html, body, [class*="css"], .stApp {
    font-family: var(--font-sans);
    background-color: var(--bg);
    color: var(--ink-92);
    font-variant-numeric: tabular-nums;
}

strong, b { font-weight: 700; }

header[data-testid="stHeader"],
#MainMenu,
footer,
[data-testid="stToolbar"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"] {
    display: none !important;
}

.block-container {
    padding-top: 1.8rem;
    padding-bottom: 2.5rem;
    max-width: 1160px;
}

.topbar {
    display: flex;
    align-items: baseline;
    margin-bottom: 6px;
}
.brand-mark {
    font-size: 26px;
    font-weight: 800;
    letter-spacing: -0.03em;
    color: var(--ink-92);
    line-height: 1.1;
}
.brand-sub {
    font-size: 14px;
    font-weight: 500;
    color: var(--ink-72);
    margin-left: 12px;
}

/* Вторичные кнопки (частые вопросы, очистка) — полоска под полоской, выравнивание слева */
.stButton > button {
    font-family: var(--font-sans);
    font-size: 13.5px;
    font-weight: 600;
    color: var(--ink-92);
    background-color: var(--surface);
    border: none;
    border-radius: var(--radius-md);
    padding: 11px 16px;
    justify-content: flex-start !important;
    text-align: left !important;
    transition: background-color 0.15s ease;
}
.stButton > button:hover {
    background-color: var(--surface-hover);
    color: var(--ink-92);
}

/* Главная кнопка отправки в форме — чёрная, чёткая */
.stFormSubmitButton > button {
    font-family: var(--font-sans);
    font-size: 14px;
    font-weight: 700;
    color: var(--btn-ink) !important;
    background-color: var(--btn-bg) !important;
    border: none !important;
    border-radius: var(--radius-md) !important;
    height: 46px !important;
    padding: 0 22px !important;
}
.stFormSubmitButton > button:hover {
    background-color: #262A34 !important;
    color: var(--btn-ink) !important;
}

/* Поле ввода чата в форме — нормальной высоты и в стиле интерфейса */
div[data-testid="stForm"] {
    border: none !important;
    padding: 0 !important;
    margin-top: 10px;
}
div[data-testid="stForm"] input[type="text"] {
    height: 46px !important;
    border-radius: var(--radius-md) !important;
    background-color: var(--surface) !important;
    border: 1px solid var(--divider) !important;
    font-family: var(--font-sans) !important;
    font-size: 14px !important;
    color: var(--ink-92) !important;
    padding: 0 16px !important;
}

/* Карточки стран на дашборде */
.vz-card {
    background: var(--surface);
    border-radius: var(--radius-lg);
    padding: 20px 22px;
    height: 100%;
    box-sizing: border-box;
}
.vz-card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 18px;
}
.vz-country {
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 19px;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: var(--ink-92);
}
.vz-flag { font-size: 24px; line-height: 1; }
.vz-status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink-85);
}
.vz-dot {
    width: 8px;
    height: 8px;
    border-radius: 999px;
    display: inline-block;
    flex-shrink: 0;
}
.vz-metrics {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--divider);
    margin-bottom: 12px;
}
.vz-m-label { font-size: 12px; font-weight: 600; color: var(--ink-72); margin-bottom: 4px; }
.vz-m-val { font-size: 28px; font-weight: 800; letter-spacing: -0.025em; color: var(--ink-92); line-height: 1.05; }
.vz-card-foot { font-size: 13px; font-weight: 500; color: var(--ink-85); line-height: 1.4; }

/* Аналитические панели со шкалами в чистой синей гамме */
.vz-panel {
    background: var(--surface);
    border-radius: var(--radius-lg);
    padding: 20px 22px;
    box-sizing: border-box;
}
.vz-panel-chart {
    min-height: 332px;
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
}
.vz-panel-days .vz-bar-row { margin-bottom: 28px; }
.vz-panel-days .vz-bar-row:last-child { margin-bottom: 0; }
.vz-panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 18px;
    flex-wrap: wrap;
}
.vz-panel-title { font-size: 15px; font-weight: 700; color: var(--ink-92); }
.vz-legend { display: flex; align-items: center; gap: 14px; font-size: 12px; font-weight: 600; color: var(--ink-72); }
.vz-legend-item { display: inline-flex; align-items: center; gap: 5px; }
.vz-swatch { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }

/* Интерактивные подсказки «?» — не пропадают при наведении на сам тултип */
.vz-help {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 15px;
    height: 15px;
    border-radius: 999px;
    background: rgb(17 19 24 / 10%);
    color: var(--ink-85);
    font-size: 10.5px;
    font-weight: 800;
    cursor: help;
    margin-left: 1px;
}
.vz-help .vz-tip {
    visibility: hidden;
    position: absolute;
    top: calc(100% + 6px);
    right: 0;
    width: 240px;
    background: var(--btn-bg);
    color: var(--btn-ink);
    font-size: 12px;
    font-weight: 500;
    line-height: 1.45;
    padding: 9px 12px;
    border-radius: 10px;
    box-shadow: 0 8px 24px rgb(17 19 24 / 18%);
    z-index: 50;
    text-align: left;
}
.vz-help::after {
    content: "";
    position: absolute;
    top: 100%;
    left: -8px;
    right: -8px;
    height: 10px;
}
.vz-help:hover .vz-tip,
.vz-help:focus-visible .vz-tip {
    visibility: visible;
}
.vz-bar-row { margin-bottom: 16px; }
.vz-bar-row:last-child { margin-bottom: 0; }
.vz-bar-top { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 6px; font-size: 13.5px; font-weight: 600; color: var(--ink-92); }
.vz-bar-nums { font-size: 13px; font-weight: 700; color: var(--ink-85); }
.vz-track { position: relative; height: 10px; background: var(--bar-track); border-radius: 999px; overflow: visible; }
.vz-fill { height: 100%; border-radius: 999px; background: var(--bar-primary); }
.vz-fill-secondary { height: 100%; border-radius: 999px; background: var(--bar-secondary); }
.vz-ref-line { position: absolute; top: -4px; bottom: -4px; width: 2px; background: var(--dot-amber); border-radius: 2px; }
.vz-pair-bars { display: flex; flex-direction: column; gap: 6px; }
.vz-pair-line { display: grid; grid-template-columns: 38px 1fr 48px; align-items: center; gap: 10px; }
.vz-pair-src { font-size: 11.5px; font-weight: 700; color: var(--ink-72); }
.vz-pair-val { font-size: 12.5px; font-weight: 700; color: var(--ink-85); text-align: right; }
.vz-split-track {
    display: flex;
    height: 10px;
    border-radius: 999px;
    overflow: hidden;
    gap: 2px;
}
.vz-split-ok { background: #22C55E; height: 100%; border-radius: 999px 0 0 999px; }
.vz-split-bad { background: #F87171; height: 100%; border-radius: 0 999px 999px 0; }

/* Таблица городов */
.vz-table { width: 100%; border-collapse: collapse; font-size: 13.5px; border: none !important; }
.vz-table th, .vz-table td { border-left: none !important; border-right: none !important; border-top: none !important; }
.vz-table th { text-align: left; font-size: 12px; font-weight: 700; color: var(--ink-72); padding: 0 12px 10px 0; border-bottom: 1px solid var(--divider) !important; }
.vz-table td { padding: 12px 12px 12px 0; color: var(--ink-92); font-weight: 600; border-bottom: 1px solid var(--divider) !important; }
.vz-table tr:last-child td { border-bottom: none !important; padding-bottom: 0; }
.vz-cell-muted { color: var(--ink-72); font-weight: 500; }

/* Требования и кейсы: полоса фактов и наглядный чек-лист с иконками */
.vz-strip {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    background: var(--surface);
    border-radius: var(--radius-lg);
    padding: 16px 20px;
    gap: 16px;
    margin: 10px 0 20px 0;
}
.vz-strip-item { border-right: 1px solid var(--divider); padding-right: 14px; }
.vz-strip-item:last-child { border-right: none; padding-right: 0; }
.vz-strip-k { font-size: 11.5px; font-weight: 700; color: var(--ink-72); margin-bottom: 4px; }
.vz-strip-v { font-size: 13.5px; font-weight: 700; color: var(--ink-92); line-height: 1.35; }
.vz-col-head { font-size: 16px; font-weight: 800; color: var(--ink-92); margin: 0 0 12px 0; }

.vz-checklist {
    background: var(--surface);
    border-radius: var(--radius-lg);
    padding: 18px 20px;
}
.vz-chk-row {
    display: grid;
    grid-template-columns: 36px 1fr;
    gap: 12px;
    align-items: start;
    padding: 9px 0;
    border-bottom: 1px solid var(--divider);
}
.vz-chk-row:first-child { padding-top: 2px; }
.vz-chk-row:last-child { border-bottom: none; padding-bottom: 2px; }
.vz-chk-ico {
    width: 36px;
    height: 36px;
    border-radius: 10px;
    background: var(--surface-white);
    font-size: 17px;
    display: flex;
    align-items: center;
    justify-content: center;
}
.vz-chk-title { font-size: 14px; font-weight: 700; color: var(--ink-92); margin-bottom: 3px; }
.vz-chk-desc { font-size: 13px; font-weight: 500; color: var(--ink-85); line-height: 1.48; }
.vz-sources-foot {
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px solid var(--divider);
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink-72);
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
}
.vz-sources-foot a { color: var(--accent); text-decoration: none; font-weight: 700; }

.vz-item { background: var(--surface); border-radius: var(--radius-md); padding: 16px 18px; margin-bottom: 12px; }
.vz-item-top { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 8px; }
.vz-item-title { font-size: 14.5px; font-weight: 700; color: var(--ink-92); }
.vz-item-body { font-size: 13.5px; font-weight: 500; color: var(--ink-85); line-height: 1.5; margin-bottom: 10px; }
.vz-item-meta { font-size: 12px; font-weight: 600; color: var(--ink-72); }
.vz-tl { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 8px; }
.vz-tl-step { background: var(--surface-white); border-radius: var(--radius-sm); padding: 4px 9px; font-size: 12px; font-weight: 600; color: var(--ink-92); }
.vz-tl-sep { color: var(--ink-72); font-size: 12px; }

.vz-risk-box {
    background: var(--surface);
    border-radius: var(--radius-md);
    padding: 14px 18px;
    margin-bottom: 14px;
}
.vz-risk-title {
    font-size: 13px;
    font-weight: 800;
    color: var(--ink-92);
    margin-bottom: 8px;
    display: flex;
    align-items: center;
    gap: 7px;
}
.vz-risk-list {
    margin: 0;
    padding-left: 18px;
    font-size: 13px;
    font-weight: 500;
    color: var(--ink-85);
    line-height: 1.5;
}
.vz-risk-list li { margin: 3px 0; }

/* Диалоговое окно AI-ассистента */
.vz-chat-wrap {
    display: flex;
    flex-direction: column;
    gap: 14px;
}
.vz-msg-row { display: flex; width: 100%; align-items: flex-start; gap: 10px; }
.vz-msg-row.user { justify-content: flex-end; }
.vz-msg-row.assistant { justify-content: flex-start; }
.vz-avatar {
    width: 34px;
    height: 34px;
    border-radius: 999px;
    background: var(--surface);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 17px;
    flex-shrink: 0;
    margin-top: 2px;
}
.vz-bubble {
    max-width: 78%;
    border-radius: 16px;
    padding: 13px 16px;
    font-size: 14px;
    line-height: 1.52;
}
.vz-bubble.user {
    background: var(--btn-bg);
    color: var(--btn-ink);
    border-bottom-right-radius: 4px;
}
.vz-bubble.assistant {
    background: var(--surface);
    color: var(--ink-92);
    border-bottom-left-radius: 4px;
}
.vz-bubble-meta { font-size: 11.5px; font-weight: 700; color: var(--ink-72); margin-bottom: 5px; }
.vz-src-list {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid var(--divider);
    font-size: 12.5px;
    color: var(--ink-85);
}
.vz-src-list a { color: var(--accent); text-decoration: none; font-weight: 600; }

.vz-faq-head {
    font-size: 15px;
    font-weight: 800;
    color: var(--ink-92);
    margin: 22px 0 10px 0;
}

@media (max-width: 820px) {
    .vz-strip { grid-template-columns: 1fr 1fr; }
    .vz-strip-item { border-right: none; }
    .vz-bubble { max-width: 92%; }
}
</style>
"""


@st.cache_resource
def get_service() -> VisaAnalyticsService:
    return build_service()


_RU_MONTHS_GEN = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}


def _format_ru_date(iso_date: str | None, with_year: bool = False) -> str:
    if not iso_date:
        return ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(iso_date).strip())
    if not m:
        return str(iso_date)
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    mon = _RU_MONTHS_GEN.get(month, "")
    if not mon:
        return str(iso_date)
    return f"{day} {mon} {year}" if with_year else f"{day} {mon}"


_RU_MONTHS_NOM = {
    1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
    5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
    9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
}


def _format_ru_month(ym: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})$", ym)
    if not m:
        return ym
    return f"{_RU_MONTHS_NOM.get(int(m.group(2)), m.group(2))} {m.group(1)}"


def _case_ref_date(case) -> str:
    sub = next((e.date for e in case.events if e.type == "submitted" and e.date), None)
    return str(sub or case.last_reported_at or "")


def _plural_cases(n: int) -> str:
    mod10, mod100 = n % 10, n % 100
    if mod10 == 1 and mod100 != 11:
        return f"{n} кейс"
    if 2 <= mod10 <= 4 and not (12 <= mod100 <= 14):
        return f"{n} кейса"
    return f"{n} кейсов"


def _help_icon(text: str) -> str:
    return f'<span class="vz-help" tabindex="0">?<span class="vz-tip">{html.escape(text)}</span></span>'


def _compact_html(snippet: str) -> str:
    return "\n".join(line.strip() for line in snippet.splitlines() if line.strip())


def render_days_panel(stats: list) -> str:
    max_days = max([s.p75_days or s.median_days or 0 for s in stats] + [35])
    ref_pct = round(15 / max_days * 100, 1)
    rows_html = []
    for s in stats:
        flag = COUNTRY_META[s.country]["flag"]
        if s.median_days is None:
            rows_html.append(
                f'<div class="vz-bar-row">'
                f'<div class="vz-bar-top"><span>{flag} {s.country}</span><span class="vz-cell-muted">Нет данных</span></div>'
                f'<div class="vz-track"><div class="vz-ref-line" style="left:{ref_pct}%"></div></div>'
                f'</div>'
            )
            continue
        med = s.median_days
        p75 = s.p75_days or med
        med_pct = round(med / max_days * 100, 1)
        p75_pct = round(p75 / max_days * 100, 1)
        num_txt = f"{med:.0f} дн." if abs(p75 - med) < 0.5 else f"{med:.0f}–{p75:.0f} дн."
        rows_html.append(
            f'<div class="vz-bar-row">'
            f'<div class="vz-bar-top"><span>{flag} {s.country}</span><span class="vz-bar-nums">{num_txt}</span></div>'
            f'<div class="vz-track">'
            f'<div class="vz-fill-secondary" style="position:absolute;left:0;top:0;width:{p75_pct}%"></div>'
            f'<div class="vz-fill" style="position:relative;width:{med_pct}%"></div>'
            f'<div class="vz-ref-line" style="left:{ref_pct}%"></div>'
            f'</div></div>'
        )
    return _compact_html(
        f"""
        <div class="vz-panel vz-panel-chart vz-panel-days">
            <div class="vz-panel-head">
                <div class="vz-panel-title">Сроки рассмотрения</div>
                <div class="vz-legend">
                    <span class="vz-legend-item"><span class="vz-swatch" style="background:var(--bar-primary)"></span>Медиана</span>
                    <span class="vz-legend-item"><span class="vz-swatch" style="background:var(--bar-secondary)"></span>75-й перц.{_help_icon("В 75% случаев из чатов решение приходило не дольше этого срока.")}</span>
                    <span class="vz-legend-item"><span class="vz-swatch" style="background:var(--dot-amber)"></span>Ориентир 15 дн.{_help_icon("Стандартный срок рассмотрения по Визовому кодексу ЕС — до 15 календарных дней.")}</span>
                </div>
            </div>
            <div>{"".join(rows_html)}</div>
        </div>
        """
    )


def render_refusal_panel(stats: list) -> str:
    rows_html = []
    for s in stats:
        flag = COUNTRY_META[s.country]["flag"]
        ec_bad = (s.ec_official_refusal_rate or 0.0) * 100
        ec_ok = 100.0 - ec_bad
        if s.chat_refusal_rate is None:
            chat_bar = '<div class="vz-track"></div>'
            chat_val = '<div class="vz-pair-val vz-cell-muted">—</div>'
        else:
            ch_bad = s.chat_refusal_rate * 100
            ch_ok = 100.0 - ch_bad
            chat_bar = f'<div class="vz-split-track"><div class="vz-split-ok" style="width:{ch_ok:.1f}%"></div><div class="vz-split-bad" style="width:{ch_bad:.1f}%"></div></div>'
            chat_val = f'<div class="vz-pair-val">{ch_ok:.0f}%</div>'
        rows_html.append(
            f'<div class="vz-bar-row">'
            f'<div class="vz-bar-top"><span>{flag} {s.country}</span></div>'
            f'<div class="vz-pair-bars">'
            f'<div class="vz-pair-line">'
            f'<span class="vz-pair-src">ЕС</span>'
            f'<div class="vz-split-track"><div class="vz-split-ok" style="width:{ec_ok:.1f}%"></div><div class="vz-split-bad" style="width:{ec_bad:.1f}%"></div></div>'
            f'<div class="vz-pair-val">{ec_ok:.1f}%</div>'
            f'</div>'
            f'<div class="vz-pair-line">'
            f'<span class="vz-pair-src">Чаты</span>'
            f'{chat_bar}'
            f'{chat_val}'
            f'</div>'
            f'</div></div>'
        )
    return _compact_html(
        f"""
        <div class="vz-panel vz-panel-chart">
            <div class="vz-panel-head">
                <div class="vz-panel-title">Одобрения и отказы</div>
                <div class="vz-legend">
                    <span class="vz-legend-item"><span class="vz-swatch" style="background:#22C55E"></span>Одобрено</span>
                    <span class="vz-legend-item"><span class="vz-swatch" style="background:#F87171"></span>Отказ</span>
                    <span class="vz-legend-item">ЕС / Чаты{_help_icon("Верхняя полоса — официальная годовая статистика Еврокомиссии (2025). Нижняя — сообщения в Telegram-чатах (обычно отказов больше, так как о них пишут чаще).")}</span>
                </div>
            </div>
            <div>{"".join(rows_html)}</div>
        </div>
        """
    )


def render_city_matrix(service: VisaAnalyticsService, period_days: int) -> str:
    cities = ["Москва", "Санкт-Петербург", "Регионы"]
    header = "<th>Страна</th>" + "".join(f"<th>{c}</th>" for c in cities)
    rows = []
    for country in ACTIVE_COUNTRIES:
        flag = COUNTRY_META[country]["flag"]
        cells = [f"<td>{flag} {country}</td>"]
        for ct in cities:
            st_c = next(x for x in service.get_dashboard_stats(city=ct, period_days=period_days) if x.country == country)
            if st_c.median_days is not None:
                cells.append(f"<td>{st_c.median_days:.0f} дн. <span class='vz-cell-muted'>· {_plural_cases(st_c.sample_size)}</span></td>")
            else:
                cells.append("<td class='vz-cell-muted'>Нет данных</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return _compact_html(
        f"""
        <div class="vz-panel" style="margin-top:16px">
            <div class="vz-panel-head" style="margin-bottom:12px">
                <div class="vz-panel-title">Сроки по городам подачи</div>
            </div>
            <table class="vz-table">
                <thead><tr>{header}</tr></thead>
                <tbody>{"".join(rows)}</tbody>
            </table>
        </div>
        """
    )


def render_summary_strip(service: VisaAnalyticsService, stats: list, city: str, period_days: int) -> str:
    with_days = [s for s in stats if s.median_days is not None]
    fastest = min(with_days, key=lambda s: s.median_days) if with_days else None
    best_ec = max(
        [s for s in stats if s.ec_official_refusal_rate is not None],
        key=lambda s: 1.0 - s.ec_official_refusal_rate,
        default=None,
    )
    all_days = []
    for c in ACTIVE_COUNTRIES:
        prof = service.get_country_profile(country=c, city=city)
        all_days.extend(cs.processing_days for cs in prof.recent_cases if cs.processing_days is not None)
    spread = f"{min(all_days)}–{max(all_days)} дн." if all_days else "—"
    total_cases = sum(s.sample_size for s in stats)

    single = len(ACTIVE_COUNTRIES) == 1
    fast_lbl = "Медиана срока" if single else "Быстрее всего"
    ec_lbl = "Одобрение ЕС (2025)" if single else "Выше одобрение ЕС"
    fast_val = f"{COUNTRY_META[fastest.country]['flag']} {fastest.median_days:.0f} дн." if (single and fastest) else (
        f"{COUNTRY_META[fastest.country]['flag']} {fastest.country} · {fastest.median_days:.0f} дн." if fastest else "—"
    )
    ec_val = (
        f"{(1.0 - best_ec.ec_official_refusal_rate) * 100:.1f}%"
        if (single and best_ec)
        else (
            f"{COUNTRY_META[best_ec.country]['flag']} {best_ec.country} · {(1.0 - best_ec.ec_official_refusal_rate) * 100:.1f}%"
            if best_ec
            else "—"
        )
    )
    return _compact_html(
        f"""
        <div class="vz-strip" style="margin:0 0 16px 0">
            <div class="vz-strip-item"><div class="vz-strip-k">{fast_lbl}</div><div class="vz-strip-v">{fast_val}</div></div>
            <div class="vz-strip-item"><div class="vz-strip-k">{ec_lbl}</div><div class="vz-strip-v">{ec_val}</div></div>
            <div class="vz-strip-item"><div class="vz-strip-k">Разброс сроков</div><div class="vz-strip-v">{spread}</div></div>
            <div class="vz-strip-item"><div class="vz-strip-k">Кейсов за {period_days} дн.</div><div class="vz-strip-v">{_plural_cases(total_cases)}</div></div>
        </div>
        """
    )


def render_slots_widget() -> str:
    rows = []
    for country in ACTIVE_COUNTRIES:
        m = COUNTRY_META[country]
        rows.append(
            f"<tr>"
            f"<td>{m['flag']} {country}</td>"
            f"<td class='vz-cell-muted'>{m['vc_short']}</td>"
            f"<td>{html.escape(m['slot_short'])}</td>"
            f"<td>{html.escape(m['key_limit'])}</td>"
            f"</tr>"
        )
    return _compact_html(
        f"""
        <div class="vz-panel" style="margin-top:16px">
            <div class="vz-panel-head" style="margin-bottom:12px">
                <div class="vz-panel-title">Запись и ключевое ограничение</div>
            </div>
            <table class="vz-table">
                <thead><tr><th>Страна</th><th>ВЦ</th><th>Обстановка с записью</th><th>Главный нюанс</th></tr></thead>
                <tbody>{"".join(rows)}</tbody>
            </table>
        </div>
        """
    )


def render_dashboard(service: VisaAnalyticsService, city: str, period_days: int) -> None:
    stats = [s for s in service.get_dashboard_stats(city=city, period_days=period_days) if s.country in ACTIVE_COUNTRIES]
    st.markdown(render_summary_strip(service, stats, city=city, period_days=period_days), unsafe_allow_html=True)

    cols = st.columns(len(stats), gap="medium")
    for col, s in zip(cols, stats):
        meta = COUNTRY_META[s.country]
        med_str = f"{s.median_days:.0f} дн." if s.median_days is not None else "—"
        ec_str = f"{(1.0 - s.ec_official_refusal_rate) * 100:.1f}%" if s.ec_official_refusal_rate is not None else "—"
        chat_app = f"{(1.0 - s.chat_refusal_rate) * 100:.0f}%" if s.chat_refusal_rate is not None else "—"
        with col:
            st.markdown(
                _compact_html(
                    f"""
                    <div class="vz-card">
                        <div class="vz-card-head">
                            <div class="vz-country"><span class="vz-flag">{meta['flag']}</span>{s.country}</div>
                            <div class="vz-cell-muted" style="font-size:12.5px;font-weight:700">{meta['vc_short']}</div>
                        </div>
                        <div class="vz-metrics">
                            <div>
                                <div class="vz-m-label">Срок по чатам</div>
                                <div class="vz-m-val">{med_str}</div>
                            </div>
                            <div>
                                <div class="vz-m-label">Одобрение ЕС</div>
                                <div class="vz-m-val">{ec_str}</div>
                            </div>
                        </div>
                        <div class="vz-card-foot">По чатам: {chat_app} одобрений · {_plural_cases(s.sample_size)} за {period_days} дн.</div>
                    </div>
                    """
                ),
                unsafe_allow_html=True,
            )
            st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
            if st.button("Подробнее →", key=f"goto_{s.country}", use_container_width=True):
                st.session_state["goto_section"] = "Требования и кейсы"
                st.session_state["goto_country"] = f"{meta['flag']}  {s.country}"
                st.rerun()

    st.markdown("<div style='height:16px'></div>", unsafe_allow_html=True)
    left, right = st.columns(2, gap="medium")
    with left:
        st.markdown(render_days_panel(stats), unsafe_allow_html=True)
    with right:
        st.markdown(render_refusal_panel(stats), unsafe_allow_html=True)

    st.markdown(render_city_matrix(service, period_days), unsafe_allow_html=True)
    if os.getenv("VISA_MODE") != "rag":
        st.markdown(render_slots_widget(), unsafe_allow_html=True)


def render_country_page(service: VisaAnalyticsService, city: str) -> None:
    if len(ACTIVE_COUNTRIES) == 1:
        country = ACTIVE_COUNTRIES[0]
    else:
        labels = [f"{COUNTRY_META[c]['flag']}  {c}" for c in ACTIVE_COUNTRIES]
        chosen = st.segmented_control("Страна", labels, default=labels[0], key="req_country", label_visibility="collapsed")
        if not chosen:
            chosen = labels[0]
        country = ACTIVE_COUNTRIES[labels.index(chosen)]
    meta = COUNTRY_META[country]
    profile = service.get_country_profile(country=country, city=city)

    st.markdown(
        _compact_html(
            f"""
            <div class="vz-strip">
                <div class="vz-strip-item"><div class="vz-strip-k">Визовый центр</div><div class="vz-strip-v">{meta['vc']}</div></div>
                <div class="vz-strip-item"><div class="vz-strip-k">Сборы</div><div class="vz-strip-v">{meta['fee']}</div></div>
                <div class="vz-strip-item"><div class="vz-strip-k">Паспорт</div><div class="vz-strip-v">{meta['passport']}</div></div>
                <div class="vz-strip-item"><div class="vz-strip-k">Страховка</div><div class="vz-strip-v">{meta['insurance']}</div></div>
            </div>
            """
        ),
        unsafe_allow_html=True,
    )

    left, right = st.columns([1, 1.15], gap="large")
    with left:
        st.markdown('<div class="vz-col-head">Официальные требования к подаче</div>', unsafe_allow_html=True)
        checklist = COUNTRY_REQUIREMENTS_CHECKLIST.get(country, [])
        chk_rows = []
        for title, desc in checklist:
            ico = REQUIREMENT_ICONS.get(title, "📄")
            chk_rows.append(
                f'<div class="vz-chk-row">'
                f'<div class="vz-chk-ico">{ico}</div>'
                f'<div><div class="vz-chk-title">{html.escape(title)}</div>'
                f'<div class="vz-chk-desc">{html.escape(desc)}</div></div>'
                f'</div>'
            )
        site_name, site_url = meta["official_site"]
        checked_raw = profile.official_rules[0].checked_at if profile.official_rules else "2026-12-12"
        checked = _format_ru_date(checked_raw, with_year=True)
        st.markdown(
            _compact_html(
                f"""
                <div class="vz-checklist">
                    {"".join(chk_rows)}
                    <div class="vz-sources-foot">
                        <span>Официальный портал: <a href="{site_url}" target="_blank">{site_name} ↗</a></span>
                        <span>Проверено {checked}</span>
                    </div>
                </div>
                """
            ),
            unsafe_allow_html=True,
        )

    with right:
        st.markdown('<div class="vz-col-head">Кейсы из чатов</div>', unsafe_allow_html=True)

        # Берём все кейсы по стране, чтобы локальный фильтр по городу работал прямо здесь
        all_country_cases = service.get_country_profile(country=country, city="Все города").recent_cases

        # Строка 1: исход на всю ширину колонки (без наложений)
        outcome_filter = st.segmented_control(
            "Исход кейса",
            ["Все", "Одобрено", "Отказ", "В процессе"],
            default="Все",
            key=f"outcome_filter_{country}",
            label_visibility="collapsed",
        )
        if not outcome_filter:
            outcome_filter = "Все"

        # Строка 2: город + месяц (достаточно ширины, без обрезания текста)
        avail_ym = sorted(
            {d[:7] for c in all_country_cases if len(d := _case_ref_date(c)) >= 7},
            reverse=True,
        )
        month_labels = ["Все даты"] + [_format_ru_month(ym) for ym in avail_ym]
        month_map = dict(zip(month_labels[1:], avail_ym))

        f_city, f_month = st.columns(2, gap="small")
        with f_city:
            city_default_idx = MVP_CITIES.index(city) if city in MVP_CITIES else 0
            case_city = st.selectbox(
                "Город подачи",
                MVP_CITIES,
                index=city_default_idx,
                key=f"case_city_{country}",
                label_visibility="collapsed",
            )
        with f_month:
            month_choice = st.selectbox(
                "Месяц",
                month_labels,
                index=0,
                key=f"case_month_{country}",
                label_visibility="collapsed",
            )

        # Строка 3: сортировка + чекбокс «Только со сроком»
        f_sort, f_chk = st.columns([1.2, 1], gap="small", vertical_alignment="center")
        with f_sort:
            sort_by = st.selectbox(
                "Сортировка",
                ["По дате подачи", "Сначала быстрее", "Сначала дольше", "Сначала свежие"],
                index=0,
                key=f"case_sort_{country}",
                label_visibility="collapsed",
            )
        with f_chk:
            only_with_days = st.checkbox("Только со сроком", value=False, key=f"only_days_{country}")

        filtered_cases = [
            c for c in all_country_cases
            if (case_city == "Все города" or c.filing_city == case_city)
            and (
                outcome_filter == "Все"
                or (outcome_filter == "Одобрено" and c.outcome == "approved")
                or (outcome_filter == "Отказ" and c.outcome == "refused")
                or (outcome_filter == "В процессе" and c.outcome not in ("approved", "refused"))
            )
            and (
                month_choice == "Все даты"
                or _case_ref_date(c).startswith(month_map[month_choice])
            )
            and (not only_with_days or c.processing_days is not None)
        ]

        if sort_by == "Сначала быстрее":
            filtered_cases.sort(
                key=lambda c: (c.processing_days is None, c.processing_days if c.processing_days is not None else 9999)
            )
        elif sort_by == "Сначала дольше":
            filtered_cases.sort(
                key=lambda c: (c.processing_days is None, -(c.processing_days if c.processing_days is not None else -1))
            )
        elif sort_by == "Сначала свежие":
            filtered_cases.sort(key=lambda c: c.last_reported_at or "", reverse=True)
        else:  # По дате подачи
            filtered_cases.sort(
                key=lambda c: (
                    next((e.date for e in c.events if e.type == "submitted" and e.date), None) is not None,
                    _case_ref_date(c),
                    c.processing_days is not None,
                ),
                reverse=True,
            )

        # Динамическая мини-сводка по отфильтрованной выборке (1 строка)
        days_list = sorted(c.processing_days for c in filtered_cases if c.processing_days is not None)
        med_str = f"медиана {days_list[len(days_list) // 2]} дн." if days_list else "сроки не указаны"
        app_cnt = sum(1 for c in filtered_cases if c.outcome == "approved")
        ref_cnt = sum(1 for c in filtered_cases if c.outcome == "refused")
        st.markdown(
            f'<div class="vz-item-meta" style="margin:0 0 8px 0">'
            f'Найдено: <b>{_plural_cases(len(filtered_cases))}</b> · {med_str} · одобрено {app_cnt} · отказов {ref_cnt}'
            f'</div>',
            unsafe_allow_html=True,
        )

        if not filtered_cases:
            st.markdown(
                '<div class="vz-panel" style="padding:18px 20px"><div class="vz-item-body" style="margin:0">По выбранным фильтрам кейсов нет.</div></div>',
                unsafe_allow_html=True,
            )
        else:
            rows_html = []
            for case in filtered_cases:
                out_lbl, out_dot = OUTCOME_RU.get(case.outcome, ("В процессе", "var(--dot-blue)"))
                days_str = f"<b>{case.processing_days} дн.</b>" if case.processing_days is not None else "<span class='vz-cell-muted'>—</span>"
                sub_date = next((e.date for e in case.events if e.type == "submitted" and e.date), None)
                dec_date = next(
                    (e.date for e in case.events if e.type in ("approved", "refused", "passport_ready") and e.date),
                    None,
                )
                if sub_date and dec_date:
                    dates_str = f"{_format_ru_date(sub_date)} → {_format_ru_date(dec_date)}"
                elif sub_date:
                    dates_str = f"Подача {_format_ru_date(sub_date)}"
                elif dec_date:
                    dates_str = f"Решение {_format_ru_date(dec_date)}"
                else:
                    dates_str = _format_ru_date(case.last_reported_at) or "—"
                note_html = (
                    f"<div class='vz-cell-muted' style='font-size:12px;margin-top:3px'>{html.escape(case.note)}</div>"
                    if case.note
                    else ""
                )
                city_lbl = html.escape(case.filing_city) if case.filing_city != "Не указан" else "Город не указан"
                rows_html.append(
                    f"<tr>"
                    f"<td><b>#{case.case_id}</b><div class='vz-cell-muted' style='font-size:12px'>{city_lbl}</div></td>"
                    f"<td>{dates_str}{note_html}</td>"
                    f"<td style='white-space:nowrap'>{days_str}</td>"
                    f"<td style='white-space:nowrap'><span class='vz-status'><span class='vz-dot' style='background:{out_dot}'></span>{out_lbl}</span></td>"
                    f"</tr>"
                )
            st.markdown(
                _compact_html(
                    f"""
                    <div class="vz-panel" style="padding:14px 16px;height:635px;overflow-y:auto">
                        <table class="vz-table">
                            <thead>
                                <tr>
                                    <th>Кейс</th>
                                    <th>Подача → решение</th>
                                    <th>Срок</th>
                                    <th>Исход</th>
                                </tr>
                            </thead>
                            <tbody>{"".join(rows_html)}</tbody>
                        </table>
                    </div>
                    """
                ),
                unsafe_allow_html=True,
            )

    # Блок частых причин отказов — аккуратно на всю ширину под обеими колонками
    reasons = meta.get("refusal_reasons") or []
    if reasons:
        r_cards = "".join(
            f'<div class="vz-strip-item" style="border-right:1px solid var(--divider);padding-right:14px">'
            f'<div class="vz-strip-v" style="font-weight:600;font-size:13px">{html.escape(r)}</div></div>'
            for r in reasons
        )
        st.markdown(
            _compact_html(
                f"""
                <div class="vz-panel" style="margin-top:18px;padding:16px 20px">
                    <div class="vz-risk-title" style="margin-bottom:10px"><span class="vz-dot" style="background:var(--dot-red)"></span>На чём чаще всего отказывают</div>
                    <div style="display:grid;grid-template-columns:repeat({len(reasons)}, 1fr);gap:16px">{r_cards}</div>
                </div>
                """
            ),
            unsafe_allow_html=True,
        )


def _format_answer_html(text: str) -> str:
    safe = html.escape(text)
    safe = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", safe)
    return safe.replace("\n", "<br/>")


def render_chat(service: VisaAnalyticsService, city: str) -> None:
    if "chat_history" not in st.session_state:
        st.session_state["chat_history"] = []

    if st.session_state.get("pending_question"):
        q = st.session_state.pop("pending_question")
        st.session_state["chat_history"].append({"role": "user", "content": q})
        q_low = q.lower().replace("ё", "е")
        if len(ACTIVE_COUNTRIES) == 1 and any(stem in q_low for stem in DISABLED_COUNTRY_STEMS):
            st.session_state["chat_history"].append(
                {
                    "role": "assistant",
                    "content": (
                        "По этой стране данные временно отключены: сейчас сервис сфокусирован только на направлении "
                        "**Франция** (подача из России). Недостаточно данных для подтверждённого ответа."
                    ),
                    "official_sources": [],
                    "case_sources": [],
                    "insufficient_data": True,
                }
            )
        else:
            res = service.ask(q, country=None, city=city)
            st.session_state["chat_history"].append(
                {
                    "role": "assistant",
                    "content": res.answer,
                    "official_sources": res.official_sources,
                    "case_sources": res.case_sources,
                    "insufficient_data": res.insufficient_data,
                }
            )

    # Диалоговое окно
    dialog = st.container(height=360, border=True)
    with dialog:
        bubbles = []
        if not st.session_state["chat_history"]:
            bubbles.append(
                '<div class="vz-msg-row assistant">'
                '<div class="vz-avatar">✈️</div>'
                '<div class="vz-bubble assistant">'
                '<div class="vz-bubble-meta">AI-ассистент Визави</div>'
                'Здравствуйте! Спросите про документы, паспорт, сборы или сроки рассмотрения визы во Францию — '
                'отвечу со ссылками на официальные порталы и похожие кейсы.'
                '</div></div>'
            )
        else:
            for msg in st.session_state["chat_history"]:
                if msg["role"] == "user":
                    bubbles.append(
                        f'<div class="vz-msg-row user">'
                        f'<div class="vz-bubble user">{html.escape(msg["content"])}</div>'
                        f'</div>'
                    )
                else:
                    src_parts = []
                    if msg.get("insufficient_data"):
                        src_parts.append(
                            "<div style='color:#B45309;font-weight:700;margin-bottom:4px'>"
                            "⚠️ Недостаточно подтверждённых данных — ответ ограничен доступными источниками.</div>"
                        )
                    if msg.get("official_sources"):
                        seen_urls = set()
                        links_list = []
                        for s in msg["official_sources"]:
                            url = (s.url or "").strip()
                            if not url or url in seen_urls:
                                continue
                            seen_urls.add(url)
                            meta = COUNTRY_META.get(s.country)
                            flag = meta["flag"] if meta else "🇪🇺"
                            label = html.escape(s.title or url)
                            date_part = f" ({html.escape(_format_ru_date(s.checked_at, with_year=True))})" if s.checked_at else ""
                            links_list.append(
                                f'<a href="{html.escape(url)}" target="_blank">{flag} {label} ↗</a>{date_part}'
                            )
                        if links_list:
                            src_parts.append(f"<div><b>Официальные источники:</b> {' · '.join(links_list)}</div>")
                    if msg.get("case_sources"):
                        cases = ", ".join(
                            f"#{c.case_id} ({COUNTRY_META.get(c.destination_country, {}).get('flag', '🇪🇺')} {c.filing_city}, {c.processing_days or '—'} дн.)"
                            for c in msg["case_sources"]
                        )
                        src_parts.append(f"<div style='margin-top:4px'><b>Похожие кейсы:</b> {cases}</div>")
                    src_html = f'<div class="vz-src-list">{"".join(src_parts)}</div>' if src_parts else ""
                    bubbles.append(
                        f'<div class="vz-msg-row assistant">'
                        f'<div class="vz-avatar">✈️</div>'
                        f'<div class="vz-bubble assistant">'
                        f'<div class="vz-bubble-meta">AI-ассистент Визави</div>'
                        f'{_format_answer_html(msg["content"])}'
                        f'{src_html}'
                        f'</div></div>'
                    )
        st.markdown(f'<div class="vz-chat-wrap">{"".join(bubbles)}</div>', unsafe_allow_html=True)

    # Строка ввода точно в ширину диалога с чёрной кнопкой «Отправить»
    with st.form("chat_form", clear_on_submit=True):
        in_col, btn_col = st.columns([5.2, 1], gap="small")
        with in_col:
            user_text = st.text_input(
                "Вопрос",
                placeholder="Напишите вопрос о документах, сроках или подаче...",
                label_visibility="collapsed",
            )
        with btn_col:
            submitted = st.form_submit_button("Отправить", use_container_width=True)
        if submitted and user_text.strip():
            st.session_state["pending_question"] = user_text.strip()
            st.rerun()

    if st.session_state["chat_history"]:
        c_sp, c_clr = st.columns([5.2, 1])
        with c_clr:
            if st.button("Очистить диалог", use_container_width=True):
                st.session_state["chat_history"] = []
                st.rerun()

    # Блок частых вопросов — ниже окна диалога, полоска под полоской (только Франция)
    st.markdown('<div class="vz-faq-head">Частые вопросы по Франции</div>', unsafe_allow_html=True)
    for idx, (c_name, q_text) in enumerate(FAQ_ITEMS):
        prefix = COUNTRY_META[c_name]["flag"] if c_name in COUNTRY_META else "⚖️"
        if st.button(f"{prefix}  {q_text}", key=f"faq_row_{idx}", use_container_width=True):
            st.session_state["pending_question"] = q_text
            st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="Визави — Аналитика по шенгенским визам",
        page_icon="🇪🇺",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    st.markdown(CSS, unsafe_allow_html=True)

    # Верхняя строка: бренд + фильтры
    h_left, h_city, h_period = st.columns([3.4, 1.1, 1.0], gap="medium")
    with h_left:
        st.markdown(
            '<div class="topbar"><span class="brand-mark">Визави</span>'
            '<span class="brand-sub">Шенген из России · 🇫🇷 Франция</span></div>',
            unsafe_allow_html=True,
        )
    with h_city:
        city = st.selectbox("Город подачи", MVP_CITIES, index=0, label_visibility="collapsed")
    with h_period:
        period_lbl = st.selectbox("Период", ["За 90 дней", "За 30 дней", "За 180 дней"], index=0, label_visibility="collapsed")
    period_days = int(period_lbl.split()[1])

    # Применяем программный переход с карточки страны до рендера виджетов навигации
    if st.session_state.get("goto_section"):
        st.session_state["active_section"] = st.session_state.pop("goto_section")
    if st.session_state.get("goto_country"):
        st.session_state["req_country"] = st.session_state.pop("goto_country")

    nav = st.segmented_control(
        "Разделы",
        ["Дашборд", "Требования и кейсы", "AI-ассистент"],
        default="Дашборд",
        key="active_section",
        label_visibility="collapsed",
    )
    if not nav:
        nav = "Дашборд"
    st.markdown('<div style="border-bottom:1px solid var(--divider);margin:8px 0 18px 0"></div>', unsafe_allow_html=True)

    try:
        service = get_service()
    except (OSError, ValueError):
        st.error("Проверьте API-ключ и индекс RAG. Инструкции по запуску есть в README.")
        return
    if os.getenv("VISA_MODE") != "rag":
        st.caption("Демо-режим. Статистика по чатам и ответы демонстрационные.")
    if nav == "Дашборд":
        render_dashboard(service, city=city, period_days=period_days)
    elif nav == "Требования и кейсы":
        render_country_page(service, city=city)
    else:
        render_chat(service, city=city)


if __name__ == "__main__":
    main()
