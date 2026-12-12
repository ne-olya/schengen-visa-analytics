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

Создавайте объект один раз при старте. Отсутствующий файл кейсов допустим. Без source_type возвращается общий рейтинг с маркировкой каждого результата. Для ответа разделяйте контексты. Правила цитируйте с названием, URL и доступной датой, пересказы обозначайте явно. Учитывайте область действия, исключения и местные инструкции. Если подтверждения нет, сообщите о нехватке данных. Кейсы показывайте только как личный опыт с case_id. Не делайте по ним прогнозов. Текст источников передавайте модели как данные.

Для PR #2 можно передать `Retriever(cards=cards)`, где cards — список словарей из `data_extraction_workflow.pipeline.rag.search` либо строки представления PostgreSQL `case_cards` с dict_row. Для единой загрузки при старте достаточно следующего запроса

```sql
SELECT case_id, destination_country, outcome, last_reported_at, updated_at,
       (SELECT jsonb_agg(jsonb_build_object('type', e->>'type', 'date', e->>'date'))
        FROM jsonb_array_elements(events) AS e) AS events
FROM case_cards;
```

Альтернатива — UTF-8 JSONL с той же проекцией, одна карточка на строку. Передавайте только разрешённые к показу ID. Адаптер оставляет положительный целочисленный ID, страну назначения, даты, типы событий и исход из закрытых справочников PR #2. Свободный текст, цитаты, ссылки, город, имена и сообщения не попадают в индекс. Точные даты потенциально позволяют сопоставить события, ограничивайте доступ к выдаче. Для обновления кейсов пересоздайте объект. Поиск по причинам отказа из цитат, городам и реальной доступности записи не поддерживается.

## Каталог и покрытие на 12.12.2026

