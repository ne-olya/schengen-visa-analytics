"""Source lifecycle tests with synthetic local documents."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
import requests

from retrieval import prepare as p
from retrieval.collection import collect

SOURCE = dict(
    id="sample",
    country="France",
    url="https://example.org/visa",
    category="fees",
    language="en",
    title="Test",
    required_text="fees",
)
HTML = b"<html><body><p>Information about fees for people who wish to apply for a tourist visa at this visa centre.</p></body></html>"


def test_refresh(tmp_path, monkeypatch):
    def response(data):
        return Mock(content=data, url=SOURCE["url"])

    new = HTML.replace(b"fees", b"updated fees")
    get = Mock(
        side_effect=[
            response(HTML),
            response(HTML),
            response(HTML + b" "),
            response(new),
            requests.Timeout(),
            response(HTML.replace(b"visa", b"captcha")),
            response(HTML.replace(b"fees", b"other")),
        ]
    )
    monkeypatch.setattr(requests, "get", get)
    for expected in ["new", "unchanged", "bytes_changed", "changed"]:
        current, report = collect(SOURCE, tmp_path, p.parse, refresh=True)
        assert report["status"] == expected
    assert current["sha256"] == hashlib.sha256(new).hexdigest()
    for _ in range(3):
        saved, report = collect(SOURCE, tmp_path, p.parse, refresh=True)
        assert report["status"] == "unavailable" and saved == current
        assert (tmp_path / "originals" / saved["sha256"]).read_bytes() == new


def test_manual_and_age(tmp_path, monkeypatch):
    get = Mock(side_effect=AssertionError("offline"))
    monkeypatch.setattr(requests, "get", get)
    file = tmp_path / "test.html"
    file.write_bytes(HTML)
    old = (datetime.now(timezone.utc) - timedelta(days=12)).isoformat()
    doc, check = collect(SOURCE, tmp_path, p.parse, manual=(file, old))
    assert doc["downloaded_at"] == old and doc["mode"] == "manual"
    assert check["last_success_at"] is None and check["stale"]
    assert (
        doc["url"] == SOURCE["url"]
        and doc["sha256"] == hashlib.sha256(HTML).hexdigest()
    )
    cached, _ = collect(SOURCE, tmp_path, p.parse, offline=True, max_age=30)
    assert not cached["stale"]
    for bad in ["2099-12-01T10:00:00Z", "2024-01-01", "2020-01-01T00:00:00Z"]:
        with pytest.raises(ValueError):
            collect(SOURCE, tmp_path, p.parse, manual=(file, bad))
    (tmp_path / "originals" / doc["sha256"]).write_bytes(b"corrupt")
    assert collect(SOURCE, tmp_path, p.parse, offline=True)[0] is None


def test_old_summary_is_not_evidence(tmp_path):
    (tmp_path / "sample.json").write_text(
        json.dumps(dict(SOURCE, mode="summary", text="fake"))
    )
    assert not collect(SOURCE, tmp_path, p.parse, offline=True)[0]


def test_manual_cli_report(tmp_path, monkeypatch):
    file = tmp_path / "saved.html"
    file.write_bytes(HTML.replace(b"Information", b"France-Visas information"))
    monkeypatch.setattr(requests, "get", Mock(side_effect=AssertionError("offline")))
    p.prepare(
        tmp_path, manual=("fr-steps", file, datetime.now(timezone.utc).isoformat())
    )
    rows = [
        json.loads(line)
        for line in (tmp_path / "chunks.jsonl").read_text(encoding="utf8").splitlines()
    ]
    assert len({c["id"] for c in rows}) == len(rows) > 0
    assert all(
        c["url"]
        and c["category"]
        and c["language"]
        and c["document_id"]
        and c["sha256"]
        for c in rows
    )
    checks = json.loads((tmp_path / "report.json").read_text(encoding="utf8"))[
        "sources"
    ]
    assert checks[0]["mode"] == "manual" and checks[1]["status"] == "missing"
