"""Read-only analysis. These functions never call Spotify."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from .models import Track


@dataclass(frozen=True)
class Stats:
    tracks: int
    artists: int
    duration_ms: int
    top_artists: list[tuple[str, int]]
    years: Counter
    added_years: list[tuple[str, int]]
    unknown_year: int


def stats(tracks: list[Track], top: int = 10) -> Stats:
    artists = Counter(name for t in tracks for name in t.artists if name)
    years = [t.year for t in tracks if t.year is not None]
    return Stats(
        tracks=len(tracks),
        artists=len(artists),
        duration_ms=sum(t.duration_ms for t in tracks),
        top_artists=artists.most_common(top),
        years=Counter(years),
        added_years=sorted(Counter(t.added_at[:4] for t in tracks if t.added_at).items()),
        unknown_year=len(tracks) - len(years),
    )


def duplicates(tracks: Iterable[Track], by_song: bool = False) -> list[list[Track]]:
    """Group repeated tracks, each group in playlist order.

    Compares exact tracks, or title and main artist when by_song is set.
    """
    groups: dict[object, list[Track]] = {}
    for track in tracks:
        key = track.song_key if by_song and not track.is_local else track.uri
        groups.setdefault(key, []).append(track)
    return [group for group in groups.values() if len(group) > 1]


def same_recordings(tracks: Iterable[Track], tolerance_ms: int = 3000) -> list[list[Track]]:
    """Group tracks that are one recording on several releases.

    They must share an ISRC and have nearly the same length, because labels
    sometimes give two versions the same code.
    """
    by_code: dict[str, list[Track]] = {}
    for track in tracks:
        if track.isrc:
            by_code.setdefault(track.isrc, []).append(track)
    groups = []
    for same_code in by_code.values():
        group: list[Track] = []
        for track in sorted(same_code, key=lambda t: t.duration_ms):
            if group and track.duration_ms - group[0].duration_ms > tolerance_ms:
                groups.append(group)
                group = []
            group.append(track)
        groups.append(group)
    return [group for group in groups if len(group) > 1]


@dataclass(frozen=True)
class Comparison:
    both: list[Track]
    only_first: list[Track]
    only_second: list[Track]


def compare(first: list[Track], second: list[Track]) -> Comparison:
    """Compare two track lists by title and main artist, ignoring repeats."""
    a, b = {}, {}
    for track in first:
        a.setdefault(track.song_key, track)
    for track in second:
        b.setdefault(track.song_key, track)
    return Comparison(
        both=[t for key, t in a.items() if key in b],
        only_first=[t for key, t in a.items() if key not in b],
        only_second=[t for key, t in b.items() if key not in a],
    )


def pick_for_year(tracks: list[Track], year: int, existing: list[Track], one_per_artist: bool) -> list[Track]:
    """Tracks released in a year that a playlist does not hold yet."""
    seen_songs = {t.song_key for t in existing}
    seen_artists = {t.artist for t in existing}
    picked = []
    for track in tracks:
        if track.year != year or track.is_local or track.song_key in seen_songs:
            continue
        if one_per_artist and track.artist in seen_artists:
            continue
        picked.append(track)
        seen_songs.add(track.song_key)
        seen_artists.add(track.artist)
    return picked
