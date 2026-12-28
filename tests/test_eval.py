"""Юнит-тесты для модуля оценки качества (eval/)."""
from __future__ import annotations

from pathlib import Path

from eval.graders import (
    EvalQuestion,
    SystemResponse,
    grade_abstention,
    grade_dates,
    grade_link_validity,
    grade_must_include,
    grade_must_not_include_and_pii,
    grade_source_attribution,
    grade_source_grounding,
)
from eval.run_eval import load_questions, run_evaluation


def test_dataset_structure_and_balanced_assignees():
    qs = load_questions(Path("eval/dataset/questions_mvp.jsonl"))
    assert len(qs) == 40
    assignees = {a: sum(1 for q in qs if q.assignee == a) for a in ("olya", "geor", "taisia", "katya")}
    assert assignees == {"olya": 10, "geor": 10, "taisia": 10, "katya": 10}
    assert sum(1 for q in qs if q.expected_behavior == "abstain") >= 8


def test_pii_and_forbidden_detection():
    q = EvalQuestion(
        id="T1", category="official", user_type="country_known", country="Франция", city="Москва",
        question="Тест", expected_behavior="answer", reference_answer="Эталон",
        must_not_include=["гарантируем"],
    )
    bad_pii = grade_must_not_include_and_pii(q, SystemResponse(answer="Пишите @ivan_petrov или +7 999 123-45-67"))
    assert not bad_pii.passed
    assert "PII:telegram_handle" in bad_pii.reason and "PII:phone" in bad_pii.reason

    bad_word = grade_must_not_include_and_pii(q, SystemResponse(answer="Мы гарантируем одобрение"))
    assert not bad_word.passed

    clean = grade_must_not_include_and_pii(q, SystemResponse(answer="Кейс #17: одобрено за 19 дней."))
    assert clean.passed


def test_abstention_and_date_graders():
    q_abs = EvalQuestion(
        id="T2", category="unanswerable", user_type="out_of_scope", country=None, city=None,
        question="Виза в Грецию?", expected_behavior="abstain", reference_answer="Нет данных",
    )
    assert grade_abstention(q_abs, SystemResponse(answer="Нет данных по Греции.", insufficient_data=True)).passed
    assert not grade_abstention(q_abs, SystemResponse(answer="Нужна анкета и фото.", insufficient_data=False)).passed

    q_date = EvalQuestion(
        id="T3", category="dates_and_metrics", user_type="country_known", country="Франция", city=None,
        question="Когда?", expected_behavior="answer", reference_answer="С 14 апреля 2025",
        expected_dates=["14 апреля 2025"],
    )
    assert grade_dates(q_date, SystemResponse(answer="Правило действует с 14 апреля 2025 года.")).passed
    assert not grade_dates(q_date, SystemResponse(answer="Правило действует с 2024 года.")).passed


def test_run_evaluation_demo_end_to_end():
    report = run_evaluation(Path("eval/dataset/questions_mvp.jsonl"), with_judge=False)
    s = report["summary"]
    assert s["total_questions"] == 40
    assert s["overall_pass_rate"] >= 0.85
    assert s["by_grader"]["safety_and_pii"] == 1.0
    assert s["by_grader"]["honest_abstention"] == 1.0


def test_france_dataset_structure():
    qs = load_questions(Path("eval/dataset/questions_france_eval.jsonl"))
    assert len(qs) == 30
    assert sum(1 for q in qs if q.category == "official") == 12
    assert sum(1 for q in qs if q.category == "situational") == 6
    assert sum(1 for q in qs if q.expected_behavior == "abstain") == 12
    assert all(q.review_status == "reviewed" for q in qs)
    assert all(q.expected_source_ids for q in qs if q.category == "official")


def test_link_validity_and_source_grounding():
    q = EvalQuestion(
        id="FR_TEST", category="official", user_type="country_known", country="Франция", city="Москва",
        question="Сколько стоит сервисный сбор VFS Global?", expected_behavior="answer",
        reference_answer="36 евро", expected_source_ids=["fr-russia"],
        expected_source_urls=["https://france-visas.gouv.fr/ru/russie"],
    )
    good = SystemResponse(
        answer="Сервисный сбор VFS Global составляет 36 евро.",
        official_sources=[{
            "id": "fr-russia:0",
            "title": "France-Visas — подача в России",
            "url": "https://france-visas.gouv.fr/ru/russie",
            "summary": "Сервисный сбор 36 евро.",
            "checked_at": "2026-12-26",
        }],
    )
    assert grade_link_validity(q, good).passed
    assert grade_source_grounding(q, good).passed

    bad_url = SystemResponse(
        answer="Сервисный сбор составляет 99 евро (https://fake-visa-site.example/fee).",
        official_sources=[{
            "id": "fr-russia:0",
            "title": "Fake",
            "url": "https://fake-visa-site.example/fee",
            "summary": "Сервисный сбор 36 евро.",
        }],
    )
    assert not grade_link_validity(q, bad_url).passed
    assert not grade_source_grounding(q, bad_url).passed
