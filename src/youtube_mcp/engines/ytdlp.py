"""Fallback transcript engine: ``yt-dlp``.

When ``youtube-transcript-api`` can't get a transcript (age-restricted,
po-token required, certain regional blocks, or a YouTube response format
the primary library doesn't yet parse), we fall through to yt-dlp.

yt-dlp ships subtitle URLs in the ``info`` dict — no media download needed.
We fetch the JSON3 timed-text directly and convert it to our internal
``Segment`` shape.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal, cast

import httpx
from yt_dlp import YoutubeDL  # type: ignore[import-untyped]
from yt_dlp.utils import (  # type: ignore[import-untyped]
    DownloadError,
    ExtractorError,
    GeoRestrictedError,
    UnavailableVideoError,
)

from ..errors import (
    NetworkError,
    NoTranscriptsAvailable,
    RateLimited,
    RegionBlocked,
    VideoNotFound,
    YouTubeMcpError,
)
from ..models import Segment
from . import EngineResult

ENGINE_NAME: Literal["yt-dlp"] = "yt-dlp"

# Format preference, best-parseable first.
_PREFERRED_FORMATS = ("json3", "srv3", "srv2", "srv1", "vtt")
_HTTP_TIMEOUT = 30.0


class YtDlpEngine:
    """yt-dlp wrapped in async-friendly methods.

    Two-phase: ``extract_info`` (sync, CPU-light but network-bound) runs in a
    thread; subtitle fetch uses async httpx.
    """

    def __init__(self) -> None:
        self._ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": ["all"],
            "extract_flat": False,
        }

    async def fetch(
        self,
        video_id: str,
        requested_lang: str | None,
    ) -> EngineResult:
        info = await asyncio.to_thread(self._extract_info, video_id)

        manual: dict[str, list[dict[str, Any]]] = info.get("subtitles") or {}
        automatic: dict[str, list[dict[str, Any]]] = info.get("automatic_captions") or {}

        if not manual and not automatic:
            raise NoTranscriptsAvailable(video_id)

        chosen_lang, chosen_formats, is_auto, was_fallback = _select_language(
            video_id, manual, automatic, requested_lang
        )

        fmt = _pick_format(chosen_formats)
        if fmt is None:
            raise NoTranscriptsAvailable(
                video_id,
                available_languages=sorted({*manual.keys(), *automatic.keys()}),
            )

        raw = await _http_get_text(cast(str, fmt["url"]))
        segments = _parse_segments(raw, ext=str(fmt.get("ext", "")))

        if not segments:
            # Empty caption body counts as "no transcript" — never silent zero.
            raise NoTranscriptsAvailable(video_id, available_languages=[chosen_lang])

        return EngineResult(
            engine=ENGINE_NAME,
            video_id=video_id,
            returned_lang=chosen_lang,
            is_auto_generated=is_auto,
            was_fallback=was_fallback,
            was_auto_translated=False,
            segments=segments,
        )

    def _extract_info(self, video_id: str) -> dict[str, Any]:
        url = f"https://www.youtube.com/watch?v={video_id}"
        try:
            with YoutubeDL(self._ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:
            raise self._map_extract_exception(video_id, exc) from exc

        if info is None:
            raise VideoNotFound(video_id, reason="yt-dlp returned no info")
        return cast(dict[str, Any], info)

    @staticmethod
    def _map_extract_exception(video_id: str, exc: BaseException) -> YouTubeMcpError:
        if isinstance(exc, YouTubeMcpError):
            return exc
        msg = str(exc)
        lower = msg.lower()

        if isinstance(exc, GeoRestrictedError):
            return RegionBlocked(video_id)
        if isinstance(exc, UnavailableVideoError) or "unavailable" in lower or "private" in lower:
            return VideoNotFound(video_id, reason=msg)
        if "sign in" in lower or "age" in lower and "restrict" in lower:
            return RegionBlocked(video_id, region="age-restricted")
        if "429" in msg or "too many requests" in lower or "rate" in lower and "limit" in lower:
            return RateLimited()
        if "no video" in lower or "not exist" in lower or "removed" in lower:
            return VideoNotFound(video_id, reason=msg)
        if isinstance(exc, (DownloadError, ExtractorError)):
            return NetworkError(f"yt-dlp: {msg}")
        return NetworkError(f"yt-dlp {type(exc).__name__}: {msg}")


# --- subtitle selection -----------------------------------------------------


def _select_language(
    video_id: str,
    manual: dict[str, list[dict[str, Any]]],
    automatic: dict[str, list[dict[str, Any]]],
    requested_lang: str | None,
) -> tuple[str, list[dict[str, Any]], bool, bool]:
    """Pick a language. Returns ``(lang, formats, is_auto, was_fallback)``.

    yt-dlp doesn't surface auto-translation directly, so we cover only:
    direct manual → direct auto → fall back to default with ``was_fallback=True``.
    """
    if requested_lang:
        formats = manual.get(requested_lang) or _match_lang_prefix(manual, requested_lang)
        if formats:
            return requested_lang, formats, False, False
        formats = automatic.get(requested_lang) or _match_lang_prefix(automatic, requested_lang)
        if formats:
            return requested_lang, formats, True, False

    # Fallback: prefer English manual, then any manual, then English auto, then any auto.
    for code in ("en",):
        if code in manual:
            return code, manual[code], False, requested_lang is not None and code != requested_lang
    if manual:
        code, formats = next(iter(manual.items()))
        return code, formats, False, requested_lang is not None and code != requested_lang
    for code in ("en",):
        if code in automatic:
            return code, automatic[code], True, requested_lang is not None and code != requested_lang
    if automatic:
        code, formats = next(iter(automatic.items()))
        return code, formats, True, requested_lang is not None and code != requested_lang

    raise NoTranscriptsAvailable(video_id)


def _match_lang_prefix(
    table: dict[str, list[dict[str, Any]]],
    requested_lang: str,
) -> list[dict[str, Any]] | None:
    """Try regional variants (``en-US`` when caller asked for ``en``, etc.)."""
    requested_lower = requested_lang.lower()
    for code, formats in table.items():
        if code.lower().split("-", 1)[0] == requested_lower:
            return formats
    return None


def _pick_format(formats: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choose the easiest-to-parse subtitle format from yt-dlp's list."""
    if not formats:
        return None
    by_ext = {f.get("ext"): f for f in formats}
    for ext in _PREFERRED_FORMATS:
        if ext in by_ext:
            return by_ext[ext]
    # Final fallback: whatever's first.
    return formats[0]


