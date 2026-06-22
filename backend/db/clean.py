"""Canonical query cleaning for the typeahead store.

Every query that enters the `queries` table -- whether seeded by the ingest
script or submitted live via POST /search -- MUST pass through clean_query()
first. Using one function for both keeps the stored text consistent, so the
unique index on query_norm aggregates the same logical query into a single row
no matter how it arrived. (Seeding "the hun" here and later searching
"the  hun" must land on the same row; that only works if both are cleaned
identically before insert.)

clean_query() handles STRUCTURE only -- whitespace, length, obvious junk. It
deliberately does NOT do content moderation: hiding adult or blocked queries is
a read-time concern (the `is_active` column) and is not a reason to throw away
real data at ingest.
"""

from __future__ import annotations

# Longest text we treat as a real typeahead suggestion. AOL's median query is
# 19 chars; past ~100 it's pasted prose, essays, or phishing, not a search.
MAX_QUERY_LEN = 100

# Browser/logger placeholder prompts. No real query begins with these. Users
# sometimes searched without clearing the box, so the prompt survives with their
# query mashed onto it ("type search words ...addresses herehttp") -- a prefix
# match catches the exact prompt and every such mangled variant.
_PLACEHOLDER_PREFIXES = (
    "type search words",
)


def clean_query(raw: str) -> str | None:
    """Return the cleaned display form of `raw`, or None if it should be dropped.

    Structural rules:
      * collapse every run of whitespace to a single space, and trim
      * drop if empty
      * drop if there is no alphanumeric character at all ('-', '!', '...')
      * drop known placeholder prompts (and their mangled variants)
      * drop anything longer than MAX_QUERY_LEN
    """
    query = " ".join(raw.split())
    if not query:
        return None
    if not any(char.isalnum() for char in query):
        return None
    lowered = query.lower()
    if any(lowered.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES):
        return None
    if len(query) > MAX_QUERY_LEN:
        return None
    return query
