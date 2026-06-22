"""Domain types shared across the system.

`Suggestion` is the single noun that flows through every layer: the repository
returns them, the service caches and returns them, and the API serialises them.
It is frozen so a suggestion cannot be mutated after it is created -- the same
instance may be handed to the cache and to a response at once.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Suggestion:
    query: str
    count: int
