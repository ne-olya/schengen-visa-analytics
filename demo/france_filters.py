"""Evidence constraints for the French demo. No dependency on index order."""

import re
from collections import defaultdict
from datetime import date

SEARCH = "search_started"
BOOK = "booked"
SUBMIT = "submitted"
YES = "approved"
NO = "refused"
READY = "passport_ready"
RECEIVE = "passport_received"
DECISION = "decision"

# Match the entire phrase before looking for a standalone word like «запись».
EVENT = re.compile(
    r"(?P<search_started>(?:поиск|искал|начал\w* искать)\w* (?:дат\w* |мест\w* )?запис\w*)"
    r"|(?P<booked>запис\w*)"
    r"|(?P<submitted>пода(?:ч|л|в|н|ют)\w*|сдач\w* документ\w*)"
    r"|(?P<approved>одобр\w*|дали визу|положительн\w* решени\w*)"
    r"|(?P<refused>отказ\w*|отрицательн\w* решени\w*)"
    r"|(?P<passport_ready>готовност\w*(?: паспорт\w*)?|паспорт (?:был |уже )?готов\w*|готов\w* паспорт\w*)"
    r"|(?P<passport_received>выдач\w* паспорт\w*|забра\w*|выдач\w*|получ\w* (?:на руки )?паспорт\w*)"
    r"|(?P<decision>решени\w*)"
)
MONTHS = [
    "январ",
    "феврал",
    "март",
    "апрел",
    "ма",
    "июн",
    "июл",
    "август",
    "сентябр",
    "октябр",
    "ноябр",
    "декабр",
]
MONTH = r"\b(" + "|".join(m if m != "ма" else "ма[йяе]" for m in MONTHS) + r")\w*"
WHEN = re.compile(
    r"\b(?P<iso>\d{4}-\d\d-\d\d)\b|"
    r"\b(?P<num>\d{1,2}[./]\d{1,2}(?:[./]\d{4})?)\b|"
    r"(?:\b(?P<day>\d{1,2}) )?(?P<month>" + MONTH + r")(?: (?:подач\w* )?(?P<year>\d{4}))?|"
    r"\b(?P<onlyyear>20\d\d)\b"
)
AMOUNTS = {
    "один": 1,
    "одну": 1,
    "два": 2,
    "две": 2,
    "три": 3,
    "трех": 3,
    "двух": 2,
    "четыре": 4,
    "пять": 5,
    "шесть": 6,
    "семь": 7,
    "восемь": 8,
    "девять": 9,
    "десять": 10,
    "одиннадцать": 11,
    "двенадцать": 12,
    "тринадцать": 13,
    "четырнадцать": 14,
    "пятнадцать": 15,
    "двадцать": 20,
}
DURATION = re.compile(
    r"\b(?:(?P<op>не более|не больше|не менее|не меньше|больше|меньше|дольше|менее|более|ровно|через|за)"
    r"(?: чем)?(?: на| через)? )?(?:(?P<n>\d+|"
    + "|".join(AMOUNTS)
    + r") )?(?P<unit>день|дня|дней|сут\w*|недел\w*|месяц\w*)\b"
)


def normalize(text):
    return " ".join(text.lower().replace("ё", "е").split())


def calendar_constraints(text, mentions):
    for match in WHEN.finditer(text):
        if match["onlyyear"]:
            y, m, d = int(match["onlyyear"]), None, None
        elif match["iso"]:
            y, m, d = map(int, match["iso"].split("-"))
        elif match["num"]:
            d, m, *years = map(int, re.split("[./]", match["num"]))
            y = years[0] if years else None
        else:
            m = next(i for i, stem in enumerate(MONTHS, 1) if match["month"].startswith(stem))
            y = int(match["year"]) if match["year"] else None
            d = int(match["day"]) if match["day"] else None
        # A following event in the next clause must not steal the previous date.
        before = [e for e in mentions if e.end() <= match.start()]
        after = [e for e in mentions if e.start() >= match.end()]
        kind = None
        inside = [e for e in mentions if match.start() <= e.start() < match.end()]
        if inside:
            kind = inside[0].lastgroup
        elif before and not re.search(r"[,.;]", text[before[-1].end() : match.start()]):
            kind = before[-1].lastgroup
        elif after:
            kind = after[0].lastgroup
        elif before:
            kind = before[-1].lastgroup
        yield kind, (y, m, d)


def duration(text):
    if re.search(r"одним днем|в (?:тот же|один) день|в день одобр", text):
        return "=", 0, "day"
    if "следующий день" in text:
        return "=", 1, "day"
    for match in DURATION.finditer(text):
        word = match["n"]
        if not (match["op"] or word):
            continue
        n = int(word) if word and word.isdigit() else AMOUNTS.get(word, 1)
        op = match["op"] or "="
        if match["unit"].startswith("недел"):
            n *= 7
        return op, n, "month" if match["unit"].startswith("месяц") else "day"
    return None


