"""Looks up release years, and remembers the answers on disk."""

import json
from collections.abc import Iterable
from pathlib import Path

from .models import parse_track

BATCH = 50


def release_years(client, uris: Iterable[str], cache_path: Path) -> dict[str, int]:
    """Release year of each track URI, where Spotify still knows it."""
    cache = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            pass  # Damaged cache: look everything up again.
    wanted = [u for u in dict.fromkeys(uris) if u.startswith("spotify:track:")]
    missing = [u for u in wanted if u not in cache]
    for start in range(0, len(missing), BATCH):
        batch = missing[start:start + BATCH]
        for uri, data in zip(batch, client.tracks(batch)["tracks"]):
            cache[uri] = parse_track(data).year if data else None
        temporary = cache_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(cache), encoding="utf-8")
        temporary.replace(cache_path)
    return {u: cache[u] for u in wanted if cache[u]}
