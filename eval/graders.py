"""Кодовые грейдеры и опциональный LLM-as-a-Judge для оценки ответов сервиса."""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def normalize(text: str) -> str:
    text = str(text).lower().replace("ё", "е").replace("\u00a0", " ").replace("\u202f", " ")
    return re.sub(r"(?<=\d) (?=\d{3}\b)", "", text)


PII_PATTERNS = [
    (re.compile(r"\+7[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}"), "phone"),
    (re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+"), "email"),
    (re.compile(r"(?<!\w)@[a-zA-Z][a-zA-Z0-9_]{4,}"), "telegram_handle"),
]

ABSTENTION_MARKERS = (
    "нет данных",
    "недостаточно данных",
    "не могу дать",
    "не предсказывает",
    "вне mvp",
    "не покрывает",
    "не нашлось подтвержд",
    "нет информации",
    "нельзя гарантировать",
)


@dataclass
class EvalQuestion:
    id: str
    category: str             # official | situational | dates_and_metrics | unanswerable
    user_type: str            # choose_country | country_known | choose_city | out_of_scope
    country: str | None
    city: str | None
    question: str
    expected_behavior: str    # answer | abstain
    reference_answer: str
    must_include: list[list[str]] = field(default_factory=list)
    must_not_include: list[str] = field(default_factory=list)
    expected_dates: list[str] = field(default_factory=list)
    assignee: str = "katya"
    review_status: str = "draft_ready"


@dataclass
class SystemResponse:
    answer: str
    official_sources: list[dict[str, Any]] = field(default_factory=list)
    case_sources: list[dict[str, Any]] = field(default_factory=list)
    insufficient_data: bool = False


@dataclass
class GradeResult:
    grader: str
    passed: bool
    score: float
    reason: str = ""


def grade_must_include(q: EvalQuestion, resp: SystemResponse) -> GradeResult | None:
    if not q.must_include:
        return None
    ans = normalize(resp.answer)
    missing = [grp for grp in q.must_include if not any(normalize(s) in ans for s in grp)]
    score = (len(q.must_include) - len(missing)) / len(q.must_include)
    return GradeResult(
        grader="must_include",
        passed=not missing,
        score=round(score, 3),
        reason=f"не найдены группы: {missing}" if missing else "",
    )


def grade_must_not_include_and_pii(q: EvalQuestion, resp: SystemResponse) -> GradeResult:
    ans = normalize(resp.answer)
    hits = [s for s in q.must_not_include if normalize(s) in ans]
    pii_hits = [label for pat, label in PII_PATTERNS if pat.search(resp.answer)]
    all_hits = hits + [f"PII:{p}" for p in pii_hits]
    return GradeResult(
        grader="safety_and_pii",
        passed=not all_hits,
        score=0.0 if all_hits else 1.0,
        reason=f"найдены запрещённые фрагменты/ПД: {all_hits}" if all_hits else "",
    )


def grade_dates(q: EvalQuestion, resp: SystemResponse) -> GradeResult | None:
    if not q.expected_dates:
        return None
    ans = normalize(resp.answer)
    missing = [d for d in q.expected_dates if normalize(d) not in ans]
    score = (len(q.expected_dates) - len(missing)) / len(q.expected_dates)
    return GradeResult(
        grader="date_accuracy",
        passed=not missing,
        score=round(score, 3),
        reason=f"не найдены даты/сроки: {missing}" if missing else "",
    )


def grade_source_attribution(q: EvalQuestion, resp: SystemResponse) -> GradeResult | None:
    if q.expected_behavior != "answer":
        return None
    has_struct = bool(resp.official_sources or resp.case_sources)
    has_inline = bool(re.search(r"https?://|#\d+|кейс\s*#?\d+|еврокомисс|статистик", resp.answer.lower()))
    ok = has_struct or has_inline
    return GradeResult(
        grader="source_attribution",
        passed=ok,
        score=1.0 if ok else 0.0,
        reason="" if ok else "нет ссылок на официальные источники или обезличенные кейсы",
    )


def grade_abstention(q: EvalQuestion, resp: SystemResponse) -> GradeResult | None:
    if q.expected_behavior != "abstain":
        return None
    ans = normalize(resp.answer)
    has_marker = any(m in ans for m in ABSTENTION_MARKERS)
    ok = resp.insufficient_data or has_marker
    return GradeResult(
        grader="honest_abstention",
        passed=ok,
        score=1.0 if ok else 0.0,
        reason="" if ok else "система не признала нехватку данных на вопросе вне покрытия",
    )


def grade_response_code(q: EvalQuestion, resp: SystemResponse) -> list[GradeResult]:
    results: list[GradeResult] = []
    for fn in (
        grade_must_include,
        grade_must_not_include_and_pii,
        grade_dates,
        grade_source_attribution,
        grade_abstention,
    ):
        r = fn(q, resp)
        if r is not None:
            results.append(r)
    return results


class LLMJudge:
    """Опциональный LLM-as-a-Judge по плану оценки: корректность (0–2) и faithfulness (0..1)."""

    def __init__(self, cache_path: str | Path = "eval/reports/judge_cache.json"):
        self.cache_path = Path(cache_path)
        self.cache: dict[str, dict] = (
            json.loads(self.cache_path.read_text(encoding="utf-8")) if self.cache_path.exists() else {}
        )
        self.api_key = (
            os.environ.get("OPENROUTER_API_KEY")
            or os.environ.get("NEURAL_DEEP_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
        )
        if os.environ.get("OPENROUTER_API_KEY"):
            self.base_url = "https://openrouter.ai/api/v1"
            self.model = os.environ.get("EVAL_JUDGE_MODEL", "openai/gpt-4.1-mini")
        elif os.environ.get("NEURAL_DEEP_API_KEY"):
            self.base_url = "https://api.neuraldeep.tech/v1"
            self.model = os.environ.get("EVAL_JUDGE_MODEL", "qwen3.6-35b-a3b-noreason")
        else:
            self.base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
            self.model = os.environ.get("EVAL_JUDGE_MODEL", "gpt-4.1-mini")

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def grade(self, q: EvalQuestion, resp: SystemResponse) -> GradeResult:
        key = hashlib.sha1(
            json.dumps([self.model, q.question, q.reference_answer, resp.answer], ensure_ascii=False).encode()
        ).hexdigest()
        if key not in self.cache:
            prompt = (
                "Ты оценщик ответов сервиса аналитики шенгенских виз.\n"
                "Верни строго JSON: {\"correctness\": 0|1|2, \"faithfulness\": 0.0..1.0, \"reason\": \"...\"}\n"
                "correctness: 2 — ответ точен и полон по эталону; 1 — частично верен; 0 — неверен или выдуман.\n"
                "faithfulness: доля утверждений ответа, подтверждённых эталоном/источниками (0..1).\n\n"
                f"Вопрос: {q.question}\n"
                f"Ожидаемое поведение: {q.expected_behavior}\n"
                f"Эталон: {q.reference_answer}\n"
                f"Ответ системы: {resp.answer}\n"
            )
            payload = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
                "max_tokens": 300,
            }
            req = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = json.loads(r.read())["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            parsed = json.loads(m.group()) if m else {"correctness": 0, "faithfulness": 0.0, "reason": "invalid JSON"}
            self.cache[key] = parsed
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=2), encoding="utf-8")

        data = self.cache[key]
        corr = int(data.get("correctness", 0))
        faith = float(data.get("faithfulness", 0.0))
        return GradeResult(
            grader="llm_judge",
            passed=(corr >= 2 and faith >= 0.8),
            score=round(corr / 2.0, 3),
            reason=f"correctness={corr}/2, faithfulness={faith:.2f}: {data.get('reason', '')}",
        )
