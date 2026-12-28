"""Запуск проверки качества (evals) по набору questions_mvp.jsonl.

Примеры:
    python -m eval.run_eval
    python -m eval.run_eval --with-judge
    python -m eval.run_eval --adapter my_module:ask_fn
"""
from __future__ import annotations

import argparse
import importlib
import json
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from eval.graders import EvalQuestion, LLMJudge, SystemResponse, grade_response_code
from ui.service import DemoVisaAnalyticsService

AdapterFn = Callable[[EvalQuestion], SystemResponse]


def load_questions(path: Path) -> list[EvalQuestion]:
    items: list[EvalQuestion] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(EvalQuestion(**json.loads(line)))
    return items


def demo_adapter() -> AdapterFn:
    svc = DemoVisaAnalyticsService()

    def _call(q: EvalQuestion) -> SystemResponse:
        res = svc.ask(q.question, country=q.country, city=q.city)
        return SystemResponse(
            answer=res.answer,
            official_sources=[asdict(r) for r in res.official_sources],
            case_sources=[asdict(c) for c in res.case_sources],
            insufficient_data=res.insufficient_data,
        )

    return _call


def load_adapter(spec: str | None) -> AdapterFn:
    if not spec:
        return demo_adapter()
    mod_name, fn_name = spec.split(":", 1)
    mod = importlib.import_module(mod_name)
    return getattr(mod, fn_name)


def run_evaluation(
    dataset_path: Path = Path("eval/dataset/questions_mvp.jsonl"),
    adapter: AdapterFn | None = None,
    with_judge: bool = False,
) -> dict:
    questions = load_questions(dataset_path)
    call_fn = adapter or demo_adapter()
    judge = LLMJudge() if with_judge else None

    records = []
    by_grader: dict[str, list[float]] = defaultdict(list)
    by_category: dict[str, list[bool]] = defaultdict(list)

    for q in questions:
        resp = call_fn(q)
        grades = grade_response_code(q, resp)
        if judge and judge.available:
            grades.append(judge.grade(q, resp))
        task_pass = all(g.passed for g in grades)
        by_category[q.category].append(task_pass)
        for g in grades:
            by_grader[g.grader].append(1.0 if g.passed else 0.0)
        records.append(
            {
                "id": q.id,
                "category": q.category,
                "assignee": q.assignee,
                "passed": task_pass,
                "question": q.question,
                "expected_behavior": q.expected_behavior,
                "insufficient_data": resp.insufficient_data,
                "answer": resp.answer,
                "official_sources": [
                    {"id": s.get("id"), "title": s.get("title"), "url": s.get("url"), "checked_at": s.get("checked_at")}
                    for s in resp.official_sources
                ],
                "case_source_ids": [c.get("case_id") for c in resp.case_sources],
                "grades": [asdict(g) for g in grades],
            }
        )

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_questions": len(questions),
        "overall_pass_count": sum(r["passed"] for r in records),
        "overall_pass_rate": round(sum(r["passed"] for r in records) / len(questions), 3) if questions else 0.0,
        "by_grader": {k: round(sum(v) / len(v), 3) for k, v in sorted(by_grader.items())},
        "by_category": {
            k: f"{sum(v)}/{len(v)} ({round(100 * sum(v) / len(v), 1)}%)"
            for k, v in sorted(by_category.items())
        },
        "judge_used": bool(judge and judge.available),
    }
    return {"summary": summary, "records": records}


def render_markdown_report(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# Отчёт проверки качества (MVP Evals)",
        "",
        f"- Дата прогона: `{s['generated_at']}`",
        f"- Всего вопросов: **{s['total_questions']}**",
        f"- Общий pass rate: **{s['overall_pass_count']}/{s['total_questions']} ({s['overall_pass_rate'] * 100:.1f}%)**",
        f"- LLM-as-a-Judge: `{'включён' if s['judge_used'] else 'выключен (только кодовые грейдеры)'}`",
        "",
        "## Метрики по грейдерам",
        "",
        "| Грейдер | Pass rate |",
        "|---|---|",
    ]
    for g, val in s["by_grader"].items():
        lines.append(f"| `{g}` | {val * 100:.1f}% |")

    lines += [
        "",
        "## Результаты по категориям вопросов",
        "",
        "| Категория | Пройдено |",
        "|---|---|",
    ]
    for cat, val in s["by_category"].items():
        lines.append(f"| `{cat}` | {val} |")

    failed = [r for r in report["records"] if not r["passed"]]
    if failed:
        lines += ["", f"## Провалы ({len(failed)})", ""]
        for r in failed:
            reasons = "; ".join(f"{g['grader']}: {g['reason']}" for g in r["grades"] if not g["passed"])
            lines.append(f"- **{r['id']}** (`{r['category']}`, {r['assignee']}): {r['question']} — {reasons}")
    else:
        lines += ["", "## Провалы", "", "Провалов по кодовым проверкам нет."]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Прогон eval-набора для визового сервиса")
    parser.add_argument("--dataset", default="eval/dataset/questions_mvp.jsonl")
    parser.add_argument("--adapter", default=None, help="module:function возвращающая SystemResponse")
    parser.add_argument("--with-judge", action="store_true", help="Подключить LLM-as-a-Judge")
    parser.add_argument("--out-dir", default="eval/reports")
    parser.add_argument("--prefix", default="latest", help="Префикс имён файлов отчёта (<prefix>.json / <prefix>.md)")
    args = parser.parse_args()

    report = run_evaluation(
        dataset_path=Path(args.dataset),
        adapter=load_adapter(args.adapter),
        with_judge=args.with_judge,
    )
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{args.prefix}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown_report(report)
    (out_dir / f"{args.prefix}.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
