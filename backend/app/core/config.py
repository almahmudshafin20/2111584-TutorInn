"""Central application settings.

Every environment variable the backend reads is declared here, with its default, so there is
one place to see what the app can be configured with. Values are read when they are used
rather than once at import time: Vercel injects them per deployment and the test suite
changes them per test.

Secrets (``JWT_SECRET``, ``PASSWORD_PEPPER``, ``CRON_SECRET``, ``SMTP_PASSWORD``) have no
usable default. When one is missing the code that needs it refuses to run instead of falling
back to a development value.
"""

import os


class Settings:
    """Typed access to the backend's environment variables."""

    @staticmethod
    def get(name: str, default: str | None = None) -> str | None:
        """Read a variable whose name is chosen at runtime, such as a rate-limit setting."""
        return os.getenv(name, default)

    # Runtime environment
    @property
    def environment(self) -> str:
        return os.getenv("ENVIRONMENT", "")

    @property
    def vercel(self) -> str | None:
        return os.getenv("VERCEL")

    @property
    def is_deployed(self) -> bool:
        """True in production and on every Vercel deployment."""
        return self.environment.lower() == "production" or self.vercel == "1"

    @property
    def enable_demo_mode(self) -> str | None:
        return os.getenv("ENABLE_DEMO_MODE")

    # Database
    @property
    def database_url(self) -> str | None:
        return (
            os.getenv("DATABASE_URL")
            or os.getenv("POSTGRES_URL")
            or os.getenv("POSTGRES_PRISMA_URL")
            or os.getenv("POSTGRES_URL_NON_POOLING")
        )

    # Origins and links
    @property
    def trusted_origins(self) -> str:
        return os.getenv("TRUSTED_ORIGINS", os.getenv("FRONTEND_ORIGIN", ""))

    @property
    def public_app_url(self) -> str:
        return (os.getenv("PUBLIC_APP_URL") or os.getenv("FRONTEND_ORIGIN") or "").strip().rstrip("/")

    # Tokens and passwords
    @property
    def jwt_secret(self) -> str:
        return os.getenv("JWT_SECRET", "")

    @property
    def jwt_issuer(self) -> str:
        return os.getenv("JWT_ISSUER", "tutorinn")

    @property
    def jwt_audience(self) -> str:
        return os.getenv("JWT_AUDIENCE", "tutorinn-web")

    @property
    def access_token_minutes(self) -> str:
        return os.getenv("ACCESS_TOKEN_MINUTES", "15")

    @property
    def refresh_token_days(self) -> str:
        return os.getenv("REFRESH_TOKEN_DAYS", "7")

    @property
    def password_pepper(self) -> str:
        return os.getenv("PASSWORD_PEPPER", "")

    # Cookies
    @property
    def cookie_secure(self) -> str | None:
        return os.getenv("COOKIE_SECURE")

    @property
    def cookie_samesite(self) -> str:
        return os.getenv("COOKIE_SAMESITE", "lax")

    # Login protection and audit
    @property
    def login_max_attempts(self) -> str:
        return os.getenv("LOGIN_MAX_ATTEMPTS", "5")

    @property
    def login_lockout_minutes(self) -> str:
        return os.getenv("LOGIN_LOCKOUT_MINUTES", "15")

    @property
    def security_event_max_per_minute(self) -> str:
        return os.getenv("SECURITY_EVENT_MAX_PER_MINUTE", "60")

    @property
    def activity_retention_days(self) -> str:
        return os.getenv("ACTIVITY_RETENTION_DAYS", "90")

    @property
    def cron_secret(self) -> str:
        return os.getenv("CRON_SECRET", "").strip()

    # Email (SMTP)
    @property
    def smtp_host(self) -> str:
        return os.getenv("SMTP_HOST", "").strip()

    @property
    def smtp_from(self) -> str:
        return os.getenv("SMTP_FROM", "").strip()

    @property
    def smtp_port(self) -> str:
        return os.getenv("SMTP_PORT", "587")

    @property
    def smtp_username(self) -> str:
        return os.getenv("SMTP_USERNAME", "")

    @property
    def smtp_password(self) -> str:
        return os.getenv("SMTP_PASSWORD", "")

    @property
    def smtp_use_tls(self) -> bool:
        return os.getenv("SMTP_USE_TLS", "true").strip().lower() in {"1", "true", "yes"}


settings = Settings()
