"""FastMCP server entry point.

Exposes the public MCP tools. Each tool parses the input via Pydantic, routes
through the dual-engine orchestrator, and returns a structured Pydantic model
the agent can rely on.

Errors raised by the tool functions are converted to ``ToolError`` (FastMCP's
mechanism for ``isError=True`` results) with a structured JSON message — the
caller learns *which* error category fired and *which* engine produced it.
"""

from __future__ import annotations

import json
import logging
from typing import Awaitable, Callable, Literal, TypeVar

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from .engines.transcript_api import TranscriptApiEngine
from .errors import YouTubeMcpError
from .formatters import format_transcript
from .metadata import fetch_basic_metadata, fetch_video_info
from .models import (
    ChaptersResult,
    SearchHit,
    SearchResults,
    Segment,
    TranscriptListing,
    TranscriptResult,
    VideoInfo,
)
from .transcript import TranscriptOrchestrator
from .url_parser import extract_video_id

log = logging.getLogger("youtube_mcp")

mcp: FastMCP = FastMCP(
    "youtube_mcp",
    instructions=(
        "Reliable YouTube transcript + metadata server. Uses youtube-transcript-api "
        "as the primary engine and yt-dlp as a fallback, with smart language fallback "
        "(manual > auto-generated > YouTube auto-translation > default language) and "
        "SponsorBlock filtering. Every tool returns a structured Pydantic model."
    ),
)

_orchestrator = TranscriptOrchestrator()
_listing_engine = TranscriptApiEngine()


T = TypeVar("T")


async def _run_or_tool_error(coro: Awaitable[T]) -> T:
    """Convert :class:`YouTubeMcpError` into ``ToolError`` with structured JSON.

    The MCP client receives ``isError=True`` plus a message of the form::

        error_type: human message
        {"error_type": "...", "video_id": "...", ...}

    so an agent can either read the prose or parse the trailing JSON.
    """
    try:
        return await coro
    except YouTubeMcpError as exc:
        payload = exc.to_dict()
        log.warning("Tool error %s: %s", payload["error_type"], payload)
        raise ToolError(f"{payload['error_type']}: {exc}\n{json.dumps(payload)}") from exc


# ---------------------------------------------------------------------------
# get_transcript
# ---------------------------------------------------------------------------


