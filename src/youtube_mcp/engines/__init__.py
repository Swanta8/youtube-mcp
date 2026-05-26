"""Transcript engines + a shared internal result type.

Two engines live behind this package: ``transcript_api`` (primary, fast) and
``ytdlp`` (fallback, robust). Both return the same :class:`EngineResult`
shape so the orchestrator can swap them transparently.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..errors import EngineName

if TYPE_CHECKING:
    from ..models import Segment


@dataclass(frozen=True)
class EngineResult:
    """The normalized output every engine produces.

    The orchestrator merges this with separately-fetched metadata
    (title, channel, duration) to build :class:`~youtube_mcp.models.TranscriptResult`.
    """

    engine: EngineName
    video_id: str
    returned_lang: str
    """BCP-47-ish code of the language that was actually returned."""

    is_auto_generated: bool
    """True if the source captions are YouTube auto-generated, not human-authored."""

    was_fallback: bool
    """True when we couldn't honour the caller's requested language and returned
    a different one instead. Auto-translation does **not** count as fallback —
    the caller still got the language they asked for."""

    was_auto_translated: bool
    """True when YouTube's auto-translation produced ``returned_lang``."""

    segments: list["Segment"] = field(default_factory=list)
    """Timestamped caption segments, in time order."""


__all__ = ["EngineResult"]
