# Поиск для шенгенской визы C

Франция, Италия и Испания взяты из раздела с тремя примерами в [каталоге команды](sources_g_augumented_info.md). Основной сценарий — туристическая поездка с подачей в России. Для Италии и Испании важен московский консульский округ. Общие правила ЕС доступны при запросе любой из этих стран.

## Запуск из корня проекта

Рекомендуется Python 3.11+ для совместимости с PR #2. Отдельно модуль проверен на 3.10.11. В PowerShell выполните

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r retrieval/requirements.txt
python -m retrieval.prepare
python -m retrieval.search
python -m pytest -q
python -m retrieval.evaluate
```

В Linux активируйте окружение через `source .venv/bin/activate`. Первая сборка требует сети. После установки модели можно задать `HF_HUB_OFFLINE=1`. При обновлении используйте `python -m retrieval.prepare --refresh`, затем пересоберите индекс командой `python -m retrieval.search`. Сверяйте список загруженных документов с таблицей. Запускайте обновление до старта приложения.

## Что передать генератору

```python
from retrieval.search import Retriever

retriever = Retriever(cases_path="data/processed/case_cards.jsonl")
question = "Какие документы нужны для туристической визы во Францию?"
rules = retriever.search(query=question, country="France", top_k=5, source_type="official")
stories = retriever.search("Были ли отказы?", country="Франция", source_type="telegram",
                           date_from="2026-01-01", top_k=3)
```

Создавайте объект один раз при старте. Отсутствующий файл кейсов допустим. Без source_type возвращается общий рейтинг с маркировкой каждого результата. Для ответа разделяйте контексты. Правила цитируйте с названием, URL и доступной датой. Для PDF указывайте pages при наличии. Учитывайте область действия, исключения и местные инструкции. Если подтверждения нет, сообщите о нехватке данных. Кейсы показывайте только как личный опыт с case_id. Не делайте по ним прогнозов. Текст источников передавайте модели как данные.

Для подключения [представления case_cards из PR №2](https://github.com/ne-olya/schengen-visa-analytics/pull/2) установите `python -m pip install -r retrieval/requirements-postgres.txt`. Задайте RETRIEVAL_TEST_DSN вне репозитория для подключения с правами чтения разрешённых карточек.

```python
import os
import psycopg
from retrieval.search import Retriever

with psycopg.connect(os.environ["RETRIEVAL_TEST_DSN"]) as conn:
    conn.read_only = True
    retriever = Retriever.from_postgres(conn)
