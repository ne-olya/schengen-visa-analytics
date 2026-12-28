"""Score case assignment and field extraction against reviewed Telegram messages."""

import argparse
from collections import Counter
import json
from pathlib import Path


APP_FIELDS = ("destination_country", "filing_country", "filing_city", "visa_type", "purpose", "citizenship")
OUTCOMES = {"approved", "refused", "withdrawn"}
ALIASES = {
    "спб": "санкт-петербург", "питер": "санкт-петербург", "мск": "москва", "екб": "екатеринбург",
    "рф": "россия", "шенген": "шенгенская", "шенгенская виза": "шенгенская",
    "туристическая": "туризм", "туристическая поездка": "туризм",
}


def normalize(value):
    value = " ".join(value.casefold().replace("ё", "е").split())
    return ALIASES.get(value, value)


def metrics(expected, predicted):
    overlap = expected & predicted
    tp, gold, output = sum(overlap.values()), sum(expected.values()), sum(predicted.values())
    return {
        "tp": tp, "fp": output - tp, "fn": gold - tp, "gold": gold,
        "precision": tp / output if output else None,
        "recall": tp / gold if gold else None,
        "f1": 2 * tp / (gold + output) if gold + output else None,
    }


def feature_sets(key, row):
    features = {k: Counter() for k in (*APP_FIELDS, "outcome", "event_type", "event_date", "event_type_and_date")}
    profile = row.get("application") or {}
    for field in APP_FIELDS:
        if value := profile.get(field):
            features[field][(key, normalize(value))] += 1
    for event in row["events"]:
        kind, when = event["event_type"], event.get("occurred_on")
        if kind in OUTCOMES:
            features["outcome"][(key, kind)] = 1
        features["event_type"][(key, kind)] += 1
        features["event_type_and_date"][(key, kind, when)] += 1
        if when is not None:
            features["event_date"][(key, kind, when)] += 1
    return features


def evaluate(gold, predictions):
    expected, predicted = Counter(), Counter()
    expected_fields = {k: Counter() for k in feature_sets(None, {"events": []})}
    predicted_fields = {k: Counter() for k in expected_fields}
    routes, errors = Counter(), []
    multi_total = multi_collapsed = 0
    for key, target in gold.items():
        result = predictions[key]
        route = "event" if result["events"] else result["action"]
        routes[(target["route"], route)] += 1
        if target.get("multi_applicant"):
            multi_total += 1
            multi_collapsed += result.get("anchor_message_id") is not None
        for row, sink in ((target, expected), (result, predicted)):
            if (anchor := row.get("anchor_message_id")) is not None:
                sink[(key, anchor)] += 1

        fields_errors = []
        if target["route"] != "needs_context":
            target_features, result_features = feature_sets(key, target), feature_sets(key, result)
            for field in expected_fields:
                expected_fields[field].update(target_features[field])
                predicted_fields[field].update(result_features[field])
                if target_features[field] != result_features[field]:
                    fields_errors.append(field)
        if route != target["route"] or fields_errors or target.get("anchor_message_id") != result.get("anchor_message_id"):
            errors.append({"chat_id": key[0], "message_id": key[1], "source": target["source"],
                           "expected_route": target["route"], "actual_route": route, "fields": fields_errors})
    gold_dates, model_dates = expected_fields["event_date"], predicted_fields["event_date"]
    date_types = sorted({key[1] for key in gold_dates.keys() | model_dates.keys()})
    date_metrics = {kind: metrics(
        Counter({key: count for key, count in gold_dates.items() if key[1] == kind}),
        Counter({key: count for key, count in model_dates.items() if key[1] == kind}),
    ) for kind in date_types}
    return {
        "windows": len(gold), "field_windows": sum(r["route"] != "needs_context" for r in gold.values()),
        "dates_by_event": date_metrics,
        "case_assignment": metrics(expected, predicted),
        "fields": {key: metrics(gold_field, predicted_fields[key]) for key, gold_field in expected_fields.items()},
        "routing": [{"expected": pair[0], "predicted": pair[1], "count": count} for pair, count in sorted(routes.items())],
        "multi_applicant": {"total": multi_total, "collapsed_to_one": multi_collapsed},
        "errors": errors,
    }