class _GetTranscriptInput(BaseModel):
    """Input schema for ``get_transcript``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    url: str = Field(
        ...,
        min_length=1,
        description=(
            "YouTube URL or bare 11-char video ID. Accepts watch?v=, youtu.be/, "
            "shorts/, embed/, m.youtube.com, and music.youtube.com forms."
        ),
    )
    lang: str | None = Field(
        default="en",
        description=(
            "Preferred BCP-47-ish language code (e.g. 'en', 'nl', 'pt-BR'). "
            "If unavailable: manual > auto-generated > auto-translation > "
            "default language (was_fallback=True in that last case). Pass null "
            "to accept the video's default language."
        ),
    )
    include_timestamps: bool = Field(
        default=False,
        description="When true, the response includes per-segment timestamps in `segments`.",
    )
    strip_ads: bool = Field(
        default=True,
        description=(
            "Remove sponsorship/intro/outro/self-promo segments via SponsorBlock "
            "before formatting. SponsorBlock failures degrade gracefully — "
            "the unfiltered transcript is still returned."
        ),
    )
    format: Literal["plain", "paragraphs", "srt", "vtt"] = Field(
        default="plain",
        description=(
            "Output format for the `text` field. 'plain' = one segment per line; "
            "'paragraphs' = readable paragraphs grouped by timing gaps; "
            "'srt' = SubRip; 'vtt' = WebVTT."
        ),
    )


@mcp.tool(
    name="get_transcript",
    annotations=ToolAnnotations(
        title="Get YouTube Transcript",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
)
async def get_transcript(params: _GetTranscriptInput) -> TranscriptResult:
    """Fetch a YouTube video transcript with smart language fallback.

    Tries ``youtube-transcript-api`` first; falls through to ``yt-dlp`` on any
    failure. Never returns silently-empty results — if no transcripts exist,
    raises ``no_transcripts_available`` with the list of languages the video
    *does* have.

    Args:
        params (_GetTranscriptInput): URL/ID + options. Defaults: ``lang='en'``,
            ``include_timestamps=False``, ``strip_ads=True``, ``format='plain'``.

    Returns:
        TranscriptResult: title, channel, duration_seconds, requested_lang,
        returned_lang, was_fallback, was_auto_generated, was_auto_translated,
        engine_used, format, char_count, segment_count, text, segments (only
        when include_timestamps=True), sponsorblock_filtered,
        sponsorblock_segments_removed.

    Errors:
        - ``invalid_video_id``: URL didn't yield an 11-char video ID.
        - ``video_not_found``: deleted/private/non-existent video.
        - ``no_transcripts_available``: video has zero captions (or none in
          any selectable language).
        - ``region_blocked``: YouTube blocked the request (age-restricted,
          geo-blocked, or po-token required).
        - ``rate_limited``: YouTube rate-limited us; back off before retrying.
        - ``network_error``: transport-level failure (DNS, timeout, etc.).
        - ``all_engines_failed``: both engines failed — payload includes
          per-engine ``error_type`` and message.
    """
    return await _run_or_tool_error(_get_transcript_impl(params))


async def _get_transcript_impl(params: _GetTranscriptInput) -> TranscriptResult:
    video_id = extract_video_id(params.url)

    engine_result = await _orchestrator.fetch(video_id, params.lang)

    metadata = await fetch_basic_metadata(video_id)

    segments = engine_result.segments
    sponsorblock_filtered = False
    sponsorblock_removed = 0

    if params.strip_ads:
        try:
            from .sponsorblock import filter_segments

            filtered, removed = await filter_segments(video_id, segments)
            if removed > 0:
                sponsorblock_filtered = True
                sponsorblock_removed = removed
                segments = filtered
        except Exception as exc:  # noqa: BLE001 — never let SponsorBlock break the call
            log.info("SponsorBlock filtering skipped (%s)", exc)

    text = format_transcript(segments, params.format)

    return TranscriptResult(
        video_id=video_id,
        title=metadata.title,
        channel=metadata.channel,
        duration_seconds=metadata.duration_seconds,
        requested_lang=params.lang,
        returned_lang=engine_result.returned_lang,
        was_fallback=engine_result.was_fallback,
        was_auto_generated=engine_result.is_auto_generated,
        was_auto_translated=engine_result.was_auto_translated,
        engine_used=engine_result.engine,
        format=params.format,
        char_count=len(text),
        segment_count=len(segments),
        text=text,
        segments=segments if params.include_timestamps else None,
        sponsorblock_filtered=sponsorblock_filtered,
        sponsorblock_segments_removed=sponsorblock_removed,
    )


# ---------------------------------------------------------------------------
# get_video_info
# ---------------------------------------------------------------------------


class _UrlOnlyInput(BaseModel):
    """Shared input for tools that only need a URL/ID."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    url: str = Field(
        ...,
        min_length=1,
        description="YouTube URL or bare 11-char video ID (any common form).",
    )


