from fastapi import APIRouter, Depends, status

from app.api.v1.params import AUTH_RESPONSES
from app.core.dependencies import get_platform_admin_service, require_admin
from app.domain.user import UserActor
from app.schemas.platform.mail_schema import EmailStatusResponse, SmtpCheckResponse
from app.services.platform_admin_service import PlatformAdminService

router = APIRouter()


@router.get(
    "/mail",
    response_model=EmailStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get the email delivery status",
    description="Returns whether email delivery is enabled by configuration and "
    "when the last email was sent and last failed, with the kind of failure. The "
    "mail server is not contacted: use `POST /admin/mail/check` for that. "
    "Accessible by admins only.",
    responses=AUTH_RESPONSES,
)
async def get_email_status(
    _admin: UserActor = Depends(require_admin),
    service: PlatformAdminService = Depends(get_platform_admin_service),
) -> EmailStatusResponse:
    return EmailStatusResponse.model_validate(await service.get_email_status())


@router.post(
    "/mail/check",
    response_model=SmtpCheckResponse,
    status_code=status.HTTP_200_OK,
    summary="Check the mail server",
    description="Connects and logs in to the mail server with the delivery "
    "settings, without sending anything, and reports whether it answered (this can "
    "take up to 10 seconds). A server that does not answer is reported in the "
    "body, not as an error. Accessible by admins only.",
    responses={
        **AUTH_RESPONSES,
        status.HTTP_409_CONFLICT: {
            "description": "Email delivery is disabled by configuration"
        },
    },
)
async def check_mail_server(
    _admin: UserActor = Depends(require_admin),
    service: PlatformAdminService = Depends(get_platform_admin_service),
) -> SmtpCheckResponse:
    """Check the mail server.

    Raises:
        MailDisabledError: email delivery is disabled by configuration.
    """
    return SmtpCheckResponse.model_validate(await service.check_mail_server())