def interval_matches(start, end, rule):
    op, n, unit = rule
    if end < start:
        return False
    if unit == "month":
        from calendar import monthrange

        year, month = divmod(start.month - 1 + n, 12)
        year += start.year
        if year > 9999:
            return False
        month += 1
        limit = date(year, month, min(start.day, monthrange(year, month)[1]))
        n = (limit - start).days
    delta = (end - start).days
    if op in ("больше", "более", "дольше"):
        return delta > n
    if op in ("меньше", "менее"):
        return delta < n
    if op in ("не больше", "не более"):
        return delta <= n
    if op in ("не меньше", "не менее"):
        return delta >= n
    return delta == n


def endpoints(text, events):
    # Explicit event pairs take priority over other stages in the query.
    for pair in re.finditer(r"\b(?:между |от )(.+?) (?:и|до) ([^,.!?]+)", text):
        start = EVENT.search(pair[1])
        end = EVENT.search(pair[2])
        if start and end:
            return start.lastgroup, end.lastgroup
    if RECEIVE in events and SUBMIT not in events:
        return next((k for k in (YES, NO, READY, DECISION) if k in events), SUBMIT), RECEIVE
    if READY in events and YES in events and SUBMIT not in events:
        return YES, READY
    if SEARCH in events and BOOK in events and SUBMIT not in events:
        return SEARCH, BOOK
    if SUBMIT in events and BOOK in events and not events & {READY, RECEIVE, YES, NO, DECISION}:
        return BOOK, SUBMIT
    return SUBMIT, next((k for k in (DECISION, YES, NO, READY, RECEIVE) if k in events), DECISION)


def negated_event(before, after):
    """Keep negation local to one event, without crossing another clause."""
    prefix = r"\b(?:без|нет|не было|не|не удалось|отсутствует|не указана?) (?:самой |самого )?$"
    suffix = (
        r"^(?: (?:в (?:этой )?(?:карточке|истории|анкете|записи|сообщении|чате|описании)"
        r"|пока|так и|еще|там|уже|вообще)){0,3} "
        r"(?:нет|не было|отсутству\w*|не (?:отмечен|указан|зафиксирован|состоял|был|упомянут)\w*)\b"
    )
    return bool(re.search(prefix, before) or re.match(suffix, after))


def case_filter(question, city, outcome):
    text = normalize(question)
    mentions = list(EVENT.finditer(text))
    absent = set()
    required = set()
    for e in mentions:
        missing = negated_event(text[: e.start()], text[e.end() :])
        (absent if missing else required).add(e.lastgroup)
    if outcome in absent:
        outcome = ""
    unknown = re.search(
        r"без (?:известного )?(?:исхода|результата)|(?:исход|результат).*не (?:указан|известен)",
        text,
    )
    if "даже если" in text or "независимо от" in text:
        unknown = False
    if re.search(r"исход неизвест|результат неизвест", text) and "даже если" not in text:
        unknown = True
    rule = duration(text)
    left, right = endpoints(text, required)
    calendar = list(calendar_constraints(text, mentions))
    dated = re.search(r"(?:известн\w*|точн\w*|\bс) дат\w*|датирован|по датам", text)
    if re.search(r"без дат|дата (?:неизвестна|не указана)", text):
        dated = None
    dated_kind = None
    if dated and mentions:
        dated_kind = next(
            (e.lastgroup for e in mentions if e.start() >= dated.end()), mentions[-1].lastgroup
        )
    unsupported = re.search(
        r"кратност|срок действия виз|длительность виз|дозапрос|дополнительн\w* документ|донести|собеседован|причин\w* отказ",
        text,
    )

    def matches(card):
        if unsupported or (city != "Все города" and city != (card["filing_city"] or "Не указан")):
            return False
        if (outcome and outcome != card["outcome"]) or (unknown and card["outcome"]):
            return False
        dates = defaultdict(set)
        present = set()
        for event in card["events"]:
            k = event["type"]
            present.add(k)
            if event["date"]:
                dates[k].add(date.fromisoformat(event["date"]))
        if present & {YES, NO}:
            present.add(DECISION)
        dates[DECISION] = dates[YES] | dates[NO]
        if absent & present or not required <= present:
            return False
        for kind, (y, m, d) in calendar:
            options = dates[kind] if kind else set().union(*dates.values())
            matching = {
                v
                for v in options
                if (y is None or v.year == y)
                and (m is None or v.month == m)
                and (d is None or v.day == d)
            }
            if not matching:
                return False
            if kind:
                dates[kind] = matching
        if (
            mentions
            and re.search(r"без дат|дата (?:неизвестна|не указана)", text)
            and dates[mentions[-1].lastgroup]
        ):
            return False
        if dated_kind and not dates[dated_kind]:
            return False
        if "в том же месяце" in text and not any(
            (a.year, a.month) == (b.year, b.month) for a in dates[left] for b in dates[right]
        ):
            return False
        if (
            "того же года" in text
            and SUBMIT in required
            and RECEIVE in required
            and not any(a.year == b.year for a in dates[SUBMIT] for b in dates[RECEIVE])
        ):
            return False
        # A dated readiness can prove order, never the decision date or duration.
        if (
            "после решения" in text
            and RECEIVE in required
            and not any(a < b for a in (dates[DECISION] or dates[READY]) for b in dates[RECEIVE])
        ):
            return False
        if rule or re.search(
            r"посчитать срок|между .* и .* прошло|сколько дней|новый год|срок рассмотр|ждал|за сколько",
            text,
        ):
            return any(
                (not rule or interval_matches(a, b, rule))
                and a <= b
                and ("новый год" not in text or a.year < b.year)
                for a in dates[left]
                for b in dates[right]
            )
        return True

    return matches


