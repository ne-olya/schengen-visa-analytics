"""Chronological, bounded-batch visa-case extraction with a shadow Jev gate."""

from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from decimal import Decimal
import heapq
import json
from time import sleep

from psycopg.rows import dict_row

from ..db import cases as case_store, postgres
from .openrouter import MODELS, OpenRouter, make_payload, reserve
from .contracts import APP_FIELDS, redact
from ..telegram.reply_context import build_window
from ..telegram.desktop_export import Message

STAGES = ("qwen", "jev")
BATCH_SIZE = 5
MAX_ATTEMPTS = 3
LOCK_ID = postgres.EXTRACTION_LOCK


class Corpus:
    def __init__(self, connection, run_id, stages):
        self.stages = stages
        self.by_chat = defaultdict(dict)
        self.work = []
        self.ready = []
        self.children = defaultdict(list)
        self.dependencies = {}
        self.done = {stage: set() for stage in STAGES}
        self.cases, self.links = case_store.load_cases(connection)
        self.by_author = defaultdict(set)
        for case in self.cases.values():
            self.by_author[case["chat_id"], case["author_key"]].add(case["case_id"])
        pending = set()
        queued = {}
        with connection.cursor(row_factory=dict_row) as cursor:
            for row in cursor.execute("""
                SELECT chat_id, message_id, author_key, author_kind, published_at, edited_at,
                       text, content_kind, reply_to_message_id, local_utc_offset_minutes,
                       processing_status, queued_at
                FROM messages ORDER BY published_at, chat_id, message_id
            """):
                chat_id = row.pop("chat_id")
                key = chat_id, row["message_id"]
                queued[key] = row.pop("queued_at")
                if row.pop("processing_status") in ("pending", "failed"):
                    pending.add(key)
                msg = Message(**row)
                self.by_chat[chat_id][msg.message_id] = msg
                if msg.text.strip():
                    self.work.append((chat_id, msg.message_id))
            for row in cursor.execute("""
                SELECT stage, window_refs, created_at FROM llm_calls WHERE run_id=%s AND status='ok'
            """, (run_id,)):
                for ref in row["window_refs"]:
                    key = tuple(ref)
                    if key in queued and row["created_at"] >= queued[key]:
                        self.done[row["stage"]].add(key)
        self.scope = pending if stages == ("qwen",) else pending | self.done["qwen"] | self.done["jev"]
        self.done["qwen"].update(key for key in self.work if key not in pending)
        self.order = {key: i for i, key in enumerate(self.work)}
        self.todo = {key for key in self.work if self.needed(key)}
        previous_author = {}
        for key in self.work:
            chat_id, msg_id = key
            msg = self.by_chat[chat_id][msg_id]
            chain = self.chain(key)
            # Keep reply dependencies and order each author's contributions
            # within the same thread. Independent discussions can fill a pack.
            thread = (chain[-1].reply_to_message_id or chain[-1].message_id) if msg.reply_to_message_id else None
            author = (chat_id, msg.author_key, thread)
            before_author = previous_author.get(author) if msg.author_key else None
            if msg.author_key:
                previous_author[author] = key
            if key not in self.todo:
                continue
            before_reply = next(((chat_id, a.message_id) for a in chain[1:]
                                 if self.order.get((chat_id, a.message_id), len(self.work)) < self.order[key]), None)
            deps = {d for d in (before_author, before_reply) if d in self.todo}
            self.dependencies[key] = len(deps)
            for parent in deps:
                self.children[parent].append(key)
            if not deps:
                heapq.heappush(self.ready, (self.order[key], key))

    def needed(self, key):
        return {stage for stage in self.stages if key in self.scope and key not in self.done[stage]}

    def chain(self, key):
        chat_id, msg_id = key
        messages = self.by_chat[chat_id]
        chain = [messages[msg_id]]
        visited = {msg_id}
        while (pid := chain[-1].reply_to_message_id) in messages and pid not in visited:
            ancestor = messages[pid]
            if (ancestor.published_at, ancestor.message_id) > (chain[0].published_at, chain[0].message_id):
                break
            chain.append(ancestor)
            visited.add(pid)
        return chain

    def window(self, key, window_id):
        chat_id, mid = key
        chain = self.chain(key)
        focus = chain[0]
        window = build_window(chain, near_ancestors=4 if len(focus.text) <= 80 else 3)
        linked = dict.fromkeys(cid for msg in chain for cid in sorted(self.links[chat_id, msg.message_id]))
        own = self.by_author[chat_id, focus.author_key] if focus.author_key else set()
        historical = sorted(own, reverse=True)
        nearby = [
            cid for cid in historical if cid not in linked and (
                self.cases[cid]["status"] != "closed" or not linked
            )
            and self.by_chat[chat_id][self.cases[cid]["anchor_message_id"]].published_at <= focus.published_at
        ][:2]
        candidates = [
            self.cases[cid] for cid in dict.fromkeys([*linked, *nearby])
            if cid in own
        ][:4]
        window["candidates"] = [
            {field: c[field] for field in ("case_id", "anchor_message_id", "status", "outcome", *APP_FIELDS)
             if c[field] is not None}
            for c in candidates
        ]
        rows = []
        for message in window["messages"]:
            is_focus = message["message_id"] == mid
            txt = redact(message["text"]) or "[" + message["content_kind"] + "]"
            limit = 2200 if is_focus else 390
            if len(txt) > limit:
                tail = 300 if is_focus else 95
                txt = txt[:limit-tail-6] + " […] " + txt[-tail:]
            rows.append({**message, "text": txt})
        window["messages"] = rows
        window["window_id"] = window_id
        return window

    def commit_model(self, connection, stage, refs, windows, reply):
        if stage == "qwen":
            values = [r for r in reply.results if isinstance(r, dict) and isinstance(r.get("window_id"), str)]
            raw = {r["window_id"]: r for r in values}
            expected = {w["window_id"] for w in windows}
            if len(windows) == len(reply.results) == 1 and isinstance(reply.results[0], dict):
                # A single object can only refer to the one submitted focus.
                raw = {windows[0]["window_id"]: reply.results[0]}
                values = reply.results
            if len(values) != len(raw) or raw.keys() != expected:
                reply.error, reply.retry = "window_id_mismatch", True
                return None, []
            results, saved = [], []
            for key, window in zip(refs, windows, strict=True):
                msg = self.by_chat[key[0]][key[1]]
                result = case_store.validate(window, raw[window["window_id"]], msg)
                case = case_store.store_result(connection, key[0], msg, result, self.cases.get(result["case_id"]))
                if case:
                    saved.append((key, case))
                results.append({"chat_id": key[0], "message_id": key[1], **result})
            return results, saved
        expected = {w["window_id"] for w in windows}
        if reply.results.keys() != expected:
            reply.error, reply.retry = "window_id_mismatch", True
            return None, []
        return [
            {"chat_id": key[0], "message_id": key[1], "choice": choice["choice"] if choice["choice"]
             in ("send", "skip", "unclear") else "unclear", "confidence": choice["confidence"]}
            for key, window in zip(refs, windows, strict=True)
            for choice in [reply.results[window["window_id"]]]
        ], []

    def advance(self, stage, refs, saved):
        self.done[stage].update(refs)
        for key, case in saved:
            cid = case["case_id"]
            self.cases[cid] = case
            self.links[key].add(cid)
            self.by_author[case["chat_id"], case["author_key"]].add(cid)
        for key in refs:
            if key not in self.todo or self.needed(key):
                continue
            self.todo.remove(key)
            for child in self.children.pop(key, ()):
                self.dependencies[child] -= 1
                if not self.dependencies[child]:
                    heapq.heappush(self.ready, (self.order[child], child))


