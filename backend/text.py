"""Shared text normalization for the serving path.

`normalize_prefix` lowercases and collapses whitespace. It is the canonical
normalization for both prefix lookups (the cache key) and keying buzz by query,
so a searched query and a stored candidate map to the same key regardless of
casing or spacing. (The write/load path uses clean_query instead, which also
drops junk and caps length.)
"""


def normalize_prefix(text: str) -> str:
    return " ".join(text.split()).lower()
