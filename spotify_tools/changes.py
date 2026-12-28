"""Changes to playlists. Each one is planned first and only written by apply()."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .analysis import duplicates, pick_for_year
from .errors import ToolError
from .library import Library
from .models import Track


@dataclass
class Plan:
    """What a command would do, and the function that does it."""

    lines: list[str] = field(default_factory=list)
    steps: list[Callable[[], str]] = field(default_factory=list)

    def apply(self) -> list[str]:
        return [step() for step in self.steps]


def _unique_uris(tracks: list[Track]) -> list[str]:
    """URIs without repeats. Local files are left out: Spotify can't add them by API."""
    return list(dict.fromkeys(t.uri for t in tracks if not t.is_local))


def _create_step(library: Library, name: str, uris: list[str], public: bool) -> Callable[[], str]:
    def step() -> str:
        library.create(name, uris, public, "Created with spotify-tools")
        return f'Created "{name}" with {len(uris)} tracks'
    return step


def year_playlists(
    library: Library, years: list[int], name: str, one_per_artist: bool, public: bool
) -> Plan:
    """One playlist per release year, from liked songs. Adds only what is missing."""
    if len(years) > 1 and "{year}" not in name:
        raise ToolError("The playlist name needs {year} in it when you give several years.")
    plan = Plan()
    liked = library.liked()
    for year in years:
        title = name.replace("{year}", str(year))
        playlist = library.find_own(title)
        existing = [t for t in library.entries(playlist) if t] if playlist else []
        uris = _unique_uris(pick_for_year(liked, year, existing, one_per_artist))
        if not uris:
            plan.lines.append(f'"{title}": nothing to add')
        elif playlist:
            plan.lines.append(f'"{title}": add {len(uris)} tracks')
            plan.steps.append(_add_step(library, playlist.id, title, uris))
        else:
            plan.lines.append(f'"{title}": create with {len(uris)} tracks')
            plan.steps.append(_create_step(library, title, uris, public))
    return plan


def _add_step(library: Library, playlist_id: str, name: str, uris: list[str]) -> Callable[[], str]:
    def step() -> str:
        library.add(playlist_id, uris)
        return f'Added {len(uris)} tracks to "{name}"'
    return step


def dedupe(library: Library, reference: str, by_song: bool) -> Plan:
    """Keep the first copy of each repeated track."""
    playlist = library.find(reference)
    if playlist.owner_id != library.user_id:
        raise ToolError(f'"{playlist.name}" belongs to someone else, so it can\'t be changed.')
    entries = library.entries(playlist)
    tracks = [t for t in entries if t]
    groups = [g for g in duplicates(tracks, by_song) if not g[0].is_local]
    plan = Plan([f"{group[0]}: {len(group)} copies, keep the first" for group in groups])
    if not groups:
        plan.lines.append(f'"{playlist.name}" has no duplicates')
        return plan

    removed = {t.uri for group in groups for t in group[1:]}
    kept = {group[0].uri for group in groups}

    def step() -> str:
        path = library.backup(playlist, tracks)
        # Spotify removes tracks by URI, which can take every copy with it, so
        # afterwards put back each kept track that went missing.
        library.remove(playlist.id, sorted(removed))
        left = {t.uri for t in library.entries(playlist) if t}
        final = _without_extras(entries, removed, kept)
        for position, uri in enumerate(final):
            if uri in kept and uri in removed and uri not in left:
                library.insert(playlist.id, uri, position)
        extra = len(entries) - len(final)
        return f'Removed {extra} duplicates from "{playlist.name}". Backup: {path}'

    plan.steps.append(step)
    return plan


def _without_extras(entries: list[Track | None], removed: set[str], kept: set[str]) -> list[str | None]:
    """The playlist's URIs in order once the extra copies are gone."""
    final, seen = [], set()
    for track in entries:
        uri = track.uri if track else None
        if uri in removed:
            if uri not in kept or uri in seen:
                continue
            seen.add(uri)
        final.append(uri)
    return final


def merge(library: Library, sources: list[str], name: str, public: bool) -> Plan:
    """Combine playlists into a new one, without repeats. The sources stay as they are."""
    if library.find_own(name):
        raise ToolError(f'You already have a playlist called "{name}".')
    songs = {}
    for source in sources:
        for track in library.tracks(source):
            if not track.is_local:
                songs.setdefault(track.song_key, track)
    uris = _unique_uris(list(songs.values()))
    if not uris:
        return Plan(["Nothing to merge"])
    return Plan(
        [f'"{name}": create with {len(uris)} tracks from {len(sources)} sources'],
        [_create_step(library, name, uris, public)],
    )


def restore(library: Library, path: Path) -> Plan:
    """Create a new private playlist from a backup. The current one is not touched."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        uris = [t["uri"] for t in data["tracks"] if not t["is_local"]]
        name = f"{data['name']} (restored)"
        local = len(data["tracks"]) - len(uris)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ToolError(f"Can't read the backup {path}: {error}") from error
    plan = Plan(
        [f'"{name}": create with {len(uris)} tracks'], [_create_step(library, name, uris, False)]
    )
    if local:
        plan.lines.append(f"{local} local files can't be restored through Spotify's API")
    return plan
