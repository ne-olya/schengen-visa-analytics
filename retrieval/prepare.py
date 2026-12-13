"""Download public documents and build a local, inspectable corpus."""

import argparse
import contextlib
import io
import json
import re
import textwrap
import unicodedata
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup
from pypdf import PdfReader

from .collection import atomic, collect, save

ROOT = Path(__file__).parent
DATA = ROOT.parent / "data/processed/retrieval"
CHUNK_SIZE = 300


def clean(text):
    seen = set()
    for line in unicodedata.normalize("NFKC", text).splitlines():
        line = " ".join(re.sub("[\u200b\ufeff\u00ad]", "", line).split())
        if line and (len(line) < 25 or line.casefold() not in seen):
            seen.add(line.casefold())
            yield line


def extract(raw):
    dates = {}
    if raw.startswith(b"%PDF"):
        pages = PdfReader(io.BytesIO(raw)).pages
        text = "\n".join(p.extract_text() for p in pages)
        text = re.sub(r"(?m)^\s*EN\s+\d*\s*EN\s*$", "", text)
        text = re.sub(r"(?<![.!?])\n(?!\s*(?:\d+[.)]|-|Article |ANNEX))", " ", text)
    else:
        soup = BeautifulSoup(raw, "html.parser")
        for key, prop in [
            ("published_at", "published_time"),
            ("updated_at", "modified_time"),
        ]:
            meta = soup.find("meta", property="article:" + prop)
            if meta and meta.get("content"):
                with contextlib.suppress(ValueError):
                    dates[key] = (
                        datetime.fromisoformat(meta["content"].replace("Z", "+00:00"))
                        .date()
                        .isoformat()
                    )
        for tag in soup.select(
            "header,footer,nav,script,style,noscript,aside,form,iframe,.advertisement,.breadcrumb,.cookie-banner,[hidden],[role=navigation]"
        ):
            tag.decompose()
        main = soup.find("article") or soup.find("main") or soup.body or soup
        for tag in main.select("p,li,h1,h2,h3,h4,tr,br,div"):
            tag.insert_after("\n")
        text = main.get_text(" ")
    text = "\n".join(clean(text))
    if len(text) < 80 or re.search(
        "Access denied|Just a moment|Enable JavaScript|403 Forbidden", text, re.I
    ):
        raise ValueError("empty or blocked document")
    return text, dates


def passport_note(raw):
    # This table has one column per country. Never index flattened rows from other states.
    pdf = PdfReader(io.BytesIO(raw))
    table = pdf.pages[64].extract_text(extraction_mode="layout")
    notes = pdf.pages[65].extract_text(extraction_mode="layout")
    row = table.partition("RUSSIAN FEDERATION")[2].partition("Diplomatic passport")[0]
    if "Ordinary passport" not in row or "C19" not in row:
        raise ValueError("Check Russian passport table and page numbers")
    sections = re.split(r"\n\s*\n", notes)
    for section in sections:
        if "C19 (with comments)" in section:
            note = " ".join(section.replace("C19 (with comments)", "").split())
            note = note.partition("C20 (with comments)")[0].strip()
            if (
                note.startswith("Non-biometric")
                and "French visa" in note
                and note.endswith("expired.")
            ):
                return "RUSSIAN FEDERATION — Ordinary passport — France (C19)\n" + note
    raise ValueError("Check France C19 note and exceptions")


def parse(raw, source):
    if source["id"] == "it-directive":
        page = (
            PdfReader(io.BytesIO(raw)).pages[0].extract_text(extraction_mode="layout")
        )
        text = page.split("TABLA A")[0].strip()
        if "SUSSISTENZA" not in text or "partecipanti" not in text:
            raise ValueError("Check financial table layout")
        return text, {"pages": [1]}
    if source["id"] == "eu-passports":
        return passport_note(raw), {"pages": [65, 66]}
    if not raw.startswith(b"%PDF") and not re.search(
        rb"<(?:html|head|body|main|article|p)\b", raw, re.I
    ):
        raise ValueError("Expected HTML or PDF")
    text, dates = extract(raw)
    if re.search(
        r"captcha|bot manager|accesso temporaneamente limitato|you have been blocked",
        text,
        re.I,
    ):
        raise ValueError("Blocked or challenge page")
    if source.get("required_text", "").casefold() not in text.casefold():
        raise ValueError("Source marker missing; review page identity")
    if source["id"] in {"fr-guide", "fr-entry"}:
        text = text.partition("Who can help me?")[0]
        if source["id"] == "fr-entry":
            text = "Non-European\n" + text.rsplit("\nNon-European\n", 1)[-1]
    if source["id"] == "fr-mfa":
        for key, label in [("published_at", "Published"), ("updated_at", "Updated")]:
            match = re.search(
                label + r" on\s*:\s*([A-Za-z]+ \d+)(?:st|nd|rd|th) (\d{4})", text
            )
            if match:
                with contextlib.suppress(ValueError):
                    dates[key] = (
                        datetime.strptime(" ".join(match.groups()), "%B %d %Y")
                        .date()
                        .isoformat()
                    )
    if source["id"] == "es-apply":
        text = text.partition("long-arrow-alt")[0].partition(
            "Примечание: Кандидаты, подающие документы на долгосрочные"
        )[0]
        text = text.rsplit("КАК ПОДАТЬ ДОКУМЕНТЫ", 1)[-1]
    text = focus(dict(source, text=text))["text"].strip()
    if len(text) < 80:
        raise ValueError("Missing relevant section")
    return text, dates


