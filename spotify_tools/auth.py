"""Sign-in and credentials."""

import os
import tomllib
from pathlib import Path

import spotipy
from spotipy.oauth2 import SpotifyOAuth

from .errors import ToolError

SCOPES = " ".join([
    "user-library-read",
    "user-library-modify",
    "user-top-read",
    "playlist-read-private",
    "playlist-read-collaborative",
    "playlist-modify-public",
    "playlist-modify-private",
])
KEYS = ("client_id", "client_secret", "redirect_uri")
CACHE_PATH = Path(".cache")


def load_config(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("rb") as f:
        try:
            return tomllib.load(f)
        except tomllib.TOMLDecodeError as error:
            raise ToolError(f"{path} is not valid TOML: {error}") from error


def load_credentials(path: Path) -> dict[str, str]:
    """Read credentials from a TOML file. SPOTIPY_* environment variables win."""
    data = load_config(path)
    credentials = {key: os.environ.get(f"SPOTIPY_{key.upper()}") or data.get(key) for key in KEYS}
    missing = [key for key, value in credentials.items() if not value]
    if missing:
        raise ToolError(
            f"Missing {', '.join(missing)}. Copy credentials.example.toml to {path} and fill it in."
        )
    if "//localhost" in credentials["redirect_uri"]:
        raise ToolError("Spotify does not accept localhost in redirect_uri. Use http://127.0.0.1:<port>.")
    return credentials


def connect(path: Path) -> spotipy.Spotify:
    auth = SpotifyOAuth(**load_credentials(path), scope=SCOPES, cache_path=str(CACHE_PATH))
    return spotipy.Spotify(auth_manager=auth)
