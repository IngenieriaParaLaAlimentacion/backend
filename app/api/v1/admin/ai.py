from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.api.v1.params import AUTH_RESPONSES, ESTABLISHMENT_NOT_FOUND_RESPONSES
from app.core.dependencies import (
    get_platform_admin_service,
    require_admin,
    require_superadmin,
)
from app.domain.user import UserActor
from app.schemas.platform.ai_settings_schema import (
    AiStatusResponse,
    AiSwitchRequest,
    EstablishmentAiResponse,
)
from app.services.platform_admin_service import PlatformAdminService

router = APIRouter()


@router.get(
    "/ai",
    response_model=AiStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the AI switches",
    description="Returns whether AI is on for the whole platform and which "
    "establishments have it turned off. Accessible by admins only.",
    responses=AUTH_RESPONSES,
)
async def get_ai_status(
    _admin: UserActor = Depends(require_admin),
    service: PlatformAdminService = Depends(get_platform_admin_service),
) -> AiStatusResponse:
    return AiStatusResponse.model_validate(await service.get_ai_status())


@router.put(
    "/ai",
    response_model=AiStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Turn AI on or off for the whole platform",
    description="Turns the AI features (receipt photo, recipe proposals and the "
    "monthly nutrition report summary) on or off for every establishment. The "
    "change applies to the next request. Accessible by the superadmin only.",
    responses=AUTH_RESPONSES,
)
async def set_global_ai(
    body: AiSwitchRequest,
    superadmin: UserActor = Depends(require_superadmin),
    service: PlatformAdminService = Depends(get_platform_admin_service),
) -> AiStatusResponse:
    result = await service.set_global_ai(body.enabled, superadmin)
    return AiStatusResponse.model_validate(result)


@router.put(
    "/establishments/{establishment_id}/ai",
    response_model=EstablishmentAiResponse,
    status_code=status.HTTP_200_OK,
    summary="Turn AI on or off for one establishment",
    description="Turns the AI features on or off for one establishment. AI runs "
    "only when it is on both for the platform and for the establishment. The "
    "change applies to the next request. Accessible by admins only.",
    responses={**AUTH_RESPONSES, **ESTABLISHMENT_NOT_FOUND_RESPONSES},
)
async def set_establishment_ai(
    establishment_id: UUID,
    body: AiSwitchRequest,
    _admin: UserActor = Depends(require_admin),
    service: PlatformAdminService = Depends(get_platform_admin_service),
) -> EstablishmentAiResponse:
    """Turn AI on or off for the establishment.

    Raises:
        EstablishmentNotFoundError: If no establishment with establishment_id
            exists.
    """
    enabled = await service.set_establishment_ai(establishment_id, body.enabled)
    return EstablishmentAiResponse(establishment_id=establishment_id, enabled=enabled)
