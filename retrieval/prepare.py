"""Download public documents and build a local, inspectable corpus."""

import argparse
import contextlib
import io
import json
import re
import textwrap
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
from pypdf.errors import PyPdfError

ROOT = Path(__file__).parent
DATA = ROOT.parent / "data/processed/retrieval"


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


def download(source, directory, refresh=False):
    cache = directory / (source["id"] + ".json")
    if cache.exists() and not refresh:
        doc = json.loads(cache.read_text(encoding="utf8"))
        if doc["url"] == source["url"]:
            return doc
    doc = {
        "source_type": "official",
        "published_at": None,
        "updated_at": None,
        **source,
    }
    summary = doc.pop("summary", None)
    try:
        response = requests.get(source["url"], timeout=(6, 25))
        response.raise_for_status()
        text, dates = extract(response.content)
        doc.update(
            dates,
            text=text,
            mode="download",
            downloaded_at=datetime.now(timezone.utc).isoformat(),
        )
    except (requests.RequestException, ValueError, PyPdfError) as error:
        print(source["id"], str(error)[:95])
        if cache.exists() and refresh:
            old = json.loads(cache.read_text(encoding="utf8"))
            if old["url"] == source["url"] and old["mode"] == "download":
                print("Keeping cached copy", old["downloaded_at"])
                return old
        if not summary:
            return None
        doc.update(
            text=summary,
            mode="summary",
            original_language=doc["language"],
            language="ru",
            downloaded_at=None,
        )
    cache.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf8")
    return doc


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
        if not sections:
            raise ValueError("BLS layout changed")
        return dict(doc, text="\n".join(sections))
    return doc


def split(text, size=420):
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
    "insurance": r"assicurazione sanitaria|medical insurance|медицинск\w* страхован|страховое покрытие",
    "finance": r"finanziari|financial means|финансовые гарантии|выписк\w* с банковского",
    "processing": r"processing time|срок\w* рассмотрения|период рассмотрения",
    "fees": r"visa cost|visa fee|сервисный сбор|визовый сбор",
    "appointment": r"предварительной записи|appointment|appuntamento",
}


def fragments(doc):
    for i, text in enumerate(split(doc["text"])):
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


def prepare(directory=DATA, refresh=False):
    directory.mkdir(exist_ok=True, parents=True)
    sources = json.loads((ROOT / "sources.json").read_text(encoding="utf8"))
    docs = []
    for source in sources:
        doc = download(source, directory, refresh)
        if doc:
            doc["issued_at"] = source.get("issued_at")
            try:
                docs.append(focus(doc))
            except ValueError as exc:
                print(source["id"], exc)
    docs = list(unique(docs))
    if not docs:
        raise RuntimeError("no documents available")
    chunks = list(unique(chunk for doc in docs for chunk in fragments(doc)))
    for name, rows in [("documents", docs), ("chunks", chunks)]:
        (directory / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf8",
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
    parser.add_argument("--refresh", action="store_true")
    prepare(refresh=parser.parse_args().refresh)
