"""Command line entry point."""

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import requests
from spotipy.exceptions import SpotifyException, SpotifyOauthError

from . import analysis, changes, history
from .auth import CACHE_PATH, connect
from .cache import Cache
from .catalogue import release_years
from .errors import ToolError
from .library import LIKED, Library
from .models import parse_track

CACHE_FOLDER = Path(".spotify-tools-cache")
PERIODS = {"4weeks": "short_term", "6months": "medium_term", "1year": "long_term"}


def parse_years(values: list[str]) -> list[int]:
    """Turn ["1990", "2018-2020"] into [1990, 2018, 2019, 2020]."""
    years = []
    for value in values:
        first, _, last = value.partition("-")
        try:
            start, end = int(first), int(last or first)
        except ValueError:
            raise ToolError(f'"{value}" is not a year or a range such as 2018-2023.') from None
        if not 1000 <= start <= end <= 9999:
            raise ToolError(f'"{value}" is not a valid range of years.')
        years.extend(range(start, end + 1))
    return list(dict.fromkeys(years))


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def duration(ms: int) -> str:
    hours, minutes = divmod(round(ms / 60000), 60)
    return f"{hours} h {minutes} min"


def table(title: str, rows: list[tuple], unit=str) -> None:
    print(f"\n{title}")
    if not rows:
        print("  None")
        return
    width = max(len(str(label)) for label, _ in rows)
    largest = max(value for _, value in rows) or 1
    for label, value in rows:
        print(f"  {str(label):<{width}}  {'█' * round(20 * value / largest):<20}  {unit(value)}")


