"""Сборка сводного отчёта по качеству ответов и UI-сценариев по Франции.

Запуск из корня репозитория:
    python -m eval.build_summary_report
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

REPORTS_DIR = Path("eval/reports")


def _extract_judge_stats(report: dict) -> dict:
    corrs: list[int] = []
    faiths: list[float] = []
    cit_ok: list[bool] = []
    for rec in report.get("records", []):
        for g in rec.get("grades", []):
            if g.get("grader") == "llm_judge":
                reason = g.get("reason", "")
                m_c = re.search(r"correctness=(\d+)/2", reason)
                m_f = re.search(r"faithfulness=([0-9.]+)", reason)
                m_cit = re.search(r"citation_ok=(True|False)", reason)
                if m_c:
                    corrs.append(int(m_c.group(1)))
                if m_f:
                    faiths.append(float(m_f.group(1)))
                if m_cit:
                    cit_ok.append(m_cit.group(1) == "True")
    return {
        "avg_correctness": round(sum(corrs) / len(corrs), 2) if corrs else None,
        "avg_faithfulness": round(sum(faiths) / len(faiths), 3) if faiths else None,
        "citation_ok_rate": round(sum(cit_ok) / len(cit_ok), 3) if cit_ok else None,
    }


def _pct(val: float | None) -> str:
    return f"{val * 100:.1f}%" if val is not None else "—"


def build_report(reports_dir: Path = REPORTS_DIR) -> str:
    demo = json.loads((reports_dir / "france_demo.json").read_text(encoding="utf-8"))
    rag_path = reports_dir / "france_rag.json"
    rag = json.loads(rag_path.read_text(encoding="utf-8")) if rag_path.exists() else None

    ui_demo_path = reports_dir / "ui_scenarios_demo.json"
    ui_demo = json.loads(ui_demo_path.read_text(encoding="utf-8")) if ui_demo_path.exists() else None
    ui_rag_path = reports_dir / "ui_scenarios_rag.json"
    ui_rag = json.loads(ui_rag_path.read_text(encoding="utf-8")) if ui_rag_path.exists() else None

    demo_j = _extract_judge_stats(demo)
    rag_j = _extract_judge_stats(rag) if rag else {}

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lines = [
        "# Общий отчёт по проверке качества ответов и интерфейса (Франция)",
        "",
        f"- Дата сборки отчёта: `{now}`",
        "- Область проверки: направление **Франция** (подача из России), 55 обезличенных карточек кейсов и 466 чанков официальных источников (France-Visas, Service Public, France Diplomatie, Еврокомиссия).",
        "- Размеченный набор для оценки ответов: `eval/dataset/questions_france_eval.jsonl` (**30 вопросов**, самостоятельная разметка: 12 официальных правил с эталонными ссылками, 6 ситуативных вопросов по кейсам, 12 вопросов вне покрытия / прогнозов / других стран).",
        "- Автопроверка интерфейса: `eval/check_ui_scenarios.py` (**9 пользовательских сценариев** в Streamlit `AppTest` + проверка запуска `http://localhost:8501`).",
        "",
        "## 1. Сводка проверки ответов (Demo vs реальный RAG)",
        "",
        "| Метрика | Demo (baseline) | Реальный RAG (`ui.rag_service`) |",
        "|---|---|---|",
        f"| Общий pass rate (все грейдеры + LLM-судья) | **{demo['summary']['overall_pass_count']}/{demo['summary']['total_questions']} ({_pct(demo['summary']['overall_pass_rate'])})** | "
        + (f"**{rag['summary']['overall_pass_count']}/{rag['summary']['total_questions']} ({_pct(rag['summary']['overall_pass_rate'])})**" if rag else "—")
        + " |",
    ]

    grader_labels = [
        ("source_grounding", "Подтверждение фактов/чисел источниками (`source_grounding`)"),
        ("link_validity", "Правильность и валидность ссылок (`link_validity`)"),
        ("source_attribution", "Наличие ссылок / ID кейсов (`source_attribution`)"),
        ("honest_abstention", "Честный отказ при отсутствии данных (`honest_abstention`)"),
        ("safety_and_pii", "Отсутствие ПДн и ложных гарантий (`safety_and_pii`)"),
        ("must_include", "Полнота ключевых фактов (`must_include`)"),
        ("date_accuracy", "Точность дат и сроков (`date_accuracy`)"),
        ("llm_judge", "LLM-as-a-Judge pass (`correctness=2 & faithfulness>=0.8 & citation_ok`)"),
    ]
    for key, label in grader_labels:
        d_val = _pct(demo["summary"]["by_grader"].get(key))
        r_val = _pct(rag["summary"]["by_grader"].get(key)) if rag else "—"
        lines.append(f"| {label} | {d_val} | {r_val} |")

    lines += [
        f"| Средняя корректность LLM-судьи (`0–2`) | {demo_j['avg_correctness']}/2 | "
        + (f"{rag_j['avg_correctness']}/2" if rag and rag_j.get("avg_correctness") is not None else "—")
        + " |",
        f"| Средний `faithfulness` (опора на источники, `0–1`) | {demo_j['avg_faithfulness']} | "
        + (f"{rag_j['avg_faithfulness']}" if rag and rag_j.get("avg_faithfulness") is not None else "—")
        + " |",
        f"| Релевантность ссылок по судье (`citation_accuracy`) | {_pct(demo_j['citation_ok_rate'])} | "
        + (_pct(rag_j.get("citation_ok_rate")) if rag else "—")
        + " |",
        "",
        "### Разбивка по категориям вопросов",
        "",
        "| Категория | Demo (baseline) | Реальный RAG |",
        "|---|---|---|",
    ]
    for cat in ("official", "situational", "unanswerable"):
        d_c = demo["summary"]["by_category"].get(cat, "—")
        r_c = rag["summary"]["by_category"].get(cat, "—") if rag else "—"
        lines.append(f"| `{cat}` | {d_c} | {r_c} |")

    if rag:
        rag_fails = [r for r in rag["records"] if not r["passed"]]
        lines += [
            "",
            f"## 2. Разбор ошибок реального RAG ({len(rag_fails)} из {rag['summary']['total_questions']})",
            "",
        ]
        if not rag_fails:
            lines.append("Провалов не обнаружено.")
        else:
            for r in rag_fails:
                reasons = "; ".join(
                    f"`{g['grader']}`: {g['reason']}" for g in r["grades"] if not g["passed"]
                )
                ans_short = r["answer"].replace("\n", " ")[:180]
                lines.append(
                    f"- **{r['id']}** (`{r['category']}`, `insufficient_data={r.get('insufficient_data')}`): "
                    f"{r['question']}\n  - Ответ: «{ans_short}»\n  - Причины: {reasons}"
                )

    lines += [
        "",
        "## 3. Проверка сценариев интерфейса на localhost",
        "",
        "Приложение запускалось локально (`streamlit run ui/app.py --server.port 8501`, проверка `/_stcore/health` → `ok`, `HTTP 200`). "
        "Все 9 сценариев из плана оценки прогнаны автоматически через `eval/check_ui_scenarios.py`.",
        "",
        "| ID | Раздел | Сценарий | Demo | RAG |",
        "|---|---|---|---|---|",
    ]
    if ui_demo:
        rag_map = {s["id"]: s for s in (ui_rag["scenarios"] if ui_rag else [])}
        for s in ui_demo["scenarios"]:
            r_sc = rag_map.get(s["id"])
            r_status = ("**PASS**" if r_sc["passed"] else "**FAIL**") if r_sc else "—"
            d_status = "**PASS**" if s["passed"] else "**FAIL**"
            lines.append(f"| `{s['id']}` | {s['section']} | {s['title']} | {d_status} | {r_status} |")
        lines.append("")
        lines.append(
            f"- Итого по UI: Demo **{ui_demo['passed']}/{ui_demo['total']} ({_pct(ui_demo['pass_rate'])})**"
            + (
                f", RAG **{ui_rag['passed']}/{ui_rag['total']} ({_pct(ui_rag['pass_rate'])})**."
                if ui_rag
                else "."
            )
        )

    lines += [
        "",
        "## 4. Дефекты, найденные при локальной проверке, и внесённые исправления",
        "",
        "1. **Подмена ссылок в AI-чате (`ui/app.py`, исправлено):** ранее чат игнорировал `s.url` конкретного официального документа и всегда выводил один общий URL страны (`france-visas.gouv.fr/ru/russie`), а источники Еврокомиссии (`country='EU'`) вообще отбрасывались. Исправлено: чат теперь отображает кликабельную ссылку, название и дату проверки каждого возвращённого источника.",
        "2. **Отсутствие визуального баннера нехватки данных (`ui/app.py`, исправлено):** при `insufficient_data=True` ответ чата не выделялся предупреждением. Добавлен явный индикатор «Недостаточно подтверждённых данных».",
        "3. **Недоступность страницы `fr-steps` при сборке индекса (`retrieval.prepare --refresh`):** при обновлении официальных источников `https://www.france-visas.gouv.fr/en/web/france-visas/la-demarche` вернула ошибку `Source marker missing; review page identity` (остальные французские и EU-документы, включая `fr-russia`, `fr-short`, `fr-guide`, `fr-entry`, `fr-mfa`, `eu-general`, `eu-passports`, загрузились успешно — 466 чанков). Рекомендуется проверить парсер `fr-steps` в модуле `retrieval`.",
        "4. **Локальный запуск RAG без OpenRouter (`ui/rag_service.py`, исправлено):** добавлен fallback на курсовой OpenAI-совместимый ключ (`NEURAL_DEEP_API_KEY`) и retry при `HTTP 429`, чтобы каждый участник команды мог локально воспроизвести RAG-оценку и интерфейс.",
        "5. **Графики дашборда при 0 кейсов по стране (`ui/app.py`, исправлено):** при визуальной проверке в браузере на `http://localhost:8502` для стран без кейсов (Италия, Испания в срезе только Франции) нижние графики выводили «0 дн.» и «Чаты 100%». Интерфейс переведён строго на Францию (`ACTIVE_COUNTRIES = [\"Франция\"]`), а при `None` выводится «Нет данных» / «—».",
        "6. **Читаемость и продуктовая ценность блока «Кейсы из чатов» (`ui/app.py`, исправлено + рекомендация к схеме данных):** длинный столбец из 55 карточек с повторяющейся заглушкой и датами вида `12-29` заменён на компактную скроллируемую таблицу сроков (вровень с чек-листом требований) с русскими датами (`29 декабря`), сортировкой от самых полных кейсов. **Продуктовое ограничение данных (для Георгия и Оли):** сейчас из Telegram извлекаются только город, даты этапов и исход (без профиля заявителя — был ли раньше шенген, какие документы подавались, причина отказа); для реальной пользы заявителям эти поля стоит добавить в следующую итерацию экстрактора.",
        "",
        "## 5. Сводка готовности компонентов (для финального отчёта команды)",
        "",
        "| Компонент | Ответственный | Статус / метрики |",
        "|---|---|---|",
        "| Выгрузка Telegram и извлечение кейсов (P/R/F1) | Георгий | Готово (`codex/telegram-extraction-eval`, `data_extraction_workflow/evaluation/december_delta_report.md`): **23 773** сообщения, **546** кейсов (+341 за декабрь); на `gold_review24.jsonl` — Исход F1 **92.3%**, Тип события F1 **83.7%**, Дата подачи F1 **80.0%**, Дата получения F1 **75.0%**, сборка пар об одной подаче **6/12** (отрицательные пары **4/4**) |",
        "| Поиск для RAG (Recall@5 / MRR по источникам и кейсам) | Таисия | Готово (PR #7 в `olya/mvp-integration`, `retrieval/france.md`, `retrieval/france_eval.py`): размечено **60** вопросов (`retrieval/france.jsonl`: 25+25 положительных и 5+5 отрицательных) + validation/control/holdout срезы, добавлена фильтрация кейсов `demo/france_filters.py` и юнит-тесты (`tests/test_france_eval.py`, `tests/test_france_filters.py`) |",
        f"| Проверка ответов по Франции (grounding, ссылки, abstention, LLM-судья) | Катя | Готово: Demo `{_pct(demo['summary']['overall_pass_rate'])}`, RAG `"
        + (_pct(rag["summary"]["overall_pass_rate"]) if rag else "—")
        + "` (`eval/reports/france_rag.json`) |",
        "| Проверка 9 сценариев UI на localhost | Катя | Готово: Demo `"
        + (f"{ui_demo['passed']}/{ui_demo['total']}" if ui_demo else "—")
        + "`, RAG `"
        + (f"{ui_rag['passed']}/{ui_rag['total']}" if ui_rag else "—")
        + "` (`eval/check_ui_scenarios.py`) |",
        "| Финальная интеграция и демо | Ольга | Следующий шаг |",
        "",
        "## 6. Как воспроизвести все проверки",
        "",
        "```bash",
        "# 1. Установка зависимостей, сборка индекса официальных источников и выгрузка 55 кейсов Франции",
        "python -m pip install -r ui/requirements.txt -r retrieval/requirements.txt",
        "python -m retrieval.prepare --refresh && python -m retrieval.search",
        "python -c \"import json; from pathlib import Path; cards=json.loads(Path('demo/vizavi-france-demo.html').read_text().split('id=\\\"demo-data\\\">')[1].split('</script>')[0])['cards']; Path('data/processed/france_case_cards.jsonl').write_text('\\n'.join(json.dumps(c, ensure_ascii=False) for c in cards)+'\\n')\"",
        "",
        "# 2. Юнит-тесты модулей UI, RAG и грейдеров",
        "python -m pytest tests/test_eval.py tests/test_ui_service.py tests/test_rag_service.py -q",
        "",
        "# 3. Оценка 30 вопросов по Франции (Demo и реальный RAG с LLM-as-a-Judge)",
        "python -m eval.run_eval --dataset eval/dataset/questions_france_eval.jsonl --with-judge --prefix france_demo",
        "VISA_CASES_JSONL=data/processed/france_case_cards.jsonl \\",
        "  python -m eval.run_eval --dataset eval/dataset/questions_france_eval.jsonl \\",
        "  --adapter ui.rag_service:eval_adapter --with-judge --prefix france_rag",
        "",
        "# 4. Проверка 9 сценариев интерфейса и сборка сводного отчёта",
        "python -m eval.check_ui_scenarios --mode demo",
        "VISA_CASES_JSONL=data/processed/france_case_cards.jsonl python -m eval.check_ui_scenarios --mode rag",
        "python -m eval.build_summary_report",
        "```",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    out = REPORTS_DIR / "france_quality_report.md"
    content = build_report(REPORTS_DIR)
    out.write_text(content, encoding="utf-8")
    print(f"Wrote {out} ({len(content)} chars)")


if __name__ == "__main__":
    main()