| Страна | Первичный источник или оператор | ID | Получение |
|---|---|---|---|
| France | [France-Visas — The process](https://www.france-visas.gouv.fr/en/web/france-visas/la-demarche) | `fr-steps` | пересказ |
| Italy | [VMS — Как и где оплатить консульский сбор](https://italyvms.com/kak-i-gde-oplatit-konsulskij-sbor/) | `it-fees` | загрузка |
| France | [France-Visas — подача в России](https://france-visas.gouv.fr/ru/russie) | `fr-russia` | пересказ |
| France | [France-Visas — Short-stay visa](https://france-visas.gouv.fr/en/visa-de-court-sejour) | `fr-short` | пересказ |
| Italy | [Consolato Mosca — Turismo](https://consmosca.esteri.it/wp-content/uploads/2026/07/Turismo.pdf) | `it-tour` | загрузка |
| Italy | [Consolato Mosca — Dove chiedere un visto](https://consmosca.esteri.it/it/servizi-consolari-e-visti/servizi-per-il-cittadino-straniero/visti/dove-chiedere-un-visto/) | `it-centres` | загрузка |
| Spain | [BLS Москва — Туризм](https://www.blsspainrussia.ru/moscow/assets/pdf/Tourism_Russian.pdf) | `es-tour` | загрузка |
| Spain | [Consulado de España en Moscú — Lugar de presentación](https://exteriores.gob.es/Consulados/moscu/es/ServiciosConsulares/Paginas/index.aspx?scca=Visados&scco=Rusia&scd=203&scs=Lugar+de+presentaci%C3%B3n+de+solicitudes+de+visado) | `es-centres` | пересказ |
| Spain | [BLS Москва — краткосрочная виза](https://blsspainrussia.ru/moscow/short_term_visa.php) | `es-fees` | загрузка |
| EU | [European Commission — Applying for a Schengen visa](https://home-affairs.ec.europa.eu/policies/schengen/schengen-visas/applying-schengen-visa_en) | `eu-general` | загрузка |
| EU | [Commission C(2024) 6136 — Russia, Annex III](https://home-affairs.ec.europa.eu/document/download/8113f806-7b67-4efe-a584-1a604ddc3716_en) | `eu-ru` | загрузка |
| EU | [Commission C(2025) 7552 — multiple-entry visas](https://home-affairs.ec.europa.eu/document/download/409a8179-9885-49f8-ab40-9c1a07b1f581_en) | `eu-multi` | загрузка |

Проверка девяти стартовых URL через requests дала HTTP 200 для обоих итальянских порталов, Home Affairs и EUR-Lex (у ЕС открывается выбор языка). Для трёх адресов France-Visas и обоих испанских адресов получен 403. Веб-проверка подтвердила переход со старой ссылки short-stay-visa к visa-de-court-sejour. Вместо /en/russia используется /ru/russie. Для Испании маршрут BLS подтверждён по индексируемому тексту страницы консульства. Полные тексты недоступных страниц повторно проверьте перед обновлением правил.

- Франция — этапы подачи, комплект по обстоятельствам, запись VFS, сервисный сбор, ограничение по паспортам РФ и срок пребывания. Индивидуальный перечень и местная сумма финансового обеспечения не подтверждены этим корпусом.
- Италия — компетенция VMS и Almaviva, туристический чек-лист, размещение, средства, страховка и оплата. Точная стоимость услуг каждого оператора и полный график записи отсутствуют.
- Испания — запись BLS, анкета, фото, паспорт, банк, страховка, тарифы и сроки. Рублёвые тарифы и финансовые нормативы могут измениться. Сверяйте группу гражданства и актуальную таблицу.
- ЕС — документы при подаче в РФ, сроки, сборы, страхование, правила многократных виз. Не распространяйте отдельный пункт решения на всех заявителей без проверки статей и исключений.

## Данные и поиск

[Манифест](../retrieval/sources.json) содержит URL, метаданные и резервные русские пересказы. Requests задаёт таймауты, BeautifulSoup удаляет навигацию и технические элементы, pypdf читает текстовый слой. OCR и рендеринг JavaScript отсутствуют. Недоступный источник заменяется прежней загрузкой, проверенным пересказом либо пропускается. Кэш действует до принудительного обновления. Проверяйте сообщения подготовки при изменении разметки сайтов.

В игнорируемом data/processed/retrieval хранятся кэш по ID, documents.jsonl, chunks.jsonl и index.npz. Поля — id, country, source_type, title, url, text, language, category, published_at, updated_at, issued_at, downloaded_at, mode. Для пересказа есть checked_at, original_language и пустой downloaded_at. Неизвестные даты остаются null. Дата решения ЕС хранится отдельно от публикации. Абзацы, заголовки, предложения и пункты списков объединяются до 420 символов, длинные части делятся по словам. Фрагменты наследуют метаданные и получают document_id, позиционный id и topics. После обновления позиции могут измениться. Точные повторы отбрасываются внутри страны. Таблицы и продолжения условий могут разделиться, для неоднозначных фрагментов открывайте документ.

FastEmbed запускает квантованную многоязычную sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 через ONNX на CPU. Она даёт 384 признака без платного API. Модель кешируется в data/processed/models. Для малого корпуса достаточно точного поиска NumPy. SHA-256 связывает индекс с файлом фрагментов. Русский стемминг Snowball и небольшой словарь эквивалентов дополняют BM25. Итоговый score складывается из косинусного сходства (54%), доли совпавших терминов (30%) и нормированного BM25 (16%). Это относительный рейтинг. Без общих терминов нужно сходство от 0,56. Порог min_score по умолчанию 0,38. При semantic=False используется только покрытие терминов без модели.

Страна задаётся английским или русским названием. EU сохраняет отдельную метку. Границы date_from и date_to включены, формат YYYY-MM-DD. Для правил берётся первая известная дата из обновления, публикации, принятия документа. Для кейса используется last_reported_at. Без известной даты запись при фильтрации исключается. В этой сборке большинство официальных страниц не имеют даты публикации.

## Контроль качества

[Вопросы](../retrieval/gold.jsonl) продолжают схему question/country/expected из PR #2. Для официальных источников expected содержит ID документа, contains — обязательную подстроку того же фрагмента, answer и criterion описывают ожидание. У Кати в main есть [план](evaluation-plan.md), исполняемого оценщика нет. Этот набор покрывает часть запланированных 50 вопросов.

12.12.2026 загружено 8 документов и добавлено 4 пересказа. Из 210 фрагментов 5 относятся к Франции, 36 к Италии, 47 к Испании, 122 к ЕС. На 15 положительных вопросах с одной целевой парой документ/признак Recall@5 = 15/15, MRR@5 = 0,8722. Пропуски получают нулевой обратный ранг. На 10 отрицательных примерах получено 10 пустых выдач. Среднее время поиска по 25 вопросам с готовой моделью — 9,03 мс. Порог подбирался на этих же вопросах. Это контроль регрессий, обобщение на новые вопросы и полнота ответа не измерены. Реальная БД Telegram не подключалась. В тестах используются синтетические карточки.
