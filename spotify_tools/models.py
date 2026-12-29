"""Plain data types built from Spotify's JSON responses."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Track:
    uri: str
    name: str
    artists: tuple[str, ...]
    album: str = ""
    album_id: str = ""
    album_type: str = ""
    release_date: str = ""
    duration_ms: int = 0
    added_at: str = ""
    is_local: bool = False
    playable: bool = True
    isrc: str = ""  # The code that identifies one recording across releases.

    @property
    def artist(self) -> str:
        return self.artists[0] if self.artists else ""

    @property
    def year(self) -> int | None:
        """Release year, or None when Spotify has no usable date."""
        year = self.release_date[:4]
        return int(year) if year.isdigit() and year != "0000" else None

    @property
    def song_key(self) -> tuple[str, str]:
        """Identifies the same song across releases, by title and main artist."""
        return _normalise(self.name), _normalise(self.artist)

    def __str__(self) -> str:
        return f"{', '.join(self.artists)} - {self.name}"


@dataclass(frozen=True)
class Playlist:
    id: str
    name: str
    owner_id: str
    total: int
    public: bool | None = None
    collaborative: bool = False
    snapshot: str = ""  # Changes whenever the playlist does.


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def parse_item(entry: dict) -> Track | None:
    """Convert a playlist or library entry. Returns None for removed tracks and episodes."""
    # Playlist entries hold the track under "item"; the library uses "track".
    data = entry.get("item") or entry.get("track")
    if not isinstance(data, dict) or not data.get("uri") or data.get("type", "track") != "track":
        return None
    return parse_track(data, entry.get("added_at") or "", bool(entry.get("is_local")))


def parse_track(data: dict, added_at: str = "", is_local: bool = False) -> Track:
    album = data.get("album") or {}
    return Track(
        uri=data["uri"],
        name=data.get("name") or "",
        artists=tuple(a.get("name") or "" for a in data.get("artists") or []),
        album=album.get("name") or "",
        album_id=album.get("id") or "",
        album_type=album.get("album_type") or "",
        release_date=album.get("release_date") or "",
        duration_ms=data.get("duration_ms") or 0,
        added_at=added_at,
        is_local=is_local or bool(data.get("is_local")),
        playable=data.get("is_playable") is not False,
        isrc=((data.get("external_ids") or {}).get("isrc") or "").upper().replace("-", ""),
    )


def parse_playlist(data: dict) -> Playlist:
    # The track count is under "items"; older responses used "tracks".
    contents = data.get("items") or data.get("tracks") or {}
    return Playlist(
        id=data["id"],
        name=data.get("name") or "",
        owner_id=(data.get("owner") or {}).get("id") or "",
        total=contents.get("total", 0),
        public=data.get("public"),
        collaborative=bool(data.get("collaborative")),
        snapshot=data.get("snapshot_id") or "",
    )
