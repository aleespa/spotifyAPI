"""Reads and writes playlists through the Spotify Web API."""

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from .errors import ToolError
from .models import Playlist, Track, parse_item, parse_playlist

LIKED = "liked"
PAGE_SIZE = 50
WRITE_BATCH = 100
LIBRARY_BATCH = 40


class Library:
    def __init__(self, client, backup_dir: Path = Path("backups")):
        self.client = client
        self.backup_dir = backup_dir
        self._user_id = None
        self._playlists = None

    @property
    def user_id(self) -> str:
        if self._user_id is None:
            self._user_id = self.client.current_user()["id"]
        return self._user_id

    def _pages(self, page: dict | None) -> Iterator[dict]:
        while page:
            yield from page["items"]
            page = self.client.next(page)

    def playlists(self) -> list[Playlist]:
        if self._playlists is None:
            page = self.client.current_user_playlists(limit=PAGE_SIZE)
            self._playlists = [parse_playlist(item) for item in self._pages(page) if item]
        return self._playlists

    def find(self, reference: str) -> Playlist:
        """Find one of your playlists by ID, URI, link or exact name."""
        playlist_id = reference.split("?")[0].rstrip("/").replace(":", "/").split("/")[-1]
        for playlist in self.playlists():
            if playlist.id == playlist_id:
                return playlist
        matches = [p for p in self.playlists() if p.name.casefold() == reference.casefold()]
        if not matches:
            raise ToolError(f'No playlist called "{reference}" in your library.')
        if len(matches) > 1:
            ids = ", ".join(p.id for p in matches)
            raise ToolError(f'Several playlists are called "{reference}". Use an ID instead: {ids}')
        return matches[0]

    def find_own(self, name: str) -> Playlist | None:
        """Find a playlist you own by name, or None if there isn't one."""
        matches = [
            p for p in self.playlists()
            if p.owner_id == self.user_id and p.name.casefold() == name.casefold()
        ]
        if len(matches) > 1:
            ids = ", ".join(p.id for p in matches)
            raise ToolError(
                f'You have several playlists called "{name}" ({ids}). Rename or delete the extras first.'
            )
        return matches[0] if matches else None

    def liked(self) -> list[Track]:
        page = self.client.current_user_saved_tracks(limit=PAGE_SIZE)
        return [t for t in map(parse_item, self._pages(page)) if t]

    def entries(self, playlist: Playlist) -> list[Track | None]:
        """Every entry in order. None marks an episode or a track that is gone."""
        page = self.client.playlist_items(playlist.id, limit=PAGE_SIZE)
        return [parse_item(item) for item in self._pages(page)]

    def tracks(self, source: str) -> list[Track]:
        """Tracks of a playlist, or of your liked songs when source is "liked"."""
        if source.casefold() == LIKED:
            return self.liked()
        return [t for t in self.entries(self.find(source)) if t]

    def create(self, name: str, uris: list[str], public: bool = False, description: str = "") -> str:
        data = self.client.current_user_playlist_create(name, public=public, description=description)
        self.add(data["id"], uris)
        return data["id"]

    def add(self, playlist_id: str, uris: list[str]) -> None:
        for start in range(0, len(uris), WRITE_BATCH):
            self.client.playlist_add_items(playlist_id, uris[start:start + WRITE_BATCH])

    def insert(self, playlist_id: str, uri: str, position: int) -> None:
        self.client.playlist_add_items(playlist_id, [uri], position=position)

    def remove(self, playlist_id: str, uris: list[str]) -> None:
        """Remove every occurrence of each URI."""
        for start in range(0, len(uris), WRITE_BATCH):
            self.client.playlist_remove_all_occurrences_of_items(playlist_id, uris[start:start + WRITE_BATCH])

    def unlike(self, uris: list[str]) -> None:
        for start in range(0, len(uris), LIBRARY_BATCH):
            self.client.current_user_saved_tracks_delete(uris[start:start + LIBRARY_BATCH])

    def backup(self, playlist_id: str, name: str, tracks: list[Track]) -> Path:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path = self.backup_dir / f"{playlist_id}-{stamp}.json"
        content = {
            "id": playlist_id,
            "name": name,
            "tracks": [
                {"uri": t.uri, "title": str(t), "added_at": t.added_at, "is_local": t.is_local}
                for t in tracks
            ],
        }
        path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