def decades(years: Counter) -> list[tuple[str, int]]:
    counts: Counter = Counter()
    for year, count in years.items():
        counts[year // 10 * 10] += count
    return [(f"{decade}s", count) for decade, count in sorted(counts.items())]


class App:
    """Connects to Spotify only when a command needs it."""

    def __init__(self, args):
        self.args = args
        self._client = None
        self.cache = Cache(CACHE_FOLDER, args.refresh)

    @property
    def client(self):
        if self._client is None:
            self._client = connect(self.args.credentials)
        return self._client

    @property
    def library(self) -> Library:
        return Library(self.client, self.cache)


def cmd_listening(app: App) -> None:
    args = app.args
    if args.start and args.end and args.start > args.end:
        raise ToolError("--from is later than --to.")
    everything = history.load(args.path)
    plays = history.between(everything, args.start, args.end)
    if not plays:
        raise ToolError(f"No plays in that period. The files cover {everything[0].day} to {everything[-1].day}.")
    counted = [p for p in plays if p.ms_played >= args.min_seconds * 1000]
    result = history.summarise(plays, counted, args.top)
    print(f"{plays[0].day} to {plays[-1].day}")
    print(f"{duration(result.ms_played)} listened, {result.plays} plays of {args.min_seconds} s or more")
    print(f"{result.songs} songs by {result.artists} artists")
    table("Listening time", result.by_period, duration)
    table("Top artists (plays)", result.top_artists)
    table("Top songs (plays)", result.top_songs)
    if args.offline:
        return
    if not any(p.uri for p in counted):
        print("\nRelease years need the extended streaming history, which identifies each song.")
        return
    most_played = [uri for uri, _ in Counter(p.uri for p in counted).most_common()]
    known = release_years(app.client, most_played, CACHE_FOLDER / "release-years.json", app.cache.liked() or [])
    years = Counter(known[p.uri] for p in counted if p.uri in known)
    share = round(100 * years.total() / len(counted))
    table(f"Release decades (known for {share}% of plays)", decades(years))
    table("Top release years (plays)", years.most_common(args.top))


def cmd_top(app: App) -> None:
    period = PERIODS[app.args.period]
    artists = app.client.current_user_top_artists(limit=50, time_range=period)["items"]
    tracks = [parse_track(t) for t in app.client.current_user_top_tracks(limit=50, time_range=period)["items"]]
    print("Top artists")
    for number, artist in enumerate(artists[:app.args.top], 1):
        print(f"  {number:>2}. {artist['name']}")
    print("\nTop songs")
    for number, track in enumerate(tracks[:app.args.top], 1):
        print(f"  {number:>2}. {track}")
    table("Release decades of your top 50 songs", decades(Counter(t.year for t in tracks if t.year)))


def cmd_playlists(app: App) -> None:
    library = app.library
    for p in sorted(library.playlists(), key=lambda p: p.name.casefold()):
        owner = "" if p.owner_id == library.user_id else "  (not yours)"
        print(f"{p.id}  {p.total:>5}  {p.name}{owner}")


def cmd_stats(app: App) -> None:
    tracks = app.library.tracks(app.args.source)
    result = analysis.stats(tracks, app.args.top)
    print(f"{result.tracks} tracks, {result.artists} artists, {duration(result.duration_ms)}")
    table("Top artists (tracks)", result.top_artists)
    table("Release decades", decades(result.years))
    if result.unknown_year:
        print(f"  Unknown: {result.unknown_year}")
    table("Year added", result.added_years)


def cmd_duplicates(app: App) -> None:
    groups = analysis.duplicates(app.library.tracks(app.args.source), app.args.by_song)
    for group in groups:
        print(f"{len(group)}x  {group[0]}")
    print(f"{len(groups)} repeated tracks")


def cmd_compare(app: App) -> None:
    library, args = app.library, app.args
    result = analysis.compare(library.tracks(args.first), library.tracks(args.second))
    sections = [
        ("In both", result.both),
        (f"Only in {args.first}", result.only_first),
        (f"Only in {args.second}", result.only_second),
    ]
    for title, tracks in sections:
        print(f"{title}: {len(tracks)}")
        for track in tracks if args.list else ():
            print(f"  {track}")


def run_plan(plan: changes.Plan, apply: bool) -> None:
    print("\n".join(plan.lines))
    if not plan.steps:
        return
    if not apply:
        print("\nPreview only, nothing was changed. Run again with --apply to do it.")
        return
    print()
    for step in plan.steps:
        print(step())


def cmd_year_playlists(app: App) -> None:
    args = app.args
    years = parse_years(args.years)
    run_plan(changes.year_playlists(app.library, years, args.name, not args.all_songs, args.public), args.apply)


def cmd_dedupe(app: App) -> None:
    args = app.args
    if args.playlist.casefold() == LIKED:
        plan = changes.dedupe_liked(app.library, args.keep)
    else:
        plan = changes.dedupe(app.library, args.playlist, args.by_song)
    run_plan(plan, args.apply)


def cmd_merge(app: App) -> None:
    args = app.args
    run_plan(changes.merge(app.library, args.sources, args.into, args.public), args.apply)


def cmd_restore(app: App) -> None:
    run_plan(changes.restore(app.library, app.args.backup), app.args.apply)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spotify-tools", description=__doc__)
    parser.description = "Analyse your Spotify listening and change your playlists."
    parser.add_argument("--credentials", type=Path, default=Path("credentials.toml"), help="credentials file")
    parser.add_argument("--refresh", action="store_true", help="read everything from Spotify again")
    commands = parser.add_subparsers(title="commands", required=True, metavar="COMMAND")

    def command(name, handler, help_text):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(handler=handler)
        return sub

    def add_top(sub):
        sub.add_argument("--top", type=positive, default=10, help="length of each ranking (default 10)")

    def add_apply(sub):
        sub.add_argument("--apply", action="store_true", help="make the change (default: preview)")

    def add_public(sub):
        sub.add_argument("--public", action="store_true", help="ask Spotify to make new playlists public")

    source_help = 'playlist name, ID or link, or "liked" for your liked songs'

    sub = command("listening", cmd_listening, "Statistics from your downloaded listening history")
    sub.add_argument("path", type=Path, help="the .zip, folder or .json file from Spotify")
    sub.add_argument("--from", dest="start", type=date.fromisoformat, metavar="YYYY-MM-DD", help="first day")
    sub.add_argument("--to", dest="end", type=date.fromisoformat, metavar="YYYY-MM-DD", help="last day")
    sub.add_argument("--min-seconds", type=int, default=30, help="shorter plays don't count in rankings (default 30)")
    sub.add_argument("--offline", action="store_true", help="skip release years, which need Spotify")
    add_top(sub)

    sub = command("top", cmd_top, "Your top artists and songs as Spotify calculates them")
    sub.add_argument("--period", choices=PERIODS, default="6months", help="approximate period (default 6months)")
    add_top(sub)

    command("playlists", cmd_playlists, "List your playlists")

    sub = command("stats", cmd_stats, "Artists, release decades and dates of a playlist")
    sub.add_argument("source", nargs="?", default="liked", help=source_help)
    add_top(sub)

    sub = command("duplicates", cmd_duplicates, "Find repeated tracks")
    sub.add_argument("source", help=source_help)
    sub.add_argument("--by-song", action="store_true", help="match title and main artist, not the exact track")

    sub = command("compare", cmd_compare, "Show what two playlists share")
    sub.add_argument("first", help=source_help)
    sub.add_argument("second", help=source_help)
    sub.add_argument("--list", action="store_true", help="list the songs, not only the counts")

    sub = command("year-playlists", cmd_year_playlists, "Make a playlist per release year from liked songs")
    sub.add_argument("years", nargs="+", help="years or ranges, such as 1990 2018-2023")
    sub.add_argument("--name", default="Playlist {year}", help='name pattern (default "Playlist {year}")')
    sub.add_argument("--all-songs", action="store_true", help="add every song, not one per artist")
    add_public(sub)
    add_apply(sub)

    sub = command("dedupe", cmd_dedupe, "Remove repeated tracks from a playlist or your liked songs, after a backup")
    sub.add_argument("playlist", help=source_help)
    sub.add_argument("--keep", choices=("original", "oldest"), default="original",
                     help="for liked songs: keep the copy on the original album (default) or the one liked first")
    sub.add_argument("--by-song", action="store_true", help="for playlists: match title and main artist, not the exact track")
    add_apply(sub)

    sub = command("merge", cmd_merge, "Combine playlists into a new one")
    sub.add_argument("sources", nargs="+", help=source_help)
    sub.add_argument("--into", required=True, metavar="NAME", help="name of the new playlist")
    add_public(sub)
    add_apply(sub)

    sub = command("restore", cmd_restore, "Recreate a playlist from a backup file")
    sub.add_argument("backup", type=Path)
    add_apply(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.handler(App(args))
    except ToolError as error:
        print(f"Error: {error}", file=sys.stderr)
    except SpotifyOauthError as error:
        if error.error == "invalid_grant":
            # Spotify ends each sign-in after six months.
            CACHE_PATH.unlink(missing_ok=True)
            print("Your Spotify sign-in has expired. Run the command again to sign in.", file=sys.stderr)
        else:
            print(f"Spotify sign-in failed: {error}", file=sys.stderr)
    except SpotifyException as error:
        print(f"Spotify refused the request: {error}", file=sys.stderr)
    except requests.RequestException as error:
        print(f"Network problem: {error}", file=sys.stderr)
    else:
        return 0
    return 1
