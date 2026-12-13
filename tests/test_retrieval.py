"""Synthetic fixtures only. No network or private messages required."""

import json
from unittest.mock import Mock

import pytest
import requests

from retrieval import prepare as p
from retrieval.search import Retriever, project


def source():
    return json.loads((p.ROOT / "sources.json").read_text(encoding="utf8"))[0]


def test_html_and_cache(tmp_path, monkeypatch):
    body = "France-Visas information about supporting documents for tourists travelling to France is here."
    html = f"""<html><head><meta property="article:published_time" content="2025-01-03"></head>
    <body><nav>junk</nav><main><script>junk</script><div class="advertisement">junk</div>
    <p>{body}</p><p>{body}</p></main><footer>junk</footer></body></html>"""
    get = Mock(return_value=Mock(content=html.encode(), url=source()["url"]))
    monkeypatch.setattr(requests, "get", get)
    doc = p.download(source(), tmp_path)
    assert doc["text"] == body
    assert doc["published_at"] == "2025-01-03" and doc["updated_at"] is None
    assert doc["downloaded_at"] and doc["mode"] == "download"
    assert p.download(source(), tmp_path) == doc and get.call_count == 1


def test_pdf(tmp_path):
    # Minimal valid single-page PDF with an embedded test string.
    body = b"BT /F1 12 Tf 10 100 Td (" + b"test document " * 8 + b") Tj ET"
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Count 1/Kids[3 0 R]>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        b"<</Length %d>>\nstream\n" % len(body) + body + b"\nendstream",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    start = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(
        b"%010d 00000 n \n" % n for n in offsets
    )
    pdf += b"trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start
    assert "test document" in p.extract(pdf)[0]
    saved = tmp_path / "test.pdf"
    saved.write_bytes(pdf)
    sample = {**source(), "required_text": "test document"}
    doc, _ = p.collect(
        sample, tmp_path, p.parse, manual=(saved, "2025-01-01T10:00:00Z")
    )
    assert doc["mode"] == "manual" and doc["stale"]
    assert (tmp_path / "originals" / doc["sha256"]).read_bytes() == pdf


def test_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(requests, "get", Mock(side_effect=requests.Timeout()))
    assert p.download({"id": "missing", "url": "https://example.org"}, tmp_path) is None
    doc = p.download(source(), tmp_path)
    assert doc is None
    with pytest.raises(RuntimeError, match="no documents"):
        p.prepare(tmp_path)
    report = json.loads((tmp_path / "report.json").read_text())
    assert all(r["status"] == "unavailable" for r in report["sources"])


def test_chunks():
    blocks = list(p.split("one two three four five six seven", 10))
    assert len(blocks) > 1 and all(len(b) <= 10 for b in blocks)
    assert " ".join(blocks) == "one two three four five six seven"
    assert (
        len(
            list(
                p.unique(
                    [
                        dict(country="Spain", text="A  B"),
                        dict(country="Spain", text="a b"),
                    ]
                )
            )
        )
        == 1
    )


@pytest.fixture
def corpus(tmp_path):
    rows = [
        dict(
            id=str(i),
            country=c,
            source_type="official",
            text="Страховка для туриста",
            published_at=None,
            updated_at="2025-03-01",
        )
        for i, c in enumerate(["France", "Spain", "Italy"])
    ]
    rows.append(dict(rows[0], id="duplicate"))
    rows.append(
        dict(rows[0], id="eu", country="EU", text="Medical insurance", updated_at=None)
    )
    (tmp_path / "chunks.jsonl").write_text(
        "\n".join(map(json.dumps, rows)), encoding="utf8"
    )
    return tmp_path


@pytest.mark.parametrize("country", ["France", "Spain", "Italy"])
def test_rules(corpus, country):
    engine = Retriever(corpus, semantic=False, cases_path=corpus / "absent")
    rows = engine.search("Какая страховка нужна?", country, min_score=0.2)
    assert [r["country"] for r in rows] == [country, "EU"]
    assert len(engine.search("страховка", country, top_k=1)) == 1
    assert (
        engine.search("погода")
        == engine.search("страховка", source_type="telegram")
        == []
    )
    assert len(engine.search("страховка", country, date_to="2025-03-01")) == 1
    assert not engine.search("страховка", date_from="2025-03-02")


def test_stale_and_summary(corpus):
    engine = Retriever(corpus, semantic=False)
    for row in engine.rows:
        row["expires_at"] = "2020-01-01T00:00:00+00:00"
    assert not engine.search("страховка")
    assert all(r["stale"] for r in engine.search("страховка", include_stale=True))
    for row in engine.rows:
        row["mode"] = "summary"
    assert not engine.search("страховка", include_stale=True)


def test_case(corpus):
    card = dict(
        case_id=42,
        destination_country="Франция",
        last_reported_at="2026-02-13T16:30:00Z",
        events=[dict(type="refused", date="2026-02-10", quote="Secret", url="private")],
        filing_city="Secret",
    )
    path = corpus / "cards.jsonl"
    path.write_text(json.dumps(card), encoding="utf8")
    engine = Retriever(corpus, semantic=False, cases_path=path)
    rows = engine.search(
        "отказ во Франции", source_type="telegram", date_from="2026-02-13"
    )
    assert (
        rows[0]["case_id"] == 42
        and "Secret" not in str(rows)
        and "private" not in str(rows)
    )
    assert not engine.search("отказ", "Italy")
    assert not engine.search("отказ", date_to="2026-02-12")
    assert not engine.search("отказ", source_type="official")
    assert project(dict(card, case_id="Secret")) is None
    assert project(dict(card, events=[dict(type="Secret")])) is None


def test_stale_index(corpus):
    import numpy as np

    np.savez(corpus / "index.npz", model="wrong", digest="wrong")
    with pytest.raises(ValueError, match="Rebuild"):
        Retriever(corpus)
