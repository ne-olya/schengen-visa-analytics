"""Opt-in search features. No arbitrary city or evidence string is returned."""

import re

from .evidence import normalize

CITIES = {
    "Москва": r"москв[ауыeеой]*",
    "Санкт-Петербург": r"(?:санкт )?петербург[аеу]?|питер[аеу]?|спб",
    "Орёл": r"орел|орл[еау]",
    "Казань": r"казан[ьи]",
    "Ростов-на-Дону": r"ростов[аеу]? на дону",
    "Саратов": r"саратов[аеу]?",
    "Самара": r"самар[аеыу]",
    "Мурманск": r"мурманск[аеу]?",
    "Екатеринбург": r"екатеринбург[аеу]?",
    "Новосибирск": r"новосибирск[аеу]?",
    "Краснодар": r"краснодар[аеу]?",
    "Ереван": r"ереван[аеу]?",
    "Нижний Новгород": r"нижн\w+ новгород[аеу]?",
    "Уфа": r"уф[аеуы]",
    "Пермь": r"перм[ьи]",
    "Владивосток": r"владивосток[аеу]?",
}
TAGS = {
    "delivery": "курьер|достав|привез|привёз",
    "income": "ндфл|справк.{0,15}доход",
    "booking": "брон",
    "single_entry": "однократ|одноразов",
    "student": "студент|учеб",
    "flight": "авиабилет|перелет",
    "invitation": "приглашен",
    "insurance": "страхов|полис",
}


def city(text):
    return next(
        (
            name
            for name, pattern in CITIES.items()
            if re.search(r"\b(?:" + pattern + r")\b", text)
        ),
        None,
    )


def private_features(card):
    raw = card.get("filing_city")
    name = city(normalize(raw)) if isinstance(raw, str) else None
    tags = frozenset(tag for tag in card.get("mentions") or [] if tag in TAGS)
    return name, tags


def case_score(query, requested_city, features, events, base):
    if re.search(
        r"официальн|статистик|сколько (?:случаев|заяв|кейсов)|в среднем|сегодня", query
    ):
        return None
    name, tags = features
    if requested_city and requested_city != name:
        return None
    requested = {tag for tag, pattern in TAGS.items() if re.search(pattern, query)}
    if "отказ" in query and "отказ" not in events:
        return None
    if "отказ" in query and "отказ" in events:
        base = max(0.4, base)
    if requested_city or requested & tags:
        base = (
            max(0.4, base) + 0.10 * bool(requested_city) + 0.24 * len(requested & tags)
        )
    return base
