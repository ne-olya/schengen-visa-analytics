"""Демонстрационные данные MVP по 3 странам (Франция, Италия, Испания).

Официальные источники синхронизированы с retrieval/sources.json (ветка taisia/official-sources-rag).
Обезличенные карточки кейсов повторяют проекцию case_cards из PR #2 (ветка xaeliudzyh/llm_data_workflow).
"""
from __future__ import annotations

from ui.models import CaseCard, CaseEvent, OfficialRule

MVP_COUNTRIES = ["Франция", "Италия", "Испания"]
MVP_CITIES = ["Все города", "Москва", "Санкт-Петербург", "Регионы"]

COUNTRY_EN_TO_RU = {
    "France": "Франция",
    "Italy": "Италия",
    "Spain": "Испания",
    "Франция": "Франция",
    "Италия": "Италия",
    "Испания": "Испания",
}

# Официальная годовая статистика отказов по консульствам в РФ (Еврокомиссия, справочный ориентир для MVP)
EC_OFFICIAL_REFUSAL = {
    "Франция": (0.142, "2025"),
    "Италия": (0.098, "2025"),
    "Испания": (0.125, "2025"),
}

SLOT_SITUATION = {
    "Франция": "Слоты VFS Global открываются волнами, быстрее всего разбирают Москву; в регионах окна появляются реже.",
    "Италия": "Запись через VMS Москва и регионы открывается регулярно, но в высокий сезон горизонт ожидания 2–4 недели.",
    "Испания": "Слоты BLS Москва выкладываются пакетами, требуется отслеживание; запись для новых заявителей плотная.",
}

OFFICIAL_RULES: list[OfficialRule] = [
    OfficialRule(
        id="fr-russia",
        country="Франция",
        category="procedure",
        title="France-Visas — подача в России",
        url="https://france-visas.gouv.fr/ru/russie",
        summary=(
            "Заявления по предварительной записи принимают 18 визовых центров VFS Global в России. "
            "Сервисный сбор за досье — 36 евро (оплата в рублях). "
            "С 14 апреля 2025 года Франция не признаёт небиометрические паспорта РФ "
            "(исключение — паспорта детей младше 15 лет)."
        ),
        checked_at="2026-12-12",
    ),
    OfficialRule(
        id="fr-steps",
        country="Франция",
        category="documents",
        title="France-Visas — The process",
        url="https://www.france-visas.gouv.fr/en/web/france-visas/la-demarche",
        summary=(
            "Нужны оригинал и копия загранпаспорта с минимум двумя чистыми страницами, "
            "две недавние фотографии стандарта ICAO, заполненная анкета CERFA, квитанция записи "
            "и подтверждающие документы (оригиналы и копии) по цели поездки."
        ),
        checked_at="2026-12-12",
    ),
    OfficialRule(
        id="fr-short",
        country="Франция",
        category="tourism",
        title="France-Visas — Short-stay visa",
        url="https://france-visas.gouv.fr/en/visa-de-court-sejour",
        summary=(
            "По краткосрочной шенгенской визе действует правило 90 дней в любом 180-дневном периоде. "
            "Точный список документов формируется онлайн-мастером France-Visas под ситуацию заявителя."
        ),
        checked_at="2026-12-12",
    ),
    OfficialRule(
        id="it-tour",
        country="Италия",
        category="tourism",
        title="Consolato Mosca — Turismo",
        url="https://consmosca.esteri.it/wp-content/uploads/2026/07/Turismo.pdf",
        summary=(
            "Для туристической визы требуются анкета, фото, загранпаспорт со сроком действия минимум 3 месяца "
            "после выезда из Шенгена, подтверждение проживания (бронь отеля или приглашение), "
            "билеты, медицинская страховка и финансовые гарантии (выписка со счёта)."
        ),
        checked_at="2026-12-12",
    ),
    OfficialRule(
        id="it-fees",
        country="Италия",
        category="fees",
        title="VMS — Как и где оплатить консульский сбор",
        url="https://italyvms.com/kak-i-gde-oplatit-konsulskij-sbor/",
        summary=(
            "При подаче через визовый центр VMS помимо консульского сбора оплачивается сервисный сбор ВЦ. "
            "Дополнительные услуги (доставка, СМС, копирование) оплачиваются отдельно."
        ),
        checked_at="2026-12-12",
    ),
    OfficialRule(
        id="it-centres",
        country="Италия",
        category="procedure",
        title="Consolato Mosca — Dove chiedere un visto",
        url="https://consmosca.esteri.it/it/servizi-consolari-e-visti/servizi-per-il-cittadino-straniero/visti/dove-chiedere-un-visto/",
        summary=(
            "Подача заявлений в московском консульском округе организована через аккредитованные "
            "визовые центры VMS по предварительной записи."
        ),
        checked_at="2026-12-12",
    ),
    OfficialRule(
        id="es-tour",
        country="Испания",
        category="tourism",
        title="BLS Москва — Туризм",
        url="https://www.blsspainrussia.ru/moscow/assets/pdf/Tourism_Russian.pdf",
        summary=(
            "Анкета заполняется на испанском или английском языке и подписывается лично. "
            "Нужны две цветные фотографии 3,5 × 4,5 см на белом фоне за последние 6 месяцев, "
            "загранпаспорт не старше 10 лет с двумя чистыми страницами и запасом минимум 3 месяца после выезда, "
            "бронь проживания на весь срок и страховка от 30 000 евро."
        ),
        checked_at="2026-12-12",
    ),
]

