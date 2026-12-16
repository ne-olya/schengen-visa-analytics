"""Юнит-тесты для сервисного слоя UI."""
from __future__ import annotations

from ui.demo_data import MVP_COUNTRIES
from ui.service import DemoVisaAnalyticsService


def test_dashboard_stats_covers_three_countries():
    svc = DemoVisaAnalyticsService()
    stats = svc.get_dashboard_stats(city="Все города", period_days=90)
    assert [s.country for s in stats] == MVP_COUNTRIES
    for s in stats:
        assert s.sample_size > 0
        assert s.median_days is not None
        assert s.ec_official_refusal_rate is not None


def test_country_profile_separates_official_and_cases():
    svc = DemoVisaAnalyticsService()
    profile = svc.get_country_profile("Франция", city="Москва")
    assert profile.official_rules
    assert all(r.url.startswith("https://") and r.checked_at for r in profile.official_rules)
    assert profile.recent_cases
    assert all(c.filing_city == "Москва" for c in profile.recent_cases)


def test_chat_abstains_on_out_of_scope_country():
    svc = DemoVisaAnalyticsService()
    res = svc.ask("Какие документы нужны для визы в Грецию?")
    assert res.insufficient_data is True
    assert not res.official_sources
    assert "нет данных" in res.answer.lower() or "не покрывает" in res.answer.lower()


def test_chat_answers_with_sources_for_mvp_country():
    svc = DemoVisaAnalyticsService()
    res = svc.ask("Можно ли податься во Францию по небиометрическому паспорту?", country="Франция")
    assert res.insufficient_data is False
    assert res.official_sources
    assert "14 апреля 2025" in res.answer
