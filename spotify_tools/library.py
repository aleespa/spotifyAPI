"""Reads and writes playlists through the Spotify Web API."""

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from .cache import Cache, Entries
from .errors import ToolError
from .models import Playlist, Track, parse_item, parse_playlist

LIKED = "liked"
PAGE_SIZE = 50
WRITE_BATCH = 100
LIBRARY_BATCH = 40


def _key(entry: Track | None) -> tuple[str, str] | None:
    return (entry.uri, entry.added_at) if entry else None


class Library:
    def __init__(self, client, cache: Cache, backup_dir: Path = Path("backups")):
        self.client = client
        self.cache = cache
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
        entries = self._update_liked(self.cache.liked() or [])
        self.cache.save_liked(entries)
        return [t for t in entries if t]

    def _update_liked(self, saved: Entries) -> Entries:
        """Bring the saved copy up to date, reading as little as possible.

        Spotify lists the newest likes first and gives the total. New likes are
        therefore at the top, and a total that is too low means that songs were
        unliked further down.
        """
        positions = {_key(entry): i for i, entry in enumerate(saved) if entry}
        page = self.client.current_user_saved_tracks(limit=PAGE_SIZE)
        total = page["total"]
        new: Entries = []
        for entry in map(parse_item, self._pages(page)):
            if _key(entry) in positions:
                entries = new + saved[positions[_key(entry)]:]
                break
            new.append(entry)
        else:
            return new  # Nothing saved matched, so this was a full read.
        if len(entries) > total:
            entries = self._drop_unliked(entries, total)
        if len(entries) == total:
            return entries
        return [parse_item(item) for item in self._pages(self.client.current_user_saved_tracks(limit=PAGE_SIZE))]

    def _drop_unliked(self, entries: Entries, total: int) -> Entries:
        """Find songs that are gone by binary search. Gives up when a full read is cheaper."""
        requests_left = total // PAGE_SIZE // 4

        def read(offset: int) -> list:
            nonlocal requests_left
            requests_left -= 1
            page = self.client.current_user_saved_tracks(limit=PAGE_SIZE, offset=offset)
            return [_key(parse_item(item)) for item in page["items"]]

        start = 0  # Everything before this is known to match.
        while len(entries) > total and requests_left > 0:
            low, high = start, total
            while low < high and requests_left > 0:
                middle = (low + high) // 2
                actual = read(middle)
                same = 0
                while same < len(actual) and actual[same] == _key(entries[middle + same]):
                    same += 1
                if same == 0:
                    high = middle
                else:
                    low = middle + same
                    if same < len(actual):
                        high = low
            if low < high:
                break
            # The songs from here to the next one that Spotify still has are gone.
            following = read(low)[0] if low < total else None
            while len(entries) > total and (low >= total or _key(entries[low]) != following):
                del entries[low]
            start = low
        return entries

    def entries(self, playlist: Playlist) -> list[Track | None]:
        """Every entry in order. None marks an episode or a track that is gone."""
        saved = self.cache.playlist(playlist.id, playlist.snapshot)
        if saved is not None:
            return saved
        page = self.client.playlist_items(playlist.id, limit=PAGE_SIZE)
        entries = [parse_item(item) for item in self._pages(page)]
        self.cache.save_playlist(playlist.id, playlist.snapshot, entries)
        return entries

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
        self.cache.forget_playlist(playlist_id)
        for start in range(0, len(uris), WRITE_BATCH):
            self.client.playlist_add_items(playlist_id, uris[start:start + WRITE_BATCH])

    def insert(self, playlist_id: str, uri: str, position: int) -> None:
        self.cache.forget_playlist(playlist_id)
        self.client.playlist_add_items(playlist_id, [uri], position=position)

    def remove(self, playlist_id: str, uris: list[str]) -> None:
        """Remove every occurrence of each URI."""
        self.cache.forget_playlist(playlist_id)
        for start in range(0, len(uris), WRITE_BATCH):
            self.client.playlist_remove_all_occurrences_of_items(playlist_id, uris[start:start + WRITE_BATCH])

    def unlike(self, uris: list[str]) -> None:
        for start in range(0, len(uris), LIBRARY_BATCH):
            batch = uris[start:start + LIBRARY_BATCH]
            self.client.current_user_saved_tracks_delete(batch)
            saved = self.cache.liked()
            if saved:
                self.cache.save_liked([t for t in saved if not t or t.uri not in batch])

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
