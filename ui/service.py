"""Сервисный слой UI: единый контракт для подключения реального RAG + генерации Оли."""
from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from statistics import median
from typing import Protocol

from ui.demo_data import (
    COUNTRY_DISCREPANCIES,
    COUNTRY_EN_TO_RU,
    DEMO_CASES,
    EC_OFFICIAL_REFUSAL,
    MVP_COUNTRIES,
    OFFICIAL_RULES,
    SLOT_SITUATION,
)
from ui.models import CaseCard, CaseEvent, ChatAnswer, CountryProfile, CountryStats, OfficialRule


class VisaAnalyticsService(Protocol):
    """Контракт бэкенда. Оля может подставить свою реализацию с Retriever + LLM."""

    def get_dashboard_stats(self, city: str = "Все города", period_days: int = 90) -> list[CountryStats]: ...

    def get_country_profile(self, country: str, city: str = "Все города") -> CountryProfile: ...

    def ask(self, question: str, country: str | None = None, city: str | None = None) -> ChatAnswer: ...


def _stems(text: str) -> set[str]:
    words = re.findall(r"[a-zа-яё0-9]+", text.lower().replace("ё", "е"))
    return {w if w.isdigit() else w[:5] for w in words if len(w) >= 3 or w.isdigit()}


def _compute_processing_days(events: list[CaseEvent]) -> int | None:
    submitted = next((e.date for e in events if e.type == "submitted" and e.date), None)
    decided = next((e.date for e in events if e.type in ("approved", "refused", "passport_ready") and e.date), None)
    if submitted and decided:
        try:
            delta = (date.fromisoformat(str(decided)) - date.fromisoformat(str(submitted))).days
            return delta if delta >= 0 else None
        except ValueError:
            return None
    return None


def load_case_cards_jsonl(path: Path) -> list[CaseCard]:
    """Читает обезличенные карточки из data/processed/case_cards.jsonl (формат PR #2)."""
    with path.open(encoding="utf-8") as file:
        return parse_case_cards(json.loads(line) for line in file if line.strip())


def parse_case_cards(rows) -> list[CaseCard]:
    cards: list[CaseCard] = []
    for raw in rows:
        country = COUNTRY_EN_TO_RU.get(raw.get("destination_country") or "", raw.get("destination_country") or "")
        if country not in MVP_COUNTRIES:
            continue
        city_raw = (raw.get("filing_city") or "").strip()
        if city_raw in ("Москва", "Санкт-Петербург"):
            city = city_raw
        elif city_raw:
            city = "Регионы"
        else:
            city = "Не указан"
        events = [
            CaseEvent(type=e.get("type", ""), date=e.get("date"), reported_at=e.get("reported_at"))
            for e in (raw.get("events") or [])
        ]
        cards.append(
            CaseCard(
                case_id=int(raw["case_id"]),
                destination_country=country,
                filing_city=city,
                outcome=raw.get("outcome"),
                status=raw.get("status") or ("closed" if raw.get("outcome") else "in_progress"),
                processing_days=_compute_processing_days(events),
                last_reported_at=str(raw.get("last_reported_at") or raw.get("updated_at") or "")[:10],
                events=events,
            )
        )
    return cards


OUT_OF_SCOPE_COUNTRIES = (
    "грец", "венгр", "герман", "португал", "австри", "нидерланд", "голланд",
    "финлянд", "польш", "чехи", "швейцар", "швеци", "норвег", "дани", "датск",
    "великобритан", "сша", "америк", "япон", "кита", "австрал", "канад",
)

UNANSWERABLE_PATTERNS = (
    "одобрят ли", "дадут ли мне", "какой шанс", "гарантир", "вероятность одобрения лично",
    "появятся слот", "откроют слот", "откроются слот", "выложат слот",
    "позвонят ли в отель", "аннулируют ли мою визу",
)