def evaluate_pairs(labels, assignments):
    """Assess links using the cases actually stored for each source message."""
    expected, predicted, pairs = Counter(), Counter(), []
    for label in labels:
        chat = label["chat_id"]
        earlier, later = label["earlier_message_id"], label["later_message_id"]
        key = (chat, earlier, later)
        old_cases = set(assignments[(chat, earlier)]["case_ids"])
        new_cases = set(assignments[(chat, later)]["case_ids"])
        shared = old_cases & new_cases
        if label["same_case"]:
            expected[key] += 1
        if shared:
            predicted[key] += 1
        if not old_cases or not new_cases:
            decision = "missing_case"
        elif shared:
            decision = "same_case"
        else:
            decision = "separate_cases"
        pairs.append({
            **label, "earlier_case_ids": sorted(old_cases), "later_case_ids": sorted(new_cases),
            "decision": decision,
        })
    return {
        "link_metrics": metrics(expected, predicted),
        "same_case": dict(Counter(row["decision"] for row in pairs if row["same_case"])),
        "different_cases": dict(Counter(row["decision"] for row in pairs if not row["same_case"])),
        "pairs": pairs,
    }


def evaluate_run(connection, run_id, gold_path, pairs_path=None):
    from psycopg.types.json import Jsonb

    gold = load(gold_path, "id")
    predictions = {}
    for (batch,) in connection.execute("""
        SELECT results FROM llm_calls
        WHERE run_id=%s AND stage='qwen' AND status='ok' ORDER BY call_id
    """, (run_id,)):
        for row in batch:
            key = row["chat_id"], row["message_id"]
            if key in gold:
                predictions[key] = row
    if missing := gold.keys() - predictions.keys():
        raise ValueError(f"Missing Qwen predictions for {sorted(missing)}")
    report = evaluate(gold, predictions)
    if pairs_path:
        labels = read_pairs(pairs_path)
        keys = {(label["chat_id"], label[field]) for label in labels
                for field in ("earlier_message_id", "later_message_id")}
        assignments = {}
        for chat_id, mid, cases in connection.execute("""
            WITH focus AS (
                SELECT * FROM jsonb_to_recordset(%s) AS ref(chat_id bigint, message_id bigint)
            )
            SELECT f.chat_id, f.message_id, ARRAY(
                SELECT e.case_id FROM case_events e
                WHERE (e.source_chat_id, e.source_message_id)=(f.chat_id, f.message_id)
                UNION
                SELECT c.case_id FROM cases c
                WHERE (c.chat_id, c.anchor_message_id)=(f.chat_id, f.message_id)
            )
            FROM focus f
        """, (Jsonb([{"chat_id": chat, "message_id": mid} for chat, mid in sorted(keys)]),)):
            assignments[chat_id, mid] = {"case_ids": cases}
        report["pair_evaluation"] = evaluate_pairs(labels, assignments)
    return report


def read_pairs(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load(path, id_field):
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            key = row["chat_id"], row[id_field]
            if key in rows:
                raise ValueError(f"Duplicate row: {key}")
            rows[key] = row
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gold", type=Path)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--pairs", type=Path, help="Manually labeled pairs (JSONL)")
    parser.add_argument("--assignments", type=Path, help="Stored case IDs per source message (JSONL)")
    args = parser.parse_args()
    gold, predictions = load(args.gold, "id"), load(args.predictions, "message_id")
    if missing := gold.keys() - predictions.keys():
        parser.error(f"Missing predictions for {sorted(missing)}")
    if bool(args.pairs) != bool(args.assignments):
        parser.error("--pairs and --assignments must be provided together")
    report = evaluate(gold, predictions)
    if args.pairs:
        labels = read_pairs(args.pairs)
        assignments = load(args.assignments, "message_id")
        keys = {(label["chat_id"], label[field]) for label in labels
                for field in ("earlier_message_id", "later_message_id")}
        if missing := keys - assignments.keys():
            parser.error(f"Missing case assignments for {sorted(missing)}")
        report["pair_evaluation"] = evaluate_pairs(labels, assignments)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