@dataclass
class Work:
    stage: str
    refs: list
    windows: list
    payload: bytes
    call_id: int = 0
    reserved: Decimal = Decimal(0)
    attempts: int = 0


def run(connection, *, run_id: str, budget: Decimal, workers: int, qwen_only: bool = True):
    if not budget.is_finite() or not Decimal(0) < budget <= Decimal(2):
        raise ValueError("budget must be positive and no greater than $2")
    if not 1 <= workers <= 36:
        raise ValueError("workers must be between 1 and 36")
    connection.autocommit = True
    if not connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]:
        raise ValueError("an extraction run is already active")
    try:
        return _run_locked(connection, run_id=run_id, budget=budget, workers=workers, qwen_only=qwen_only)
    finally:
        connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))


def _run_locked(connection, *, run_id, budget, workers, qwen_only):
    postgres.initialize(connection)
    connection.execute("""
        UPDATE llm_calls SET status='error', error_kind='interrupted', finished_at=now()
        WHERE run_id=%s AND status='reserved'
    """, (run_id,))
    stages = ("qwen",) if qwen_only else STAGES
    corpus = Corpus(connection, run_id, stages)
    ledger = case_store.Ledger(connection, budget, run_id)
    if not corpus.todo:
        return {"run_id": run_id, "status": "complete", "remaining": 0, "new_calls": 0,
                "windows": len(corpus.work), "ledger_usd": str(ledger.used)}

    client = OpenRouter()
    usage_start = client.usage()
    print(json.dumps({"run": run_id, "remaining": len(corpus.todo), "budget_usd": str(budget),
                      "key_usage_before": str(usage_start)}), flush=True)
    pending = {}
    stopped = None
    new_calls = 0
    handled = 0
    errors = 0

    lanes = len(stages)
    with ThreadPoolExecutor(max_workers=workers * lanes) as pool:
        def submit(work):
            nonlocal new_calls, stopped
            if stopped:
                return
            work.reserved = reserve(work.stage, work.payload)
            work.call_id = ledger.book(work.stage, MODELS[work.stage], work.refs, work.reserved)
            if work.call_id is None:
                stopped = "budget"
                return
            work.attempts += 1
            new_calls += 1
            pending[pool.submit(client.call, work.stage, work.payload)] = work

        while pending or (corpus.ready and not stopped):
            # One probe batch per endpoint before allowing concurrent paid calls.
            active_limit = lanes if handled < lanes else workers * lanes
            while corpus.ready and not stopped and len(pending) + lanes <= active_limit:
                # A thin reply frontier still needs independent requests in flight.
                if len(corpus.ready) < BATCH_SIZE and len(pending) >= min(active_limit, 4 * lanes):
                    break
                picked = [heapq.heappop(corpus.ready) for _ in range(min(BATCH_SIZE, len(corpus.ready)))]
                while True:
                    refs = [key for _, key in picked]
                    windows = {key: corpus.window(key, "w" + str(i)) for i, key in enumerate(refs)}
                    built = []
                    try:
                        for stage in stages:
                            keys = [key for key in refs if stage in corpus.needed(key)]
                            if keys:
                                selected = [windows[key] for key in keys]
                                built.append(Work(stage, keys, selected, make_payload(stage, selected)))
                    except ValueError:
                        if len(picked) == 1:
                            raise
                        heapq.heappush(corpus.ready, picked.pop())
                    else:
                        break
                for work in built:
                    submit(work)
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                work = pending.pop(future)
                response = future.result()
                handled += 1
                if response.cost is not None and not Decimal(0) <= response.cost <= work.reserved:
                    stopped = "charge_exceeds_reserve"
                with connection.transaction():
                    results, saved = (None, []) if response.error else corpus.commit_model(
                        connection, work.stage, work.refs, work.windows, response
                    )
                    ledger.close(work.call_id, work.reserved, response, results)
                if response.error:
                    errors += 1
                    if response.error == "window_id_mismatch" and len(work.refs) > 1 and not stopped:
                        # Keep completed dependencies. Retry ambiguous batches with one focus each.
                        for key, window in zip(work.refs, work.windows, strict=True):
                            single = [{**window, "window_id": "w0"}]
                            submit(Work(work.stage, [key], single, make_payload(work.stage, single)))
                    elif response.retry and work.attempts < MAX_ATTEMPTS and not stopped:
                        sleep(max(response.pause, min(2, 0.3 * work.attempts)) if response.pause < 4 else 4)
                        submit(work)
                    else:
                        stopped = stopped or f"{work.stage}:{response.error}"
                else:
                    corpus.advance(work.stage, work.refs, saved)
                if handled % 100 == 0:
                    print(json.dumps({"calls_finished": handled, "remaining": len(corpus.todo),
                                      "ledger_usd": str(ledger.used), "errors": errors}), flush=True)

    try:
        usage_delta = str(client.usage() - usage_start)
    except Exception:
        usage_delta = None
    return {"run_id": run_id, "status": stopped or ("complete" if not corpus.todo else "incomplete"),
            "windows": len(corpus.work), "remaining": len(corpus.todo), "new_calls": new_calls,
            "call_errors": errors, "ledger_usd": str(ledger.used), "key_usage_delta": usage_delta,
            "qwen": len(corpus.done["qwen"]), "jev": len(corpus.done["jev"])}
