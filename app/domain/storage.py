from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID


@dataclass(frozen=True)
class StoredObject:
    """An object in external storage, as the storage lists it."""

    key: str
    size: int
    last_modified: datetime


@dataclass(frozen=True)
class EstablishmentStorageUsage:
    """Receipt photos of one establishment.

    ``establishment_id`` and ``name`` are None for photos whose key names no
    establishment, and ``name`` alone for an establishment that was deleted.
    """

    establishment_id: UUID | None
    name: str | None
    photos: int
    bytes: int


@dataclass(frozen=True)
class StorageUsage:
    """Receipt photos in storage, against the storage limit."""

    photos: int
    bytes: int
    limit_bytes: int
    by_establishment: list[EstablishmentStorageUsage]


@dataclass(frozen=True)
class PhotoCleanupFilter:
    """Which receipt photos a cleanup covers. With no filter, it covers all."""

    uploaded_before: date | None = None
    establishment_id: UUID | None = None

    @property
    def is_total(self) -> bool:
        """Whether the cleanup covers every photo in storage."""
        return self.uploaded_before is None and self.establishment_id is None


@dataclass(frozen=True)
class CleanupResult:
    """Photos and bytes a cleanup covers; ``failed`` photos could not be deleted."""

    photos: int
    bytes: int
    failed: int = 0
