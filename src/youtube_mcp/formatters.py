"""Format a list of :class:`Segment` instances into the four output formats.

Outputs:
- ``plain``: just the text, one segment per line, no timestamps.
- ``paragraphs``: text grouped by timing gaps into readable paragraphs.
- ``srt``: SubRip format with ``HH:MM:SS,mmm`` timestamps.
- ``vtt``: WebVTT format with ``HH:MM:SS.mmm`` timestamps.
"""

from __future__ import annotations

from typing import Literal

from .models import Segment

TranscriptFormat = Literal["plain", "paragraphs", "srt", "vtt"]

DEFAULT_PARAGRAPH_GAP_SECONDS = 2.5


def format_transcript(
    segments: list[Segment],
    fmt: TranscriptFormat,
    *,
    paragraph_gap_seconds: float = DEFAULT_PARAGRAPH_GAP_SECONDS,
) -> str:
    """Dispatch to the right formatter."""
    if fmt == "plain":
        return format_plain(segments)
    if fmt == "paragraphs":
        return format_paragraphs(segments, gap_seconds=paragraph_gap_seconds)
    if fmt == "srt":
        return format_srt(segments)
    if fmt == "vtt":
        return format_vtt(segments)
    raise ValueError(f"Unknown format: {fmt!r}")


def format_plain(segments: list[Segment]) -> str:
    """One line per segment, no timestamps. Trailing newline omitted."""
    return "\n".join(s.text for s in segments if s.text)


def format_paragraphs(
    segments: list[Segment],
    *,
    gap_seconds: float = DEFAULT_PARAGRAPH_GAP_SECONDS,
) -> str:
    """Group consecutive segments into paragraphs by gap heuristic.

    A new paragraph starts when the gap between this segment's start and the
    previous segment's end exceeds ``gap_seconds``. This produces readable
    blocks for long-form videos where sentences naturally cluster.
    """
    if not segments:
        return ""

    paragraphs: list[list[str]] = []
    current: list[str] = []
    prev_end = 0.0

    for seg in segments:
        if not seg.text:
            continue
        if current and (seg.start - prev_end) > gap_seconds:
            paragraphs.append(current)
            current = []
        current.append(seg.text)
        prev_end = seg.start + seg.duration

    if current:
        paragraphs.append(current)

    return "\n\n".join(" ".join(p) for p in paragraphs)


def format_srt(segments: list[Segment]) -> str:
    """SubRip (``.srt``) — 1-indexed, ``HH:MM:SS,mmm --> HH:MM:SS,mmm``."""
    out: list[str] = []
    for i, seg in enumerate(segments, start=1):
        if not seg.text:
            continue
        start = _format_timestamp(seg.start, separator=",")
        end = _format_timestamp(seg.start + seg.duration, separator=",")
        out.append(f"{i}\n{start} --> {end}\n{seg.text}\n")
    return "\n".join(out)


def format_vtt(segments: list[Segment]) -> str:
    """WebVTT (``.vtt``) — header + ``HH:MM:SS.mmm --> HH:MM:SS.mmm``."""
    lines = ["WEBVTT", ""]
    for seg in segments:
        if not seg.text:
            continue
        start = _format_timestamp(seg.start, separator=".")
        end = _format_timestamp(seg.start + seg.duration, separator=".")
        lines.append(f"{start} --> {end}")
        lines.append(seg.text)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _format_timestamp(seconds: float, *, separator: str) -> str:
    """``HH:MM:SS<sep>mmm`` where ``<sep>`` is ``,`` (SRT) or ``.`` (VTT)."""
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{ms:03d}"


__all__ = [
    "DEFAULT_PARAGRAPH_GAP_SECONDS",
    "TranscriptFormat",
    "format_paragraphs",
    "format_plain",
    "format_srt",
    "format_transcript",
    "format_vtt",
]
