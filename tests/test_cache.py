import random

import pytest
from conftest import FakeSpotify, track

from spotify_tools import library
from spotify_tools.auth import QuotaError
from spotify_tools.cache import Cache
from spotify_tools.library import Library


def make(count):
    fake = FakeSpotify()
    fake.saved = fake.put(*[track(f"t{i}", f"S{i}", "Abba") for i in range(count)])
    return fake


def liked(fake, tmp_path, refresh=False):
    fake.reads.clear()
    return [t.uri for t in Library(fake, Cache(tmp_path, refresh)).liked()]


def test_unchanged_library_takes_one_request(tmp_path):
    fake = make(101)
    assert liked(fake, tmp_path) == fake.saved
    assert len(fake.reads) == 51
    assert liked(fake, tmp_path) == fake.saved
    assert len(fake.reads) == 1
    assert liked(fake, tmp_path, refresh=True) == fake.saved
    assert len(fake.reads) == 51


@pytest.mark.parametrize("seed", range(150))
def test_any_change_gives_the_same_result_as_a_full_read(tmp_path, monkeypatch, seed):
    monkeypatch.setattr(library, "PAGE_SIZE", 2)  # The fake's page size.
    rng = random.Random(seed)
    fake = make(rng.choice([0, 1, 2, 5, 60]))
    liked(fake, tmp_path)
    for step in range(3):
        gone = rng.sample(fake.saved, min(len(fake.saved), rng.choice([0, 1, 2, 9])))
        if rng.random() < 0.3:  # A run of neighbours, such as an album.
            start = rng.randrange(len(fake.saved) + 1)
            gone += fake.saved[start:start + 6]
        fake.saved = [u for u in fake.saved if u not in gone]
        new = [track(f"n{step}-{i}", "New", "Blur") for i in range(rng.choice([0, 1, 4]))]
        fake.saved = fake.put(*new) + fake.saved
        assert liked(fake, tmp_path) == fake.saved


def test_one_unliked_song_is_found_without_a_full_read(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "PAGE_SIZE", 2)
    fake = make(1000)
    liked(fake, tmp_path)
    del fake.saved[617]
    assert liked(fake, tmp_path) == fake.saved
    assert len(fake.reads) < 15


def test_damaged_cache_is_ignored(tmp_path):
    fake = make(3)
    liked(fake, tmp_path)
    for content in ("{", "[]", '{"version": "", "tracks": [{"old": 1}]}'):
        (tmp_path / "liked.json").write_text(content)
        assert liked(fake, tmp_path) == fake.saved


def test_playlists_are_read_again_only_after_a_change(spotify, run):
    uris = spotify.put(track("a", "A", "Abba"), track("b", "B", "Blur"))
    spotify.make("p", "Mix", uris)
    run("stats", "Mix")
    spotify.reset()
    run("stats", "Mix")
    assert len(spotify.reads) == 1  # Only the list of playlists.
    spotify.lists["p"]["uris"].append(uris[0])
    assert "3 tracks" in run("stats", "Mix")
    assert "Removed 1" in run("dedupe", "Mix", "--apply")
    assert "2 tracks" in run("stats", "Mix")


def test_unliking_updates_the_saved_copy(spotify, run):
    spotify.saved = spotify.put(*[track(i, "Song", "Abba", isrc="X") for i in "abc"])
    run("dedupe", "liked", "--apply")
    spotify.reset()
    assert "1 tracks" in run("stats")
    assert len(spotify.reads) == 1


def test_release_years_survive_the_quota(spotify, run, tmp_path, monkeypatch):
    import json
    spotify.put(*[track(f"t{i}", f"S{i}", "Abba", "1976") for i in range(60)])
    plays = [
        {"ts": f"2024-01-01T10:{i:02}:00Z", "ms_played": 60_000, "master_metadata_track_name": f"S{i}",
         "master_metadata_album_artist_name": "Abba", "spotify_track_uri": f"spotify:track:t{i}"}
        for i in range(60)
    ]
    (tmp_path / "h.json").write_text(json.dumps(plays))
    real = spotify.tracks

    def limited(uris):
        if spotify.lookups:
            raise QuotaError("Quota is used up.")
        return real(uris)

    monkeypatch.setattr(spotify, "tracks", limited)
    out = run("listening", "h.json")
    assert "Quota is used up" in out and "known for 83% of plays" in out
    monkeypatch.setattr(spotify, "tracks", real)
    assert "known for 100% of plays" in run("listening", "h.json")
    assert spotify.lookups == 2
