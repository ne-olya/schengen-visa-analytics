"""Контракты данных между UI и бэкендом (совместимы с retrieval Таисии и case_cards Георгия)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class OfficialRule:
    id: str
    country: str          # "Франция" | "Италия" | "Испания"
    category: str         # "documents" | "procedure" | "tourism" | "fees"
    title: str
    url: str
    summary: str
    checked_at: str       # YYYY-MM-DD


@dataclass
class CaseEvent:
    type: str             # search_started | booked | submitted | approved | refused | withdrawn | passport_ready | passport_received
    date: str | None = None
    reported_at: str | None = None


@dataclass
class CaseCard:
    case_id: int
    destination_country: str
    filing_city: str
    outcome: str | None   # approved | refused | withdrawn | None
    status: str           # open | in_progress | closed
    processing_days: int | None
    last_reported_at: str
    events: list[CaseEvent] = field(default_factory=list)
    note: str = ""        # обезличенная сводка без ПД


@dataclass
class CountryStats:
    country: str
    filing_city: str      # "Все города" или конкретный город
    period_label: str     # например, "последние 90 дней"
    sample_size: int
    median_days: float | None
    p75_days: float | None
    chat_refusal_rate: float | None       # доля отказов по чатам (0..1)
    ec_official_refusal_rate: float | None  # официальная статистика Еврокомиссии (0..1)
    ec_year: str
    slot_situation: str


@dataclass
class CountryProfile:
    country: str
    filing_city: str
    stats: CountryStats
    official_rules: list[OfficialRule]
    recent_cases: list[CaseCard]
    discrepancies: list[str]


@dataclass
class ChatAnswer:
    answer: str
    official_sources: list[OfficialRule] = field(default_factory=list)
    case_sources: list[CaseCard] = field(default_factory=list)
    insufficient_data: bool = False
    checked_at: str = "2026-12-12"
