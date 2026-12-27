"""Кодовые грейдеры и опциональный LLM-as-a-Judge для оценки ответов сервиса."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def normalize(text: str) -> str:
    text = str(text).lower().replace("ё", "е").replace("\u00a0", " ").replace("\u202f", " ")
    return re.sub(r"(?<=\d) (?=\d{3}\b)", "", text)


TRUSTED_OFFICIAL_DOMAINS = frozenset({
    "france-visas.gouv.fr",
    "www.france-visas.gouv.fr",
    "service-public.gouv.fr",
    "www.service-public.gouv.fr",
    "diplomatie.gouv.fr",
    "www.diplomatie.gouv.fr",
    "home-affairs.ec.europa.eu",
    "consmosca.esteri.it",
    "italyvms.com",
    "www.blsspainrussia.ru",
    "blsspainrussia.ru",
    "exteriores.gob.es",
    "ambcittadelmessico.esteri.it",
})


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
    expected_source_ids: list[str] = field(default_factory=list)
    expected_source_urls: list[str] = field(default_factory=list)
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


def _extract_source_id_prefix(source_id: str) -> str:
    return str(source_id).split(":", 1)[0].strip()


def _is_trusted_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    return parsed.scheme == "https" and parsed.netloc.lower() in TRUSTED_OFFICIAL_DOMAINS


def grade_link_validity(q: EvalQuestion, resp: SystemResponse) -> GradeResult | None:
    """Проверяет правильность ссылок: доверенные домены, отсутствие битых URL и совпадение с эталоном."""
    if q.expected_behavior != "answer":
        return None
    errors: list[str] = []

    # 1. Все URL в official_sources должны быть валидными https-ссылками с официальных доменов
    returned_urls: list[str] = []
    returned_ids: list[str] = []
    for src in resp.official_sources:
        url = str(src.get("url") or "").strip()
        sid = _extract_source_id_prefix(src.get("id") or "")
        if sid:
            returned_ids.append(sid)
        if not url:
            errors.append(f"пустой URL у источника {src.get('id') or src.get('title')}")
        elif not _is_trusted_url(url):
            errors.append(f"недоверенный/невалидный URL: {url}")
        else:
            returned_urls.append(url)

    # 2. Все inline URL в тексте ответа тоже должны вести на доверенные домены
    for url in re.findall(r"https?://[^\s)\]>\"']+", resp.answer):
        clean_url = url.rstrip(".,;:")
        if not _is_trusted_url(clean_url):
            errors.append(f"недоверенный inline URL: {clean_url}")

    # 3. Если заданы эталонные источники/URL — хотя бы один должен совпасть
    if q.expected_source_ids or q.expected_source_urls:
        id_match = bool(set(returned_ids) & set(q.expected_source_ids))
        url_match = any(
            any(exp.rstrip("/") == got.rstrip("/") for exp in q.expected_source_urls)
            for got in returned_urls
        )
        if not (id_match or url_match):
            errors.append(
                f"источники не совпадают с эталоном (ожидались {q.expected_source_ids or q.expected_source_urls}, "
                f"получены {returned_ids or returned_urls or 'пусто'})"
            )

    # 4. Для ситуативных вопросов по кейсам — должны быть валидные case_id
    if q.category == "situational" and not resp.case_sources:
        errors.append("нет обезличенных кейсов (case_sources) для ситуативного вопроса")

    ok = not errors
    return GradeResult(
        grader="link_validity",
        passed=ok,
        score=1.0 if ok else 0.0,
        reason="; ".join(errors),
    )


def grade_source_grounding(q: EvalQuestion, resp: SystemResponse) -> GradeResult | None:
    """Кодовая проверка опоры на источники: числа из ответа должны подтверждаться источниками или вопросом."""
    if q.expected_behavior != "answer":
        return None
    if resp.insufficient_data:
        return GradeResult(
            grader="source_grounding",
            passed=False,
            score=0.0,
            reason="система отказалась отвечать на ответимый вопрос",
        )

    source_blobs: list[str] = [normalize(q.question)]
    for src in resp.official_sources:
        source_blobs.append(normalize(f"{src.get('title', '')} {src.get('summary', '')} {src.get('url', '')} {src.get('checked_at', '')}"))
    for cs in resp.case_sources:
        events_txt = " ".join(
            f"{e.get('type', '')} {e.get('date', '')}"
            for e in (cs.get("events") or [])
            if isinstance(e, dict)
        )
        source_blobs.append(
            normalize(
                f"кейс #{cs.get('case_id', '')}, id={cs.get('case_id', '')}, город={cs.get('filing_city', '')}, "
                f"исход={cs.get('outcome', '')}, дней={cs.get('processing_days', '')}, {cs.get('note', '')} {events_txt}"
            )
        )

    if len(source_blobs) == 1:
        return GradeResult(
            grader="source_grounding",
            passed=False,
            score=0.0,
            reason="нет прикреплённых источников для подтверждения ответа",
        )

    evidence_text = " ".join(source_blobs)
    # Убираем ID-цитаты вида [fr-russia:0] и URL перед проверкой чисел
    ans_clean = re.sub(r"https?://\S+", " ", resp.answer)
    ans_clean = re.sub(r"\[[^\]]+\]", " ", ans_clean)
    ans_norm = normalize(ans_clean)

    # Проверяем значимые числа (кроме одиночных номеров списков 1..3)
    answer_nums = set(re.findall(r"\b\d+(?:[.,]\d+)?\b", ans_norm))
    evidence_nums = set(re.findall(r"\b\d+(?:[.,]\d+)?\b", evidence_text))
    # Допускаем округление целых чисел (например 14.2 -> 14) и медиан/процентов из кейсов
    case_days = [
        cs.get("processing_days")
        for cs in resp.case_sources
        if isinstance(cs.get("processing_days"), (int, float))
    ]
    if case_days:
        sorted_d = sorted(case_days)
        mid = sorted_d[len(sorted_d) // 2]
        evidence_nums.add(str(int(round(mid))))
        if len(sorted_d) % 2 == 0:
            avg_mid = (sorted_d[len(sorted_d) // 2 - 1] + sorted_d[len(sorted_d) // 2]) / 2
            evidence_nums.add(str(int(round(avg_mid))))
            evidence_nums.add(f"{avg_mid:.1f}")

    ungrounded = sorted(
        n for n in answer_nums
        if n not in evidence_nums and n not in {"1", "2", "3"}
    )
    if not answer_nums:
        return GradeResult(grader="source_grounding", passed=True, score=1.0, reason="")
    ratio = (len(answer_nums) - len(ungrounded)) / len(answer_nums)
    ok = not ungrounded
    return GradeResult(
        grader="source_grounding",
        passed=ok,
        score=round(ratio, 3),
        reason=f"числа без опоры в переданных источниках: {ungrounded}" if ungrounded else "",
    )


def grade_response_code(q: EvalQuestion, resp: SystemResponse) -> list[GradeResult]:
    results: list[GradeResult] = []
    for fn in (
        grade_must_include,
        grade_must_not_include_and_pii,
        grade_dates,
        grade_source_attribution,
        grade_link_validity,
        grade_source_grounding,
        grade_abstention,
    ):
        r = fn(q, resp)
        if r is not None:
            results.append(r)
    return results


class LLMJudge:
    """Опциональный LLM-as-a-Judge по плану оценки: корректность (0–2), faithfulness (0..1) и точность ссылок."""

    def __init__(self, cache_path: str | Path = "eval/reports/judge_cache.json"):
        self.cache_path = Path(cache_path)
        self.cache: dict[str, dict] = (
            json.loads(self.cache_path.read_text(encoding="utf-8")) if self.cache_path.exists() else {}
        )
        self.api_key = (
            os.environ.get("OPENROUTER_API_KEY")
            or os.environ.get("NEURAL_DEEP_API_KEY")
            or os.environ.get("NEURALDEEP_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
        )
        if os.environ.get("OPENROUTER_API_KEY"):
            self.base_url = "https://openrouter.ai/api/v1"
            self.model = os.environ.get("EVAL_JUDGE_MODEL", "openai/gpt-4.1-mini")
        elif os.environ.get("NEURAL_DEEP_API_KEY") or os.environ.get("NEURALDEEP_API_KEY"):
            self.base_url = os.environ.get("NEURALDEEP_BASE_URL", "https://api.neuraldeep.tech/v1").rstrip("/")
            self.model = os.environ.get("EVAL_JUDGE_MODEL", "qwen3.6-35b-a3b-noreason")
        else:
            self.base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
            self.model = os.environ.get("EVAL_JUDGE_MODEL", "gpt-4.1-mini")

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def grade(self, q: EvalQuestion, resp: SystemResponse) -> GradeResult:
        sources_summary = []
        for s in resp.official_sources:
            sources_summary.append(
                f"[official:{s.get('id', '')}] {s.get('title', '')} ({s.get('url', '')}): {str(s.get('summary', ''))[:600]}"
            )
        for c in resp.case_sources:
            sources_summary.append(
                f"[case:#{c.get('case_id', '')}] city={c.get('filing_city', '')}, outcome={c.get('outcome', '')}, "
                f"days={c.get('processing_days', '')}, note={c.get('note', '')}"
            )
        sources_blob = "\n".join(sources_summary) if sources_summary else "(источники не переданы)"

        key = hashlib.sha1(
            json.dumps(
                ["v2", self.model, q.question, q.reference_answer, resp.answer, sources_blob],
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        if key not in self.cache:
            prompt = (
                "Ты строгий оценщик ответов RAG-сервиса аналитики шенгенских виз.\n"
                "Верни строго JSON без пояснений вокруг: "
                "{\"correctness\": 0|1|2, \"faithfulness\": 0.0..1.0, \"citation_accuracy\": true|false, \"reason\": \"...\"}\n"
                "Правила:\n"
                "- correctness: 2 — ответ точен, полон по эталону и без смысловых искажений (напр. 'младше 15' != 'старше 15'); "
                "1 — частично верен или неполный; 0 — неверен, выдуман или необоснованный отказ.\n"
                "- faithfulness: доля утверждений ответа, прямо подтверждённых переданными источниками (0..1). "
                "Если expected_behavior='abstain' и система честно отказалась без выдумок, ставь faithfulness=1.0, correctness=2, citation_accuracy=true.\n"
                "- citation_accuracy: true, если прикреплённые источники и ссылки действительно относятся к теме ответа (или для abstain нет выдуманных ссылок).\n\n"
                f"Вопрос: {q.question}\n"
                f"Ожидаемое поведение: {q.expected_behavior}\n"
                f"Эталон: {q.reference_answer}\n"
                f"Ответ системы (insufficient_data={resp.insufficient_data}): {resp.answer}\n"
                f"Переданные системой источники:\n{sources_blob}\n"
            )
            payload = {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
                "max_tokens": 350,
            }
            req = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            )
            raw = ""
            for attempt in range(4):
                try:
                    with urllib.request.urlopen(req, timeout=60) as r:
                        raw = json.loads(r.read())["choices"][0]["message"]["content"]
                    break
                except urllib.error.HTTPError as exc:
                    if exc.code in (429, 502, 503) and attempt < 3:
                        time.sleep(4 * (2 ** attempt))
                        continue
                    raise
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            parsed = json.loads(m.group()) if m else {
                "correctness": 0, "faithfulness": 0.0, "citation_accuracy": False, "reason": "invalid JSON"
            }
            self.cache[key] = parsed
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=2), encoding="utf-8")

        data = self.cache[key]
        corr = int(data.get("correctness", 0))
        faith = float(data.get("faithfulness", 0.0))
        cit_ok = bool(data.get("citation_accuracy", True))
        return GradeResult(
            grader="llm_judge",
            passed=(corr >= 2 and faith >= 0.8 and cit_ok),
            score=round(corr / 2.0, 3),
            reason=f"correctness={corr}/2, faithfulness={faith:.2f}, citation_ok={cit_ok}: {data.get('reason', '')}",
        )
