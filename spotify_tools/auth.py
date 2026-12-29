"""Sign-in and credentials."""

import os
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import requests
import spotipy
from requests.adapters import HTTPAdapter
from spotipy.oauth2 import SpotifyOAuth
from urllib3.util import Retry

from .errors import QuotaError, ToolError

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
LONGEST_WAIT = 60  # Seconds


class ShortRetry(Retry):
    """Waits out brief rate limits, but stops when Spotify's quota is used up.

    That can take a day to reset, and spotipy would wait silently.
    """

    def sleep_for_retry(self, response) -> bool:
        # Read the header itself, because urllib3 cuts long waits down to six hours.
        header = response.headers.get("Retry-After", "")
        wait = int(header) if header.isdigit() else 0
        if wait > LONGEST_WAIT:
            until = datetime.now() + timedelta(seconds=wait)
            raise QuotaError(f"Spotify's request quota is used up. Try again after {until:%Y-%m-%d %H:%M}.")
        return super().sleep_for_retry(response)


def build_session() -> requests.Session:
    session = requests.Session()
    retry = ShortRetry(
        total=3,
        read=False,
        backoff_factor=0.3,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "POST", "PUT", "DELETE"),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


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
    return spotipy.Spotify(auth_manager=auth, requests_session=build_session())
