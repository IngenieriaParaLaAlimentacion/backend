from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.mail import EmailErrorType


class SmtpCheckResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reachable: bool = Field(
        description="Whether the mail server answered and accepted the login."
    )
    checked_at: datetime
    error_type: EmailErrorType | None = Field(
        description="Kind of failure; None when the server is reachable."
    )


class EmailDeliveryStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    last_success_at: datetime | None = Field(
        description="When an email was last sent; None if none was sent yet."
    )
    last_failure_at: datetime | None = Field(
        description="When an email last failed; None if none failed yet."
    )
    last_failure_type: EmailErrorType | None = Field(
        description="Kind of the last failure."
    )


class EmailStatusResponse(BaseModel):
    """State of email delivery: configuration, live check and last deliveries."""

    model_config = ConfigDict(from_attributes=True)

    enabled: bool = Field(
        description="Whether email delivery is enabled by configuration."
    )
    check: SmtpCheckResponse | None = Field(
        description="Live check of the mail server; None when delivery is disabled."
    )
    last_delivery: EmailDeliveryStatusResponse
