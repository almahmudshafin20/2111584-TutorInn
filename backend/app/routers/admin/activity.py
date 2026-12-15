"""Activity log, security incidents and activity retention."""

import hmac
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.orm import Session

from ...core.config import settings
from ...core.audit import record_security_event
from ...core.rbac import require_admin_permission
from ...database import get_db
from ...models import SecurityEvent, UserAccount
from .common import _audit
from ...services.admin_queries import filter_created_range, role_account_labels

router = APIRouter(tags=["Admin"])


@router.get("/api/admin/activity")
def admin_activity(
    event_type: str | None = Query(default=None, max_length=64),
    q: str = Query(default="", max_length=120),
    account_id: int | None = Query(default=None, ge=1),
    created_from: date | None = Query(default=None),
    created_to: date | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=100000), limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_activity")),
) -> dict:
    statement = select(SecurityEvent)
    if event_type:
        statement = statement.where(SecurityEvent.event_type == event_type)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(SecurityEvent.event_type.ilike(needle),
            SecurityEvent.attempted_email.ilike(needle), SecurityEvent.details.ilike(needle),
            SecurityEvent.ip_address.ilike(needle),
            cast(SecurityEvent.account_id, String).ilike(needle)))
    if account_id:
        statement = statement.where(SecurityEvent.account_id == account_id)
    if created_from and created_to and created_from > created_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    statement = filter_created_range(statement, SecurityEvent.created_at, created_from, created_to)
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.scalars(statement.order_by(SecurityEvent.created_at.desc(), SecurityEvent.id.desc()).offset(offset).limit(limit)).all()
    account_ids = {row.account_id for row in rows if row.account_id}
    labels = role_account_labels(db, account_ids)
    return {"items": [{
        "id": row.id, "event_type": row.event_type, "account_id": row.account_id,
        "account_label": labels[row.account_id]["label"] if row.account_id in labels else None,
        "account_email": labels[row.account_id]["email"] if row.account_id in labels else None,
        "target": row.attempted_email, "ip_address": row.ip_address,
        "created_at": row.created_at, "details": row.details,
    } for row in rows], "total": total, "offset": offset, "limit": limit}


