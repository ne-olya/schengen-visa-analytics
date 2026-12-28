-- One current card per case. The view reflects committed events immediately.
CREATE OR REPLACE VIEW case_cards AS
SELECT c.case_id, c.destination_country, c.filing_country, c.filing_city,
       c.citizenship, c.visa_type, c.purpose, c.status, c.outcome,
       c.updated_at, e.last_reported_at, e.events,
       to_tsvector('russian', concat_ws(' ', c.destination_country, c.filing_country,
           c.filing_city, c.citizenship, c.visa_type, c.purpose, c.outcome, e.evidence)) AS search_document
FROM cases c
JOIN LATERAL (
    SELECT max(m.published_at) AS last_reported_at,
           string_agg(ev.evidence, ' ') AS evidence,
           jsonb_agg(jsonb_build_object(
               'type', ev.event_type, 'date', ev.occurred_on, 'reported_at', m.published_at,
               'quote', ev.evidence, 'message_id', ev.source_message_id,
               'url', CASE
                   WHEN s.username ~ '^[A-Za-z][A-Za-z0-9_]+$'
                   THEN 'https://t.me/' || s.username || '/' || ev.source_message_id
               END
           ) ORDER BY COALESCE(ev.occurred_on, m.published_at::date), m.published_at, ev.event_id) AS events
    FROM case_events ev
    JOIN messages m ON (m.chat_id, m.message_id) = (ev.source_chat_id, ev.source_message_id)
    JOIN telegram_sources s ON s.chat_id = ev.source_chat_id
    WHERE ev.case_id = c.case_id
    HAVING count(*) > 0
) e ON true;
