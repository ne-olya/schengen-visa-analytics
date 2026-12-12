"""Case, event and usage ledger persistence."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
import re

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..pipeline.contracts import ACTIONS, APP_FIELDS, EVENT_TYPES, OUTCOMES, ACTIVE_PROMPTS, PROMPT_V2, focus_spans, parse_date, redact


def normalized(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def validate(window: dict, result, message, *, version: str | None = None) -> dict:
    """Bind event output to a known candidate and an actual excerpt of the focus."""
    def empty(action, reason=None):
        return {"action": action, "case_id": None, "events": [], "reason": reason}

    if not isinstance(result, dict) or result.get("action") not in ACTIONS:
        return empty("needs_context", "missing_or_invalid_result")
    action = result["action"]
    if action in ("skip", "needs_context"):
        return empty(action)
    if not message.author_key or message.author_kind not in ("user", "unknown"):
        return empty("needs_context", "unsupported_author")
    case_id = result.get("case_id")
    candidates = {c["case_id"]: c for c in window["candidates"]}
    if action == "update_case" and (type(case_id) is not int or case_id not in candidates):
        return empty("needs_context", "invalid_case_link")

    focus = next(m for m in window["messages"] if m["message_id"] == message.message_id)
    reference = normalized(focus["text"])
    focus_date = datetime.fromisoformat(focus["published_at"]).date()
    raw_events = result.get("events")
    if not isinstance(raw_events, list) or not raw_events or len(raw_events) > len(EVENT_TYPES):
        return empty("needs_context", "empty_events")
    valid_events = {}
    experimental = (version or ACTIVE_PROMPTS["qwen"]) == PROMPT_V2
    spans = focus_spans(window) if experimental else {}
    for item in raw_events:
        if not isinstance(item, dict):
            if experimental:
                continue
            return empty("needs_context", "invalid_event")
        kind = item.get("event_type")
        quote = item.get("quote")
        if experimental:
            span = item.get("span")
            if type(span) is not int or span not in spans:
                continue
            quote = spans[span]
            item = {**item, "source_message_id": message.message_id}
        if (kind not in EVENT_TYPES or item.get("source_message_id") != message.message_id
                or not isinstance(quote, str) or not 2 <= len(quote) <= 250
                or normalized(quote) not in reference or not any(c.isalnum() for c in quote)):
            if experimental:
                continue
            return empty("needs_context", "unsupported_evidence")
        event_date = parse_date(item.get("occurred_on"))
        event_date = event_date.isoformat() if event_date and event_date <= focus_date else None
        new_event = {
            "event_type": kind, "occurred_on": event_date,
            "source_message_id": message.message_id, "quote": quote,
        }
        if kind in valid_events and valid_events[kind] != new_event:
            return empty("needs_context", "ambiguous_repeated_event")
        valid_events[kind] = new_event

    if not valid_events:
        return empty("needs_context", "unsupported_evidence")

    reported_outcomes = {event for event in valid_events if event in OUTCOMES}
    prior_outcome = candidates.get(case_id, {}).get("outcome") if action == "update_case" else None
    if len(reported_outcomes) > 1 or (prior_outcome and reported_outcomes - {prior_outcome}):
        return empty("needs_context", "conflicting_outcome")

    application = result.get("application")
    if not isinstance(application, dict):
        application = {}
    profile = {
        field: (redact(value)[:100] or None) if isinstance(value := application.get(field), str) else None
        for field in APP_FIELDS
    }
    return {
        "action": action, "case_id": case_id if action == "update_case" else None,
        "application": profile, "events": list(valid_events.values()),
    }


def load_cases(connection):
    with connection.cursor(row_factory=dict_row) as cursor:
        cases = {r["case_id"]: r for r in cursor.execute("SELECT * FROM cases")}
        links = defaultdict(set)
        for row in cases.values():
            links[row["chat_id"], row["anchor_message_id"]].add(row["case_id"])
        for row in cursor.execute("SELECT case_id, source_chat_id, source_message_id FROM case_events"):
            links[row["source_chat_id"], row["source_message_id"]].add(row["case_id"])
    return cases, links


def store_result(connection, chat_id: int, msg, result: dict, current: dict | None):
    action = result["action"]
    if action in ("skip", "needs_context"):
        connection.execute(
            "UPDATE messages SET processing_status=%s, processed_at=now() WHERE chat_id=%s AND message_id=%s",
            ("needs_context" if action == "needs_context" else "done", chat_id, msg.message_id),
        )
        return None

    events = result["events"]
    profile = result["application"]
    outcome = next((e["event_type"] for e in events if e["event_type"] in OUTCOMES), None)
    if current and current["outcome"]:
        outcome = current["outcome"]
    in_progress = bool(current and current["status"] == "in_progress") or any(
        e["event_type"] != "search_started" for e in events
    )
    status = "closed" if outcome else "in_progress" if in_progress else "open"
    with connection.cursor(row_factory=dict_row) as cursor:
        if action == "create_case":
            cursor.execute("""
                INSERT INTO cases (
                    chat_id, anchor_message_id, author_key, destination_country,
                    filing_country, filing_city, citizenship, visa_type, purpose, status, outcome
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (chat_id, anchor_message_id) DO UPDATE SET
                    status=CASE
                        WHEN cases.outcome IS NOT NULL OR EXCLUDED.outcome IS NOT NULL THEN 'closed'
                        WHEN cases.status='in_progress' OR EXCLUDED.status='in_progress' THEN 'in_progress'
                        ELSE 'open'
                    END,
                    outcome=COALESCE(cases.outcome,EXCLUDED.outcome),
                    updated_at=now()
                RETURNING *
            """, (chat_id, msg.message_id, msg.author_key, *(profile[f] for f in APP_FIELDS), status, outcome))
        else:
            cursor.execute("""
                UPDATE cases SET destination_country=COALESCE(destination_country,%s),
                    filing_country=COALESCE(filing_country,%s), filing_city=COALESCE(filing_city,%s),
                    citizenship=COALESCE(citizenship,%s), visa_type=COALESCE(visa_type,%s),
                    purpose=COALESCE(purpose,%s), status=%s, outcome=%s, updated_at=now()
                WHERE case_id=%s AND chat_id=%s AND author_key=%s RETURNING *
            """, (*(profile[f] for f in APP_FIELDS), status, outcome, result["case_id"], chat_id, msg.author_key))
        case = cursor.fetchone()
        if case is None:
            raise ValueError("case was no longer available")
    result["case_id"] = case["case_id"]
    result["anchor_message_id"] = case["anchor_message_id"]
    with connection.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO case_events(case_id, source_chat_id, source_message_id, event_type, occurred_on, evidence)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (case_id, source_chat_id, source_message_id, event_type)
            DO UPDATE SET occurred_on=COALESCE(EXCLUDED.occurred_on, case_events.occurred_on),
                          evidence=EXCLUDED.evidence
        """, [
            (case["case_id"], chat_id, msg.message_id, e["event_type"], e["occurred_on"], e["quote"])
            for e in events
        ])
    connection.execute(
        "UPDATE messages SET processing_status='done', processed_at=now() WHERE chat_id=%s AND message_id=%s",
        (chat_id, msg.message_id),
    )
    return case