# --- subtitle parsing -------------------------------------------------------


async def _http_get_text(url: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.text
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise RateLimited() from exc
        raise NetworkError(f"caption fetch failed: HTTP {exc.response.status_code}") from exc
    except httpx.RequestError as exc:
        raise NetworkError(f"caption fetch failed: {exc}") from exc


def _parse_segments(raw: str, ext: str) -> list[Segment]:
    ext_lower = ext.lower()
    if ext_lower in {"json3", "srv3", "srv2", "srv1"} or raw.lstrip().startswith("{"):
        try:
            return _parse_json3(raw)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass
    if ext_lower == "vtt" or "WEBVTT" in raw[:200]:
        return _parse_vtt(raw)
    # Last-ditch — try both parsers.
    try:
        return _parse_json3(raw)
    except Exception:
        return _parse_vtt(raw)


def _parse_json3(raw: str) -> list[Segment]:
    """Parse YouTube's JSON3 timed-text format.

    Schema::

        {"events": [{"tStartMs": 0, "dDurationMs": 1500,
                     "segs": [{"utf8": "Hello"}, {"utf8": " world"}]}, ...]}
    """
    data = json.loads(raw)
    events = data.get("events", [])
    out: list[Segment] = []
    for event in events:
        segs = event.get("segs")
        if not segs:
            continue
        text = "".join(seg.get("utf8", "") for seg in segs).strip()
        if not text or text == "\n":
            continue
        start_ms = event.get("tStartMs", 0)
        dur_ms = event.get("dDurationMs", 0)
        out.append(
            Segment(
                text=text,
                start=float(start_ms) / 1000.0,
                duration=float(dur_ms) / 1000.0,
            )
        )
    return out


def _parse_vtt(raw: str) -> list[Segment]:
    """Minimal WebVTT parser sufficient for YouTube's output.

    Schema::

        WEBVTT

        00:00:00.000 --> 00:00:01.500
        Hello world
    """
    out: list[Segment] = []
    lines = raw.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if "-->" in line:
            try:
                start_s, end_s = _parse_vtt_timestamp_pair(line)
            except ValueError:
                i += 1
                continue
            text_lines: list[str] = []
            i += 1
            while i < len(lines) and lines[i].strip():
                text_lines.append(_strip_vtt_tags(lines[i]))
                i += 1
            text = " ".join(s for s in text_lines if s).strip()
            if text:
                out.append(
                    Segment(
                        text=text,
                        start=start_s,
                        duration=max(0.0, end_s - start_s),
                    )
                )
        i += 1
    return out


def _parse_vtt_timestamp_pair(line: str) -> tuple[float, float]:
    left, _, right = line.partition("-->")
    return _parse_vtt_timestamp(left.strip()), _parse_vtt_timestamp(right.strip().split(" ", 1)[0])


def _parse_vtt_timestamp(ts: str) -> float:
    # HH:MM:SS.mmm or MM:SS.mmm
    parts = ts.split(":")
    parts = [p.replace(",", ".") for p in parts]
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    if len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    raise ValueError(f"unrecognized VTT timestamp: {ts!r}")


def _strip_vtt_tags(line: str) -> str:
    """Strip the ``<00:00:01.000>`` and ``<c>`` cue tags YouTube embeds."""
    out: list[str] = []
    in_tag = False
    for ch in line:
        if ch == "<":
            in_tag = True
            continue
        if ch == ">":
            in_tag = False
            continue
        if not in_tag:
            out.append(ch)
    return "".join(out).strip()


__all__ = ["ENGINE_NAME", "YtDlpEngine"]
