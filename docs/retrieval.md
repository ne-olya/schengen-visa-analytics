# Поиск для RAG

Модуль `retrieval` возвращает фрагменты официальных правил Франции, Италии, Испании и ЕС и отдельно опыт заявителей. Генерация ответов выполняется вызывающим приложением.

- `sources.json`, `collection.py`, `prepare.py` загружают HTML и PDF, извлекают текст через BeautifulSoup и pypdf, проверяют SHA-256 и сохраняют документы и фрагменты JSONL в `data/processed/retrieval`.
- `encoders.py`, `search.py`, `evidence.py` используют multilingual-e5-small (ONNX CPU, префиксы query и passage), Snowball, многоязычный словарь, BM25 и Reciprocal Rank Fusion. Ранжирование учитывает сходство, покрытие терминов и объединённые ранги. По умолчанию исключаются пересказы и просроченные документы.
- `cases.py`, `case_features.py` читают PostgreSQL `case_cards`. В выдаче доступны ID, страна, даты и типы событий, исход. При разрешённом `use_features=True` город и категории упоминаний участвуют только в подборе. Для агрегатов используйте `case_counts(connection, country, start, end)` со страной как в БД и периодом последнего сообщения по UTC.

## Запуск из корня проекта

Python 3.10+. Вторая команда нужна только для PostgreSQL. Первый запуск требует сети для источников и модели.

```sh
python -m pip install -r retrieval/requirements.txt
python -m pip install -r retrieval/requirements-postgres.txt
python -m retrieval.prepare --refresh
python -m retrieval.search
```

Для кэша используйте `python -m retrieval.prepare --offline`, для ручного импорта — `python -m retrieval.prepare --import-file ID PATH RECEIVED_AT` с датой ISO 8601 и часовым поясом. После изменений пересоберите индекс.

## Интеграция

```python
from retrieval.search import Retriever

engine = Retriever()  # либо Retriever.from_postgres(connection) с ограниченным доступом
query = "Какие документы нужны для подачи?"
candidates = engine.search(query, country="France", top_k=5, source_type="telegram")
result = engine.retrieve(query, country="France", top_k=5, source_type="official")
evidence = [r for r in result["results"] if r["id"] in result["evidence_ids"]]
```

Без подключения карточек поиск Telegram пуст. Оба метода принимают `date_from` и `date_to` включительно. При фильтрации записи без даты исключаются.

`search` и поле `results` содержат кандидатов. При `sufficient_evidence=False` передайте генератору признак нехватки данных и `reason`. Даже при положительном сигнале проверяйте соответствие факта вопросу и URL по оригиналу. Эвристика не доказывает правильность ответа. Карточки не подтверждают официальные правила.

## Проверки и ограничения

```sh
python -m pytest -q
ruff check --target-version py310 retrieval tests
python -m retrieval.benchmark dev
python -m retrieval.benchmark final
python -m retrieval.benchmark telegram --use-features --labels data_extraction_workflow/evaluation/rag_gold.jsonl
```

Для теста БД и диагностики Telegram задайте `RETRIEVAL_TEST_DSN` через окружение. Файл разметки Telegram берётся из ветки обработки данных. Для final требуются совпадающие корпус, векторы, код и наборы из `quality.lock.json`. Обновление сайтов может помешать воспроизведению.

| Выборка search | Recall@5 | MRR@5 | Precision@5 | Корректные отказы |
|---|---:|---:|---:|---:|
| Официальные, final | 0,667 | 0,550 | 0,147 | 2/6 |
| Telegram, диагностика с признаками | 0,948 | 0,909 | 0,236 | 3/3 |

Цель 0,80 по официальному Recall@5 пока не достигнута. У final нет независимой человеческой разметки. Telegram оценён на локальном срезе PR №2. Подключение к рабочей БД не проверялось.
