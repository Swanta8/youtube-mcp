"""Pydantic response models for every MCP tool this server exposes.

Every tool returns a model from this file. No raw strings, no untyped dicts —
the agent always gets a structured shape it can rely on, and we always know
which engine produced which field.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EngineUsed = Literal["youtube-transcript-api", "yt-dlp"]
TranscriptFormat = Literal["plain", "paragraphs", "srt", "vtt"]


class _Strict(BaseModel):
    """Base with strict validation defaults for every response model."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )


class Segment(_Strict):
    """One timestamped caption line."""

    text: str = Field(..., description="Caption text for this segment")
    start: float = Field(..., ge=0, description="Start offset from video start, in seconds")
    duration: float = Field(..., ge=0, description="Duration of this segment in seconds")


class LanguageEntry(_Strict):
    """A language available on a video."""

    code: str = Field(..., description="BCP-47-ish language code, e.g. 'en', 'nl', 'pt-BR'")
    name: str = Field(..., description="Human-readable language name, e.g. 'English'")


class Chapter(_Strict):
    """A YouTube-defined chapter inside a video."""

    title: str = Field(..., description="Chapter title")
    start_time: float = Field(..., ge=0, description="Chapter start, in seconds")
    end_time: float | None = Field(
        default=None,
        ge=0,
        description="Chapter end, in seconds (None for the final chapter when unknown)",
    )


class TranscriptResult(_Strict):
    """The structured response from ``get_transcript``."""

    video_id: str = Field(..., description="11-character YouTube video ID")
    title: str = Field(..., description="Video title")
    channel: str = Field(..., description="Channel name (uploader)")
    duration_seconds: int = Field(..., ge=0, description="Video duration in whole seconds")

    requested_lang: str | None = Field(
        default=None,
        description="Language the caller asked for (None if no preference was passed)",
    )
    returned_lang: str = Field(
        ...,
        description="Language code of the transcript actually returned",
    )
    was_fallback: bool = Field(
        ...,
        description=(
            "True when the requested language wasn't directly available and we "
            "fell back to another language (either via YouTube auto-translation "
            "or by returning the video's default language)."
        ),
    )
    was_auto_generated: bool = Field(
        ...,
        description="True if the returned transcript is auto-generated, not manually authored",
    )
    was_auto_translated: bool = Field(
        default=False,
        description="True if returned_lang was produced by YouTube's auto-translation",
    )

    engine_used: EngineUsed = Field(
        ...,
        description="Which extractor produced this transcript",
    )

    format: TranscriptFormat = Field(
        default="plain",
        description="Format of the `text` field",
    )
    char_count: int = Field(..., ge=0, description="Length of `text` in characters")
    segment_count: int = Field(..., ge=0, description="Number of timestamped segments")

    text: str = Field(..., description="The transcript text, formatted per `format`")
    segments: list[Segment] | None = Field(
        default=None,
        description="Per-segment data when include_timestamps=True, else None",
    )

    sponsorblock_filtered: bool = Field(
        default=False,
        description="True when SponsorBlock removed at least one sponsor/intro/outro segment",
    )
    sponsorblock_segments_removed: int = Field(
        default=0,
        ge=0,
        description="Count of original segments dropped by SponsorBlock filtering",
    )


class TranscriptListing(_Strict):
    """The structured response from ``list_available_transcripts``."""

    video_id: str = Field(..., description="11-character YouTube video ID")
    manual: list[LanguageEntry] = Field(
        default_factory=list,
        description="Languages with human-authored captions",
    )
    auto_generated: list[LanguageEntry] = Field(
        default_factory=list,
        description="Languages with YouTube auto-generated captions",
    )
    translatable_to: list[LanguageEntry] = Field(
        default_factory=list,
        description="Languages YouTube can auto-translate the captions into",
    )


class VideoInfo(_Strict):
    """The structured response from ``get_video_info``."""

    video_id: str = Field(..., description="11-character YouTube video ID")
    title: str = Field(..., description="Video title")
    channel: str = Field(..., description="Channel name (uploader)")
    channel_id: str = Field(..., description="Channel ID (UC...)")
    duration_seconds: int = Field(..., ge=0, description="Video duration in whole seconds")
    upload_date: str | None = Field(
        default=None,
        description="Upload date in ISO format (YYYY-MM-DD) when known",
    )
    view_count: int | None = Field(
        default=None, ge=0, description="View count when reported by YouTube"
    )
    description: str = Field(default="", description="Full video description")
    chapters: list[Chapter] = Field(
        default_factory=list, description="Video chapters (empty if not chaptered)"
    )
    transcripts_manual: list[LanguageEntry] = Field(
        default_factory=list, description="Languages with manual captions"
    )
    transcripts_auto_generated: list[LanguageEntry] = Field(
        default_factory=list, description="Languages with auto-generated captions"
    )


class SearchHit(_Strict):
    """One match returned by ``search_in_transcript``."""

    timestamp: float = Field(..., ge=0, description="Timestamp of the match in seconds")
    text_with_context: str = Field(
        ..., description="Matched line plus surrounding context"
    )
    youtube_link: str = Field(
        ..., description="Deep link of the form https://youtu.be/<id>?t=<seconds>"
    )


class SearchResults(_Strict):
    """The structured response from ``search_in_transcript``."""

    video_id: str = Field(..., description="11-character YouTube video ID")
    query: str = Field(..., description="The search query the caller used")
    hits: list[SearchHit] = Field(default_factory=list, description="Matches in time order")
    hit_count: int = Field(..., ge=0, description="Number of hits returned")


class ChaptersResult(_Strict):
    """The structured response from ``get_chapters``."""

    video_id: str = Field(..., description="11-character YouTube video ID")
    chapters: list[Chapter] = Field(default_factory=list, description="Chapters in time order")


__all__ = [
    "Chapter",
    "ChaptersResult",
    "EngineUsed",
    "LanguageEntry",
    "SearchHit",
    "SearchResults",
    "Segment",
    "TranscriptFormat",
    "TranscriptListing",
    "TranscriptResult",
    "VideoInfo",
]
