"""Render measured quality results with their dataset and backend boundaries."""
import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORTS = {
    "retrieval": ROOT / "reports/retrieval-frozen.json",
    "extraction": ROOT.parent / "data_extraction_workflow/evaluation/december_delta_report.md",
    "answers": ROOT.parent / "eval/reports/france_quality_report.md",
    "checks": ROOT / "DEMO-CHECK.md",
}


def panel():
    retrieval = json.loads(REPORTS["retrieval"].read_text())["summary"]
    extraction = REPORTS["extraction"].read_text()

    def f1(label):
        row = next(line for line in extraction.splitlines() if line.startswith(f"| {label} |"))
        return escape(row.split("|")[-2].strip())

    def pct(value):
        return f"{value * 100:.0f}%"

    official, telegram = retrieval["official"], retrieval["telegram"]
    return f'''<section class="panel" aria-labelledby="quality-title" id="quality-panel">
<h2 id="quality-title">Проверка качества</h2>
<div class="metrics">
<div class="metric"><span>Извлечение исхода · F1</span><strong>{f1("Исход")}</strong></div>
<div class="metric"><span>Поиск источников · Recall@5</span><strong>{pct(official["recall"])}</strong></div>
<div class="metric"><span>Поиск кейсов · Recall@5</span><strong>{pct(telegram["recall"])}</strong></div>
</div>
<p class="note">Извлечение: 24 примера. Поиск: 60 вопросов, архив 55 кейсов.
Полная проверка ответов локальной модели на новых 196 кейсах ещё не проведена.</p>
<details><summary>Подробнее и отчёты</summary>
<p>Поиск: MRR@5 — {official["rr5"]:.2f} / {telegram["rr5"]:.2f}.
Набор использовался при разработке фильтров; оценка не независимая.</p>
<p>Отдельный RAG-пайплайн в проверке Кати: 17/30 (56,7%).
Эта оценка не относится к локальной Qwen3.5-4B.</p>
<p><a href="/quality/extraction" target="_blank">Извлечение</a> ·
<a href="/quality/retrieval" target="_blank">Поиск</a> ·
<a href="/quality/answers" target="_blank">Ответы</a> ·
<a href="/quality/checks" target="_blank">Проверка сборки</a></p>
</details></section>'''