def download(source, directory, refresh=False):
    return collect(source, directory, parse, refresh=refresh)[0]


def focus(doc):
    if doc["id"] == "es-fees":
        # Exclude navigation, ads and unrelated rows of the multi-category tariff table.
        text = doc["text"]
        sections = []
        for start, end in [
            ("Наш сайт содержит", "Каждый заявитель обязан"),
            ("Ниже Вы можете ознакомиться с тарифами", "Бизнес"),
            (
                "За обработку документов дополнительно",
                "Обращаем Ваше внимание, что визовый центр",
            ),
        ]:
            section, found, _ = text.partition(start)[2].partition(end)
            if found:
                sections.append(" ".join((start + section).split()))
        if len(sections) != 3:
            raise ValueError("BLS layout changed")
        return dict(doc, text="\n".join(sections))
    return doc


def split(text, size=CHUNK_SIZE):
    block = ""
    for line in clean(re.sub(r"(?<!\d\.)(?<=[.!?]) +(?=[А-ЯA-Z])", "\n", text)):
        # Leave space for a short heading or a trailing line of a PDF paragraph.
        width = size - 60 if size >= 200 and len(line) > size else size
        for part in textwrap.wrap(line, width):
            heading = part.endswith("?") or re.match(r"^(Article \d+|\d+[.)] )", part)
            if block and (
                len(block) + len(part) >= size
                or (heading and len(block) >= 45)
                or (
                    len(block) > 95
                    and len(part) > 75
                    and not part.startswith("This period")
                )
            ):
                yield block
                block = ""
            block = (block + " " + part).strip()
    if block:
        yield block


TOPICS = {
    "insurance": r"assicurazione sanitaria|medical insurance|insurance covering|медицинск\w* страхован|страховое покрытие",
    "finance": r"finanziari|financial means|resources required|mezzi di sussistenza|финансовые гарантии|выписк\w* с банковского",
    "restrictions": r"non-biometric|multiple-?\s*entry|небиометрич",
    "processing": r"processing time|срок\w* рассмотрения|период рассмотрения",
    "fees": r"visa cost|visa fee|сервисный сбор|визовый сбор",
    "appointment": r"предварительной записи|appointment|appuntamento",
}


def fragments(doc, size=CHUNK_SIZE):
    # Keep column headings and passport exceptions with the rule.
    blocks = (
        [doc["text"]]
        if doc["id"] in {"eu-passports", "it-directive"}
        else split(doc["text"], size)
    )
    for i, text in enumerate(blocks):
        topics = [
            key for key, pattern in TOPICS.items() if re.search(pattern, text, re.I)
        ]
        yield dict(
            doc,
            document_id=doc["id"],
            id=f"{doc['id']}:{i}",
            text=text,
            category=topics[0] if topics else doc["category"],
            topics=topics,
        )


def unique(rows):
    seen = set()
    for row in rows:
        key = row["country"], " ".join(row["text"].lower().split())
        if key not in seen:
            seen.add(key)
            yield row


def prepare(directory=DATA, refresh=False, *, manual=None, max_age=7, offline=False):
    directory.mkdir(exist_ok=True, parents=True)
    sources = json.loads((ROOT / "sources.json").read_text(encoding="utf8"))
    docs = []
    checks = []
    if max_age < 1:
        raise ValueError("max_age must be positive")
    if manual and manual[0] not in {s["id"] for s in sources}:
        raise ValueError("Unknown ID in sources.json")
    for source in sources:
        upload = (
            (Path(manual[1]), manual[2])
            if manual and manual[0] == source["id"]
            else None
        )
        doc, check = collect(
            source,
            directory,
            parse,
            refresh=refresh,
            manual=upload,
            max_age=max_age,
            offline=offline or bool(manual and not refresh),
        )
        check["topics"] = [
            key
            for key, pattern in TOPICS.items()
            if doc and re.search(pattern, doc["text"], re.I)
        ]
        checks.append(check)
        if doc:
            docs.append(doc)
        print(source["id"], check["status"], check.get("error") or "")
    report = {
        "max_age_days": max_age,
        "sources": checks,
        "changed": [c["id"] for c in checks if c["status"] == "changed"],
        "unavailable": [c["id"] for c in checks if c["status"] == "unavailable"],
        "stale": [c["id"] for c in checks if c["mode"] and c["stale"]],
    }
    save(directory / "report.json", report)
    if refresh:
        save(directory / "last-refresh.json", report)
    docs = list(unique(docs))
    if not docs:
        raise RuntimeError("no documents available")
    chunks = list(unique(chunk for doc in docs for chunk in fragments(doc)))
    for name, rows in [("documents", docs), ("chunks", chunks)]:
        atomic(
            directory / f"{name}.jsonl",
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode(),
        )
    for d in docs:
        print(
            d["id"],
            d["mode"],
            len(d["text"]),
            sum(c["document_id"] == d["id"] for c in chunks),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh", action="store_true")
    mode.add_argument("--offline", action="store_true")
    parser.add_argument(
        "--import-file", dest="manual", nargs=3, metavar=("ID", "PATH", "RECEIVED_AT")
    )
    parser.add_argument("--max-age", type=int, default=7)
    prepare(**vars(parser.parse_args()))