@router.get("/api/admin/security")
def admin_security(
    hours: int = Query(default=24, ge=1, le=720),
    min_events: int = Query(default=3, ge=1, le=1000),
    event_type: str | None = Query(default=None, max_length=64),
    q: str = Query(default="", max_length=120),
    account_id: int | None = Query(default=None, ge=1),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db), _: UserAccount = Depends(require_admin_permission("view_security")),
) -> dict:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    suspicious_types = [
        "login_failed", "login_locked", "login_succeeded", "refresh_token_reuse", "refresh_token_rejected",
        "refresh_token_expired", "access_denied", "access_token_rejected", "auth_rate_limited",
        "blocked_inactive_account", "refresh_blocked_inactive_account", "admin_bootstrap_denied", "admin_password_setup_denied", "registration_succeeded",
        "refresh_succeeded", "session_revoked", "password_changed", "account_status_changed",
        "bulk_account_status_changed", "account_session_revoked", "admin_role_granted", "admin_role_revoked",
    ]
    failure_types = [
        "login_failed", "login_locked", "refresh_token_reuse", "refresh_token_rejected",
        "refresh_token_expired", "access_denied", "access_token_rejected", "auth_rate_limited",
        "blocked_inactive_account", "refresh_blocked_inactive_account", "admin_bootstrap_denied", "admin_password_setup_denied",
    ]
    scoped = SecurityEvent.created_at >= cutoff
    statement = select(SecurityEvent).where(scoped, SecurityEvent.event_type.in_(suspicious_types))
    if event_type:
        statement = statement.where(SecurityEvent.event_type == event_type)
    if account_id:
        statement = statement.where(SecurityEvent.account_id == account_id)
    if q.strip():
        needle = "%" + q.strip().replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(
            SecurityEvent.event_type.ilike(needle),
            SecurityEvent.attempted_email.ilike(needle),
            SecurityEvent.ip_address.ilike(needle),
            SecurityEvent.user_agent.ilike(needle),
            SecurityEvent.details.ilike(needle),
            cast(SecurityEvent.account_id, String).ilike(needle),
        ))
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    events = db.scalars(statement.order_by(
        SecurityEvent.created_at.desc(), SecurityEvent.id.desc()
    ).offset(offset).limit(limit)).all()

    summary_scope = (scoped, SecurityEvent.event_type.in_(failure_types))
    ip_rows = db.execute(select(
        SecurityEvent.ip_address,
        func.count(SecurityEvent.id),
        func.max(SecurityEvent.created_at),
        func.count(func.distinct(SecurityEvent.account_id)),
    ).where(*summary_scope, SecurityEvent.ip_address != "")
     .group_by(SecurityEvent.ip_address)
     .having(func.count(SecurityEvent.id) >= min_events)
     .order_by(func.count(SecurityEvent.id).desc()).limit(20)).all()
    ip_event_rows = db.execute(select(
        SecurityEvent.ip_address, SecurityEvent.event_type,
    ).where(*summary_scope, SecurityEvent.ip_address.in_([row[0] for row in ip_rows]))
     .distinct()).all()
    ip_event_types: dict[str, list[str]] = {}
    for ip, kind in ip_event_rows:
        ip_event_types.setdefault(ip, []).append(kind)

    registration_identity = case(
        (SecurityEvent.account_id.is_not(None), cast(SecurityEvent.account_id, String)),
        (SecurityEvent.details.like("deleted_account_id=%"), SecurityEvent.details),
        else_=None,
    )
    registration_ip_rows = db.execute(select(
        SecurityEvent.ip_address, func.count(SecurityEvent.id), func.max(SecurityEvent.created_at),
        func.count(func.distinct(registration_identity)),
    ).where(scoped, SecurityEvent.event_type == "registration_succeeded", SecurityEvent.ip_address != "")
     .group_by(SecurityEvent.ip_address)
     .having(func.count(SecurityEvent.id) >= min_events)
     .order_by(func.count(SecurityEvent.id).desc()).limit(20)).all()

    account_rows = db.execute(select(
        SecurityEvent.account_id, UserAccount.email, UserAccount.status,
        func.count(SecurityEvent.id), func.max(SecurityEvent.created_at),
        func.count(func.distinct(SecurityEvent.ip_address)),
    ).join(UserAccount, UserAccount.id == SecurityEvent.account_id)
     .where(*summary_scope, SecurityEvent.account_id.is_not(None))
     .group_by(SecurityEvent.account_id, UserAccount.email, UserAccount.status)
     .having(func.count(SecurityEvent.id) >= min_events)
     .order_by(func.count(SecurityEvent.id).desc()).limit(20)).all()
    account_event_rows = db.execute(select(
        SecurityEvent.account_id, SecurityEvent.event_type,
    ).where(*summary_scope, SecurityEvent.account_id.in_([row[0] for row in account_rows]))
     .distinct()).all()
    account_event_types: dict[int, list[str]] = {}
    for account_key, kind in account_event_rows:
        account_event_types.setdefault(account_key, []).append(kind)

    attempted_summaries = db.execute(select(
        SecurityEvent.attempted_email, func.count(SecurityEvent.id), func.max(SecurityEvent.created_at)
    ).where(*summary_scope, SecurityEvent.account_id.is_(None), SecurityEvent.attempted_email != "")
     .group_by(SecurityEvent.attempted_email)
     .having(func.count(SecurityEvent.id) >= min_events)
     .order_by(func.count(SecurityEvent.id).desc()).limit(20)).all()

    hostile_events = db.scalars(select(SecurityEvent).where(
        scoped, SecurityEvent.event_type.in_(failure_types)
    ).order_by(SecurityEvent.created_at.desc(), SecurityEvent.id.desc()).limit(50)).all()

    def serialize_event(item: SecurityEvent) -> dict:
        return {
            "id": item.id, "event_type": item.event_type, "account_id": item.account_id,
            "target": item.attempted_email, "ip_address": item.ip_address,
            "user_agent": item.user_agent, "created_at": item.created_at, "details": item.details,
        }

    return {
        "hours": hours, "min_events": min_events, "incident_count": total,
        "total": total, "offset": offset, "limit": limit,
        "by_ip": [{
            "ip_address": ip, "count": count, "last_seen": last_seen,
            "distinct_accounts": distinct_accounts, "event_types": sorted(ip_event_types.get(ip, [])),
        } for ip, count, last_seen, distinct_accounts in ip_rows],
        "registrations_by_ip": [{
            "ip_address": ip, "registrations": count, "last_seen": last_seen,
            "distinct_accounts": distinct_accounts,
        } for ip, count, last_seen, distinct_accounts in registration_ip_rows],
        "by_account": [{
            "account_id": account_key, "email": email, "status": status,
            "count": count, "last_seen": last_seen, "distinct_source_ips": distinct_ips,
            "event_types": sorted(account_event_types.get(account_key, [])),
        } for account_key, email, status, count, last_seen, distinct_ips in account_rows],
        "by_attempted_email": [{
            "email": email, "count": count, "last_seen": last_seen,
        } for email, count, last_seen in attempted_summaries],
        "events": [serialize_event(item) for item in events],
        "hostile_events": [serialize_event(item) for item in hostile_events],
    }


