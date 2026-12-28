class ToolError(Exception):
    """A problem to show to the user without a traceback."""


class QuotaError(ToolError):
    """Spotify won't answer more requests for now."""