class DemoVisaAnalyticsService:
    """Рабочая реализация для прототипа UI и оффлайн-проверки eval-пайплайна.

    Если в `data/processed/case_cards.jsonl` лежат выгруженные карточки из БД Георгия,
    сервис подхватывает их автоматически; иначе использует встроенный демо-срез.
    """

    def __init__(
        self,
        rules: list[OfficialRule] | None = None,
        cases: list[CaseCard] | None = None,
        cases_jsonl: str | Path = "data/processed/case_cards.jsonl",
    ):
        self.rules = list(rules) if rules is not None else list(OFFICIAL_RULES)
        if cases is not None:
            self.cases = list(cases)
        else:
            p = Path(cases_jsonl)
            loaded = load_case_cards_jsonl(p) if p.exists() else []
            self.cases = loaded if loaded else list(DEMO_CASES)

    def _filter_cases(self, country: str | None = None, city: str = "Все города") -> list[CaseCard]:
        res = self.cases
        if country and country in MVP_COUNTRIES:
            res = [c for c in res if c.destination_country == country]
        if city and city != "Все города":
            res = [c for c in res if c.filing_city == city]
        return res

    def _cases_in_period(self, country, city, period_days):
        return self._filter_cases(country=country, city=city)

    def get_dashboard_stats(self, city: str = "Все города", period_days: int = 90) -> list[CountryStats]:
        out: list[CountryStats] = []
        for country in MVP_COUNTRIES:
            items = self._cases_in_period(country, city, period_days)
            days = sorted(c.processing_days for c in items if c.processing_days is not None)
            decided = [c for c in items if c.outcome in ("approved", "refused")]
            refused = [c for c in decided if c.outcome == "refused"]
            ec_rate, ec_year = EC_OFFICIAL_REFUSAL[country]
            p75 = days[int(0.75 * (len(days) - 1))] if days else None
            out.append(
                CountryStats(
                    country=country,
                    filing_city=city,
                    period_label=f"последние {period_days} дней",
                    sample_size=len(items),
                    median_days=round(float(median(days)), 1) if days else None,
                    p75_days=float(p75) if p75 is not None else None,
                    chat_refusal_rate=round(len(refused) / len(decided), 3) if decided else None,
                    ec_official_refusal_rate=ec_rate,
                    ec_year=ec_year,
                    slot_situation=SLOT_SITUATION[country],
                )
            )
        return out

    def get_country_profile(self, country: str, city: str = "Все города") -> CountryProfile:
        stats = next(s for s in self.get_dashboard_stats(city=city) if s.country == country)
        rules = [r for r in self.rules if r.country == country]
        cases = sorted(
            self._filter_cases(country=country, city=city),
            key=lambda c: c.last_reported_at,
            reverse=True,
        )
        return CountryProfile(
            country=country,
            filing_city=city,
            stats=stats,
            official_rules=rules,
            recent_cases=cases,
            discrepancies=list(COUNTRY_DISCREPANCIES.get(country, [])),
        )

    def _detect_country(self, question: str, country: str | None) -> str | None:
        if country and country in MVP_COUNTRIES:
            return country
        q = question.lower()
        found = []
        if "франц" in q or "france" in q or "vfs" in q:
            found.append("Франция")
        if "итал" in q or "italy" in q or "vms" in q:
            found.append("Италия")
        if "испан" in q or "spain" in q or "bls" in q:
            found.append("Испания")
        if len(found) == 1:
            return found[0]
        return None

    def ask(self, question: str, country: str | None = None, city: str | None = None) -> ChatAnswer:
        q_low = question.lower().replace("ё", "е")

        # 1. Явная проверка вопросов вне покрытия MVP или непредсказуемых прогнозов
        if any(stem in q_low for stem in OUT_OF_SCOPE_COUNTRIES):
            return ChatAnswer(
                answer=(
                    "По этой стране пока нет данных. "
                    "Сейчас в сервисе доступны три направления подачи из России: Франция, Италия и Испания. "
                    "Не могу дать подтверждённый ответ без проверенных источников."
                ),
                insufficient_data=True,
            )

        if any(pat in q_low for pat in UNANSWERABLE_PATTERNS):
            target_country = self._detect_country(question, country)
            if target_country:
                profile = self.get_country_profile(target_country, city=city or "Все города")
                ec_ok = (
                    f"{(1.0 - profile.stats.ec_official_refusal_rate) * 100:.1f}%"
                    if profile.stats.ec_official_refusal_rate is not None
                    else "—"
                )
                med = f"{profile.stats.median_days:.0f} дн." if profile.stats.median_days is not None else "—"
                top_rules = profile.official_rules[:2]
                top_cases = profile.recent_cases[:2]
                return ChatAnswer(
                    answer=(
                        f"Гарантировать или предсказать индивидуальное решение консульства и точное время открытия будущих слотов я не могу — недостаточно данных для прогноза.\n\n"
                        f"**На что можно ориентироваться по направлению «{target_country}»:**\n"
                        f"- Официальная доля одобрений ЕС ({profile.stats.ec_year}): **{ec_ok}**, медианный срок в свежих кейсах чатов — **{med}**.\n"
                        f"- Обстановка с записью: {profile.stats.slot_situation}\n"
                        f"- Проверьте базовые требования в официальных источниках ниже и свежие кейсы заявителей."
                    ),
                    official_sources=top_rules,
                    case_sources=top_cases,
                    insufficient_data=True,
                )
            return ChatAnswer(
                answer=(
                    "Недостаточно данных для прогноза: сервис не предсказывает индивидуальный исход "
                    "рассмотрения визы и не знает точное время открытия будущих слотов. "
                    "Уточните страну (Франция, Италия или Испания) — покажу официальные требования, статистику ЕС и похожие кейсы."
                ),
                insufficient_data=True,
            )

        target_country = self._detect_country(question, country)
        q_stems = _stems(question)

        # 2. Подбор официальных источников
        candidate_rules = [r for r in self.rules if not target_country or r.country == target_country]
        scored_rules = []
        for r in candidate_rules:
            score = len(q_stems & _stems(f"{r.title} {r.summary} {r.category} {r.country}"))
            if score > 0:
                scored_rules.append((score, r))
        scored_rules.sort(key=lambda x: -x[0])
        top_rules = [r for _, r in scored_rules[:3]]

        # Если вопрос про сравнение стран / выбор направления
        if not target_country and any(k in q_low for k in ("сравн", "какую стран", "куда лучше", "быстрее", "проще")):
            stats = self.get_dashboard_stats(city=city or "Все города")
            lines = ["Сравнение стран при подаче из России (кейсы чатов и официальная статистика ЕС):"]
            for s in stats:
                med = f"{s.median_days:.0f} дн." if s.median_days is not None else "нет данных"
                ec = f"{s.ec_official_refusal_rate * 100:.1f}%" if s.ec_official_refusal_rate is not None else "—"
                lines.append(
                    f"- **{s.country}**: медианный срок в чатах ~{med} (выборка {s.sample_size} кейс.), "
                    f"официальная доля отказов ЕС ({s.ec_year}) — {ec}."
                )
            lines.append("Примечание: в чатах об отказах пишут чаще, поэтому для оценки риска ориентируйтесь на статистику ЕС.")
            return ChatAnswer(
                answer="\n".join(lines),
                official_sources=self.rules[:3],
                case_sources=self.cases[:3],
                insufficient_data=False,
            )

        # 3. Подбор похожих обезличенных кейсов
        city_filter = city if city and city != "Все города" else "Все города"
        top_cases = self._filter_cases(country=target_country, city=city_filter)[:3]

        if not top_rules and not top_cases:
            return ChatAnswer(
                answer=(
                    "По вашему вопросу не нашлось подтверждённых фрагментов в официальных источниках "
                    "и обезличенных кейсах. Уточните страну (Франция, Италия или Испания) и интересующий аспект."
                ),
                insufficient_data=True,
            )

        # 4. Сборка структурированного ответа с разделением официальных правил и опыта чатов
        parts: list[str] = []
        if top_rules:
            parts.append("**По официальным источникам:**")
            for r in top_rules[:2]:
                parts.append(f"- {r.summary} (источник: {r.title}, проверено {r.checked_at}, {r.url})")
        if top_cases:
            outcome_ru = {"approved": "одобрено", "refused": "отказ", "withdrawn": "отозвано"}
            days = [c.processing_days for c in top_cases if c.processing_days is not None]
            days_note = f", медианный срок в показанных кейсах — {median(days):.0f} дн." if days else ""
            case_ids = ", ".join(f"#{c.case_id}" for c in top_cases)
            parts.append(
                f"\n**По обезличенному опыту из чатов** (кейсы {case_ids}{days_note}): "
                + "; ".join(
                    f"кейс #{c.case_id} ({c.filing_city}, {outcome_ru.get(c.outcome, 'в процессе')}, {c.processing_days} дн.)"
                    for c in top_cases
                )
                + ". Это личный опыт заявителей, он не гарантирует аналогичный результат."
            )

        return ChatAnswer(
            answer="\n".join(parts),
            official_sources=top_rules,
            case_sources=top_cases,
            insufficient_data=False,
        )


def build_service() -> VisaAnalyticsService:
    """The prototype runs offline unless RAG mode is explicitly enabled."""
    if os.getenv("VISA_MODE") == "rag":
        from ui.rag_service import build_rag_service

        return build_rag_service()
    return DemoVisaAnalyticsService()
