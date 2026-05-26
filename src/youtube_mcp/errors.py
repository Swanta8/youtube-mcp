"""Typed errors raised by the youtube-mcp server.

The MCP layer maps each one to a structured response with an ``error_type``
field so the calling agent can branch on the failure mode instead of parsing
free-form strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


EngineName = Literal["youtube-transcript-api", "yt-dlp"]


class YouTubeMcpError(Exception):
    """Base class for every error this package raises."""

    error_type: str = "unknown"

    def to_dict(self) -> dict[str, object]:
        return {"error_type": self.error_type, "message": str(self)}


class InvalidVideoIdError(YouTubeMcpError, ValueError):
    """The input couldn't be resolved to a valid 11-char YouTube video ID."""

    error_type = "invalid_video_id"


class VideoNotFound(YouTubeMcpError):
    """Video is deleted, private, or simply doesn't exist."""

    error_type = "video_not_found"

    def __init__(self, video_id: str, reason: str | None = None) -> None:
        self.video_id = video_id
        self.reason = reason
        detail = f": {reason}" if reason else ""
        super().__init__(f"Video {video_id!r} not found{detail}")

    def to_dict(self) -> dict[str, object]:
        d = super().to_dict()
        d["video_id"] = self.video_id
        if self.reason:
            d["reason"] = self.reason
        return d


class NoTranscriptsAvailable(YouTubeMcpError):
    """Video exists but has zero captions in any language."""

    error_type = "no_transcripts_available"

    def __init__(
        self,
        video_id: str,
        available_languages: list[str] | None = None,
    ) -> None:
        self.video_id = video_id
        self.available_languages = available_languages or []
        if self.available_languages:
            super().__init__(
                f"Video {video_id!r} has no usable transcripts. "
                f"Available languages: {', '.join(self.available_languages)}"
            )
        else:
            super().__init__(f"Video {video_id!r} has no transcripts at all")

    def to_dict(self) -> dict[str, object]:
        d = super().to_dict()
        d["video_id"] = self.video_id
        d["available_languages"] = self.available_languages
        return d


class RegionBlocked(YouTubeMcpError):
    """YouTube refused the request from this region."""

    error_type = "region_blocked"

    def __init__(self, video_id: str, region: str | None = None) -> None:
        self.video_id = video_id
        self.region = region
        detail = f" from region {region!r}" if region else ""
        super().__init__(f"Video {video_id!r} is blocked{detail}")

    def to_dict(self) -> dict[str, object]:
        d = super().to_dict()
        d["video_id"] = self.video_id
        if self.region:
            d["region"] = self.region
        return d


class RateLimited(YouTubeMcpError):
    """YouTube rate-limited us (HTTP 429 or equivalent)."""

    error_type = "rate_limited"

    def __init__(self, retry_after_seconds: int | None = None) -> None:
        self.retry_after_seconds = retry_after_seconds
        detail = f" Retry after ~{retry_after_seconds}s." if retry_after_seconds else ""
        super().__init__(f"YouTube rate-limited the request.{detail}")

    def to_dict(self) -> dict[str, object]:
        d = super().to_dict()
        if self.retry_after_seconds is not None:
            d["retry_after_seconds"] = self.retry_after_seconds
        return d


class NetworkError(YouTubeMcpError):
    """Transport-level failure (DNS, timeout, connection reset)."""

    error_type = "network_error"


@dataclass(frozen=True)
class EngineFailure:
    """One engine's reason for giving up. Carried by ``AllEnginesFailed``."""

    engine: EngineName
    error_type: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "engine": self.engine,
            "error_type": self.error_type,
            "message": self.message,
        }


class AllEnginesFailed(YouTubeMcpError):
    """Every transcript engine attempted to handle the request and failed.

    Carries per-engine details so the caller knows *which* engine failed and
    *why* — never a silent empty result.
    """

    error_type = "all_engines_failed"

    def __init__(self, video_id: str, failures: list[EngineFailure]) -> None:
        self.video_id = video_id
        self.failures: list[EngineFailure] = list(failures)
        summary = "; ".join(
            f"{f.engine}: {f.error_type} ({f.message})" for f in self.failures
        )
        super().__init__(
            f"All transcript engines failed for {video_id!r}. {summary}"
        )

    def to_dict(self) -> dict[str, object]:
        d = super().to_dict()
        d["video_id"] = self.video_id
        d["failures"] = [f.to_dict() for f in self.failures]
        return d


__all__ = [
    "AllEnginesFailed",
    "EngineFailure",
    "EngineName",
    "InvalidVideoIdError",
    "NetworkError",
    "NoTranscriptsAvailable",
    "RateLimited",
    "RegionBlocked",
    "VideoNotFound",
    "YouTubeMcpError",
]


# Silence unused-import warnings for the dataclass field import.
_ = field