@router.get("/api/internal/maintenance/activity-retention")
def run_activity_retention(request: Request, db: Session = Depends(get_db)) -> dict:
    expected = settings.cron_secret
    authorization = request.headers.get("authorization", "")
    supplied = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if not expected:
        raise HTTPException(status_code=503, detail="Scheduled maintenance is not configured.")
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Unauthorized maintenance request.")

    try:
        retention_days = int(settings.activity_retention_days)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="ACTIVITY_RETENTION_DAYS must be an integer.") from exc
    if not 0 <= retention_days <= 3650:
        raise HTTPException(status_code=503, detail="ACTIVITY_RETENTION_DAYS must be between 0 and 3650.")

    now = datetime.now(timezone.utc).replace(microsecond=0)
    last_run = db.scalar(select(SecurityEvent.created_at).where(
        SecurityEvent.event_type == "activity_retention_cleanup"
    ).order_by(SecurityEvent.created_at.desc()).limit(1))
    if last_run:
        last_run_at = datetime.fromisoformat(last_run.replace("Z", "+00:00"))
        if last_run_at.tzinfo is None:
            last_run_at = last_run_at.replace(tzinfo=timezone.utc)
        if now - last_run_at < timedelta(hours=1):
            return {"skipped": True, "reason": "Cleanup already ran within the last hour.", "removed": 0}

    if retention_days == 0:
        record_security_event(
            db, "activity_retention_cleanup", request,
            details="disabled=true; removed=0; security incidents and audit evidence preserved",
        )
        return {"skipped": False, "disabled": True, "removed": 0, "retention_days": 0}

    cutoff = (now - timedelta(days=retention_days)).isoformat()
    removable = db.query(SecurityEvent).filter(
        SecurityEvent.created_at < cutoff,
        SecurityEvent.event_type.like("auth_attempt_%"),
    )
    removed = removable.count()
    removable.delete(synchronize_session=False)
    db.commit()
    record_security_event(
        db, "activity_retention_cleanup", request,
        details=f"retention_days={retention_days}; removed={removed}; before={cutoff}; rate_limit_counters_only=true; login_history_and_incidents_preserved=true",
    )
    return {
        "skipped": False, "disabled": False, "removed": removed,
        "retention_days": retention_days, "cutoff": cutoff,
        "preserved": "Successful-login history, security incidents, moderation history, password/session events and Admin audit evidence.",
    }


@router.delete("/api/admin/activity/purge")
def purge_old_success_activity(payload: dict, request: Request, db: Session = Depends(get_db),
                               actor: UserAccount = Depends(require_admin_permission("manage_retention"))) -> dict:
    if not actor.is_first_admin:
        raise HTTPException(status_code=403, detail="Only the First Admin can run activity cleanup.")
    before = str(payload.get("before", "")).strip()
    reason = str(payload.get("reason", "")).strip()
    if payload.get("confirm") is not True or len(reason) < 5 or len(reason) > 500:
        raise HTTPException(status_code=422, detail="Explicit confirmation and a reason between 5 and 500 characters are required.")
    try:
        cutoff = datetime.fromisoformat(before.replace("Z", "+00:00"))
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Provide an ISO-8601 cutoff timestamp.") from exc
    try:
        retention_days = int(settings.activity_retention_days)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="ACTIVITY_RETENTION_DAYS must be an integer.") from exc
    if not 0 <= retention_days <= 3650:
        raise HTTPException(status_code=503, detail="ACTIVITY_RETENTION_DAYS must be between 0 and 3650.")
    if retention_days == 0:
        raise HTTPException(status_code=422, detail="Activity retention is disabled; indefinite retention is configured.")
    if cutoff > datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=retention_days):
        raise HTTPException(
            status_code=422,
            detail=f"Activity cleanup is limited to rate-limit counter events older than the configured {retention_days}-day retention period.",
        )
    cutoff_text = cutoff.isoformat()
    query = db.query(SecurityEvent).filter(
        SecurityEvent.event_type.like("auth_attempt_%"),
        SecurityEvent.created_at < cutoff_text,
    )
    removed = query.count()
    query.delete(synchronize_session=False)
    db.commit()
    _audit(db, request, actor, "activity_retention_cleanup", "rate_limit_counters",
           f"removed={removed}; before={cutoff_text}; reason={reason.strip()}")
    return {
        "removed": removed,
        "preserved": "Successful-login history, security incidents, moderation history and Admin audit events.",
    }
