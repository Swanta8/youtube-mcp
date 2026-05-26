"""Parse YouTube URLs (or bare IDs) into an 11-char video ID.

A YouTube video ID is exactly 11 characters from the URL-safe base64 alphabet
(``[A-Za-z0-9_-]``). This module accepts every URL shape we've seen in the wild
and rejects anything that doesn't yield exactly that.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from .errors import InvalidVideoIdError

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

_PATH_PREFIXES = ("/shorts/", "/embed/", "/v/", "/live/")

_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}


def extract_video_id(value: str) -> str:
    """Return the 11-character YouTube video ID for ``value``.

    Accepts:
    - ``https://www.youtube.com/watch?v=VIDEO_ID`` (with any extra params)
    - ``https://youtu.be/VIDEO_ID``
    - ``https://www.youtube.com/shorts/VIDEO_ID``
    - ``https://www.youtube.com/embed/VIDEO_ID``
    - ``https://www.youtube.com/v/VIDEO_ID``
    - ``https://m.youtube.com/watch?v=VIDEO_ID``
    - A bare ``VIDEO_ID`` (11 chars, ``[A-Za-z0-9_-]``)

    Raises:
        InvalidVideoIdError: if no valid 11-char ID can be extracted.
    """
    if not isinstance(value, str) or not value.strip():
        raise InvalidVideoIdError("URL or video ID must be a non-empty string")

    candidate = value.strip()

    if _ID_RE.match(candidate):
        return candidate

    parsed = urlparse(candidate if "://" in candidate else f"https://{candidate}")
    host = (parsed.hostname or "").lower()

    if host not in _YOUTUBE_HOSTS:
        raise InvalidVideoIdError(
            f"Not a YouTube URL and not an 11-char video ID: {value!r}"
        )

    if host == "youtu.be":
        vid = parsed.path.lstrip("/").split("/", 1)[0]
        return _validate(vid, value)

    if parsed.path in ("", "/", "/watch"):
        vid_list = parse_qs(parsed.query).get("v", [])
        if vid_list:
            return _validate(vid_list[0], value)
        raise InvalidVideoIdError(
            f"YouTube watch URL is missing the 'v' query parameter: {value!r}"
        )

    for prefix in _PATH_PREFIXES:
        if parsed.path.startswith(prefix):
            vid = parsed.path[len(prefix):].split("/", 1)[0]
            return _validate(vid, value)

    raise InvalidVideoIdError(
        f"Could not extract a video ID from YouTube URL: {value!r}"
    )


def _validate(candidate: str, original: str) -> str:
    if _ID_RE.match(candidate):
        return candidate
    raise InvalidVideoIdError(
        f"Extracted segment {candidate!r} from {original!r} is not a valid "
        "11-character YouTube ID"
    )