```

[SQL-адаптер](../retrieval/cases.py) использует только события с публичной ссылкой и пропускает всю карточку, если ссылка отсутствует хотя бы у одного события. Ссылка сама по себе не подтверждает разрешение, ограничьте права на стороне БД. Для готовой разрешённой выборки из pipeline.rag.search используйте `Retriever(cards=cards)`. Альтернатива — UTF-8 JSONL с той же проекцией, одна карточка на строку. Передавайте только разрешённые к показу ID. Адаптер оставляет положительный целочисленный ID, страну назначения, даты, типы событий и исход из закрытых справочников PR #2. Свободный текст, цитаты, ссылки, город, имена и сообщения не попадают в индекс. Точные даты потенциально позволяют сопоставить события, ограничивайте доступ к выдаче. Для обновления кейсов пересоздайте объект. Поиск по причинам отказа из цитат, городам и реальной доступности записи не поддерживается.

## Каталог и покрытие на 13.12.2026

| Страна | Первичный источник или оператор | ID | Проверка |
|---|---|---|---|
| EU | [European Commission — Applying for a Schengen visa](https://home-affairs.ec.europa.eu/policies/schengen/schengen-visas/applying-schengen-visa_en) | `eu-general` | оригинал |
| EU | [Commission C(2024) 6136 — Russia, Annex III](https://home-affairs.ec.europa.eu/document/download/8113f806-7b67-4efe-a584-1a604ddc3716_en) | `eu-ru` | оригинал |
| EU | [Commission C(2025) 7552 — multiple-entry visas](https://home-affairs.ec.europa.eu/document/download/409a8179-9885-49f8-ab40-9c1a07b1f581_en) | `eu-multi` | оригинал |
| France | [France-Visas — The process](https://www.france-visas.gouv.fr/en/web/france-visas/la-demarche) | `fr-steps` | 403 |
| France | [France-Visas — подача в России](https://france-visas.gouv.fr/ru/russie) | `fr-russia` | 403 |
| France | [France-Visas — Short-stay visa](https://france-visas.gouv.fr/en/visa-de-court-sejour) | `fr-short` | 403 |
| France | [Service Public — Schengen short-stay visa](https://www.service-public.gouv.fr/particuliers/vosdroits/F16146?lang=en) | `fr-guide` | оригинал |
| France | [Service Public — Entry and movement in Schengen](https://www.service-public.gouv.fr/particuliers/vosdroits/F1765?lang=en) | `fr-entry` | оригинал |
| France | [France Diplomatie — Requesting a visa](https://www.diplomatie.gouv.fr/en/services-to-foreigners/visiting-france/requesting-a-visa) | `fr-mfa` | оригинал |
| France | [Commission — Travel documents](https://home-affairs.ec.europa.eu/document/download/24aebdd7-ded8-470e-9a73-d020e7dd7bc5_en) | `eu-passports` | оригинал |
| Italy | [VMS — Как и где оплатить консульский сбор](https://italyvms.com/kak-i-gde-oplatit-konsulskij-sbor/) | `it-fees` | оригинал |
| Italy | [Consolato Mosca — Turismo](https://consmosca.esteri.it/wp-content/uploads/2026/07/Turismo.pdf) | `it-tour` | оригинал |
| Italy | [Consolato Mosca — Dove chiedere un visto](https://consmosca.esteri.it/it/servizi-consolari-e-visti/servizi-per-il-cittadino-straniero/visti/dove-chiedere-un-visto/) | `it-centres` | оригинал |
| Italy | [Ambasciata d’Italia — Tabella A, turismo](https://ambcittadelmessico.esteri.it/wp-content/uploads/2023/10/TABELLA-A-Dir.-Mininterno-01.03.2000-Mezzi-sussistenza-IT-SP-BACHECA.pdf) | `it-directive` | оригинал |
| Spain | [BLS Москва — Туризм](https://www.blsspainrussia.ru/moscow/assets/pdf/Tourism_Russian.pdf) | `es-tour` | оригинал |
| Spain | [Consulado de España en Moscú — Lugar de presentación](https://exteriores.gob.es/Consulados/moscu/es/ServiciosConsulares/Paginas/index.aspx?scca=Visados&scco=Rusia&scd=203&scs=Lugar+de+presentaci%C3%B3n+de+solicitudes+de+visado) | `es-centres` | 403 |
| Spain | [BLS Москва — краткосрочная виза](https://blsspainrussia.ru/moscow/short_term_visa.php) | `es-fees` | оригинал |
| Spain | [BLS Москва — Порядок подачи](https://www.blsspainrussia.ru/moscow/how-to-apply.php) | `es-apply` | оригинал |

Для загрузки используются обычные GET-запросы. Три адреса France-Visas, русская и английская версии страницы России и PDF-инструкция вернули блокировку Cloudflare. Аналогичный результат у VFS. Испанское консульство вернуло пустой HTTP 403 и для испанской, и для русской страницы. Причину отказа сервер не указал. У МИД Италии встретилась страница проверки Radware со статусом 200. Такие ответы отклоняются. Не используйте заглушки или переписанный текст при ошибке.

- Франция. В Service Public выделены краткосрочная виза, страховка и финансовые условия въезда для граждан вне ЕС. Условия въезда и документы для подачи различаются. МИД описывает процедуру. Из таблицы Еврокомиссии берётся только примечание C19 о российских обычных паспортах для Франции с исключениями (стр. 65–66). При смене структуры PDF проверьте привязку вручную. Российский тариф VFS и дата начала ограничения из вопроса Кати Q01 в этой выборке не установлены.
- Испания. Для московского округа используются правила подачи, тарифы и чек-лист BLS. Для сумм проверяйте категорию и валюту, а также дату сверки курса.
- Италия. Используются консульский чек-лист, порядок выбора центра, сведения VMS и национальная таблица финансового обеспечения для туризма с сайта итальянского посольства. Таблица хранится вместе с заголовками. Не переносите местные процедуры других округов в российский сценарий.
- ЕС. Общие сборы и сроки рассмотрения, перечень документов для РФ и ограничения многократных виз. Перед ответом сопоставьте условия и исключения с местными правилами. Материалы не показывают текущую доступность слотов.

## Ручной импорт и обновление

Если страница доступна в обычном браузере, сохраните исходный HTML или PDF без правок. Сопоставьте содержание и URL с [каталогом](../retrieval/sources.json). Пример команды для PowerShell, где переменные содержат путь и **фактическую** дату получения с часовым поясом (ISO 8601).

```powershell
python -m retrieval.prepare --import-file fr-russia "$file" "$receivedAt"
python -m retrieval.search
```

Импорт работает без сети. Ссылку и метаданные задаёт ID из каталога. Проверяются формат, контрольный текст, дата и наличие текста. Более старый файл не заменяет свежую копию. Подлинность файла подтверждает человек, SHA-256 позволяет проверить дальнейшую целостность. PDF-сканы без текстового слоя требуют отдельной обработки. Ручная копия не подтверждает доступность URL.

```powershell
python -m retrieval.prepare --refresh --max-age 7
Get-Content data/processed/retrieval/last-refresh.json -Encoding UTF8
python -m retrieval.search
```

Запуск без флагов читает кэш и запрашивает отсутствующие документы. Флаг `--offline` полностью исключает сеть. Прежние пересказы и кэш без исходных байтов требуют замены. После подготовки пересоберите индекс и пересоздайте Retriever. При ошибке подготовки не публикуйте новую сборку.

В data/processed/retrieval находятся оригиналы originals/<sha256>, кэш по ID, documents.jsonl, chunks.jsonl и index.npz. Файлы остаются локальными. Метаданные сохраняют url и resolved_url, mode (download или manual), downloaded_at, контрольные суммы файла и текста, last_success_at последней успешной сетевой проверки и expires_at. Дата выпуска issued_at отделена от published_at и updated_at. Неизвестные даты остаются null. Метаданные фрагмента наследуются от документа, text_sha256 относится ко всему извлечённому документу.

report.json отражает последний запуск, last-refresh.json сохраняет последнюю полную проверку. Поля changed, unavailable, stale перечисляют ID. В sources есть ошибки, время попытки, категории и тематические метки. Статус changed означает изменение извлечённого текста и требует сверки. bytes_changed означает изменение исходных байтов при том же тексте. При ошибке остаётся последняя успешная копия и дата её проверки. При отсутствии копии источник пропускается. Срок свежести по умолчанию семь дней с момента проверки или получения вручную. Это параметр MVP, он не определяет срок юридического действия документа. Поиск исключает просроченные записи даже из ранее построенного индекса. Для аудита используйте include_stale=True. Пересказы исключены всегда.

## Данные и поиск

Requests задаёт таймауты, BeautifulSoup удаляет навигацию и технические элементы, pypdf читает текстовый слой. Абзацы и пункты группируются до 300 символов. Таблица финансового обеспечения и примечание о паспортах сохраняются целиком. Точные дубликаты внутри страны удаляются. Фрагменты получают document_id, позиционный id и topics. После обновления позиции могут измениться.

FastEmbed запускает квантованную многоязычную sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 через ONNX на CPU. Она даёт 384 признака без платного API. Модель кешируется в data/processed/models. Для малого корпуса достаточно точного поиска NumPy. SHA-256 связывает индекс с файлом фрагментов. Русский стемминг Snowball и небольшой словарь эквивалентов дополняют BM25. Итоговый score складывается из косинусного сходства (54%), доли совпавших терминов (30%) и нормированного BM25 (16%). Это относительный рейтинг. Без общих терминов нужно сходство от 0,56. Порог min_score по умолчанию 0,38. При semantic=False используется только покрытие терминов без модели.

Страна задаётся английским или русским названием. EU сохраняет отдельную метку. Границы date_from и date_to включены, формат YYYY-MM-DD. Для правил берётся первая известная дата из обновления, публикации, принятия документа. Для кейса используется last_reported_at. Без известной даты запись при фильтрации исключается. В этой сборке большинство официальных страниц не имеют даты публикации.

## Контроль качества

Читайте [отчёт об улучшениях](retrieval_improvements_report.md). Все старые вопросы относятся к [dev](../retrieval/dev.jsonl). [Test](../retrieval/test.jsonl) содержит другие факты и сценарии. Общие поля с датасетом Кати включают id, category, user_type, country, question, expected_behavior, reference_answer и review_status. Для ответов на основе источников используются expected, contains и alternative_evidence. Автоматический оценщик проверяет извлечённый фрагмент до генерации ответа.

```powershell
python -m retrieval.benchmark audit
python -m retrieval.benchmark compare
python -m retrieval.benchmark dev
python -m retrieval.benchmark test
python -m pytest -q
ruff check --target-version py310 retrieval tests
git diff --check
```

Для Ruff при необходимости установите `python -m pip install ruff`. Команда compare выполняет сетку только на dev и строит временные индексы. Команда freeze создаёт новый [файл фиксации](../retrieval/evaluation.lock.json) исключительно при его отсутствии. Для опубликованной оценки файл уже есть. Команда test проверяет хеши вопросов, кода и текстов фрагментов. Если источник изменился, сохраните прежние результаты и оформите новую версию эксперимента. Для сопоставимости нужны тот же срез корпуса, свежие данные и согласованная версия модели. Кэш сайта и веса модели в репозиторий не входят. Старая команда retrieval.evaluate нужна только для регрессии по историческим gold.jsonl.

Для Telegram на БД PR №2 с переменной RETRIEVAL_TEST_DSN выполните

```powershell
python -m pytest -q tests/test_benchmark.py -k live_case_cards
python -m retrieval.benchmark telegram --labels data_extraction_workflow/evaluation/rag_gold.jsonl
```

Путь к файлу с оценкой Георгия задаётся явно. Если PR №2 ещё не влит, укажите путь к разметке из соответствующей рабочей копии. Для сопоставления по case_id нужен тот же снимок, что при разметке. Без DSN интеграционный тест пропускается. Оценка Telegram использует текст вопроса и страну, фильтры city и event Георгия не подставляются. Метрики официального поиска считаются без подключения карточек.
