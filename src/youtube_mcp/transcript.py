"""Dual-engine orchestrator.

Tries the primary engine first; on any failure, tries the fallback. If
both fail, raises :class:`~youtube_mcp.errors.AllEnginesFailed` with
per-engine details — the caller always learns *which* engine failed
with *which* error.

``InvalidVideoIdError`` always propagates immediately; it's a caller bug,
not a YouTube issue, and there's no point asking yt-dlp.
"""

from __future__ import annotations

import logging
from typing import Protocol

from .engines import EngineResult
from .engines.transcript_api import TranscriptApiEngine
from .engines.ytdlp import YtDlpEngine
from .errors import (
    AllEnginesFailed,
    EngineFailure,
    InvalidVideoIdError,
    YouTubeMcpError,
)

log = logging.getLogger(__name__)


class _Engine(Protocol):
    async def fetch(
        self,
        video_id: str,
        requested_lang: str | None,
    ) -> EngineResult: ...


class TranscriptOrchestrator:
    """Coordinate primary + fallback transcript engines.

    Engines are injected for testability — by default we use the real
    primary and fallback engines, but tests can swap in stubs.
    """

    def __init__(
        self,
        primary: _Engine | None = None,
        fallback: _Engine | None = None,
    ) -> None:
        self._primary: _Engine = primary or TranscriptApiEngine()
        self._fallback: _Engine = fallback or YtDlpEngine()

    async def fetch(
        self,
        video_id: str,
        requested_lang: str | None = None,
    ) -> EngineResult:
        failures: list[EngineFailure] = []

        for label, engine in (
            ("youtube-transcript-api", self._primary),
            ("yt-dlp", self._fallback),
        ):
            try:
                return await engine.fetch(video_id, requested_lang)
            except InvalidVideoIdError:
                raise
            except YouTubeMcpError as exc:
                log.info(
                    "Engine %s failed for %s: %s — trying next engine",
                    label,
                    video_id,
                    exc,
                )
                failures.append(
                    EngineFailure(
                        engine=label,  # type: ignore[arg-type]
                        error_type=exc.error_type,
                        message=str(exc),
                    )
                )
            except Exception as exc:  # noqa: BLE001 — defensive: classify anything else
                log.exception("Engine %s raised unexpected error for %s", label, video_id)
                failures.append(
                    EngineFailure(
                        engine=label,  # type: ignore[arg-type]
                        error_type="unexpected",
                        message=f"{type(exc).__name__}: {exc}",
                    )
                )

        raise AllEnginesFailed(video_id, failures)


__all__ = ["TranscriptOrchestrator"]
