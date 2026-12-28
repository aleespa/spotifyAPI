"""Saved copies of liked songs and playlists, so that repeat runs need few requests."""

import json
from dataclasses import asdict
from pathlib import Path

from .models import Track

Entries = list[Track | None]


def write_json(path: Path, content) -> None:
    """Write through a temporary file, so an interrupted run can't leave half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def read_json(path: Path):
    """The file's content, or None if it is missing or damaged."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


class Cache:
    def __init__(self, folder: Path, refresh: bool = False):
        self.folder = folder
        self.refresh = refresh  # Ignore what is saved, but still save what is read.

    def _load(self, path: Path, version: str) -> Entries | None:
        data = None if self.refresh else read_json(path)
        try:
            if data["version"] != version:
                return None
            return [Track(**{**t, "artists": tuple(t["artists"])}) if t else None for t in data["tracks"]]
        except (KeyError, TypeError):
            return None  # Nothing saved, or saved by another version of these tools.

    def _save(self, path: Path, version: str, entries: Entries) -> None:
        write_json(path, {"version": version, "tracks": [asdict(t) if t else None for t in entries]})

    def _playlist(self, playlist_id: str) -> Path:
        return self.folder / "playlists" / f"{playlist_id}.json"

    def liked(self) -> Entries | None:
        return self._load(self.folder / "liked.json", "")

    def save_liked(self, entries: Entries) -> None:
        self._save(self.folder / "liked.json", "", entries)

    def playlist(self, playlist_id: str, snapshot: str) -> Entries | None:
        """The saved entries, if the playlist hasn't changed since."""
        return self._load(self._playlist(playlist_id), snapshot) if snapshot else None

    def save_playlist(self, playlist_id: str, snapshot: str, entries: Entries) -> None:
        self._save(self._playlist(playlist_id), snapshot, entries)

    def forget_playlist(self, playlist_id: str) -> None:
        self._playlist(playlist_id).unlink(missing_ok=True)
