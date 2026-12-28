"""Listening statistics from the history files Spotify lets you download."""

import json
import zipfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from .errors import ToolError


@dataclass(frozen=True)
class Play:
    ended_at: datetime  # In UTC, as Spotify stores it.
    ms_played: int
    track: str
    artist: str
    uri: str = ""

    @property
    def day(self) -> date:
        """The day in this computer's time zone."""
        return self.ended_at.astimezone().date()

    @property
    def song(self) -> str:
        return f"{self.artist} - {self.track}"


def _json_files(path: Path) -> Iterator[tuple[str, bytes]]:
    if path.is_dir():
        for file in sorted(path.rglob("*.json")):
            yield str(file), file.read_bytes()
    elif path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            for name in sorted(archive.namelist()):
                if name.lower().endswith(".json"):
                    yield name, archive.read(name)
    else:
        yield str(path), path.read_bytes()


def load(path: Path) -> list[Play]:
    """Load every music play from a folder, .zip or .json file, oldest first.

    Reads both the extended history (whole account) and the shorter history in
    the account data export (last year). If both are present only the extended
    one is used, so that plays are not counted twice.
    """
    if not path.exists():
        raise ToolError(f"{path} does not exist.")
    extended: set[Play] = set()
    basic: list[Play] = []
    for name, content in _json_files(path):
        try:
            entries = json.loads(content.decode("utf-8-sig"))
        except ValueError as error:
            raise ToolError(f"{name} is not valid JSON: {error}") from error
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if "ms_played" in entry and "ts" in entry:
                if entry.get("master_metadata_track_name"):  # Empty for podcasts and videos.
                    extended.add(_extended_play(entry))
            elif "msPlayed" in entry and "trackName" in entry:
                basic.append(_basic_play(entry))
    plays = list(extended) or basic
    if not plays:
        raise ToolError(f"Found no listening history in {path}.")
    return sorted(plays, key=lambda p: (p.ended_at, p.song, p.ms_played))


def _extended_play(entry: dict) -> Play:
    return Play(
        ended_at=datetime.fromisoformat(entry["ts"]).astimezone(timezone.utc),
        ms_played=entry["ms_played"],
        track=entry["master_metadata_track_name"],
        artist=entry.get("master_metadata_album_artist_name") or "",
        uri=entry.get("spotify_track_uri") or "",
    )


def _basic_play(entry: dict) -> Play:
    return Play(
        ended_at=datetime.strptime(entry["endTime"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc),
        ms_played=entry["msPlayed"],
        track=entry["trackName"],
        artist=entry.get("artistName") or "",
    )


def between(plays: list[Play], start: date | None, end: date | None) -> list[Play]:
    """Plays from start to end, both days included."""
    return [p for p in plays if (not start or p.day >= start) and (not end or p.day <= end)]


@dataclass(frozen=True)
class ListeningStats:
    ms_played: int
    plays: int
    artists: int
    songs: int
    top_artists: list[tuple[str, int]]
    top_songs: list[tuple[str, int]]
    by_period: list[tuple[str, int]]  # Milliseconds per month, or per year for long spans.


def summarise(plays: list[Play], counted: list[Play], top: int = 10) -> ListeningStats:
    """Summarise a period.

    Listening time covers all plays. Rankings use `counted`, the plays long
    enough not to be skips.
    """
    time_by_period: Counter = Counter()
    months = {(p.day.year, p.day.month) for p in plays}
    pattern = "%Y-%m" if len(months) <= 24 else "%Y"
    for play in plays:
        time_by_period[play.day.strftime(pattern)] += play.ms_played
    artists = Counter(p.artist for p in counted)
    songs = Counter(p.song for p in counted)
    return ListeningStats(
        ms_played=sum(p.ms_played for p in plays),
        plays=len(counted),
        artists=len(artists),
        songs=len(songs),
        top_artists=artists.most_common(top),
        top_songs=songs.most_common(top),
        by_period=sorted(time_by_period.items()),
    )
