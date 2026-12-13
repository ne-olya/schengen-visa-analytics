"""Read the public projection of Georgiy's PostgreSQL case_cards (PR #2)."""

from psycopg.rows import dict_row

from .case_features import CITIES, TAGS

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


def load_cards(connection, *, use_features=False):
    """The caller supplies a connection with access only to authorized cards."""
    with connection.cursor(row_factory=dict_row) as cursor:
        if not use_features:
            return cursor.execute(SQL).fetchall()
        # Expressions are fixed; city values and patterns are bound parameters.
        statement = SQL.replace("t.me/%", "t.me/%%").replace(
            "SELECT case_id,",
            """
            SELECT case_id,
                CASE WHEN filing_city=ANY(%s) THEN filing_city END AS filing_city,
                ARRAY(SELECT tag FROM unnest(%s::text[], %s::text[]) AS signals(tag, pattern)
                      WHERE EXISTS (SELECT FROM jsonb_array_elements(events) AS x(ev)
                                    WHERE lower(ev->>'quote') ~ pattern)) AS mentions,
        """,
        )
        return cursor.execute(
            statement, (list(CITIES), list(TAGS), list(TAGS.values()))
        ).fetchall()


def case_counts(connection, country, start, end):
    """Counts of distinct cards by last report day (UTC), not decision dates."""
    statement = """
        WITH selected AS (SELECT outcome, events
        FROM case_cards
        WHERE destination_country=%s
          AND (last_reported_at AT TIME ZONE 'UTC')::date BETWEEN %s AND %s
          AND jsonb_array_length(events)>0
          AND NOT EXISTS (SELECT FROM jsonb_array_elements(events) AS x(ev)
                          WHERE coalesce(ev->>'url','') NOT LIKE 'https://t.me/%%')
        ), durations AS (
          SELECT outcome, CASE WHEN n_start=1 AND n_end=1 AND decided>=submitted
                               THEN decided-submitted END AS days
          FROM selected CROSS JOIN LATERAL (
              SELECT count(*) FILTER (WHERE e->>'type'='submitted') AS n_start,
                     count(*) FILTER (WHERE e->>'type' IN ('approved','refused')) AS n_end,
                     min((e->>'date')::date) FILTER (WHERE e->>'type'='submitted') AS submitted,
                     min((e->>'date')::date) FILTER (WHERE e->>'type' IN ('approved','refused')) AS decided
              FROM jsonb_array_elements(events) AS x(e)
          ) AS timeline
        )
        SELECT count(*), count(*) FILTER (WHERE outcome='approved'),
               count(*) FILTER (WHERE outcome='refused'), count(days),
               percentile_cont(0.5) WITHIN GROUP (ORDER BY days) FROM durations
    """
    from psycopg.rows import tuple_row

    with connection.cursor(row_factory=tuple_row) as cursor:
        counts = cursor.execute(statement, (country, start, end)).fetchone()
    return dict(
        zip(
            ("reported", "approved", "refused", "dated_pairs", "median_days"),
            counts,
            strict=True,
        )
    )
