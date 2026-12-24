import ipaddress
import re
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    api_environment: Literal["development", "test", "staging", "production"] = Field(
        default="development",
        validation_alias=AliasChoices("APP_ENV", "API_ENVIRONMENT", "api_environment"),
    )
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://aevyra:aevyra_dev_only@127.0.0.1:5432/aevyra"
    )
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = ["http://localhost:3000"]
    payment_provider: Literal["mock"] = "mock"
    mock_checkout_enabled: bool = True
    redemption_code_pepper: SecretStr | None = None
    session_lifetime_seconds: int = Field(default=86400, ge=300, le=604800)
    session_cookie_secure: bool = False
    public_pilot: bool = False
    public_base_url: str | None = None
    research_mode: bool = False
    shared_proxy_rate_limits: bool = False
    enabled_model_providers: list[str] = []
    private_upload_root: Path = Path("/var/lib/auvylen/uploads")
    private_model_root: Path = Path("/var/lib/auvylen/models")
    research_max_pending: int = Field(default=2, ge=1, le=10)
    research_daily_limit: int = Field(default=50, ge=1, le=1000)
    owner_max_projects: int = Field(default=100, ge=20, le=200)
    owner_max_datasets: int = Field(default=300, ge=100, le=500)
    owner_max_images: int = Field(default=1000, ge=500, le=2000)
    owner_storage_mib: int = Field(default=2048, ge=512, le=4096)
    owner_max_pairs: int = Field(default=50000, ge=10000, le=100000)
    owner_max_models: int = Field(default=300, ge=100, le=500)
    owner_max_pending: int = Field(default=4, ge=2, le=8)
    owner_daily_limit: int = Field(default=200, ge=50, le=500)
    research_max_running: int = Field(default=1, ge=1, le=2)
    owner_fresh_auth_seconds: int = Field(default=600, ge=60, le=900)
    worker_queue: Literal["cpu", "gpu"] = "cpu"
    job_lease_seconds: int = Field(default=60, ge=30, le=3600)
    # Phase 6 aesthetic model: off until an authorized, validated checkpoint is pinned.
    aesthetic_scoring_enabled: bool = False
    aesthetic_model_version: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9.-]{0,63}$")
    aesthetic_manifest_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    # Development/test only: lets automated tests exercise the pipeline with a checkpoint
    # trained on generated data. Results stay labelled synthetic.
    aesthetic_allow_synthetic_test_checkpoint: bool = False
    # Separate Owner laboratory preview. Never changes NativeProvider release eligibility.
    native_preview_enabled: bool = False
    # Phase 7A: collection is off until reviewed. Fixtures never become human training data.
    study_collection_enabled: bool = False
    study_ai_import_enabled: bool = False
    study_external_import_enabled: bool = False
    study_real_collection_enabled: bool = False
    # Separate, default-off gate for real sealed-holdout aggregate evaluation.
    study_holdout_real_evaluation_enabled: bool = False
    study_holdout_evaluation_review_reference: str | None = Field(
        default=None, min_length=1, max_length=200
    )
    study_collection_review_reference: str | None = Field(
        default=None, min_length=3, max_length=200
    )
    study_max_photos: int = Field(default=200, ge=10, le=1000)
    # Independent primary ratings a portrait needs before export. Three is the floor.
    study_export_min_raters: int = Field(default=5, ge=3, le=30)
    native_preview_checkpoint: Path | None = None
    native_preview_manifest_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    native_preview_review_reference: str | None = Field(default=None, min_length=1, max_length=200)
    # Free photo-quality check (docs/photo-check.md). Gemini API Standard paid tier only:
    # the operator sets FREE_HOOK_PAID_TIER_CONFIRMED after checking AI Studio billing.
    free_hook_enabled: bool = False
    gemini_api_key: SecretStr | None = None
    # Two model slots (owner decision 2026-11-27): the default model serves free checks; the
    # advanced model serves checks paid with Credits and the Owner's. Since 2026-12-02 (owner
    # decision) both default to gemini-3.5-flash-lite: Gemini 4 Hydrogen's thinking limits
    # broke checks. FREE_HOOK_MODEL is the old name of GEMINI_MODEL and is still accepted.
    gemini_model: str = Field(
        default="gemini-3.5-flash-lite",
        pattern=r"^[a-z0-9][a-z0-9.-]{0,63}$",
        validation_alias=AliasChoices("GEMINI_MODEL", "FREE_HOOK_MODEL", "gemini_model"),
    )
    gemini_model_advanced: str = Field(
        default="gemini-3.5-flash-lite",
        pattern=r"^[a-z0-9][a-z0-9.-]{0,63}$",
        validation_alias=AliasChoices("GEMINI_MODEL_ADVANCED", "gemini_model_advanced"),
    )
    free_hook_paid_tier_confirmed: bool = False
    # Photo check quota (owner decision 2026-11-25): lifetime free checks per account, then
    # free checks per ISO week (Monday 00:00 UTC), then Credits per check.
    photo_check_free_signup: int = Field(default=3, ge=0, le=100)
    photo_check_free_weekly: int = Field(default=1, ge=0, le=10)
    photo_check_credit_cost: int = Field(default=1, ge=1, le=1000)
    free_hook_daily_budget_usd: Decimal = Field(default=Decimal("3.00"), ge=0, le=1000)
    # USD per 1M tokens; output includes thinking tokens.
    free_hook_price_input_per_m: Decimal = Field(default=Decimal("0.30"), gt=0, le=100)
    free_hook_price_output_per_m: Decimal = Field(default=Decimal("2.50"), gt=0, le=1000)
    free_hook_thinking_level: Literal["", "minimal", "low"] = "minimal"
    # Advanced model prices, USD per 1M tokens (output includes thinking), and thinking level.
    gemini_advanced_price_input_per_m: Decimal = Field(default=Decimal("0.30"), gt=0, le=100)
    gemini_advanced_price_output_per_m: Decimal = Field(default=Decimal("2.50"), gt=0, le=1000)
    gemini_advanced_thinking_level: Literal["", "minimal", "low"] = "minimal"
    free_hook_timeout_seconds: int = Field(default=30, ge=5, le=120)
    # Stripe Checkout for Credit packs (docs/stripe-checkout.md). Test mode only: live keys
    # are refused until the owner records a decision and a later change lifts this guard.
    stripe_checkout_enabled: bool = False
    stripe_secret_key: SecretStr | None = None
    stripe_webhook_secret: SecretStr | None = None
    # Site origin Checkout returns to, e.g. https://auvylen.duckdns.org
    stripe_return_url: str | None = None

    @field_validator(
        "aesthetic_model_version",
        "aesthetic_manifest_sha256",
        "gemini_api_key",
        "study_collection_review_reference",
        "study_holdout_evaluation_review_reference",
        "stripe_secret_key",
        "stripe_webhook_secret",
        "stripe_return_url",
        mode="before",
    )
    @classmethod
    def blank_is_unset(cls, value: object) -> object:
        return None if value == "" else value  # Compose passes unset variables as "".

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def trim_api_key(cls, value: object) -> object:
        # Surrounding whitespace (including CRLF and non-breaking spaces) is never part
        # of a key; anything else malformed is reported by the photo check instead of
        # crashing startup.
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @model_validator(mode="after")
    def production_defaults(self) -> "Settings":
        if self.study_collection_enabled and (not self.research_mode or self.public_pilot):
            raise ValueError("Study collection requires private research mode")
        if self.study_real_collection_enabled and (
            not self.study_collection_enabled
            or not self.study_collection_review_reference
            or not self.study_collection_review_reference.strip()
            or self.api_environment not in {"staging", "production"}
            or not self.session_cookie_secure
        ):
            raise ValueError("Real study collection requires an explicit review reference")
        if self.study_holdout_real_evaluation_enabled and (
            not self.study_real_collection_enabled
            or not (self.study_holdout_evaluation_review_reference or "").strip()
        ):
            raise ValueError("Real holdout evaluation requires a separate review")
        if self.native_preview_enabled and (
            self.api_environment not in {"development", "test"}
            or not self.research_mode
            or self.public_pilot
            or not self.native_preview_checkpoint
            or not self.native_preview_manifest_sha256
            or not (self.native_preview_review_reference or "").strip()
        ):
            raise ValueError(
                "Native preview requires private development/test research and a reviewed pin"
            )
        if any(
            slug not in {"custom", "comboloss", "fpem", "faclip", "swingfvqa-ca", "auvylen-native"}
            for slug in self.enabled_model_providers
        ):
            raise ValueError("Unknown enabled model provider")
        if self.aesthetic_scoring_enabled and (
            not self.aesthetic_model_version or not self.aesthetic_manifest_sha256
        ):
            raise ValueError("Aesthetic scoring requires a pinned model version and manifest")
        if self.aesthetic_allow_synthetic_test_checkpoint and self.api_environment not in {
            "development",
            "test",
        }:
            raise ValueError("Synthetic aesthetic checkpoints are forbidden in deployments")
        if self.stripe_checkout_enabled:
            secret = self.stripe_secret_key.get_secret_value() if self.stripe_secret_key else ""
            webhook = (
                self.stripe_webhook_secret.get_secret_value() if self.stripe_webhook_secret else ""
            )
            if not secret.startswith(("sk_test_", "rk_test_")):
                raise ValueError("Stripe Checkout accepts test-mode secret keys only")
            if not webhook.startswith("whsec_"):
                raise ValueError("Stripe Checkout requires STRIPE_WEBHOOK_SECRET")
            try:
                target = urlsplit(self.stripe_return_url or "")
            except ValueError:
                raise ValueError("STRIPE_RETURN_URL must be a site origin") from None
            local = target.hostname in {"localhost", "127.0.0.1"}
            if (
                target.scheme not in ({"https", "http"} if local else {"https"})
                or not target.hostname
                or target.path not in {"", "/"}
                or target.query
                or target.fragment
                or target.username is not None
            ):
                raise ValueError("STRIPE_RETURN_URL must be a site origin")
        if self.public_pilot:
            if self.api_environment != "staging":
                raise ValueError("PUBLIC_PILOT requires APP_ENV=staging")
            try:
                origin = urlsplit(self.public_base_url or "")
                hostname = origin.hostname or ""
                port = origin.port
            except ValueError:
                raise ValueError("PUBLIC_BASE_URL must be a canonical HTTPS origin") from None
            if (
                origin.scheme != "https"
                or origin.username is not None
                or origin.password is not None
                or origin.path
                or origin.query
                or origin.fragment
                or hostname == "localhost"
                or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", hostname)
                or "." not in hostname
                or ".." in hostname
                or self.public_base_url != f"https://{hostname}" + (f":{port}" if port else "")
            ):
                raise ValueError("PUBLIC_BASE_URL must be a canonical HTTPS origin")
            try:
                ipaddress.ip_address(hostname)
            except ValueError:
                pass
            else:
                raise ValueError("PUBLIC_BASE_URL requires a public DNS hostname")
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS is forbidden")
            self.cors_origins = [self.public_base_url]
        elif self.public_base_url is not None:
            raise ValueError("PUBLIC_BASE_URL requires explicit PUBLIC_PILOT mode")
        if self.api_environment != "test" and (
            self.redemption_code_pepper is None
            or len(self.redemption_code_pepper.get_secret_value()) < 32
            or self.redemption_code_pepper.get_secret_value().startswith("REPLACE_")
        ):
            raise ValueError("REDEMPTION_CODE_PEPPER requires a securely generated secret")
        if self.api_environment in {"staging", "production"}:
            self.session_cookie_secure = True
        if self.api_environment in {"staging", "production"}:
            try:
                url = make_url(self.database_url.get_secret_value())
            except Exception:
                raise ValueError("Invalid database configuration") from None
            if (
                "database_url" not in self.model_fields_set
                or url.drivername != "postgresql+psycopg"
                or not url.host
                or not url.database
                or not url.username
                or not url.password
                or len(url.password) < 24
                or "aevyra_dev_only" in url.password
                or url.password.startswith("REPLACE_")
            ):
                raise ValueError(
                    "Deployment requires explicit database credentials of at least 24 characters"
                )
            if (
                "redis_url" not in self.model_fields_set
                or not self.redis_url.get_secret_value().startswith(("redis://", "rediss://"))
            ):
                raise ValueError("Deployment requires an explicit Redis URL")
            if "cors_origins" not in self.model_fields_set or "*" in self.cors_origins:
                raise ValueError("Deployment CORS must be explicitly configured")
            if self.api_environment == "production" and any(
                not origin.startswith("https://") for origin in self.cors_origins
            ):
                raise ValueError("Production CORS origins must use HTTPS")
            if self.log_level == "DEBUG":
                raise ValueError("Deployment debug logging is disabled")
        return self