# Promote only passages whose text confirms the requested aspect. The lexical
# and vector scores still order passages with identical coverage.
ASPECTS = (
    (
        r"доверен|полномочи|представител|(?:муж|жен[ае]|родител|сын|дочь|друг)\b.*(?:подать|отнес|подаст|понес|подтверд)",
        r"доверен|родств",
    ),
    (
        r"запас действ|действи\w* (?:загран)?паспорт|(?:загран)?паспорт\w*.*(?:выезд|истека|страниц)|давност\w* выдачи",
        r"после .*выезда|чистыми страниц",
    ),
    (r"сервис|тариф|сбор|vfs.*(?:оплат|плат)", r"сервисный сбор"),
    (r"страхов|страхован|полис|репатриац", r"страхован|репатриац"),
    (r"фото|сним[ок]|icao", r"фотограф"),
    (r"\bотел|гостиниц|брон|(?:средств|денег).*границ", r"брони отеля"),
    (r"подпис\w*.*анкет|анкет\w*.*подпис|опекун", r"опекун"),
    (r"небиометр|пятилетн|5-летн", r"небиометр"),
    (r"срок\w* рассмотр|ожидани\w* решени|дней на решени", r"решение принимают"),
    (r"повторн\w*.*(?:отпечат|биомет)|личн\w* явк", r"повторно"),
    (r"90/180|наклейк|отсчет шенгенск|срок\w* пребыван", r"180-дневн"),
)
UNSUPPORTED = re.compile(
    r"справк|работодател|самозанят|зарплат|выписк|остат[оа]к|на счет|банк|доход"
    r"|ретуш|пиксел|\bфон(?:а|е)?\b|размер\w* фото"
    r"|расписан|час\w* (?:работ|прием)|время (?:работ|заканч|откры)|по (?:понедельник|вторник|средам|четверг|пятниц)"
    r"|страхов\w* компани|картой|карт[ау] мир|возврат|вернут|бесплатн"
    r"|доставк|парковк|фотокабин|восстанов\w* парол|собеседован"
)


# Specific attributes need explicit textual evidence, not just a topic hit.
DETAILS = re.compile(
    r"\b(линз|цвет|очк|оправ|одежд|головн|разрешени[ея] сним|скид|льгот|рассроч|"
    r"пенсионер|студент|инвалид|комисс|франшиз|график|выходн\w* дн|перевод|апостил|заверен|легализац|"
    r"скан|курьер|почт|электронн|онлайн|дистанционн|e-mail|email|факс|загруз|пересыл|пересл|"
    r"оригинал|копи(?=[яиюей])|свидетельств|распечата|нотариальн|авиабилет|спонсор)\w*\b"
)


def coverage(question, row):
    body = normalize(row[4])
    return sum(
        bool(re.search(proof, body)) for query, proof in ASPECTS if re.search(query, question)
    )


def rerank(question, ranked):
    query = normalize(question)
    ranked[:5] = sorted(ranked[:5], key=lambda row: coverage(query, row), reverse=True)


def context(question, ranked):
    query = normalize(question)
    if not ranked or UNSUPPORTED.search(query):
        return []
    aspects = [proof for pattern, proof in ASPECTS if re.search(pattern, query)]
    details = {m[1] for m in DETAILS.finditer(query)}
    # Preserve the entire lexical stem. Inflections of the same word may vary.
    remaining = set(aspects)
    result = []
    for score, lexical, _, url, answer in ranked[:5]:
        if any(
            not re.search(r"\b" + re.escape(detail) + r"\w*\b", normalize(answer))
            for detail in details
        ):
            continue
        if not aspects:
            return [{"url": url, "text": answer}] if lexical >= 0.65 and score >= 0 else []
        supported = {p for p in remaining if re.search(p, normalize(answer))}
        if supported:
            result.append({"url": url, "text": answer})
            remaining -= supported
        if not remaining:
            return result
    return []
