\set ON_ERROR_STOP on
-- Run only on a disposable clone of the completed extraction database.
BEGIN;

UPDATE messages SET text = '' WHERE text <> '';
UPDATE case_events SET evidence = '' WHERE evidence <> '';

-- Keep scored output and costs. Remove source excerpts batched in the ledger.
UPDATE llm_calls AS call
SET results = (
    SELECT jsonb_agg(
        CASE WHEN jsonb_typeof(row.item->'events') = 'array' THEN
            jsonb_set(row.item, '{events}', COALESCE((
                SELECT jsonb_agg(event.item - 'quote' ORDER BY event.position)
                FROM jsonb_array_elements(row.item->'events') WITH ORDINALITY AS event(item, position)
            ), '[]'::jsonb))
        ELSE row.item END
        ORDER BY row.position
    )
    FROM jsonb_array_elements(call.results) WITH ORDINALITY AS row(item, position)
)
WHERE jsonb_typeof(call.results) = 'array' AND jsonb_array_length(call.results) > 0;

COMMIT;
