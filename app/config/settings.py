import enum
from typing import Optional

from limits import parse as parse_limit
from pydantic import (
    AnyUrl,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.user import UserRole


class LogLevel(str, enum.Enum):
    """Possible log levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    FATAL = "FATAL"


class Settings(BaseSettings):
    """Application settings loaded from environment variables or a .env file."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )
    # Server
    host: str = "0.0.0.0"
    port: int = 8080
    environment: str = "development"
    log_level: str = LogLevel.INFO
    service_name: str = "backend"

    # Database - DATABASE_URL is not set
    database_host: str = "localhost"
    database_name: str = "db"
    database_port: int = 5432
    database_user: str = "admin"
    database_password: str = "password"

    # Database - DATABASE_URL is set
    database_url: Optional[str] = None

    database_connect_timeout_seconds: float = Field(default=10, gt=0)
    database_pool_size: int = Field(default=5, ge=1)
    database_max_overflow: int = Field(default=10, ge=0)

    # Upper bound for the readiness probe's database round trip, connection
    # included, so a hung database fails the probe instead of stalling it.
    readiness_db_timeout_seconds: float = Field(default=2, gt=0)

    # JWT
    jwt_secret_field_worker: str = "secret_field_worker"
    jwt_secret_admin: str = "secret_admin"
    jwt_secret_analyst: str = "secret_analyst"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # superadmin
    seed_admin_email: EmailStr = "admin@dashboard.com"
    seed_admin_password: str = "Admin123!"

    # Email verification
    email_verification_token_expire_minutes: int = 1440  # 24 hours

    # Password recovery
    password_recovery_token_expire_minutes: int = 30

    # SMTP
    smtp_enabled: bool = False
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_use_tls: bool = False
    smtp_sender_email: EmailStr = "no-reply@tpp.com"

    # Base URL used by every frontend deeplink (all links target the backoffice).
    backoffice_deeplink_base: AnyUrl = "http://i_need_deeplink.com"

    password_recovery_path: str = "/reset-password"
    email_verification_path: str = "/verify-email"
    invite_path: str = "/invite"
    backoffice_signin_path: str = "/signin"
    # Public URL of this API; email images are served from its /static mount.
    public_base_url: AnyUrl = "http://localhost:8000"

    # Receipt upload
    receipt_image_max_bytes: int = 10 * 1024 * 1024  # 10 MiB
    receipt_image_allowed_types: set[str] = {
        "image/jpeg",
        "image/png",
        "image/webp",
    }

    receipt_food_match_min_word_similarity: float = 0.5
    receipt_food_match_min_similarity: float = 0.22

    # Object storage (Cloudflare R2, S3-compatible).
    storage_endpoint_url: Optional[str] = None
    storage_bucket: Optional[str] = None
    storage_access_key_id: Optional[str] = None
    storage_secret_access_key: Optional[str] = None
    storage_region: str = "auto"

    # LLM: use the explicitly configured OpenRouter models for each workload.
    openrouter_api_key: SecretStr | None = None
    openrouter_receipt_models: list[str] = Field(default_factory=list, max_length=2)
    openrouter_recipe_models: list[str] = Field(default_factory=list, max_length=2)
    openrouter_report_models: list[str] = Field(default_factory=list, max_length=2)
    openrouter_allowed_providers: list[str] = Field(default_factory=list)
    openrouter_max_output_tokens: int = Field(default=8192, ge=256, le=65536)
    openrouter_request_timeout_seconds: float = Field(default=25, gt=0, le=25)
    openrouter_completion_timeout_seconds: float = Field(default=40, gt=0, le=40)
    receipt_generation_timeout_seconds: float = Field(default=60, gt=0, le=60)
    recipe_generation_timeout_seconds: float = Field(default=90, gt=0, le=240)
    report_generation_timeout_seconds: float = Field(default=90, gt=0, le=240)

    # Rate limiting - each limit is "<count>/<period>", e.g. "5/minute".
    rate_limit_redis_url: str = "redis://localhost:6379/0"
    rate_limit_redis_connect_timeout_seconds: float = 0.2
    rate_limit_redis_socket_timeout_seconds: float = 0.2
    rate_limit_login_email: str = "5/minute"
    rate_limit_login_ip: str = "20/minute"
    rate_limit_mail_sending_email: str = "3/hour"
    rate_limit_mail_sending_ip: str = "10/hour"
    rate_limit_token_ip: str = "20/minute"
    rate_limit_register_ip: str = "5/hour"
    rate_limit_ai_user: str = "20/hour"
    # Header where the edge proxy writes the address the connection came from.
    rate_limit_client_ip_header: str = "x-real-ip"
    # Shared with the backoffice, which reports its users' addresses. Unset
    # disables trusting those reports.
    internal_service_token: SecretStr | None = None

    # Anthropometric evaluations use an explicitly installed reference version.
    sap_assessment_ruleset: str | None = None
    sap_assessment_visible_ruleset: str | None = None
    sap_assessment_visible: bool = False

    # Stale-establishment notifications
    fcm_project_id: str | None = None
    fcm_client_email: str | None = None
    fcm_private_key: str | None = None

    @property
    def has_fcm_credentials(self) -> bool:
        """Return whether every FCM service-account field is present."""
        return all((self.fcm_project_id, self.fcm_client_email, self.fcm_private_key))

    def _build_deeplink(self, base: str | AnyUrl, path: str) -> str:
        base = str(base).rstrip("/")
        if not path.startswith("/"):
            path = f"/{path}"
        return f"{base}{path}"

    @property
    def backoffice_password_reset_deeplink(self) -> str:
        """Derived password reset deeplink URL from the backoffice base URL."""
        return self._build_deeplink(
            self.backoffice_deeplink_base, self.password_recovery_path
        )

    @property
    def email_verification_deeplink_url(self) -> str:
        """Derived email verification deeplink URL from the backoffice base URL."""
        return self._build_deeplink(
            self.backoffice_deeplink_base, self.email_verification_path
        )

    @property
    def backoffice_signin_url(self) -> str:
        """Derived backoffice sign-in URL from the backoffice base URL."""
        return self._build_deeplink(
            self.backoffice_deeplink_base, self.backoffice_signin_path
        )

    @property
    def email_logo_url(self) -> str:
        """Derived URL of the logo shown in system emails."""
        return self._build_deeplink(
            self.public_base_url, "/static/emails/raiz-logo.png"
        )

    def invite_deeplink_url(self, role: UserRole) -> str:
        """Derived invitation deeplink URL for a backoffice role."""
        return self._build_deeplink(
            self.backoffice_deeplink_base, f"{self.invite_path}/{role}"
        )

    @field_validator("openrouter_api_key", mode="before")
    @classmethod
    def empty_openrouter_key_is_unset(cls, value):
        """Return no credential for an empty deployment variable."""
        if value is None or value == "":
            return None
        return value

    @field_validator("openrouter_allowed_providers")
    @classmethod
    def provider_ids_are_nonempty(cls, values: list[str]) -> list[str]:
        """Accept only unique, nonempty, trimmed provider IDs."""
        if any(not value.strip() or value != value.strip() for value in values):
            raise ValueError("Provider IDs must be nonempty and trimmed")
        if len(set(values)) != len(values):
            raise ValueError("Provider IDs must be unique")
        return values

    @field_validator("internal_service_token")
    @classmethod
    def treat_empty_service_token_as_unset(cls, value: SecretStr | None):
        """Return ``None`` for an empty service token."""
        # An empty token would match an empty header, so a blank variable in the
        # deploy must disable the feature rather than trust every request.
        if value is not None and not value.get_secret_value():
            return None
        return value

    @field_validator(
        "rate_limit_login_email",
        "rate_limit_login_ip",
        "rate_limit_mail_sending_email",
        "rate_limit_mail_sending_ip",
        "rate_limit_token_ip",
        "rate_limit_register_ip",
        "rate_limit_ai_user",
    )
    @classmethod
    def validate_rate_limit(cls, value: str) -> str:
        """Reject a rate limit that is not written as ``<count>/<period>``."""
        # The limit is otherwise only parsed on the first request that uses it,
        # so a typo would let the service start with the endpoint unprotected.
        try:
            parse_limit(value)
        except ValueError as exc:
            raise ValueError(f"invalid rate limit {value!r}: {exc}") from exc
        return value

    @model_validator(mode="after")
    def verify_sap_ruleset(self) -> "Settings":
        """Reject configuration that exposes a missing assessment version."""
        self.sap_assessment_ruleset = self.sap_assessment_ruleset or None
        self.sap_assessment_visible_ruleset = (
            self.sap_assessment_visible_ruleset or None
        )
        if self.sap_assessment_visible and not (
            self.sap_assessment_ruleset or self.sap_assessment_visible_ruleset
        ):
            raise ValueError("Visible SAP assessments require a ruleset")
        from app.reference_data.sap_reference import load_ruleset

        for version in (
            self.sap_assessment_ruleset,
            self.sap_assessment_visible_ruleset,
        ):
            if version is not None:
                load_ruleset(version)
        return self

    @model_validator(mode="after")
    def build_database_url(self) -> "Settings":
        """Resolve the final async-compatible database URL.

        SQLAlchemy requires the scheme 'postgresql+asyncpg://' to use the
        asyncpg driver. This validator ensures the correct scheme regardless
        of how the URL is provided.
        """
        if self.database_url:
            self.database_url = self.database_url.replace(
                "postgres://", "postgresql+asyncpg://", 1
            ).replace("postgresql://", "postgresql+asyncpg://", 1)
        else:
            self.database_url = (
                f"postgresql+asyncpg://{self.database_user}:{self.database_password}"
                f"@{self.database_host}:{self.database_port}/{self.database_name}"
            )
        return self


settings = Settings()
