from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.storage import PhotoCleanupFilter


class PhotoCleanupRequest(BaseModel):
    """Which receipt photos to delete. With no filter, every photo is deleted,
    which only the superadmin may do."""

    uploaded_before: date | None = Field(
        default=None,
        description="Only photos uploaded before this day (Argentina time).",
    )
    establishment_id: UUID | None = Field(
        default=None, description="Only photos of this establishment."
    )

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