DEMO_CASES: list[CaseCard] = [
    CaseCard(
        case_id=17,
        destination_country="Франция",
        filing_city="Москва",
        outcome="approved",
        status="closed",
        processing_days=19,
        last_reported_at="2026-12-03",
        events=[
            CaseEvent("submitted", "2026-11-12"),
            CaseEvent("approved", "2026-12-01"),
            CaseEvent("passport_received", "2026-12-03"),
        ],
        note="Туризм, биометрический паспорт, выписка с движением за 3 месяца; паспорт доставил курьер.",
    ),
    CaseCard(
        case_id=65,
        destination_country="Франция",
        filing_city="Санкт-Петербург",
        outcome="approved",
        status="closed",
        processing_days=22,
        last_reported_at="2026-12-05",
        events=[
            CaseEvent("submitted", "2026-11-11"),
            CaseEvent("approved", "2026-12-03"),
            CaseEvent("passport_received", "2026-12-05"),
        ],
        note="Подача в СПб, виза на полгода, доставка курьером в другой город.",
    ),
    CaseCard(
        case_id=50,
        destination_country="Франция",
        filing_city="Регионы",
        outcome="approved",
        status="closed",
        processing_days=25,
        last_reported_at="2026-11-29",
        events=[
            CaseEvent("submitted", "2026-11-02"),
            CaseEvent("approved", "2026-11-27"),
            CaseEvent("passport_received", "2026-11-29"),
        ],
        note="Подача в региональном ВЦ (Орёл), рассмотрение заняло 25 календарных дней.",
    ),
    CaseCard(
        case_id=108,
        destination_country="Франция",
        filing_city="Москва",
        outcome="refused",
        status="closed",
        processing_days=16,
        last_reported_at="2026-12-01",
        events=[
            CaseEvent("submitted", "2026-11-15"),
            CaseEvent("refused", "2026-12-01"),
        ],
        note="Отказ по пункту обоснования цели поездки (неотслеживаемые отменяемые брони отелей).",
    ),
    CaseCard(
        case_id=201,
        destination_country="Италия",
        filing_city="Москва",
        outcome="approved",
        status="closed",
        processing_days=28,
        last_reported_at="2026-12-06",
        events=[
            CaseEvent("booked", "2026-10-20"),
            CaseEvent("submitted", "2026-11-06"),
            CaseEvent("approved", "2026-12-04"),
            CaseEvent("passport_received", "2026-12-06"),
        ],
        note="Туризм через VMS Москва, выдана виза под даты поездки + запас.",
    ),
    CaseCard(
        case_id=204,
        destination_country="Италия",
        filing_city="Санкт-Петербург",
        outcome="approved",
        status="closed",
        processing_days=31,
        last_reported_at="2026-12-02",
        events=[
            CaseEvent("submitted", "2026-11-01"),
            CaseEvent("approved", "2026-12-02"),
        ],
        note="Туризм, выписка с остатком и движением за 3 месяца, без дозапросов.",
    ),
    CaseCard(
        case_id=209,
        destination_country="Италия",
        filing_city="Москва",
        outcome="refused",
        status="closed",
        processing_days=24,
        last_reported_at="2026-11-28",
        events=[
            CaseEvent("submitted", "2026-11-04"),
            CaseEvent("refused", "2026-11-28"),
        ],
        note="Отказ из-за недостаточного остатка на счёте относительно длительности поездки.",
    ),
    CaseCard(
        case_id=301,
        destination_country="Испания",
        filing_city="Москва",
        outcome="approved",
        status="closed",
        processing_days=21,
        last_reported_at="2026-12-07",
        events=[
            CaseEvent("submitted", "2026-11-16"),
            CaseEvent("approved", "2026-12-07"),
        ],
        note="Подача через BLS Москва, полный пакет с выкупленными билетами и страховкой.",
    ),
    CaseCard(
        case_id=305,
        destination_country="Испания",
        filing_city="Санкт-Петербург",
        outcome="approved",
        status="closed",
        processing_days=26,
        last_reported_at="2026-12-04",
        events=[
            CaseEvent("submitted", "2026-11-08"),
            CaseEvent("approved", "2026-12-04"),
        ],
        note="Туризм, повторный шенген, выдана мультивиза на 3 месяца.",
    ),
    CaseCard(
        case_id=309,
        destination_country="Испания",
        filing_city="Москва",
        outcome="refused",
        status="closed",
        processing_days=18,
        last_reported_at="2026-11-30",
        events=[
            CaseEvent("submitted", "2026-11-12"),
            CaseEvent("refused", "2026-11-30"),
        ],
        note="Отказ: в анкете и бронях не совпадали даты прилёта.",
    ),
]

COUNTRY_DISCREPANCIES = {
    "Франция": [
        "Официально срок рассмотрения заявлен от 15 календарных дней, в свежих кейсах чатов фактический срок чаще 19–25 дней.",
        "В чатах доля отказов выглядит выше годовой статистики Еврокомиссии (14.2%), так как об отказах пишут чаще, чем о стандартных одобрениях.",
        "С 14.04.2025 строго проверяют наличие биометрического паспорта (10-летнего) для взрослых заявителей.",
    ],
    "Италия": [
        "Фактические сроки рассмотрения в чатах (24–31 день) выше стандартного ориентира 15 дней, особенно перед праздниками.",
        "Заявители в чатах отмечают более внимательную проверку финансового остатка и движения средств за последние 3 месяца.",
    ],
    "Испания": [
        "BLS Москва строго проверяет соответствие анкеты, броней и билетов — расхождения в датах часто приводят к отказу.",
        "Фактический срок в свежих сообщениях — около 18–26 дней; запись в BLS требует регулярного мониторинга слотов.",
    ],
}
