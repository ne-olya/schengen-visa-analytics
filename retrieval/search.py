"""Hybrid retrieval over official texts and a safe projection of case_cards."""

import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import snowballstemmer
from rank_bm25 import BM25Okapi

from .prepare import DATA

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
WEIGHTS = (0.54, 0.30, 0.16)
THRESHOLD = 0.38
COUNTRIES = {"France": "франц", "Spain": "испан", "Italy": "итал"}
EVENTS = {
    "search_started": "начало поиска записи",
    "booked": "запись на подачу",
    "submitted": "подача документов",
    "approved": "одобрение",
    "refused": "отказ",
    "withdrawn": "отзыв заявления",
    "passport_ready": "паспорт готов",
    "passport_received": "получение паспорта",
}
STEM = snowballstemmer.stemmer("russian")
STOP = set(
    [
        "в",
        "на",
        "по",
        "как",
        "какая",
        "какой",
        "какие",
        "что",
        "где",
        "сколько",
        "когда",
        "есть",
        "нужен",
        "нужны",
        "надо",
        "для",
        "при",
        "за",
        "можно",
        "ли",
        "это",
        "у",
        "и",
        "с",
        "о",
        "из",
        "мне",
        "во",
        "кто",
        "туристической",
        "визы",
        "виза",
        "шенгенскую",
    ]
)
# Domain equivalents give exact matches even when the question and evidence use different scripts.
TERMS = [
    "страховка страхование полис assicurazione insurance",
    "паспорт загранпаспорт passaporto passport",
    "проживание размещение гостиница alloggio accommodation",
    "финансы финансовые деньги средства finanziari means resources sussistenza гарантии",
    "выписка банк bank statement банковский",
    "небиометрические biometric",
    "фотография фото fotografia foto photo",
    "сбор стоимость цена fee fees тариф cost стоит",
    "запись записаться appointment appuntamento",
    "документы документ документы documenti documents documentation",
    "сроки рассмотрение processing решение",
    "центр оператор центры centri centres",
    "москва москвы mosca moscow",
    "отказ отказали отказано",
    "одобрение одобрили одобрено",
    "получили получение забрали",
    "мультивиза многократная multiple",
    "пребывание дней days soggiorno giorni",
    "анкета formulario form",
    "подача подать подавать presentare apply",
    "истории кейсы опыт история",
]


def country_name(value):
    if not value:
        return None
    for name, prefix in COUNTRIES.items():
        if value.lower() == name.lower() or re.fullmatch(
            prefix + r"(?:ия|ию|ии|ией)", value.lower()
        ):
            return name
    raise ValueError(f"Unknown country {value}")


def stem(word):
    return STEM.stemWord(word.lower())


ALIASES = {
    stem(w): str(i) + "_term" for i, line in enumerate(TERMS) for w in line.split()
}


def tokens(text):
    words = re.findall(r"[^\W_]+", text.lower())
    return [
        ALIASES.get(s, s)
        for w in words
        if len(w) > 1
        and w not in STOP
        and not w.startswith(tuple(COUNTRIES.values()))
        and w not in ("france", "italy", "spain")
        for s in [stem(w)]
    ]


def iso(value):
    return date.fromisoformat(str(value)[:10]).isoformat() if value else None


def project(card):
    """Only numeric IDs, dates and closed vocabularies may leave this adapter."""
    if not isinstance(card, dict):
        return None
    cid = card.get("case_id")
    if type(cid) is not int or cid <= 0:
        return None
    try:
        country = country_name(card.get("destination_country"))
    except (ValueError, AttributeError):
        return None
    facts = []
    for event in card.get("events") or []:
        if not isinstance(event, dict):
            continue
        label = (
            EVENTS.get(event.get("type"))
            if isinstance(event.get("type"), str)
            else None
        )
        if label:
            facts.append(" ".join(filter(None, [iso(event.get("date")), label])))
    outcome = (
        EVENTS.get(card.get("outcome"))
        if card.get("outcome") in ("approved", "refused", "withdrawn")
        else None
    )
    if outcome and not any(f.endswith(outcome) for f in facts):
        facts.append(outcome)
    if not country or not facts:
        return None
    return dict(
        id=f"case:{cid}",
        case_id=cid,
        country=country,
        source_type="telegram",
        title="Telegram · личный опыт",
        category="case",
        language="ru",
        url=None,
        text="История заявителя. " + "; ".join(facts),
        published_at=iso(card.get("last_reported_at")),
        updated_at=iso(card.get("updated_at")),
        downloaded_at=None,
    )


def read(path):
    with Path(path).open(encoding="utf8") as file:
        return [json.loads(line) for line in file if line.strip()]


def embedder(offline):
    from fastembed import TextEmbedding

    return TextEmbedding(
        MODEL,
        cache_dir=str(DATA.parent / "models"),
        local_files_only=offline,
        threads=2,
    )


