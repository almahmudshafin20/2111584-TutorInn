"""Compatibility module.

Authentication code now lives in ``app.core`` (``security``, ``audit`` and ``rbac``).
This module re-exports the same names so existing imports keep working.
"""

from .core.security import (  # noqa: F401
    password_hasher,
    ACCESS_ALGORITHM,
    utc_now,
    timestamp,
    _jwt_settings,
    validate_jwt_settings,
    refresh_token_days,
    token_hash,
    PASSWORD_HASH_PREFIX,
    _password_pepper,
    _peppered_password,
    hash_password,
    verify_password,
    password_hash_needs_upgrade,
    create_access_token,
    decode_access_token,
)

from .core.audit import (  # noqa: F401
    _safe_log_text,
    record_security_event,
    record_activity_event,
    enforce_auth_rate_limit,
    failed_login_count,
)

from .core.rbac import (  # noqa: F401
    bearer_scheme,
    get_current_account,
    require_roles,
)
