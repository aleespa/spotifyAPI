# Spotify tools

Command line tools for analysing what you listen to on Spotify and changing your playlists.

## Setup

You need Python 3.11 or later and a Spotify Premium account.

1. Create an app in the [Spotify dashboard](https://developer.spotify.com/dashboard) and add
   `http://127.0.0.1:8000/callback` as a redirect URI. Spotify no longer accepts `localhost`.
2. Copy `credentials.example.toml` to `credentials.toml` and fill in the app's values.
3. Install the tools with `pip install -e .`

The first command that needs Spotify opens your browser to sign in. Spotify ends each sign-in after
six months, so you'll be asked again now and then.

## Analyse

| Command | What it shows |
| --- | --- |
| `spotify-tools listening my_spotify_data.zip --from 2024-01-01 --to 2024-12-31` | Listening time, top artists and songs, and release years for any period |
| `spotify-tools top --period 1year` | Your top artists and songs as Spotify ranks them (`4weeks`, `6months` or `1year`) |
| `spotify-tools playlists` | Your playlists and their IDs |
| `spotify-tools stats "Road trip"` | Artists, release decades and dates added. Uses your liked songs if you give no playlist |
| `spotify-tools duplicates "Road trip" --by-song` | Repeated tracks |
| `spotify-tools compare "Road trip" liked --list` | What two playlists share |

### Listening history

Spotify's API doesn't offer long-term listening history, so `listening` reads the files Spotify sends you. Request
**Extended streaming history** from the [privacy page](https://www.spotify.com/account/privacy/) of your
account. It covers the life of your account. The smaller "Account data" export also works, but it covers one
year and can't show release years.

- Plays under 30 seconds count towards listening time but not rankings. Change this with `--min-seconds`.
- Days follow your computer's time zone.
- Release years are those of the album Spotify links to, so a remaster or compilation can look newer than the song.
- Spotify counts every song it looks up towards your quota. The most played songs go first, and if the quota runs out you
  can run the same command later to fill in the rest.
- `--offline` skips release years, and then needs no sign-in.

The export contains personal data such as IP addresses. Git ignores the usual file names, but
check before you commit.

## Change

These commands only show a preview until you add `--apply`.

| Command | What it does |
| --- | --- |
| `spotify-tools year-playlists 1990 2018-2023` | Makes a playlist per release year from your liked songs, one song per artist. Running it again adds only what is missing |
| `spotify-tools dedupe "Road trip"` | Keeps the first copy of each repeated track |
| `spotify-tools dedupe liked` | Unlikes extra copies of the same recording from other releases, keeping the one on the original album. `--keep oldest` keeps the one you liked first |
| `spotify-tools merge "Road trip" liked --into "Everything"` | Combines playlists into a new one |
| `spotify-tools restore backups/<file>.json` | Recreates a playlist from a backup, as a new playlist |

New playlists are requested as private unless you add `--public`, but Spotify can ignore that. To be sure, use
**Make private** in the Spotify app, because its API has no setting that restricts who can open a playlist. `dedupe` saves a backup in `backups/` first. When Spotify removes every
copy of a track, `dedupe` puts one back, so its "date added" becomes today.

`dedupe liked` compares the recording code (ISRC) and length, so live versions, remixes and different performances stay.
The original album is a guess from the release type, the edition name and the year, so check the preview.
Its backup holds the songs it removed, and `restore` puts them in a playlist.

Run any command with `--help` for all its options.

## Saved data

Spotify limits how many requests your app can make, and using up that quota can block it for about a day. To avoid that, the tools
keep a copy of your liked songs, playlists and release years in `.spotify-tools-cache/`, and ask Spotify only for what changed:

- **Liked songs:** new likes are at the top of the list, so an update usually takes one request. Songs you unliked elsewhere take a few more.
- **Playlists:** a playlist is read again only when Spotify says it has changed.

Use `spotify-tools --refresh <command>` to read everything again, for example if Spotify has corrected an album.
If the quota runs out, the tools stop and say when to try again.

## Tests

```
pip install -e ".[dev]"
pytest
```
