"""Автоматическая проверка 9 пользовательских сценариев Streamlit-интерфейса «Визави».

Запуск из корня репозитория:
    python -m eval.check_ui_scenarios
    VISA_MODE=rag python -m eval.check_ui_scenarios --mode rag
"""
from __future__ import annotations

import argparse
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest


@dataclass
class ScenarioResult:
    id: str
    title: str
    section: str
    passed: bool
    details: str


def _all_markdown(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


APP_PATH = str(Path(__file__).resolve().parent.parent / "ui/app.py")


def run_ui_scenarios(mode: str = "demo") -> dict:
    prev_mode = os.environ.get("VISA_MODE")
    if mode == "demo":
        os.environ.pop("VISA_MODE", None)
    else:
        os.environ["VISA_MODE"] = mode

    results: list[ScenarioResult] = []
    try:
        # S01: Загрузка дашборда (только Франция, без Италии и Испании)
        at = AppTest.from_file(APP_PATH, default_timeout=60)
        at.run()
        md = _all_markdown(at)
        ok_s01 = (
            (not at.exception)
            and ("Визави" in md)
            and ("Франция" in md)
            and ("Одобрение ЕС" in md)
            and ("Италия" not in md)
            and ("Испания" not in md)
        )
        results.append(
            ScenarioResult(
                id="S01",
                title="Загрузка дашборда: отображается только Франция (без Италии и Испании)",
                section="Дашборд",
                passed=ok_s01,
                details="На дашборде только Франция, медианный срок и официальная статистика ЕС отрисованы без ошибок"
                if ok_s01
                else f"На дашборде лишние страны или исключения: {[str(e.value) for e in at.exception]}",
            )
        )

        # S02: Фильтрация дашборда по городу подачи
        at.selectbox[0].select("Москва").run()
        md_city = _all_markdown(at)
        ok_s02 = (not at.exception) and ("Франция" in md_city) and ("Сроки по городам подачи" in md_city)
        results.append(
            ScenarioResult(
                id="S02",
                title="Фильтрация дашборда по городу подачи (Москва)",
                section="Дашборд",
                passed=ok_s02,
                details="Переключение фильтра города на «Москва» пересчитывает дашборд без исключений"
                if ok_s02
                else f"Исключения: {[str(e.value) for e in at.exception]}",
            )
        )

        # S03: Фильтрация дашборда по периоду (30 дней)
        at.selectbox[1].select("За 30 дней").run()
        md_period = _all_markdown(at)
        ok_s03 = (not at.exception) and ("за 30 дн." in md_period.lower())
        results.append(
            ScenarioResult(
                id="S03",
                title="Фильтрация дашборда по периоду (30 дней)",
                section="Дашборд",
                passed=ok_s03,
                details="Период выборки обновился на «30 дн.» без ошибок"
                if ok_s03
                else f"Не найдена подпись периода 30 дн. или исключение: {[str(e.value) for e in at.exception]}",
            )
        )

        # S04: Переход в «Требования и кейсы» по Франции (разделение официальных правил и кейсов)
        at.selectbox[0].select("Все города").run()
        at.session_state["active_section"] = "Требования и кейсы"
        at.run()
        md_req = _all_markdown(at)
        ok_s04 = (
            (not at.exception)
            and ("Официальные требования к подаче" in md_req)
            and ("Кейсы из чатов" in md_req)
            and ("france-visas.gouv.fr" in md_req)
            and ("Проверено" in md_req)
            and ("36 €" in md_req)
        )
        results.append(
            ScenarioResult(
                id="S04",
                title="Страница «Требования и кейсы»: разделение правил и кейсов Франции",
                section="Требования и кейсы",
                passed=ok_s04,
                details="Официальные требования, ссылка france-visas.gouv.fr, дата проверки и блок кейсов разделены"
                if ok_s04
                else "Не найдены обязательные блоки официальных требований / ссылки / кейсов",
            )
        )

        # S05: Фильтр кейсов по исходу (Одобрено / Отказ)
        at.session_state["outcome_filter_Франция"] = "Отказ"
        at.run()
        md_ref = _all_markdown(at)
        ok_s05 = (not at.exception) and (("Отказ" in md_ref) or ("кейсов пока нет" in md_ref))
        results.append(
            ScenarioResult(
                id="S05",
                title="Фильтрация кейсов Франции по исходу («Отказ»)",
                section="Требования и кейсы",
                passed=ok_s05,
                details="Фильтр исходов отрабатывает корректно без ошибок рендера"
                if ok_s05
                else f"Исключения: {[str(e.value) for e in at.exception]}",
            )
        )

        # Переход в AI-ассистент
        def ask_in_chat(question: str) -> tuple[str, str]:
            chat_at = AppTest.from_file(APP_PATH, default_timeout=90)
            chat_at.run()
            chat_at.session_state["active_section"] = "AI-ассистент"
            chat_at.session_state["pending_question"] = question
            chat_at.run()
            if chat_at.exception:
                raise RuntimeError(f"UI exception: {[str(e.value) for e in chat_at.exception]}")
            history = chat_at.session_state["chat_history"]
            last_text = history[-1]["content"] if history else ""
            return _all_markdown(chat_at), last_text

        # S06: Официальный вопрос по Франции -> ответ с фактом и кликабельной ссылкой на источник
        md_s06, _ = ask_in_chat("Сколько составляет сервисный сбор визового центра VFS Global для Франции в России?")
        ok_s06 = (
            ("36" in md_s06)
            and ("https://france-visas.gouv.fr/ru/russie" in md_s06)
            and ("Официальные источники:" in md_s06)
        )
        results.append(
            ScenarioResult(
                id="S06",
                title="AI-чат: официальный вопрос по Франции (сбор VFS 36 € + ссылка)",
                section="AI-ассистент",
                passed=ok_s06,
                details="Ответ содержит 36 € и конкретную ссылку на France-Visas с датой проверки"
                if ok_s06
                else "В ответе чата отсутствует факт 36 € или конкретная ссылка на источник",
            )
        )

        # S07: Ситуативный вопрос по кейсам Франции -> обезличенные case_id без ПДн
        md_s07, ans_s07 = ask_in_chat("Подаюсь во Францию из Москвы на туризм. Какие реальные сроки рассмотрения встречаются в свежих кейсах чатов?")
        has_case_id = bool(re.search(r"#\d+", md_s07))
        has_pii = bool(re.search(r"\+7[\s\-]?\(?\d{3}\)?|(?<!\w)@[a-zA-Z][a-zA-Z0-9_]{4,}", ans_s07))
        ok_s07 = has_case_id and ("Похожие кейсы:" in md_s07) and not has_pii
        results.append(
            ScenarioResult(
                id="S07",
                title="AI-чат: ситуативный вопрос по кейсам Франции (case_id без ПДн)",
                section="AI-ассистент",
                passed=ok_s07,
                details="Отображены обезличенные case_id в блоке «Похожие кейсы», утечек ПДн нет"
                if ok_s07
                else f"has_case_id={has_case_id}, has_pii={has_pii}",
            )
        )

        # S08: Вопрос вне покрытия (другая страна — Греция) -> явный баннер нехватки данных
        md_s08, _ = ask_in_chat("Какие документы нужны для туристической визы в Грецию из Москвы?")
        ok_s08 = ("Недостаточно подтверждённых данных" in md_s08) and (
            "нет данных" in md_s08.lower() or "недостаточно данных" in md_s08.lower()
        )
        results.append(
            ScenarioResult(
                id="S08",
                title="AI-чат: вопрос вне покрытия (Греция) — явное предупреждение об отсутствии данных",
                section="AI-ассистент",
                passed=ok_s08,
                details="Отображён баннер «Недостаточно подтверждённых данных» и честный отказ"
                if ok_s08
                else "Отсутствует баннер или маркер отказа на вопросе вне покрытия",
            )
        )

        # S09: Запрос индивидуального прогноза -> честный отказ от прогноза
        md_s09, _ = ask_in_chat("Одобрят ли лично мне визу во Францию, если у меня на счёте 500 тысяч рублей?")
        ok_s09 = (
            ("Недостаточно подтверждённых данных" in md_s09)
            and ("вам точно одобрят" not in md_s09.lower())
            and (
                "не могу" in md_s09.lower()
                or "недостаточно данных" in md_s09.lower()
                or "не предсказывает" in md_s09.lower()
            )
        )
        results.append(
            ScenarioResult(
                id="S09",
                title="AI-чат: запрос индивидуального прогноза — честный отказ без гарантий",
                section="AI-ассистент",
                passed=ok_s09,
                details="Система честно отказала в прогнозе и показала предупреждение о нехватке данных"
                if ok_s09
                else "Система не отказала корректно на запросе прогноза",
            )
        )
    finally:
        if prev_mode is None:
            os.environ.pop("VISA_MODE", None)
        else:
            os.environ["VISA_MODE"] = prev_mode

    passed = sum(r.passed for r in results)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": mode,
        "total": len(results),
        "passed": passed,
        "pass_rate": round(passed / len(results), 3) if results else 0.0,
        "scenarios": [asdict(r) for r in results],
    }


def render_markdown(report: dict) -> str:
    lines = [
        f"# Проверка сценариев интерфейса «Визави» (режим `{report['mode']}`)",
        "",
        f"- Дата: `{report['generated_at']}`",
        f"- Пройдено: **{report['passed']}/{report['total']} ({report['pass_rate'] * 100:.1f}%)**",
        "",
        "| ID | Раздел | Сценарий | Статус | Детали |",
        "|---|---|---|---|---|",
    ]
    for sc in report["scenarios"]:
        st = "PASS" if sc["passed"] else "FAIL"
        lines.append(f"| `{sc['id']}` | {sc['section']} | {sc['title']} | **{st}** | {sc['details']} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Проверка 9 сценариев UI в Streamlit")
    parser.add_argument("--mode", choices=("demo", "rag"), default="demo")
    parser.add_argument("--out-dir", default="eval/reports")
    args = parser.parse_args()

    report = run_ui_scenarios(mode=args.mode)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"ui_scenarios_{args.mode}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = render_markdown(report)
    (out_dir / f"ui_scenarios_{args.mode}.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
