"""Measure retrieval and optional generation against the sprint's case snapshot."""

from decimal import Decimal
import json
from pathlib import Path
from statistics import median

from ..pipeline import rag


def benchmark(connection, labels: Path, *, generate: bool = False):
    samples = [json.loads(line) for line in labels.read_text(encoding="utf-8").splitlines() if line.strip()]
    if generate and len(samples) > 20:
        raise ValueError("The paid benchmark is limited to 20 questions, with a $0.005 ceiling per question")
    rows = []
    for sample in samples:
        question, expected = sample["question"], sample["expected"]
        filters = {key: sample[key] for key in ("country", "city", "event") if key in sample}
        cards = rag.search(connection, question, **filters)
        retrieved = [card["case_id"] for card in cards]
        found = len(set(retrieved) & set(expected))
        recall = found / len(expected) if expected else None
        row = {"question": question, "expected": expected, "retrieved": retrieved, "recall": recall}
        if generate:
            row["answer"] = rag.answer(question, cards, budget=Decimal("0.005"))
        rows.append(row)
    positive = [row for row in rows if row["expected"]]
    billed = [row["answer"]["usage"] for row in rows if generate and row["answer"]["usage"]]
    known_cost = sum((Decimal(item["cost_usd"]) for item in billed if item["cost_usd"] is not None), Decimal(0))
    return {
        "questions": len(rows),
        "with_reference_cases": len(positive),
        "hit_at_5": sum(bool(row["recall"]) for row in positive),
        "recall_at_5": round(sum(row["recall"] for row in positive) / len(positive), 4) if positive else None,
        "generation_calls": len(billed),
        "known_generation_cost_usd": str(known_cost),
        "median_generation_latency_ms": median([item["latency_ms"] for item in billed]) if billed else None,
        "rows": rows,
    }