def build(directory=DATA):
    path = directory / "chunks.jsonl"
    model = embedder(False)
    vectors = np.array(list(model.embed([r["text"] for r in read(path)])))
    np.savez(
        directory / "index.npz",
        vectors=vectors,
        model=MODEL,
        digest=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    print(vectors.shape)


class Retriever:
    @classmethod
    def from_postgres(cls, connection, **kwargs):
        from .cases import load_cards

        return cls(cards=load_cards(connection), **kwargs)

    def __init__(self, directory=DATA, *, cases_path=None, cards=(), semantic=True):
        path = Path(directory) / "chunks.jsonl"
        self.rows = read(path)
        if cases_path and Path(cases_path).is_file():
            cards = read(cases_path)
        cases = list(filter(None, map(project, cards or ())))
        self.model = None
        if semantic:
            with np.load(path.with_name("index.npz")) as index:
                if (
                    index["model"] != MODEL
                    or index["digest"] != hashlib.sha256(path.read_bytes()).hexdigest()
                ):
                    raise ValueError("Rebuild index with python -m retrieval.search")
                vectors = index["vectors"]
            self.model = embedder(True)
            if cases:
                vectors = np.vstack(
                    [vectors, list(self.model.embed([x["text"] for x in cases]))]
                )
            self.vectors = vectors / np.maximum(
                np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9
            )
        self.rows.extend(cases)
        self.words = [tokens(row["text"]) for row in self.rows]
        self.bm = BM25Okapi(self.words) if any(self.words) else None

    def search(
        self,
        query,
        country=None,
        top_k=5,
        *,
        source_type=None,
        date_from=None,
        date_to=None,
        min_score=THRESHOLD,
        weights=WEIGHTS,
        include_stale=False,
    ):
        country = country_name(country)
        if country is None:
            mentioned = [
                c
                for c, p in COUNTRIES.items()
                if re.search(
                    r"\b(?:" + c + "|" + p + r"(?:ия|ию|ии|ией))\b", query, re.I
                )
            ]
            if len(mentioned) == 1:
                country = mentioned[0]
        start, end = iso(date_from), iso(date_to)
        terms = set(tokens(query))
        # Static documents cannot establish live appointment availability.
        live_slots = re.search(
            r"слот|свободн\w* (?:мест|окн|дат)", query, re.I
        ) and re.search(r"сейчас|сегодня|завтра|свободн|откроют|доступн", query, re.I)
        amount = re.search(r"сколько|размер|стоимост|сумм|цен[ау]", query, re.I)
        service_fee = re.search(r"сервисн\w* сбор|service fee", query, re.I)
        if not terms or not self.bm or top_k <= 0:
            return []
        lexical = self.bm.get_scores(sorted(terms))
        dense = np.zeros(len(self.rows))
        if self.model:
            vector = next(self.model.embed([query]))
            dense = self.vectors @ (vector / max(np.linalg.norm(vector), 1e-9))
        results = []
        current = datetime.now(timezone.utc)
        for i, row in enumerate(self.rows):
            if row["source_type"] == "official":
                if live_slots:
                    continue
                if (
                    amount
                    and service_fee
                    and not (
                        re.search(
                            r"сервисн\w* сбор|service (?:fee|charge)", row["text"], re.I
                        )
                        and re.search(
                            r"(?:€|EUR|руб|₽|евро)\s*\d|\d\s*(?:€|EUR|руб|₽|евро)",
                            row["text"],
                            re.I,
                        )
                    )
                ):
                    continue
            if row.get("mode") == "summary":
                continue
            expires = row.get("expires_at")
            stale = row.get("stale", False) or bool(
                expires and datetime.fromisoformat(expires) < current
            )
            if stale and not include_stale:
                continue
            if country and row["country"] not in (country, "EU"):
                continue
            if source_type and source_type != row["source_type"]:
                continue
            when = iso(
                row["published_at"]
                if row["source_type"] == "telegram"
                else row["updated_at"] or row["published_at"] or row.get("issued_at")
            )
            if (start and (not when or when < start)) or (
                end and (not when or when > end)
            ):
                continue
            hits = terms.intersection(self.words[i])
            coverage = len(hits) / len(terms)
            if not hits and dense[i] < 0.56:
                continue
            score = (
                weights[0] * float(dense[i])
                + weights[1] * coverage
                + weights[2] * max(0, lexical[i]) / (3 + abs(lexical[i]))
            )
            if not self.model:
                score = coverage
            if score >= min_score:
                results.append(dict(row, score=round(float(score), 6), stale=stale))
        seen = set()
        output = []
        for row in sorted(results, key=lambda r: -r["score"]):
            key = (
                row["source_type"],
                row["country"],
                " ".join(row["text"].lower().split()),
            )
            if key not in seen:
                output.append(row)
                seen.add(key)
            if len(output) == top_k:
                break
        return output


if __name__ == "__main__":
    build()
