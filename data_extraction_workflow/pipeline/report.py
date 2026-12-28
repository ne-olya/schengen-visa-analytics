"""Aggregate completed extraction records and evaluate labelled message windows."""

from collections import Counter, defaultdict
from decimal import Decimal
import json

from psycopg.rows import dict_row

SHADOW_SKIP_CONFIDENCE = 0.8


def usd(value):
    return str(value.quantize(Decimal("0.000000001")))


def is_skipped(result):
    return (result or {}).get("choice") == "skip" and (result or {}).get("confidence", 0) >= SHADOW_SKIP_CONFIDENCE


def f1(matches, predicted, expected):
    return round(2 * matches / (predicted + expected), 4) if predicted + expected else None


def routing_metrics(labels, jev):
    """Compare the effective confidence gate with preserving all ambiguous windows."""
    gold_routes = ("event", "needs_context", "skip")
    decisions = {route: {"keep": 0, "discard": 0} for route in gold_routes}
    raw = {route: {"send": 0, "unclear": 0, "skip": 0} for route in gold_routes}
    for label in labels:
        key = label["chat_id"], label["id"]
        answer = jev[key]
        gold = label["route"]
        raw[gold][answer["choice"]] += 1
        decisions[gold]["discard" if is_skipped(answer) else "keep"] += 1

    tp = decisions["event"]["keep"] + decisions["needs_context"]["keep"]
    fn = decisions["event"]["discard"] + decisions["needs_context"]["discard"]
    fp = decisions["skip"]["keep"]
    tn = decisions["skip"]["discard"]

    def ratio(n, d):
        return round(n / d, 4) if d else None

    return {
        "threshold": SHADOW_SKIP_CONFIDENCE,
        "raw_choice_by_gold": raw,
        "decision_by_gold": decisions,
        "keep_precision": ratio(tp, tp + fp),
        "keep_recall": ratio(tp, tp + fn),
        "keep_f1": f1(tp, tp + fp, tp + fn),
        "discard_precision": ratio(tn, tn + fn),
        "discard_recall": ratio(tn, tn + fp),
        "accuracy": ratio(tp + tn, len(labels)),
    }


def evaluate(labels, qwen, jev):
    expected = Counter()
    direct = Counter()
    cascade = Counter()
    correct_direct_routes = correct_cascade_routes = filtered_positive = 0
    anchor_true = anchor_direct = anchor_cascade = 0

    def facts(events, key):
        return Counter((key, event["event_type"], event.get("occurred_on")) for event in events)

    for label in labels:
        key = (label["chat_id"], label["id"])
        extraction = qwen[key]
        predicted = extraction["events"]
        gate = is_skipped(jev.get(key))
        route = "event" if predicted else extraction["action"]
        anchor = label["anchor_message_id"]
        expected.update(facts(label["events"], key))
        direct.update(facts(predicted, key))
        if not gate:
            cascade.update(facts(predicted, key))
        correct_direct_routes += route == label["route"]
        correct_cascade_routes += ("skip" if gate else route) == label["route"]
        filtered_positive += gate and label["route"] == "event"
        if anchor is not None and label["route"] == "event":
            anchor_true += 1
            right = extraction.get("anchor_message_id") == anchor
            anchor_direct += right
            anchor_cascade += right and not gate

    expected_count = sum(expected.values())
    def score(p, routes, anchors):
        hits = sum((expected & p).values())
        total = sum(p.values())
        return {"events_predicted": total, "events_exact": hits, "event_f1": f1(hits, total, expected_count),
                "correct_routes": routes, "correct_anchors": anchors}

    gate_available = all((l["chat_id"], l["id"]) in jev for l in labels)
    return {
        "windows": len(labels), "gold_routes": dict(Counter(l["route"] for l in labels)),
        "gold_events": expected_count, "gold_anchors": anchor_true,
        "qwen": score(direct, correct_direct_routes, anchor_direct),
        "jev_qwen_shadow": score(cascade, correct_cascade_routes, anchor_cascade) if gate_available else None,
        "positive_windows_filtered": filtered_positive,
        "jev_routing": routing_metrics(labels, jev) if gate_available else None,
    }


