"""Looks up release years and genres, and remembers the answers on disk."""

import json
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import requests

from . import __version__
from .models import parse_track

SPOTIFY_BATCH = 50
MUSICBRAINZ = "https://musicbrainz.org/ws/2"
ARTIST_URL = "https://open.spotify.com/artist/"


class MusicBrainz:
    """Finds genres on musicbrainz.org, which allows one request per second."""

    URL_BATCH = 50

    def __init__(self, contact: str, session=None, sleep=time.sleep):
        self.session = session or requests.Session()
        self.headers = {
            "User-Agent": f"spotify-tools/{__version__} ( {contact} )",
            "Accept": "application/json",
        }
        self.sleep = sleep

    def _get(self, path: str, params: dict) -> dict | None:
        for attempt in range(4):
            self.sleep(1.1 * 2**attempt)
            response = self.session.get(
                f"{MUSICBRAINZ}/{path}", params=params, headers=self.headers, timeout=30
            )
            if response.status_code != 503:
                break
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def _match(self, artist_ids: list[str]) -> dict[str, str]:
        """Map Spotify artist IDs to MusicBrainz ones through the links it stores."""
        found = {}
        for start in range(0, len(artist_ids), self.URL_BATCH):
            resources = [ARTIST_URL + i for i in artist_ids[start:start + self.URL_BATCH]]
            data = self._get("url", {"resource": resources, "inc": "artist-rels", "fmt": "json"}) or {}
            # One match comes back as the object itself, several as a list.
            for url in data.get("urls", [data] if "resource" in data else []):
                for relation in url.get("relations", []):
                    if "artist" in relation:
                        found[url["resource"].rsplit("/", 1)[-1]] = relation["artist"]["id"]
                        break
        return found

    def genres(self, artist_ids: list[str]) -> Iterable[tuple[str, list[str]]]:
        matches = self._match(artist_ids)
        for artist_id in artist_ids:
            names = []
            if artist_id in matches:
                data = self._get(f"artist/{matches[artist_id]}", {"inc": "genres", "fmt": "json"}) or {}
                ranked = sorted(data.get("genres", []), key=lambda g: -g.get("count", 0))
                names = [g["name"] for g in ranked[:5]]
            yield artist_id, names


@dataclass(frozen=True)
class Details:
    year: int | None
    artist_id: str


class Catalogue:
    def __init__(self, client, cache_path: Path, musicbrainz: MusicBrainz | None = None):
        self.client = client
        self.cache_path = cache_path
        self.musicbrainz = musicbrainz
        self.cache = {"tracks": {}, "spotify_genres": {}, "musicbrainz_genres": {}}
        if cache_path.exists():
            try:
                self.cache.update(json.loads(cache_path.read_text(encoding="utf-8")))
            except ValueError:
                pass  # Damaged cache: look everything up again.

    def _save(self) -> None:
        temporary = self.cache_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.cache_path)

    def details(self, uris: Iterable[str]) -> dict[str, Details]:
        """Release year and main artist of each track URI that Spotify still knows."""
        cached = self.cache["tracks"]
        wanted = [u for u in dict.fromkeys(uris) if u.startswith("spotify:track:")]
        missing = [u for u in wanted if u not in cached]
        for start in range(0, len(missing), SPOTIFY_BATCH):
            batch = missing[start:start + SPOTIFY_BATCH]
            for uri, data in zip(batch, self.client.tracks(batch)["tracks"]):
                track = parse_track(data) if data else None
                cached[uri] = [track.year, track.artist_ids[0] if track.artist_ids else ""] if track else None
            self._save()
        return {u: Details(*cached[u]) for u in wanted if cached[u]}

    def genres(self, artist_ids: Iterable[str]) -> dict[str, list[str]]:
        """Genres per artist, from Spotify and then MusicBrainz for the rest."""
        wanted = [a for a in dict.fromkeys(artist_ids) if a]
        spotify = self.cache["spotify_genres"]
        missing = [a for a in wanted if a not in spotify]
        for start in range(0, len(missing), SPOTIFY_BATCH):
            batch = missing[start:start + SPOTIFY_BATCH]
            for artist_id, data in zip(batch, self.client.artists(batch)["artists"]):
                spotify[artist_id] = (data or {}).get("genres") or []
            self._save()
        other = self.cache["musicbrainz_genres"]
        if self.musicbrainz:
            missing = [a for a in wanted if not spotify[a] and a not in other]
            for artist_id, names in self.musicbrainz.genres(missing) if missing else ():
                other[artist_id] = names
                self._save()
        return {a: spotify[a] or other.get(a, []) for a in wanted}


@dataclass(frozen=True)
class GenreStats:
    top: list[tuple[str, int]]
    covered: int  # Plays or tracks whose artist has a known genre.
    total: int


def count_genres(catalogue: Catalogue, artists: Counter, max_artists: int, top: int) -> GenreStats:
    """Count genres, weighting each artist ID by its number of plays or tracks."""
    genres = catalogue.genres(a for a, _ in artists.most_common(max_artists))
    counts: Counter = Counter()
    for artist_id, names in genres.items():
        for name in names:
            counts[name] += artists[artist_id]
    covered = sum(artists[a] for a, names in genres.items() if names)
    return GenreStats(counts.most_common(top), covered, artists.total())
