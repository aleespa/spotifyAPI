"""Looks up release years, and remembers the answers on disk."""

from collections.abc import Iterable
from pathlib import Path

from .cache import read_json, write_json
from .errors import QuotaError
from .models import Track, parse_track

BATCH = 50


def release_years(client, uris: Iterable[str], path: Path, liked: Iterable[Track | None]) -> dict[str, int]:
    """Release year of each track URI, where Spotify still knows it.

    Uses saved answers and liked songs first. Spotify counts every song looked
    up towards its quota, so give the most important URIs first: if the quota
    runs out, this returns what it has.
    """
    years = read_json(path) or {}
    years.update({t.uri: t.year for t in liked if t})
    wanted = [u for u in dict.fromkeys(uris) if u.startswith("spotify:track:")]
    missing = [u for u in wanted if u not in years]
    try:
        for start in range(0, len(missing), BATCH):
            batch = missing[start:start + BATCH]
            for uri, data in zip(batch, client.tracks(batch)["tracks"]):
                years[uri] = parse_track(data).year if data else None
            write_json(path, years)
    except QuotaError as error:
        print(f"\n{error} Run the same command then to fill in the rest.")
    return {u: years[u] for u in wanted if years.get(u)}