class Ledger:
    def __init__(self, connection, budget: Decimal, run_id: str):
        self.connection = connection
        self.budget = budget
        self.run_id = run_id
        self.used = connection.execute(
            "SELECT COALESCE(SUM(COALESCE(cost_usd, reserved_usd)),0) FROM llm_calls WHERE run_id=%s",
            (run_id,),
        ).fetchone()[0]

    def book(self, stage, model, refs, amount):
        if self.used + amount > self.budget:
            return None
        call_id = self.connection.execute("""
            INSERT INTO llm_calls
                (run_id,stage,model,prompt_version,window_refs,status,reserved_usd)
            VALUES (%s,%s,%s,%s,%s,'reserved',%s) RETURNING call_id
        """, (self.run_id, stage, model, ACTIVE_PROMPTS[stage], Jsonb(refs), amount)).fetchone()[0]
        self.used += amount
        return call_id

    def close(self, call_id, reserved, response, results):
        self.connection.execute("""
            UPDATE llm_calls SET status=%s, error_kind=%s, provider=%s, provider_request_id=%s,
                input_tokens=%s, output_tokens=%s, latency_ms=%s, cost_usd=%s, results=%s, finished_at=now()
            WHERE call_id=%s AND status='reserved'
        """, ("error" if response.error else "ok", response.error, response.provider, response.request_id,
              response.input_tokens, response.output_tokens, response.latency_ms, response.cost,
              Jsonb(results) if results is not None else None, call_id))
        if response.cost is not None:
            self.used += response.cost - reserved