def report(connection, *, run_id, gold=None):
    results = {"qwen": {}, "jev": {}}
    totals = defaultdict(Decimal)
    stages = {}
    share = defaultdict(Decimal)
    casts = Counter()
    with connection.cursor(row_factory=dict_row) as cursor:
        for record in cursor.execute("""
            SELECT stage, status, window_refs, results, cost_usd, reserved_usd, input_tokens, output_tokens, error_kind
            FROM llm_calls WHERE run_id=%s ORDER BY call_id
        """, (run_id,)):
            stage = record["stage"]
            entry = stages.setdefault(stage, {"attempts": 0, "ok": 0, "in": 0, "out": 0, "pack_of_five": 0})
            entry["attempts"] += 1
            entry["in"] += record["input_tokens"] or 0
            entry["out"] += record["output_tokens"] or 0
            if record["cost_usd"] is None:
                totals[stage + "_unsettled"] += record["reserved_usd"]
            else:
                totals[stage] += record["cost_usd"]
                if stage == "qwen":
                    refs = record["window_refs"]
                    for pair in refs:
                        share[tuple(pair)] += record["cost_usd"] / len(refs)
            if record["status"] == "ok":
                entry["ok"] += 1
                entry["pack_of_five"] += len(record["window_refs"]) == 5
                for item in record["results"]:
                    results[stage][item["chat_id"], item["message_id"]] = item
            else:
                casts[stage, record["error_kind"] or "reserved"] += 1

        groups = cursor.execute("""
            SELECT s.chat_id, s.username,
              (SELECT COUNT(*) FROM messages m WHERE m.chat_id=s.chat_id) AS messages,
              (SELECT COUNT(*) FROM messages m WHERE m.chat_id=s.chat_id AND m.text ~ '[^[:space:]]') AS text_messages,
              (SELECT COUNT(*) FROM cases c WHERE c.chat_id=s.chat_id) AS cases,
              (SELECT COUNT(*) FROM cases c WHERE c.chat_id=s.chat_id AND c.status='closed') AS closed_cases,
              (SELECT COUNT(*) FROM case_events e WHERE e.source_chat_id=s.chat_id) AS events,
              (SELECT COUNT(*) FROM case_events e WHERE e.source_chat_id=s.chat_id AND e.occurred_on IS NOT NULL) AS dated_events
            FROM telegram_sources s ORDER BY s.chat_id
        """).fetchall()
        counts = cursor.execute("""
            SELECT event_type, COUNT(*) AS events FROM case_events GROUP BY event_type ORDER BY event_type
        """).fetchall()

    qwen, jev = results["qwen"], results["jev"]
    for stage, entry in stages.items():
        entry["cost_usd"] = usd(totals[stage])
        entry["unsettled_upper_usd"] = usd(totals[stage + "_unsettled"])
        entry["windows"] = len(results[stage])
    both = qwen.keys() & jev.keys()
    discarded = {key for key, result in jev.items() if is_skipped(result)}
    result = {
        "run_id": run_id, "stages": stages, "completed_both": len(both),
        "api_billed_usd": usd(totals["qwen"] + totals["jev"]),
        "api_unsettled_upper_usd": usd(totals["qwen_unsettled"] + totals["jev_unsettled"]),
        "errors": {f"{stage}:{kind}": count for (stage, kind), count in casts.items()},
        "database": groups, "event_types": counts,
        "qwen_routes": dict(Counter(row["action"] for row in qwen.values())),
        "qwen_review_reasons": dict(Counter(row["reason"] for row in qwen.values() if row.get("reason"))),
        "jev_routes": dict(Counter(row["choice"] for row in jev.values())),
        "shadow": {
            "threshold": SHADOW_SKIP_CONFIDENCE, "discarded": len(discarded),
            "discarded_qwen_event_windows": sum(bool(qwen[key]["events"]) for key in discarded & qwen.keys()),
            "cost_allocated_usd": usd(totals["jev"] + sum((cost for key, cost in share.items() if key not in discarded), Decimal(0))),
        } if both else None,
    }
    if gold:
        chat_ids = {row["username"]: row["chat_id"] for row in groups}
        sources = {"fr": "visa_france_chat", "uk": "uk_visa_chat"}
        labels = [json.loads(line) for line in gold.read_text(encoding="utf-8").splitlines() if line.strip()]
        for label in labels:
            label["chat_id"] = chat_ids[sources[label["source"]]]
        ready = [l for l in labels if (l["chat_id"], l["id"]) in qwen]
        result["evaluation"] = {
            "labelled": len(labels), "compared": len(ready),
            **{split: evaluate([l for l in ready if l["sample"] == split], qwen, jev)
               for split in ("random", "challenge")},
            "total": evaluate(ready, qwen, jev),
        }
    return result
