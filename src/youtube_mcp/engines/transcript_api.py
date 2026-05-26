"""Primary transcript engine: jdepoix's ``youtube-transcript-api``.

This engine handles roughly 90% of cases (fast, no subprocess) but doesn't
cover age-restricted videos, certain regional blocks, or videos that require
a po-token. Those cases fall through to the yt-dlp engine.

Language selection follows the spec exactly:

1. Direct hit, manual captions preferred over auto-generated.
2. Auto-translation if YouTube offers it for the requested language.
3. Default-language fallback with ``was_fallback=True``.
4. ``NoTranscriptsAvailable`` only when the video genuinely has nothing.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Literal

from youtube_transcript_api import (
    AgeRestricted,
    CouldNotRetrieveTranscript,
    IpBlocked,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    YouTubeTranscriptApi,
)

from ..errors import (
    NetworkError,
    NoTranscriptsAvailable,
    RateLimited,
    RegionBlocked,
    VideoNotFound,
    YouTubeMcpError,
)
from ..models import LanguageEntry, Segment, TranscriptListing
from . import EngineResult

if TYPE_CHECKING:
    from youtube_transcript_api import Transcript, TranscriptList

ENGINE_NAME: Literal["youtube-transcript-api"] = "youtube-transcript-api"


class TranscriptApiEngine:
    """Sync ``youtube-transcript-api`` wrapped in async-friendly methods."""

    def __init__(self) -> None:
        self._api = YouTubeTranscriptApi()

    async def fetch(
        self,
        video_id: str,
        requested_lang: str | None,
    ) -> EngineResult:
        """Fetch a transcript for ``video_id``.

        Raises one of the typed errors from :mod:`youtube_mcp.errors`
        — never a generic Exception, never a silent empty result.
        """
        return await asyncio.to_thread(self._fetch_sync, video_id, requested_lang)

    def _fetch_sync(
        self,
        video_id: str,
        requested_lang: str | None,
    ) -> EngineResult:
        try:
            transcript_list = self._api.list(video_id)
        except Exception as e:
            raise self._map_exception(video_id, e) from e

        transcript, was_fallback, was_auto_translated = _select_transcript(
            video_id, transcript_list, requested_lang
        )

        try:
            fetched = transcript.fetch()
        except Exception as e:
            raise self._map_exception(video_id, e) from e

        segments = [
            Segment(text=s.text, start=float(s.start), duration=float(s.duration))
            for s in fetched.snippets
        ]

        return EngineResult(
            engine=ENGINE_NAME,
            video_id=video_id,
            returned_lang=fetched.language_code,
            is_auto_generated=bool(fetched.is_generated),
            was_fallback=was_fallback,
            was_auto_translated=was_auto_translated,
            segments=segments,
        )

    async def list_languages(self, video_id: str) -> TranscriptListing:
        """Return the three language buckets the spec asks for.

        Manual = human-authored, auto_generated = YouTube ASR, translatable_to
        = the union of every ``translation_language`` reported across the
        available transcripts.
        """
        return await asyncio.to_thread(self._list_languages_sync, video_id)

    def _list_languages_sync(self, video_id: str) -> TranscriptListing:
        try:
            transcript_list = self._api.list(video_id)
        except Exception as e:
            raise self._map_exception(video_id, e) from e

        manual: list[LanguageEntry] = []
        auto: list[LanguageEntry] = []
        translatable: dict[str, str] = {}

        for t in transcript_list:
            entry = LanguageEntry(code=t.language_code, name=t.language)
            (auto if t.is_generated else manual).append(entry)
            if t.is_translatable:
                for tl in t.translation_languages:
                    translatable.setdefault(tl.language_code, tl.language)

        manual.sort(key=lambda e: e.code)
        auto.sort(key=lambda e: e.code)
        translatable_list = [
            LanguageEntry(code=c, name=n) for c, n in sorted(translatable.items())
        ]

        return TranscriptListing(
            video_id=video_id,
            manual=manual,
            auto_generated=auto,
            translatable_to=translatable_list,
        )

    @staticmethod
    def _map_exception(video_id: str, exc: BaseException) -> YouTubeMcpError:
        """Translate jdepoix exceptions into our typed errors.

        The library's exception hierarchy is a moving target; we match by
        ``isinstance`` (broad → narrow) and keep an open-world fallback so
        new exception types don't crash the server.
        """
        if isinstance(exc, YouTubeMcpError):
            return exc
        if isinstance(exc, TranscriptsDisabled):
            return NoTranscriptsAvailable(video_id)
        if isinstance(exc, VideoUnavailable):
            return VideoNotFound(video_id, reason="VideoUnavailable")
        if isinstance(exc, AgeRestricted):
            return RegionBlocked(video_id, region="age-restricted")
        if isinstance(exc, (IpBlocked, RequestBlocked)):
            # The library uses RequestBlocked / IpBlocked for both 429 and
            # outright bot blocks. Surface as rate-limited so the agent can
            # retry intelligently.
            return RateLimited()
        if isinstance(exc, PoTokenRequired):
            return RegionBlocked(video_id, region="po-token-required")
        if isinstance(exc, NoTranscriptFound):
            return NoTranscriptsAvailable(video_id)
        if isinstance(exc, CouldNotRetrieveTranscript):
            return NetworkError(str(exc) or "transcript retrieval failed")
        return NetworkError(f"{type(exc).__name__}: {exc}")


def _select_transcript(
    video_id: str,
    transcript_list: "TranscriptList",
    requested_lang: str | None,
) -> tuple["Transcript", bool, bool]:
    """Apply the four-step language selection rules from the spec.

    Returns ``(transcript, was_fallback, was_auto_translated)``.
    """
    all_transcripts = list(transcript_list)
    if not all_transcripts:
        raise NoTranscriptsAvailable(video_id)

    if requested_lang:
        # 1. Direct manual
        for t in all_transcripts:
            if t.language_code == requested_lang and not t.is_generated:
                return t, False, False

        # 2. Direct auto-generated
        for t in all_transcripts:
            if t.language_code == requested_lang and t.is_generated:
                return t, False, False

        # 3. Auto-translation when YouTube offers it
        for t in all_transcripts:
            if t.is_translatable and any(
                tl.language_code == requested_lang for tl in t.translation_languages
            ):
                return t.translate(requested_lang), False, True

        # 4. Default-language fallback (caller asked for X, we return Y)
        fallback = _pick_best_available(all_transcripts)
        if fallback is None:
            raise NoTranscriptsAvailable(
                video_id,
                available_languages=[t.language_code for t in all_transcripts],
            )
        return fallback, True, False

    # No language preference: prefer manual, then auto-generated.
    best = _pick_best_available(all_transcripts)
    if best is None:
        raise NoTranscriptsAvailable(video_id)
    return best, False, False


def _pick_best_available(transcripts: list["Transcript"]) -> "Transcript | None":
    for t in transcripts:
        if not t.is_generated:
            return t
    for t in transcripts:
        if t.is_generated:
            return t
    return None


__all__ = ["ENGINE_NAME", "TranscriptApiEngine"]
