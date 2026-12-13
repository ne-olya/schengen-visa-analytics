"""Read the public projection of Georgiy's PostgreSQL case_cards (PR #2)."""

from psycopg.rows import dict_row

# Never send evidence, URLs, author keys, cities or search_document to Python.
SQL = """
SELECT case_id, destination_country, outcome, last_reported_at, updated_at,
       (SELECT jsonb_agg(jsonb_build_object('type', item->>'type',
                                           'date', item->>'date') ORDER BY pos)
        FROM jsonb_array_elements(events) WITH ORDINALITY AS e(item,pos)) AS events
FROM case_cards
WHERE destination_country IS NOT NULL AND jsonb_array_length(events)>0
  AND NOT EXISTS (
    SELECT 1 FROM jsonb_array_elements(events) AS e(item)
    WHERE coalesce(item->>'url','') NOT LIKE 'https://t.me/%'
  )
ORDER BY case_id
"""


def load_cards(connection):
    """The caller supplies a connection with access only to authorized cards."""
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(SQL).fetchall()
