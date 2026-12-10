from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.storage import PhotoCleanupFilter


class PhotoCleanupRequest(BaseModel):
    """Which receipt photos to delete: those a filter covers, or every photo with
    ``all`` set. Exactly one of the two is required, and unknown fields are
    rejected."""

    # A misspelled filter must not be dropped silently: the cleanup would then
    # cover every photo.
    model_config = ConfigDict(extra="forbid")

    uploaded_before: date | None = Field(
        default=None,
        description="Only photos uploaded before this day (Argentina time).",
    )
    establishment_id: UUID | None = Field(
        default=None, description="Only photos of this establishment."
    )
    all: bool = Field(
        default=False,
        description="Delete every photo. Not allowed together with a filter.",
    )

    @model_validator(mode="after")
    def filter_or_all(self) -> "PhotoCleanupRequest":
        has_filter = (
            self.uploaded_before is not None or self.establishment_id is not None
        )
        if has_filter and self.all:
            raise ValueError("Send either a filter or all, not both.")
        if not has_filter and not self.all:
            raise ValueError("Send a filter, or all set to true to delete every photo.")
        return self

    def to_domain(self) -> PhotoCleanupFilter:
        return PhotoCleanupFilter(
            uploaded_before=self.uploaded_before,
            establishment_id=self.establishment_id,
        )


class EstablishmentStorageUsageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    establishment_id: UUID | None = Field(
        description="None for photos stored under no establishment."
    )
    name: str | None = Field(description="None when the establishment was deleted.")
    photos: int
    bytes: int


class StorageUsageResponse(BaseModel):
    """Receipt photos in storage, in total and per establishment (largest first),
    against the storage limit."""

    model_config = ConfigDict(from_attributes=True)

    photos: int
    bytes: int
    limit_bytes: int = Field(description="Size of the storage plan, in bytes.")
    by_establishment: list[EstablishmentStorageUsageResponse]


class CleanupPreviewResponse(BaseModel):
    """What a cleanup with the same filter would delete."""

    model_config = ConfigDict(from_attributes=True)

    photos: int
    bytes: int


class CleanupResponse(BaseModel):
    """What a cleanup deleted."""

    model_config = ConfigDict(from_attributes=True)

    photos: int = Field(description="Photos deleted.")
    bytes: int = Field(description="Bytes freed.")
    failed: int = Field(
        description="Photos that could not be deleted; a new cleanup with the same "
        "filter retries them."
    )
