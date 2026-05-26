"""SponsorBlock client + segment filter.

SponsorBlock (https://sponsor.ajay.app) is a community-maintained database of
sponsorship, intro, outro, and self-promo timestamps inside YouTube videos.
We hit its public API (no key required) and drop our transcript segments
whose time range overlaps with any flagged segment.

Graceful degradation is non-negotiable: SponsorBlock outages must never block
``get_transcript``. The caller's ``try/except`` catches anything we raise.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .models import Segment

log = logging.getLogger(__name__)

SPONSORBLOCK_API = "https://sponsor.ajay.app/api/skipSegments"
_DEFAULT_CATEGORIES = ("sponsor", "selfpromo", "intro", "outro", "interaction", "preview")
_HTTP_TIMEOUT = 8.0  # SponsorBlock should be quick; cap to avoid stalling get_transcript


async def fetch_skip_segments(
    video_id: str,
    *,
    categories: tuple[str, ...] = _DEFAULT_CATEGORIES,
    http_client: httpx.AsyncClient | None = None,
) -> list[tuple[float, float]]:
    """Return a list of ``(start_seconds, end_seconds)`` ranges to skip.

    Returns an empty list when the video has no flagged segments or the API
    returns 404 (a normal "no data" response, not an error).
    """
    params: list[tuple[str, str | int | float | bool | None]] = [("videoID", video_id)]
    params.extend(("category", c) for c in categories)

    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=_HTTP_TIMEOUT)
    try:
        resp = await client.get(SPONSORBLOCK_API, params=params)
    finally:
        if own_client:
            await client.aclose()

    if resp.status_code == 404:
        return []  # SponsorBlock convention: 404 = "no segments for this video"
    resp.raise_for_status()

    data: Any = resp.json()
    out: list[tuple[float, float]] = []
    if not isinstance(data, list):
        return out
    for entry in data:
        if not isinstance(entry, dict):
            continue
        segment = entry.get("segment")
        if not isinstance(segment, list) or len(segment) != 2:
            continue
        try:
            start, end = float(segment[0]), float(segment[1])
        except (TypeError, ValueError):
            continue
        if end > start:
            out.append((start, end))
    out.sort()
    return out


async def filter_segments(
    video_id: str,
    segments: list[Segment],
    *,
    categories: tuple[str, ...] = _DEFAULT_CATEGORIES,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[list[Segment], int]:
    """Drop transcript segments that overlap any SponsorBlock skip range.

    Returns ``(filtered_segments, count_removed)``. The count makes it easy
    for ``get_transcript`` to report what happened in the response model.
    """
    try:
        skip_ranges = await fetch_skip_segments(
            video_id, categories=categories, http_client=http_client
        )
    except Exception as exc:  # noqa: BLE001 — never let SponsorBlock break the caller
        log.info("SponsorBlock fetch failed for %s: %s", video_id, exc)
        return segments, 0

    if not skip_ranges:
        return segments, 0

    kept: list[Segment] = []
    removed = 0
    for seg in segments:
        seg_start, seg_end = seg.start, seg.start + seg.duration
        if any(_overlaps(seg_start, seg_end, skip_start, skip_end) for skip_start, skip_end in skip_ranges):
            removed += 1
            continue
        kept.append(seg)
    return kept, removed


def _overlaps(a_start: float, a_end: float, b_start: float, b_end: float) -> bool:
    """Half-open overlap: ``[a_start, a_end) ∩ [b_start, b_end)`` non-empty."""
    return a_start < b_end and b_start < a_end


__all__ = ["fetch_skip_segments", "filter_segments", "SPONSORBLOCK_API"]
