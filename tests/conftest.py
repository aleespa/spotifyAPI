import copy

import pytest

from spotify_tools import auth, cli


def track(uri, name, artist, release="2000-01-01", local=False, isrc=None, album="Album", ms=180_000, album_type="album", playable=True):
    return {
        "uri": uri if ":" in uri else f"spotify:track:{uri}",
        "type": "track",
        "name": name,
        "artists": [{"name": artist}],
        "album": {"id": album, "name": album, "album_type": album_type, "release_date": release},
        "duration_ms": ms,
        "is_local": local,
        "is_playable": playable,
        "external_ids": {"isrc": isrc} if isrc else {},
    }


class FakeSpotify:
    """Behaves like spotipy.Spotify for the calls the tools make, with pages of two."""

    def __init__(self):
        self.catalogue = {}
        self.saved = []
        self.lists = {}
        self.writes = []
        self.lookups = 0
        self.reads = []

    def put(self, *tracks):
        for t in tracks:
            self.catalogue[t["uri"]] = t
        return [t["uri"] for t in tracks]

    def make(self, playlist_id, name, uris, owner="me"):
        self.lists[playlist_id] = {"name": name, "uris": list(uris), "owner": owner}

    def reset(self):
        self.reads.clear()
        self.writes.clear()

    def _page(self, items, start=0):
        end = start + 2
        self.reads.append(start)
        return {"items": items[start:end], "total": len(items), "next": (items, end) if end < len(items) else None}

    def next(self, page):
        return self._page(*page["next"]) if page["next"] else None

    def current_user(self):
        return {"id": "me"}

    def current_user_playlists(self, limit):
        assert limit <= 50
        return self._page([
            {"id": i, "name": p["name"], "owner": {"id": p["owner"]}, "items": {"total": len(p["uris"])}, "snapshot_id": str(p["uris"])}
            for i, p in self.lists.items()
        ])

    def current_user_saved_tracks(self, limit, offset=0):
        return self._page(
            [{"added_at": f"2023-05-01T{u}", "track": self.catalogue[u]} for u in self.saved], offset
        )

    def playlist_items(self, playlist_id, limit):
        # "track" can be a flag rather than the track itself, so tools must read "item".
        return self._page([
            {"added_at": "2022-01-01T00:00:00Z", "item": copy.deepcopy(self.catalogue.get(u)), "track": True}
            for u in self.lists[playlist_id]["uris"]
        ])

    def current_user_playlist_create(self, name, public, description):
        new_id = f"new{len(self.lists)}"
        self.make(new_id, name, [])
        self.lists[new_id]["public"] = public
        self.writes.append("create")
        return {"id": new_id}

    def playlist_add_items(self, playlist_id, uris, position=None):
        assert 0 < len(uris) <= 100
        items = self.lists[playlist_id]["uris"]
        position = len(items) if position is None else position
        items[position:position] = uris
        self.writes.append("add")

    def playlist_remove_all_occurrences_of_items(self, playlist_id, uris):
        assert 0 < len(uris) <= 100
        items = self.lists[playlist_id]["uris"]
        items[:] = [u for u in items if u not in uris]
        self.writes.append("remove")

    def current_user_saved_tracks_delete(self, uris):
        assert 0 < len(uris) <= 40
        self.saved = [u for u in self.saved if u not in uris]
        self.writes.append("unlike")

    def tracks(self, uris):
        assert len(uris) <= 50
        self.lookups += 1
        return {"tracks": [self.catalogue.get(u) for u in uris]}

    def current_user_top_artists(self, limit, time_range):
        return {"items": [{"name": "Abba"}]}

    def current_user_top_tracks(self, limit, time_range):
        return {"items": list(self.catalogue.values())}


@pytest.fixture
def spotify(monkeypatch, tmp_path):
    fake = FakeSpotify()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "connect", lambda path: fake)
    for key in auth.KEYS:
        monkeypatch.delenv(f"SPOTIPY_{key.upper()}", raising=False)
    return fake


@pytest.fixture
def run(spotify, capsys):
    def run(*args, code=0):
        assert cli.main([str(a) for a in args]) == code
        captured = capsys.readouterr()
        return captured.err if code else captured.out
    return run
