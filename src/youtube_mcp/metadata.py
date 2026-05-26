"""yt-dlp based metadata extraction.

Used by ``get_transcript`` to fill in title/channel/duration, and by
``get_video_info`` / ``list_available_transcripts`` directly.

We never download media — ``skip_download=True`` plus ``extract_flat=False``
gives us the full metadata dict in one network round-trip.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, cast

from yt_dlp import YoutubeDL  # type: ignore[import-untyped]
from yt_dlp.utils import (  # type: ignore[import-untyped]
    DownloadError,
    ExtractorError,
    GeoRestrictedError,
    UnavailableVideoError,
)

from .errors import (
    NetworkError,
    RateLimited,
    RegionBlocked,
    VideoNotFound,
    YouTubeMcpError,
)
from .models import Chapter, LanguageEntry, VideoInfo


@dataclass(frozen=True)
class BasicMetadata:
    """Minimal slice consumed by ``get_transcript``."""

    title: str
    channel: str
    duration_seconds: int


_BASE_OPTS: dict[str, Any] = {
    "quiet": True,
    "no_warnings": True,
    "skip_download": True,
    "extract_flat": False,
}


async def fetch_basic_metadata(video_id: str) -> BasicMetadata:
    """Return just the fields ``get_transcript`` needs.

    Same yt-dlp call as :func:`fetch_video_info`, but we throw away the
    parts ``get_transcript`` doesn't need so the response stays small.
    """
    info = await _extract_info(video_id, with_subtitles=False)
    return BasicMetadata(
        title=str(info.get("title") or video_id),
        channel=str(info.get("uploader") or info.get("channel") or "Unknown"),
        duration_seconds=int(info.get("duration") or 0),
    )


async def fetch_video_info(video_id: str) -> VideoInfo:
    """Build a full :class:`VideoInfo` from a single yt-dlp call."""
    info = await _extract_info(video_id, with_subtitles=True)

    chapters_raw = info.get("chapters") or []
    chapters = [
        Chapter(
            title=str(c.get("title") or ""),
            start_time=float(c.get("start_time") or 0.0),
            end_time=float(c["end_time"]) if c.get("end_time") is not None else None,
        )
        for c in chapters_raw
    ]

    upload_date_raw = info.get("upload_date")
    upload_date = (
        f"{upload_date_raw[:4]}-{upload_date_raw[4:6]}-{upload_date_raw[6:8]}"
        if isinstance(upload_date_raw, str) and len(upload_date_raw) == 8
        else None
    )

    return VideoInfo(
        video_id=video_id,
        title=str(info.get("title") or video_id),
        channel=str(info.get("uploader") or info.get("channel") or "Unknown"),
        channel_id=str(info.get("channel_id") or info.get("uploader_id") or ""),
        duration_seconds=int(info.get("duration") or 0),
        upload_date=upload_date,
        view_count=int(info["view_count"]) if info.get("view_count") is not None else None,
        description=str(info.get("description") or ""),
        chapters=chapters,
        transcripts_manual=_languages_from(info.get("subtitles")),
        transcripts_auto_generated=_languages_from(info.get("automatic_captions")),
    )


def _languages_from(table: Any) -> list[LanguageEntry]:
    """Turn a yt-dlp ``subtitles``/``automatic_captions`` dict into LanguageEntry list."""
    if not isinstance(table, dict):
        return []
    out: list[LanguageEntry] = []
    for code, formats in table.items():
        name = code
        if isinstance(formats, list) and formats:
            first = formats[0]
            if isinstance(first, dict) and isinstance(first.get("name"), str):
                name = first["name"]
        out.append(LanguageEntry(code=str(code), name=name))
    out.sort(key=lambda e: e.code)
    return out


async def _extract_info(video_id: str, *, with_subtitles: bool) -> dict[str, Any]:
    opts = dict(_BASE_OPTS)
    if with_subtitles:
        opts["writesubtitles"] = True
        opts["writeautomaticsub"] = True
        opts["subtitleslangs"] = ["all"]

    info = await asyncio.to_thread(_extract_info_sync, video_id, opts)
    if info is None:
        raise VideoNotFound(video_id, reason="yt-dlp returned no info")
    return info


def _extract_info_sync(video_id: str, opts: dict[str, Any]) -> dict[str, Any] | None:
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise _map_metadata_exception(video_id, exc) from exc
    return cast(dict[str, Any] | None, info)


def _map_metadata_exception(video_id: str, exc: BaseException) -> YouTubeMcpError:
    if isinstance(exc, YouTubeMcpError):
        return exc
    msg = str(exc)
    lower = msg.lower()
    if isinstance(exc, GeoRestrictedError):
        return RegionBlocked(video_id)
    if isinstance(exc, UnavailableVideoError):
        return VideoNotFound(video_id, reason=msg)
    if "unavailable" in lower or "private" in lower or "removed" in lower:
        return VideoNotFound(video_id, reason=msg)
    if "sign in" in lower:
        return RegionBlocked(video_id, region="age-restricted")
    if "429" in msg or "too many requests" in lower:
        return RateLimited()
    if isinstance(exc, (DownloadError, ExtractorError)):
        return NetworkError(f"yt-dlp metadata: {msg}")
    return NetworkError(f"yt-dlp metadata {type(exc).__name__}: {msg}")


__all__ = ["BasicMetadata", "fetch_basic_metadata", "fetch_video_info"]
