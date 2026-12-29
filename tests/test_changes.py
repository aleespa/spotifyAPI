from conftest import track

import pytest


def uris(*ids):
    return [f"spotify:track:{i}" for i in ids]


def test_year_playlists_preview_changes_nothing(spotify, run):
    spotify.saved = spotify.put(track("a", "One", "Abba", "1990"))
    assert "Preview only" in run("year-playlists", "1990")
    assert spotify.writes == []


def test_year_playlists_are_safe_to_repeat(spotify, run):
    spotify.saved = spotify.put(
        track("a", "One", "Abba", "1990-02-01"),
        track("b", "Two", "Abba", "1990"),
        track("c", "Three", "Blur", "1991"),
        track("d", "No date", "Cher", ""),
    )
    out = run("year-playlists", "1990-1992", "--apply")
    created = {p["name"]: p for p in spotify.lists.values()}
    assert {n: p["uris"] for n, p in created.items()} == {"Playlist 1990": uris("a"), "Playlist 1991": uris("c")}
    assert created["Playlist 1990"]["public"] is False
    assert '"Playlist 1992": nothing to add' in out

    spotify.writes.clear()
    # A newer like by an artist already in the playlist must not get in.
    spotify.saved = spotify.put(track("z", "Newer", "Abba", "1990")) + spotify.saved
    run("year-playlists", "1990-1992", "--apply")
    assert spotify.writes == []

    run("year-playlists", "1990", "--all-songs", "--apply")
    assert sorted(created["Playlist 1990"]["uris"]) == uris("a", "b", "z")


def test_more_than_100_songs(spotify, run):
    spotify.saved = spotify.put(*[track(f"t{i}", f"Song {i}", f"Artist {i}", "2020") for i in range(230)])
    run("year-playlists", "2020", "--apply")
    assert len(spotify.lists["new0"]["uris"]) == 230


def test_dedupe_keeps_first_copy_and_order_then_restores(spotify, run, tmp_path):
    spotify.put(*[track(i, f"Song {i}", "Abba") for i in "abc"])
    # "gone" has no track data, like an episode or a removed track.
    original = uris("a", "b", "a", "gone", "c", "b", "a", "c")
    spotify.make("p", "Mix", original)
    run("dedupe", "Mix")
    assert spotify.lists["p"]["uris"] == original
    assert "Removed 4 duplicates" in run("dedupe", "Mix", "--apply")
    assert spotify.lists["p"]["uris"] == uris("a", "b", "gone", "c")

    (backup,) = (tmp_path / "backups").iterdir()
    run("restore", backup, "--apply")
    assert spotify.lists["new1"]["name"] == "Mix (restored)"
    assert spotify.lists["new1"]["uris"] == [u for u in original if u != "spotify:track:gone"]


def test_dedupe_by_song(spotify, run):
    spotify.put(track("a", "Song", "Abba"), track("b", "song ", "ABBA"), track("c", "Song", "Blur"))
    spotify.make("p", "Mix", uris("c", "a", "b", "a"))
    assert "no duplicates" not in run("dedupe", "Mix", "--by-song", "--apply")
    assert spotify.lists["p"]["uris"] == uris("c", "a")


def test_dedupe_liked(spotify, run, tmp_path):
    spotify.saved = spotify.put(
        track("hits", "Song", "Abba", isrc="US-1", album="Hits", ms=181_000),
        track("lp", "Song - Remaster", "Abba", isrc="US1", album="LP"),
        track("lp2", "Other", "Abba", isrc="US2", album="LP"),
        track("best1", "Third", "Abba", isrc="US4", album="Best", album_type="compilation"),
        track("best2", "Fourth", "Abba", album="Best", album_type="compilation"),
        track("single", "Third", "Abba", isrc="US4", album="Single"),
        track("live", "Song", "Abba", isrc="US3", album="Live"),
        track("long", "Song", "Abba", isrc="US1", album="Long", ms=300_000),
        track("none", "Song", "Abba"),
    )
    before = list(spotify.saved)
    assert "2 of 9 liked songs to unlike" in run("dedupe", "liked")
    assert spotify.saved == before
    run("dedupe", "liked", "--apply")
    assert spotify.saved == [u for u in before if u not in uris("hits", "best1")]
    assert "no copies" in run("dedupe", "liked", "--apply")
    (backup,) = (tmp_path / "backups").iterdir()
    run("restore", backup, "--apply")
    assert spotify.lists["new0"]["uris"] == uris("hits", "best1")


@pytest.mark.parametrize("other", [
    {"album": "Hits", "album_type": "compilation", "release": "1960"},
    {"album": "Song", "album_type": "single", "release": "1960"},
    {"album": "LP (Deluxe Edition)", "release": "1970"},
    {"album": "LP (Reissue)", "release": "2009"},
    {"album": "LP", "release": "1960", "playable": False},
])
def test_dedupe_liked_prefers_the_original_album(spotify, run, other):
    spotify.saved = spotify.put(
        track("other", "Song", "Abba", isrc="US1", **other),
        track("lp", "Song", "Abba", isrc="US1", album="LP", release="1970-05-01"),
    )
    run("dedupe", "liked", "--apply")
    assert spotify.saved == uris("lp")


def test_dedupe_liked_keeps_oldest_and_splits_batches(spotify, run):
    songs = [track(f"{c}{i}", f"S{i}", "Abba", isrc=f"X{i}") for c in "ab" for i in range(50)]
    spotify.saved = spotify.put(*songs)
    run("dedupe", "liked", "--keep", "oldest", "--apply")
    assert len(spotify.saved) == 50
    assert spotify.writes == ["unlike", "unlike"]


def test_dedupe_refuses_playlists_of_others(spotify, run):
    spotify.make("p", "Mix", [], owner="someone")
    assert "belongs to someone else" in run("dedupe", "p", code=1)


def test_merge(spotify, run):
    local = track("spotify:local:x", "Local", "Me", local=True)
    spotify.put(track("a", "A", "Abba"), track("b", "B", "Blur"), track("b2", "B", "Blur"), local)
    spotify.make("p", "One", uris("a", "b") + [local["uri"]])
    spotify.saved = uris("b2")
    run("merge", "One", "liked", "--into", "Both", "--apply")
    assert spotify.lists["new1"]["uris"] == uris("a", "b")
    assert "already have" in run("merge", "One", "--into", "both", code=1)


@pytest.mark.parametrize("reference", ["p1", "spotify:playlist:p1", "https://open.spotify.com/playlist/p1?si=x"])
def test_find_by_reference(spotify, run, reference):
    spotify.make("p1", "Mix", [])
    spotify.make("p2", "Mix", [])
    assert "no duplicates" in run("dedupe", reference)
    assert "Use an ID instead: p1, p2" in run("dedupe", "Mix", code=1)


@pytest.mark.parametrize("years", ["abc", "2020-2010", "20"])
def test_bad_years(run, years):
    assert "Error" in run("year-playlists", years, code=1)
