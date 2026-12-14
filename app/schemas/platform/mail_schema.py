from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.mail import EmailErrorType


class SmtpCheckResponse(BaseModel):
    """Result of connecting and logging in to the mail server, without sending."""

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
    """State of email delivery: configuration and last deliveries."""

    model_config = ConfigDict(from_attributes=True)

    enabled: bool = Field(
        description="Whether email delivery is enabled by configuration."
    )
    last_delivery: EmailDeliveryStatusResponse
