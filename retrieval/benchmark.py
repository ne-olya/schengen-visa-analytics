"""Reproducible retrieval-only evaluation. No generation or external services."""

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from .encoders import E5, REVISION
from .prepare import CHUNK_SIZE, DATA, ROOT, fragments, unique
from .search import THRESHOLD, WEIGHTS, Retriever, build, embedder, read, tokens

LOCK = ROOT / "quality.lock.json"
SIZES = (300, 420, 600)
GRID = [WEIGHTS, (0.70, 0.20, 0.10), (0.40, 0.35, 0.25)]
THRESHOLDS = (0.30, 0.38, 0.46)


def questions(split):
    return read(ROOT / f"{split}.jsonl")


def relevant(q, row):
    if "case_id" in row:
        return row["case_id"] in q["expected"]
    pairs = [(doc, q["contains"]) for doc in q["expected"]]
    pairs.extend(q.get("alternative_evidence", {}).items())
    text = " ".join(row["text"].casefold().split())
    return any(
        row["document_id"] == doc and span.casefold() in text for doc, span in pairs
    )


def measure(engine, qs, kind="official", **options):
    positives = []
    negatives = []
    latency = []
    for q in qs:
        t = perf_counter()
        rows = engine.search(
            q["question"], q["country"], source_type=kind, top_k=5, **options
        )
        latency.append((perf_counter() - t) * 1000)
        if not q["expected"]:
            negatives.append(not rows)
            continue
        hits = [i for i, row in enumerate(rows, 1) if relevant(q, row)]
        positives.append((hits, not rows, len(q["expected"])))
    stats = {"positive": len(positives), "negative": len(negatives)}
    for k in (1, 3, 5):
        # One evidence target per official question. Case judgments may contain several IDs.
        stats[f"recall@{k}"] = (
            mean(min(1, sum(i <= k for i in hits) / n) for hits, _, n in positives)
            if positives
            else None
        )
    stats["mrr@5"] = (
        mean(1 / h[0] if h else 0 for h, _, _ in positives) if positives else None
    )
    stats["precision@5"] = (
        mean(len(h) / 5 for h, _, _ in positives) if positives else None
    )
    stats["correct_abstention"] = mean(negatives) if negatives else None
    stats["false_abstention"] = (
        mean(empty for _, empty, _ in positives) if positives else None
    )
    stats["ms"] = mean(latency) if latency else None
    return {k: round(v, 5) if isinstance(v, float) else v for k, v in stats.items()}


def audit():
    dev, test = questions("dev") + questions("test"), questions("final")
    if set(x["topic"] for x in dev) & set(x["topic"] for x in test):
        raise ValueError("Shared intent")
    texts = [x["question"] for x in dev + test]
    normalized = [" ".join(tokens(t)) for t in texts]
    if set(normalized[: len(dev)]) & set(normalized[len(dev) :]):
        raise ValueError("Duplicate question")
    vectors = np.array(list(embedder(True).embed(texts, query=True)))
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    scores = vectors[: len(dev)] @ vectors[len(dev) :].T
    for i, j in zip(*np.where(scores >= 0.90), strict=True):
        print(
            round(float(scores[i, j]), 3),
            dev[i]["id"],
            test[j]["id"],
            dev[i]["question"],
            test[j]["question"],
        )
    print("Maximum similarity", float(scores.max()))


def signature():
    files = [
        "dev.jsonl",
        "test.jsonl",
        "final.jsonl",
        "search.py",
        "prepare.py",
        "benchmark.py",
        "evidence.py",
        "encoders.py",
        "case_features.py",
        "cases.py",
    ]
    with np.load(DATA / "index.npz") as index:
        if str(index["model"]) != E5 or str(index["revision"]) != REVISION:
            raise ValueError("Rebuild E5 index")
        vector_hash = hashlib.sha256(index["vectors"].tobytes()).hexdigest()
    rows = [(r["id"], r["text"]) for r in read(DATA / "chunks.jsonl")]
    return {
        "model": E5,
        "revision": REVISION,
        "vectors": vector_hash,
        "weights": list(WEIGHTS),
        "threshold": THRESHOLD,
        "size": CHUNK_SIZE,
        "corpus": hashlib.sha256(
            json.dumps(rows, ensure_ascii=False).encode()
        ).hexdigest(),
        "hashes": {
            f: hashlib.sha256(
                (ROOT / f).read_text(encoding="utf8").encode()
            ).hexdigest()
            for f in files
        },
    }


def compare():
    dev = questions("dev")
    for size in SIZES:
        path = DATA if size == CHUNK_SIZE else DATA / str(size)
        if path != DATA:
            path.mkdir(exist_ok=True)
            rows = unique(
                c for d in read(DATA / "documents.jsonl") for c in fragments(d, size)
            )
            raw = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
            file = path / "chunks.jsonl"
            if (
                not file.exists()
                or file.read_text(encoding="utf8") != raw
                or not (path / "index.npz").exists()
            ):
                file.write_text(raw, encoding="utf8")
                build(path)
        engine = Retriever(path)
        available = sum(
            any(relevant(q, r) for r in engine.rows) for q in dev if q["expected"]
        )
        print("size", size, len(engine.rows), "intact", available, flush=True)
        context = [
            ("fr-entry", ["€32.50", "€65", "€120"]),
            ("fr-guide", ["90 days", "180 days"]),
            ("eu-general", ["15 days", "45 days"]),
            ("es-tour", ["счета", "операциями"]),
            ("es-tour", ["самозанятых", "КНД"]),
            ("eu-passports", ["15 years", "expired"]),
            ("it-tour", ["30.000", "rimpatrio"]),
        ]
        for doc, terms in context:
            if not any(
                row["document_id"] == doc and all(term in row["text"] for term in terms)
                for row in engine.rows
            ):
                print("Missing joint context", doc, terms)
        for weights in GRID:
            for threshold in THRESHOLDS:
                print(
                    weights,
                    threshold,
                    measure(engine, dev, weights=weights, min_score=threshold),
                    flush=True,
                )


def telegram(connection, labels, use_features=False):
    engine = Retriever.from_postgres(connection, use_features=use_features)
    print(Counter(r["country"] for r in engine.rows if r["source_type"] == "telegram"))
    print(measure(engine, labels, "telegram"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode",
        choices=["audit", "compare", "freeze", "dev", "test", "final", "telegram"],
    )
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--use-features", action="store_true")
    args = parser.parse_args()
    if args.mode == "audit":
        audit()
    elif args.mode == "compare":
        compare()
    elif args.mode == "freeze":
        with LOCK.open("x", encoding="utf8") as file:
            json.dump(signature(), file, indent=2)
            file.write("\n")
    elif args.mode == "telegram":
        import psycopg

        labels = [
            q
            for q in read(args.labels)
            if q.get("country") in ("Франция", "Италия", "Испания")
        ]
        with psycopg.connect(os.environ["RETRIEVAL_TEST_DSN"]) as conn:
            telegram(conn, labels, args.use_features)
    else:
        if (
            args.mode == "final"
            and json.loads(LOCK.read_text(encoding="utf8")) != signature()
        ):
            raise SystemExit(
                "Configuration, corpus or labels differ from the frozen run"
            )
        print(measure(Retriever(), questions(args.mode)))
