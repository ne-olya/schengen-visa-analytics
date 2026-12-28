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
<p class="note">Результаты проверок команды. У каждого показателя — своя выборка и версия системы.</p>
<div class="metrics">
<div class="metric"><span>Извлечение исхода · F1</span><strong>{f1("Исход")}</strong><span>Ручная проверка: 24 окна, поля — на 18 однозначных примерах.</span></div>
<div class="metric"><span>Поиск источников · Recall@5</span><strong>{pct(official["recall"])}</strong><span>25 вопросов с ответом + 5 без ответа.</span></div>
<div class="metric"><span>Поиск кейсов · Recall@5</span><strong>{pct(telegram["recall"])}</strong><span>25 вопросов с ответом + 5 без ответа.</span></div>
</div>
<details><summary>Как проверяли и какие есть ограничения</summary>
<p><b>Извлечение Telegram.</b> F1 типа события: {f1("Тип события")}; даты события: {f1("Дата события")};
связи двух сообщений об одной подаче: {f1("Связь двух сообщений об одной подаче")}.
Ошибки: неверные даты, дубли кейсов, объединение нескольких заявителей.
<a href="/quality/extraction" target="_blank">Разметка, метрики и примеры ошибок</a>.</p>
<p><b>Поиск.</b> MRR@5: {official["rr5"]:.2f} по источникам и {telegram["rr5"]:.2f} по кейсам.
Отказы при отсутствии подтверждения: {pct(official["abstention"])} и {pct(telegram["abstention"])}.
Проверено на 60 вопросах и архиве из 55 кейсов. Этот набор использовался при разработке фильтров;
результат не является независимой оценкой. <a href="/quality/retrieval" target="_blank">Результаты по каждому вопросу</a>.</p>
<p><b>Ответы LLM.</b> В отчёте Кати отдельный Streamlit/API RAG-пайплайн прошёл 17 из 30 вопросов (56,7%).
Проверялись правильность, подтверждение источниками, ссылки и отказы.
Эта оценка не относится к локальной Qwen3.5-4B в данном окне.
Для неё и нового корпуса из 196 карточек полная проверка ответов пока не проведена.
<a href="/quality/answers" target="_blank">Отчёт о проверке ответов</a>.</p>
<p><b>Работоспособность.</b> Автоматические тесты и проверки запуска описаны в
<a href="/quality/checks" target="_blank">отчёте сборки</a>. Они проверяют работу приложения,
но не подтверждают правильность всех ответов модели.</p>
</details></section>'''
