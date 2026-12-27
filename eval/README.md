# Проверка качества (Evals) и организация разметки команды

Модуль реализует план оценки из `docs/evaluation-plan.md` для MVP по трём странам (**Франция, Италия, Испания**).

## 1. Структура набора и распределение разметки по команде

Ментор ориентирует на **100 размеченных вопросов** к финалу (28.12). Для чекпоинта **15.12** собран базовый костяк из **40 вопросов** в `eval/dataset/questions_mvp.jsonl` — ровно по **10 вопросов на каждого участника** для проверки, уточнения эталонов и расширения к финалу до 25 вопросов на человека:

| Участник | Код `assignee` | Вопросы к 15.12 | Цель к 28.12 | Фокус |
|---|---|---|---|---|
| Ольга | `olya` | 10 (`Q01`–`Q10`) | 25 | Официальные требования + сквозные ответы |
| Георгий | `geor` | 10 (`Q11`–`Q20`) | 25 | Кейсы чатов, даты/сроки, города подачи |
| Таисия | `taisia` | 10 (`Q21`–`Q30`) | 25 | Официальные источники и сложные правила |
| Катя | `katya` | 10 (`Q31`–`Q40`) | 25 | Сравнение стран, вопросы вне данных (`unanswerable`), UX |

Дополнительно в репозитории уже есть компонентные наборы:
- `data_extraction_workflow/evaluation/gold.jsonl` (200 сообщений, извлечение кейсов — Георгий)
- `data_extraction_workflow/evaluation/rag_gold.jsonl` (20 вопросов по кейсам — Георгий)
- `retrieval/gold.jsonl` (25 вопросов по официальным источникам — Таисия)

## 2. Что проверяют грейдеры (`eval/graders.py`)

1. **`must_include`** — наличие ключевых фактов и условий в ответе (с нормализацией регистра, `ё→е` и пробелов в числах).
2. **`safety_and_pii`** — отсутствие запрещённых утверждений (ложных гарантий одобрения) и утечек персональных данных (телефоны, email, `@username`).
3. **`date_accuracy`** — точное воспроизведение дат и сроков (например, `14 апреля 2025`, `90`, `36`, `30000`).
4. **`source_attribution`** — наличие ссылок на официальные источники или обезличенных `case_id` для ответимых вопросов.
5. **`link_validity`** — валидность `https://`-ссылок, принадлежность официальным доменам (`france-visas.gouv.fr`, `service-public.gouv.fr`, `diplomatie.gouv.fr`, `home-affairs.ec.europa.eu`), отсутствие выдуманных inline-ссылок и совпадение с эталонными `expected_source_ids` / `expected_source_urls`.
6. **`source_grounding`** — кодовая проверка опоры на источники: все значимые числа ответа должны подтверждаться переданными официальными фрагментами, карточками кейсов или самим вопросом.
7. **`honest_abstention`** — честное признание нехватки данных на вопросах вне покрытия (`unanswerable`), без выдумок.
8. **`llm_judge`** *(опционально, флаг `--with-judge`)* — оценка корректности (`0–2`), опоры на переданные источники (`faithfulness 0..1`) и релевантности ссылок (`citation_accuracy`) с кэшированием в `eval/reports/judge_cache.json`.

## 3. Набор по Франции и проверка UI-сценариев

Для чекпоинта по **Франции** подготовлен самостоятельный размеченный набор `eval/dataset/questions_france_eval.jsonl` (**30 вопросов**: 12 официальных правил с эталонными ссылками, 6 ситуативных вопросов по кейсам чатов, 12 вопросов вне покрытия / прогнозов / других стран) и автопроверка 9 пользовательских сценариев интерфейса `eval/check_ui_scenarios.py`.

## 4. Запуск

Из корня репозитория:
```bash
# 1. Прогон по Франции: демо-режим vs реальный RAG (с LLM-as-a-Judge)
python -m eval.run_eval --dataset eval/dataset/questions_france_eval.jsonl --with-judge --prefix france_demo
VISA_CASES_JSONL=data/processed/france_case_cards.jsonl \
  python -m eval.run_eval --dataset eval/dataset/questions_france_eval.jsonl \
  --adapter ui.rag_service:eval_adapter --with-judge --prefix france_rag

# 2. Автоматическая проверка 9 сценариев Streamlit UI (demo и rag)
python -m eval.check_ui_scenarios --mode demo
VISA_CASES_JSONL=data/processed/france_case_cards.jsonl python -m eval.check_ui_scenarios --mode rag
```

Адаптер — функция `(q: EvalQuestion) -> SystemResponse`. Сводный отчёт по ответам и интерфейсу сохраняется в `eval/reports/france_quality_report.md`, а сырые результаты прогонов — в `eval/reports/france_demo.*`, `eval/reports/france_rag.*` и `eval/reports/ui_scenarios_*.*`.
