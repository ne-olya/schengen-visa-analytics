"""One bounded OpenRouter request per batch. API secrets stay in the local environment."""

from dataclasses import dataclass
from decimal import Decimal
import json
import os
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .contracts import (
    ACTIVE_PROMPTS, JEV_CRITERIA, JEV_GUIDE, JEV_V2, PROMPT_V2, QWEN_PROMPT,
    QWEN_V2, SCHEMA, V2_SCHEMA, focus_spans,
)

QWEN = "qwen/qwen4-35b-a3b"
JEV = "typesafe/jev-1.14"
MODELS = {"qwen": QWEN, "jev": JEV}
MAX_OUTPUT_TOKENS = 1600
MAX_REQUEST_BYTES = 28_000
ORIGIN = "https://openrouter.ai"
PATHS = {"qwen": "/api/v1/chat/completions", "jev": "/api/alpha/decisions"}


def compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@dataclass
class Reply:
    results: dict | list | None
    cost: Decimal | None
    input_tokens: int | None
    output_tokens: int | None
    request_id: str | None
    provider: str | None
    latency_ms: int
    error: str | None = None
    retry: bool = False
    pause: float = 0


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def qwen_body(prompt, input_data, name, schema):
    return {
        "model": QWEN,
        "provider": {
            "only": ["darkbloom/int4"],
            "allow_fallbacks": False,
            "require_parameters": True,
            "max_price": {"prompt": 0.024, "completion": 0.144},
        },
        "reasoning": {"enabled": False},
        "temperature": 0,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": compact(input_data)},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": name, "strict": True, "schema": schema},
        },
    }


def make_payload(stage: str, windows: list[dict], *, version: str | None = None) -> bytes:
    experimental = (version or ACTIVE_PROMPTS[stage]) == PROMPT_V2
    if stage == "qwen":
        if experimental:
            windows = [{**window, "focus_spans": focus_spans(window)} for window in windows]
        body = qwen_body(
            QWEN_V2 if experimental else QWEN_PROMPT, {"windows": windows},
            "visa_facts_batch", V2_SCHEMA if experimental else SCHEMA,
        )
    else:
        body = {
            "model": JEV,
            "state": (JEV_V2 if experimental else JEV_GUIDE) + "\n" + compact({"windows": windows}),
            "questions": {
                w["window_id"]: {
                    "type": "choice",
                    "instructions": "Оцени только окно " + w["window_id"] + ".",
                    "criteria": JEV_CRITERIA,
                }
                for w in windows
            },
        }
    payload = compact(body).encode("utf-8")
    if len(payload) > MAX_REQUEST_BYTES:
        raise ValueError(f"{stage} payload exceeds {MAX_REQUEST_BYTES} bytes")
    return payload


def reserve(stage: str, body: bytes) -> Decimal:
    # Each UTF-8 byte is an upper bound on one input token, with ample
    # allowance for provider framing and an explicit provider price ceiling.
    input_price = Decimal("0.024" if stage == "qwen" else "0.042")
    output_price = Decimal("0.144" if stage == "qwen" else "0")
    return ((len(body) + 6000) * input_price + MAX_OUTPUT_TOKENS * output_price) / 1_000_000


class OpenRouter:
    def __init__(self):
        if not (key := os.environ.get("OPENROUTER_API_KEY", "").strip()):
            raise ValueError("OPENROUTER_API_KEY is missing from .env")
        self.key = key

    def request(self, path: str, payload: bytes | None):
        request = Request(ORIGIN + path, data=payload, headers={"Content-Type": "application/json"})
        request.add_unredirected_header("Authorization", "Bearer " + self.key)
        deadline = monotonic() + 60
        with build_opener(NoRedirect()).open(request, timeout=30) as result:
            body = bytearray()
            while chunk := result.read1(65_536):
                body.extend(chunk)
                if monotonic() >= deadline:
                    raise TimeoutError("OpenRouter response deadline exceeded")
                if len(body) > 1_500_000:
                    raise ValueError("OpenRouter response exceeds size limit")
            return json.loads(body, parse_float=Decimal)

    def usage(self) -> Decimal:
        for attempt in range(3):
            try:
                return Decimal(str(self.request("/api/v1/key", None)["data"]["usage"]))
            except HTTPError as exc:
                if exc.code < 500 or attempt == 2:
                    raise
            except (URLError, TimeoutError, OSError):
                if attempt == 2:
                    raise
            sleep(attempt + 1)
        raise RuntimeError("unreachable usage request state")

    def call(self, stage: str, payload: bytes) -> Reply:
        started = monotonic()

        def elapsed():
            return round((monotonic() - started) * 1000)

        try:
            response = self.request(PATHS[stage], payload)
        except HTTPError as exc:
            code = exc.code
            try:
                retry_after = float(exc.headers.get("Retry-After", "0"))
            except ValueError:
                retry_after = 0
            return Reply(None, Decimal(0) if code in {400, 401, 402, 403, 404, 429} else None,
                         None, None, None, None, elapsed(), f"http_{code}",
                         code == 429 or code >= 500, min(max(retry_after, 0), 30))
        except (URLError, TimeoutError, OSError, ValueError):
            return Reply(None, None, None, None, None, None, elapsed(), "transport", True)

        try:
            usage = response["usage"]
            cost = Decimal(str(usage["cost"]))
            input_count = usage.get("prompt_tokens", usage.get("input_tokens"))
            output_count = usage.get("completion_tokens", usage.get("output_tokens"))
            result = Reply(None, cost, input_count, output_count, response.get("id"), response.get("provider"), elapsed())
        except (KeyError, ValueError, TypeError, ArithmeticError):
            return Reply(None, None, None, None, None, None, elapsed(), "missing_usage")
        try:
            if stage == "jev":
                result.results = {
                    key: {"choice": value["choice"], "confidence": float(value.get("confidence", 0))}
                    for key, value in response["answers"].items()
                }
            else:
                choice = response["choices"][0]
                result.results = json.loads(choice["message"]["content"])["results"]
                if not isinstance(result.results, list) or choice.get("finish_reason") == "length":
                    raise ValueError("invalid results array")
        except (KeyError, ValueError, TypeError, AttributeError, IndexError):
            result.error = "invalid_response"
            result.retry = True
        return result
