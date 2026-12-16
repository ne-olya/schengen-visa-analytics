"""Collect verified originals only. Raw files and state stay outside Git."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import requests
from pypdf.errors import PyPdfError


def atomic(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(content)
    Path(f.name).replace(path)


def save(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode())


def now():
    return datetime.now(timezone.utc)


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt > now():
        raise ValueError(
            "Supply the actual acquisition timestamp with timezone, not in the future"
        )
    return dt.astimezone(timezone.utc).isoformat()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_cache(path, source):
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf8"))
    except (ValueError, UnicodeError):
        return None
    if doc.get("url") != source["url"] or doc.get("mode") not in {"manual", "download"}:
        return None
    if not doc.get("sha256"):
        # A first-generation cache has no original bytes to authenticate.
        return None
    raw = path.parent / "originals" / doc["sha256"]
    if (
        not raw.is_file()
        or sha(raw.read_bytes()) != doc["sha256"]
        or sha(doc["text"].encode()) != doc["text_sha256"]
    ):
        return None
    return doc


def fetch(source, manual):
    if manual:
        file, received = manual
        return file.read_bytes(), timestamp(received), source["url"]
    response = requests.get(source["url"], timeout=(6, 25))
    response.raise_for_status()
    final = response.url
    host = urlsplit(source["url"]).hostname
    if urlsplit(final).scheme != "https" or urlsplit(final).hostname not in {
        host,
        "www." + host,
    }:
        raise ValueError("Review redirect outside the registered HTTPS host")
    return response.content, now().isoformat(), final


def collect(
    source, directory, parse, *, refresh=False, manual=None, max_age=7, offline=False
):
    path = directory / (source["id"] + ".json")
    old = read_cache(path, source)
    doc = old
    if old:
        try:
            text, dates = parse(
                (directory / "originals" / old["sha256"]).read_bytes(), source
            )
            doc = dict(old, **dates, text=text, text_sha256=sha(text.encode()))
            old = doc
        except (ValueError, PyPdfError, KeyError, IndexError, EOFError) as exc:
            if offline:
                raise ValueError(f"{source['id']}: {exc}") from exc
            refresh = True
    report = {
        "id": source["id"],
        "url": source["url"],
        "category": source.get("category"),
        "status": "cached",
        "attempted_at": None,
        "error": None,
        "previous_sha256": old.get("sha256") if old else None,
    }
    if offline and not old:
        report["status"] = "missing"
    if manual or (not offline and (refresh or not old)):
        report["attempted_at"] = now().isoformat()
        try:
            raw, received, final = fetch(source, manual)
            if manual and old and received < old["downloaded_at"]:
                raise ValueError("Manual copy predates current version")
            text, dates = parse(raw, source)
            digest = sha(raw)
            text_hash = sha(text.encode())
            old_hash = sha(old["text"].encode()) if old else None
            if not old:
                report["status"] = "new"
            elif old_hash != text_hash:
                report["status"] = "changed"
            elif old["sha256"] != digest:
                report["status"] = "bytes_changed"
            else:
                report["status"] = "unchanged"
            raw_dir = directory / "originals"
            raw_dir.mkdir(exist_ok=True)
            atomic(raw_dir / digest, raw)
            checked = old.get("last_success_at") if old else None
            doc = {
                **source,
                "source_type": "official",
                "published_at": None,
                "updated_at": None,
                **dates,
                "text": text,
                "mode": "manual" if manual else "download",
                "downloaded_at": received,
                "resolved_url": final,
                "sha256": digest,
                "text_sha256": text_hash,
                "last_success_at": checked if manual else now().isoformat(),
            }
            save(path, doc)
        except (
            requests.RequestException,
            ValueError,
            PyPdfError,
            KeyError,
            IndexError,
            EOFError,
        ) as exc:
            if manual:
                raise
            report.update(
                status="unavailable", error=str(exc)[:300] or type(exc).__name__
            )
    if doc:
        reference = (
            doc.get("last_success_at")
            if doc["mode"] == "download"
            else doc["downloaded_at"]
        )
        expires = (
            datetime.fromisoformat(reference) + timedelta(days=max_age)
            if reference
            else None
        )
        stale = not expires or now() > expires
        doc = dict(
            doc,
            stale=stale,
            expires_at=expires.isoformat() if expires else None,
            issued_at=source.get("issued_at"),
        )
        report.update(
            {
                k: doc.get(k)
                for k in (
                    "mode",
                    "sha256",
                    "text_sha256",
                    "downloaded_at",
                    "last_success_at",
                    "expires_at",
                    "stale",
                )
            }
        )
    else:
        report.update(mode=None, stale=True, last_success_at=None)
    return doc, report
