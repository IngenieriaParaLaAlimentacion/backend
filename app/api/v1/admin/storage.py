from fastapi import APIRouter, Depends, status

from app.api.v1.params import AUTH_RESPONSES, PhotoCleanupQuery
from app.core.dependencies import get_storage_admin_service, require_admin
from app.domain.user import UserActor
from app.schemas.platform.storage_schema import (
    CleanupPreviewResponse,
    CleanupResponse,
    PhotoCleanupRequest,
    StorageUsageResponse,
)
from app.services.storage_admin_service import StorageAdminService

router = APIRouter()

_STORAGE_UNAVAILABLE = {
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Storage is not reachable"}
}


@router.get(
    "/storage",
    response_model=StorageUsageResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the storage usage",
    description="Returns how many receipt photos the bucket holds and how much "
    "space they take, in total and per establishment (largest first), together "
    "with the configured storage limit. Accessible by admins only.",
    responses={**AUTH_RESPONSES, **_STORAGE_UNAVAILABLE},
)
async def get_storage_usage(
    _admin: UserActor = Depends(require_admin),
    service: StorageAdminService = Depends(get_storage_admin_service),
) -> StorageUsageResponse:
    return StorageUsageResponse.model_validate(await service.get_usage())


@router.get(
    "/storage/cleanup-preview",
    response_model=CleanupPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Preview a storage cleanup",
    description="Returns how many receipt photos, and how many bytes, a cleanup "
    "with the same filter would delete. Nothing is deleted. Accessible by admins "
    "only.",
    responses={**AUTH_RESPONSES, **_STORAGE_UNAVAILABLE},
)
async def preview_storage_cleanup(
    query: PhotoCleanupQuery = Depends(),
    _admin: UserActor = Depends(require_admin),
    service: StorageAdminService = Depends(get_storage_admin_service),
) -> CleanupPreviewResponse:
    result = await service.preview_cleanup(query.to_domain())
    return CleanupPreviewResponse.model_validate(result)


@router.post(
    "/storage/cleanup",
    response_model=CleanupResponse,
    status_code=status.HTTP_200_OK,
    summary="Clean up storage",
    description="Deletes from the bucket the receipt photos the filter covers. "
    "Their food intakes are kept, with no photo. Admins must give at least one "
    "filter; only the superadmin may give none, which deletes every photo.",
    responses={
        **AUTH_RESPONSES,
        status.HTTP_403_FORBIDDEN: {
            "description": "Insufficient permissions, or a cleanup with no filter "
            "by someone other than the superadmin"
        },
        **_STORAGE_UNAVAILABLE,
    },
)
async def clean_up_storage(
    body: PhotoCleanupRequest,
    admin: UserActor = Depends(require_admin),
    service: StorageAdminService = Depends(get_storage_admin_service),
) -> CleanupResponse:
    """Delete the photos the filter covers.

    Raises:
        RoleNotAllowedError: a cleanup with no filter by someone other than the
            superadmin.
        StorageUnavailableError: storage could not be listed or reached.
    """
    result = await service.cleanup(body.to_domain(), admin)
    return CleanupResponse.model_validate(result)
