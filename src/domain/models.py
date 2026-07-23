from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class MediaKind(StrEnum):
    PHOTO = "photo"
    VIDEO = "video"


@dataclass(frozen=True, slots=True)
class MediaFile:
    path: Path
    kind: MediaKind
    size: int
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True, slots=True)
class DownloadResult:
    media: tuple[MediaFile, ...]
    description: str | None = None
