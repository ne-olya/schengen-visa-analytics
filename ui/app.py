"""Streamlit UI для сервиса «Аналитика по шенгенским визам» (MVP: Франция, Италия, Испания).

Запуск из корня репозитория:
    streamlit run ui/app.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.demo_data import MVP_CITIES, MVP_COUNTRIES
from ui.service import VisaAnalyticsService, build_service

OUTCOME_LABELS = {
    "approved": "Одобрено",
    "refused": "Отказ",
    "withdrawn": "Отозвано",
    None: "В процессе",
}

CATEGORY_LABELS = {
    "procedure": "Процедура подачи",
    "documents": "Документы",
    "tourism": "Туризм",
    "fees": "Сборы",
}

QUICK_QUESTIONS = [
    "Можно ли податься во Францию с небиометрическим 5-летним паспортом РФ?",
    "Какие требования к фото и страховке для туристической визы в Испанию?",
    "Сравни Францию, Италию и Испанию по срокам и доле отказов",
    "Какие документы нужны для туристической визы в Италию?",
    "Какие требования для визы в Грецию? (вопрос вне MVP)",
    "Одобрят ли лично мне визу во Францию на следующей неделе? (непредсказуемый вопрос)",
]


@st.cache_resource
def get_service() -> VisaAnalyticsService:
    return build_service()


def render_dashboard(service: VisaAnalyticsService, city: str, period_days: int) -> None:
    st.subheader("Сравнение стран въезда (подача из России)")
    st.caption(
        "Сводка по трём направлениям MVP. Официальная статистика Еврокомиссии публикуется раз в год; "
        "данные из Telegram-чатов обновляются ежедневно, но смещены в сторону отказов и проблемных кейсов."
    )

    stats = service.get_dashboard_stats(city=city, period_days=period_days)

    cols = st.columns(len(stats))
    for col, s in zip(cols, stats):
        with col:
            with st.container(border=True):
                st.markdown(f"### {s.country}")
                med_str = f"{s.median_days:.0f} дн." if s.median_days is not None else "нет данных"
                ec_str = f"{s.ec_official_refusal_rate * 100:.1f}%" if s.ec_official_refusal_rate is not None else "—"
                chat_ref = f"{s.chat_refusal_rate * 100:.0f}%" if s.chat_refusal_rate is not None else "—"
                st.metric("Медианный срок (чаты)", med_str)
                st.metric(f"Отказы ЕС ({s.ec_year})", ec_str, help="Официальная годовая статистика Еврокомиссии")
                st.caption(f"Отказы в чатах: **{chat_ref}** · Выборка: **{s.sample_size}** кейс. · {s.period_label}")
                st.caption(f"Запись: {s.slot_situation}")

    st.markdown("#### Сводная таблица")
    rows = []
    for s in stats:
        rows.append(
            {
                "Страна въезда": s.country,
                "Город подачи": s.filing_city,
                "Медианный срок, дн.": s.median_days,
                "75-й перцентиль, дн.": s.p75_days,
                "Отказы по чатам, %": round(s.chat_refusal_rate * 100, 1) if s.chat_refusal_rate is not None else None,
                f"Отказы ЕС ({s.ec_year}), %": round(s.ec_official_refusal_rate * 100, 1)
                if s.ec_official_refusal_rate is not None
                else None,
                "Выборка, кейсов": s.sample_size,
            }
        )
    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True)

    chart_df = df.dropna(subset=["Медианный срок, дн."]).set_index("Страна въезда")[["Медианный срок, дн."]]
    if not chart_df.empty:
        st.bar_chart(chart_df, horizontal=False)

    st.info(
        "Показатели рассчитаны по обезличенным сообщениям чатов за выбранный период. "
        "При малом размере выборки в отдельном городе ориентируйтесь на официальную статистику ЕС и общую картину по стране."
    )


def render_country_page(service: VisaAnalyticsService, city: str) -> None:
    country = st.selectbox("Выберите страну въезда", MVP_COUNTRIES, index=0)
    profile = service.get_country_profile(country=country, city=city)

    st.subheader(f"{profile.country} · город подачи: {profile.filing_city}")

    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Медианный срок (чаты)",
        f"{profile.stats.median_days:.0f} дн." if profile.stats.median_days is not None else "нет данных",
    )
    c2.metric(
        f"Отказы ЕС ({profile.stats.ec_year})",
        f"{profile.stats.ec_official_refusal_rate * 100:.1f}%"
        if profile.stats.ec_official_refusal_rate is not None
        else "—",
    )
    c3.metric("Обезличенных кейсов", profile.stats.sample_size)

    if profile.discrepancies:
        with st.container(border=True):
            st.markdown("#### Где практика чатов отличается от официальных ориентиров")
            for item in profile.discrepancies:
                st.markdown(f"- {item}")

    left, right = st.columns(2)
    with left:
        st.markdown("#### Официальные требования")
        st.caption("Данные консульств и аккредитованных ВЦ со ссылкой и датой проверки.")
        for rule in profile.official_rules:
            with st.container(border=True):
                cat = CATEGORY_LABELS.get(rule.category, rule.category)
                st.markdown(f"**{rule.title}** · `{cat}`")
                st.write(rule.summary)
                st.caption(f"Проверено: {rule.checked_at} · [Открыть источник]({rule.url})")

    with right:
        st.markdown("#### Обезличенные кейсы из чатов")
        st.caption("Личный опыт заявителей без персональных данных. Не является прогнозом одобрения.")
        if not profile.recent_cases:
            st.warning("По выбранному городу подачи пока нет кейсов. Переключите фильтр на «Все города».")
        for case in profile.recent_cases:
            with st.container(border=True):
                outcome_ru = OUTCOME_LABELS.get(case.outcome, str(case.outcome))
                days_str = f"{case.processing_days} дн." if case.processing_days is not None else "срок не указан"
                st.markdown(f"**Кейс #{case.case_id}** · {case.filing_city} · **{outcome_ru}** · {days_str}")
                if case.note:
                    st.write(case.note)
                timeline = " → ".join(
                    f"{e.type}" + (f" ({e.date})" if e.date else "") for e in case.events
                )
                if timeline:
                    st.caption(f"Этапы: {timeline}")
                st.caption(f"Последнее сообщение: {case.last_reported_at}")


def render_chat(service: VisaAnalyticsService) -> None:
    st.subheader("AI-чат по шенгенским визам")
    st.caption(
        "Ответ разделяет официальные требования и обезличенный опыт из чатов. "
        "Если данных недостаточно или страна вне MVP, ассистент сообщает об этом."
    )

    col_c, col_city = st.columns(2)
    with col_c:
        country_opt = st.selectbox("Страна въезда", ["Не определена (сравнить / авто)"] + MVP_COUNTRIES)
    with col_city:
        city_opt = st.selectbox("Город подачи", MVP_CITIES, key="chat_city")

    selected_country = None if country_opt.startswith("Не определена") else country_opt

    with st.expander("Примеры вопросов для проверки", expanded=False):
        for q in QUICK_QUESTIONS:
            if st.button(q, key=f"quick_{hash(q)}"):
                st.session_state["pending_question"] = q

    if "chat_history" not in st.session_state:
        st.session_state["chat_history"] = []

    for msg in st.session_state["chat_history"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg["role"] == "assistant":
                if msg.get("insufficient_data"):
                    st.warning("Недостаточно подтверждённых данных — ответ ограничен доступной базой MVP.")
                if msg.get("official_sources"):
                    with st.expander(f"Официальные источники ({len(msg['official_sources'])})"):
                        for src in msg["official_sources"]:
                            st.markdown(f"- [{src.title}]({src.url}) (проверено {src.checked_at})")
                if msg.get("case_sources"):
                    with st.expander(f"Похожие обезличенные кейсы ({len(msg['case_sources'])})"):
                        for c in msg["case_sources"]:
                            out_ru = OUTCOME_LABELS.get(c.outcome, "В процессе")
                            st.markdown(
                                f"- Кейс **#{c.case_id}** ({c.destination_country}, {c.filing_city}): "
                                f"{out_ru}, {c.processing_days or '—'} дн."
                            )

    prompt = st.chat_input("Задайте вопрос про документы, сроки, сборы или подачу...")
    if not prompt and st.session_state.get("pending_question"):
        prompt = st.session_state.pop("pending_question")

    if prompt:
        st.session_state["chat_history"].append({"role": "user", "content": prompt})
        res = service.ask(prompt, country=selected_country, city=city_opt)
        st.session_state["chat_history"].append(
            {
                "role": "assistant",
                "content": res.answer,
                "official_sources": res.official_sources,
                "case_sources": res.case_sources,
                "insufficient_data": res.insufficient_data,
            }
        )
        st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="Визави — Аналитика по шенгенским визам",
        page_icon="🇪🇺",
        layout="wide",
    )

    st.title("Визави · Аналитика по шенгенским визам")
    st.caption("Подача из России · MVP: Франция, Италия, Испания · Официальные источники + обезличенные кейсы чатов")

    with st.sidebar:
        st.header("Фильтры")
        city = st.selectbox("Город подачи", MVP_CITIES, index=0)
        period_days = st.select_slider("Период для дашборда (дней)", options=[30, 60, 90, 180], value=90)
        st.divider()
        st.caption("Режим данных: MVP (проверено 2026-12-12)")
        st.caption("Персональные данные из сообщений не публикуются.")

    service = get_service()
    tab_dash, tab_country, tab_chat = st.tabs(["Дашборд", "Страница страны", "AI-чат"])

    with tab_dash:
        render_dashboard(service, city=city, period_days=period_days)
    with tab_country:
        render_country_page(service, city=city)
    with tab_chat:
        render_chat(service)


if __name__ == "__main__":
    main()
