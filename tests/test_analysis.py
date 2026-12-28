import json
import zipfile

import pytest
from conftest import track
from spotipy.exceptions import SpotifyOauthError

from spotify_tools import auth, catalogue, cli
from spotify_tools.errors import ToolError


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()


def play(ts, name, artist, uri, ms=200_000):
    return {
        "ts": ts, "ms_played": ms, "master_metadata_track_name": name,
        "master_metadata_album_artist_name": artist, "spotify_track_uri": f"spotify:track:{uri}",
    }


@pytest.fixture
def export(tmp_path, spotify):
    spotify.put(track("a", "One", "Abba", "1976"), track("b", "Two", "Blur", "1994"))
    spotify.genres = {"id-Abba": ["pop", "disco"]}
    first = [
        play("2023-12-31T23:59:59Z", "One", "Abba", "a"),
        play("2024-01-01T00:00:00Z", "One", "Abba", "a"),
        play("2024-06-01T10:00:00Z", "Two", "Blur", "b", ms=5_000),
        {"ts": "2024-06-01T11:00:00Z", "ms_played": 999_999, "master_metadata_track_name": None},
    ]
    second = [
        first[1],  # The same play in two files counts once.
        play("2024-12-31T23:00:00Z", "Two", "Blur", "b"),
        play("2024-12-31T23:30:00Z", "Lost", "Nobody", "lost"),
    ]
    basic = [{"endTime": "2024-05-01 10:00", "artistName": "X", "trackName": "Y", "msPlayed": 100_000}]
    path = tmp_path / "my_spotify_data.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("h/Streaming_History_Audio_2023.json", json.dumps(first))
        z.writestr("h/Streaming_History_Audio_2024.json", json.dumps(second))
        z.writestr("h/StreamingHistory_music_0.json", json.dumps(basic))
        z.writestr("h/Userdata.json", "{}")
    return path


def test_listening_for_a_period(run, export, spotify):
    out = run("listening", export, "--from", "2024-01-01", "--to", "2024-12-31")
    assert "0 h 10 min listened, 3 plays of 30 s or more" in out
    assert "3 songs by 3 artists" in out
    for label in ("2024-01", "1970s", "1990s", "pop", "Genres (known for 50% of plays)"):
        assert label in out
    assert "2023" not in out

    lookups = spotify.lookups
    run("listening", export)
    assert spotify.lookups == lookups  # Everything comes from the saved lookups.


def test_listening_offline_never_connects(run, export, monkeypatch):
    monkeypatch.setattr(cli, "connect", lambda path: pytest.fail("connected"))
    assert "Release" not in run("listening", export, "--offline")
    assert "cover 2023-12-31 to 2024-12-31" in run("listening", export, "--from", "2030-01-01", code=1)


def test_account_data_history(run, tmp_path):
    path = tmp_path / "StreamingHistory_music_0.json"
    path.write_text(json.dumps([{"endTime": "2024-05-01 10:00", "artistName": "X", "trackName": "Y", "msPlayed": 60_000}]))
    assert "need the extended streaming history" in run("listening", path)


def test_top_and_stats(run, spotify):
    spotify.saved = spotify.put(track("a", "One", "Abba", "1976"), track("b", "Two", "Abba", ""))
    spotify.genres = {"id-Abba": ["pop"]}
    assert "pop" in run("top", "--period", "4weeks")
    out = run("stats", "--genres")
    assert "2 tracks, 1 artists" in out and "Unknown: 1" in out and "pop" in out


def test_compare_and_duplicates(run, spotify):
    a, b, c = spotify.put(track("a", "A", "Abba"), track("b", "B", "Blur"), track("c", "C", "Cher"))
    spotify.make("p", "One", [a, b, a])
    spotify.make("q", "Two", [b, c])
    out = run("compare", "One", "Two", "--list")
    assert "In both: 1\n  Blur - B" in out and "Only in One: 1" in out and "Only in Two: 1" in out
    assert "2x  Abba - A" in run("duplicates", "One")
    assert "Mix" not in run("playlists")


class Response:
    def __init__(self, status, data=None):
        self.status_code, self.data = status, data

    def json(self):
        return self.data

    def raise_for_status(self):
        assert self.status_code == 200


def test_musicbrainz_fills_gaps(spotify, tmp_path):
    waits = []

    class Session:
        replies = [
            Response(503),
            Response(200, {"resource": "https://open.spotify.com/artist/x", "relations": [{"artist": {"id": "mb"}}]}),
            Response(200, {"genres": [{"name": "indie", "count": 1}, {"name": "rock", "count": 9}]}),
        ]

        def get(self, url, params, headers, timeout):
            assert "me@example.com" in headers["User-Agent"]
            return self.replies.pop(0)

    source = catalogue.MusicBrainz("me@example.com", Session(), waits.append)
    cache = tmp_path / "cache.json"
    result = catalogue.Catalogue(spotify, cache, source).genres(["x", "y"])
    assert result == {"x": ["rock", "indie"], "y": []}
    assert all(w >= 1 for w in waits)
    # Session has no replies left, so this only passes if the cache is used.
    assert catalogue.Catalogue(spotify, cache, source).genres(["x", "y"]) == result


def test_credentials(tmp_path, monkeypatch):
    for key in auth.KEYS:
        monkeypatch.delenv(f"SPOTIPY_{key.upper()}", raising=False)
    path = tmp_path / "credentials.toml"
    with pytest.raises(ToolError, match="Missing client_id"):
        auth.load_credentials(path)
    path.write_text('client_id="a"\nclient_secret="b"\nredirect_uri="http://localhost:8000"')
    with pytest.raises(ToolError, match="localhost"):
        auth.load_credentials(path)


def test_expired_sign_in(run, spotify, tmp_path):
    (tmp_path / ".cache").write_text("{}")

    def expired(limit):
        raise SpotifyOauthError("expired", error="invalid_grant")

    spotify.current_user_playlists = expired
    assert "sign-in has expired" in run("playlists", code=1)
    assert not (tmp_path / ".cache").exists()
