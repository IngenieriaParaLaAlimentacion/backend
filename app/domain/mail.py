from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class EmailErrorType(StrEnum):
    """Kind of failure when reaching the mail server."""

    AUTHENTICATION = "authentication"
    TIMEOUT = "timeout"
    REJECTED = "rejected"
    CONNECTION = "connection"
    OTHER = "other"


@dataclass(frozen=True)
class EmailDeliveryStatus:
    """Outcome of the most recent email deliveries.

    A success leaves the last failure in place, and a failure leaves the last
    success.
    """

    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_failure_type: EmailErrorType | None = None


@dataclass(frozen=True)
class SmtpCheck:
    """Result of connecting and logging in to the mail server, without sending."""

    reachable: bool
    checked_at: datetime
    error_type: EmailErrorType | None = None


@dataclass(frozen=True)
class EmailStatus:
    """State of email delivery for the admin panel."""

    enabled: bool
    last_delivery: EmailDeliveryStatus