@mcp.tool(
    name="get_video_info",
    annotations=ToolAnnotations(
        title="Get YouTube Video Info",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
)
async def get_video_info(params: _UrlOnlyInput) -> VideoInfo:
    """Fetch full metadata for a YouTube video.

    Uses ``yt-dlp`` under the hood (no media download). Returns the same
    information YouTube surfaces on its public pages plus the lists of
    manual and auto-generated transcript languages.

    Args:
        params (_UrlOnlyInput): ``{ "url": "..." }``.

    Returns:
        VideoInfo: video_id, title, channel, channel_id, duration_seconds,
        upload_date (YYYY-MM-DD or null), view_count, description, chapters,
        transcripts_manual, transcripts_auto_generated.

    Errors: ``invalid_video_id``, ``video_not_found``, ``region_blocked``,
    ``rate_limited``, ``network_error``.
    """
    return await _run_or_tool_error(_get_video_info_impl(params))


async def _get_video_info_impl(params: _UrlOnlyInput) -> VideoInfo:
    video_id = extract_video_id(params.url)
    return await fetch_video_info(video_id)


# ---------------------------------------------------------------------------
# list_available_transcripts
# ---------------------------------------------------------------------------


@mcp.tool(
    name="list_available_transcripts",
    annotations=ToolAnnotations(
        title="List Available Transcript Languages",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
)
async def list_available_transcripts(params: _UrlOnlyInput) -> TranscriptListing:
    """List every language this video has captions in.

    Splits the result into three groups: ``manual`` (human-authored),
    ``auto_generated`` (YouTube ASR), and ``translatable_to`` (the set of
    languages YouTube can auto-translate the captions into).

    Args:
        params (_UrlOnlyInput): ``{ "url": "..." }``.

    Returns:
        TranscriptListing: video_id + the three language lists, each a list
        of ``{"code": str, "name": str}``.

    Errors: ``invalid_video_id``, ``video_not_found``,
    ``no_transcripts_available``, ``region_blocked``, ``rate_limited``,
    ``network_error``.
    """
    return await _run_or_tool_error(_list_available_transcripts_impl(params))


async def _list_available_transcripts_impl(params: _UrlOnlyInput) -> TranscriptListing:
    video_id = extract_video_id(params.url)
    return await _listing_engine.list_languages(video_id)


# ---------------------------------------------------------------------------
# search_in_transcript
# ---------------------------------------------------------------------------


class _SearchInTranscriptInput(BaseModel):
    """Input for ``search_in_transcript``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    url: str = Field(..., min_length=1, description="YouTube URL or 11-char ID.")
    query: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Substring to search for (case-insensitive).",
    )
    lang: str | None = Field(
        default="en",
        description="Preferred transcript language; same fallback rules as get_transcript.",
    )
    context_seconds: float = Field(
        default=10.0,
        ge=0.0,
        le=120.0,
        description="Seconds of context to include around each match (±this many).",
    )


@mcp.tool(
    name="search_in_transcript",
    annotations=ToolAnnotations(
        title="Search Inside YouTube Transcript",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
)
async def search_in_transcript(params: _SearchInTranscriptInput) -> SearchResults:
    """Find occurrences of a phrase inside a YouTube transcript.

    Returns hits in time order. Each hit includes a deep link of the form
    ``https://youtu.be/<id>?t=<seconds>`` that jumps the viewer straight to
    the timestamp of the match.

    Args:
        params (_SearchInTranscriptInput): URL/ID, query, optional lang and
            ``context_seconds`` (default 10s of context on either side).

    Returns:
        SearchResults: ``{video_id, query, hits, hit_count}`` where each hit
        is ``{timestamp, text_with_context, youtube_link}``.

    Errors: same set as ``get_transcript``.
    """
    return await _run_or_tool_error(_search_in_transcript_impl(params))


async def _search_in_transcript_impl(params: _SearchInTranscriptInput) -> SearchResults:
    video_id = extract_video_id(params.url)
    engine_result = await _orchestrator.fetch(video_id, params.lang)
    hits = _scan_segments(
        video_id,
        engine_result.segments,
        params.query,
        context_seconds=params.context_seconds,
    )
    return SearchResults(
        video_id=video_id,
        query=params.query,
        hits=hits,
        hit_count=len(hits),
    )


def _scan_segments(
    video_id: str,
    segments: list[Segment],
    query: str,
    *,
    context_seconds: float,
) -> list[SearchHit]:
    needle = query.lower()
    hits: list[SearchHit] = []
    for i, seg in enumerate(segments):
        if needle not in seg.text.lower():
            continue
        center = seg.start
        context_window = [
            other.text
            for other in segments
            if (other.start + other.duration) >= (center - context_seconds)
            and other.start <= (center + context_seconds)
        ]
        _ = i  # quiet linter; kept for future "by-index" context if we change strategy
        hits.append(
            SearchHit(
                timestamp=center,
                text_with_context=" ".join(t for t in context_window if t).strip(),
                youtube_link=f"https://youtu.be/{video_id}?t={int(center)}",
            )
        )
    return hits


# ---------------------------------------------------------------------------
# get_chapters
# ---------------------------------------------------------------------------


@mcp.tool(
    name="get_chapters",
    annotations=ToolAnnotations(
        title="Get YouTube Video Chapters",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
)
async def get_chapters(params: _UrlOnlyInput) -> ChaptersResult:
    """Return the chapter list for a YouTube video.

    Empty list if the video has no chapters defined.

    Args:
        params (_UrlOnlyInput): ``{ "url": "..." }``.

    Returns:
        ChaptersResult: ``{video_id, chapters: [{title, start_time, end_time}]}``.

    Errors: same as ``get_video_info``.
    """
    return await _run_or_tool_error(_get_chapters_impl(params))


async def _get_chapters_impl(params: _UrlOnlyInput) -> ChaptersResult:
    video_id = extract_video_id(params.url)
    info = await fetch_video_info(video_id)
    return ChaptersResult(video_id=video_id, chapters=info.chapters)


# ---------------------------------------------------------------------------
# Server entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Console-script entry point for ``youtube-mcp-server``."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    mcp.run()


if __name__ == "__main__":
    main()


__all__ = ["main", "mcp"]


# Implementation helpers exposed for the test suite.
_run_or_tool_error_for_tests: Callable[[Awaitable[T]], Awaitable[T]] = _run_or_tool_error
