import logging
from typing import List, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.config.supabase import supabase_admin
from app.utils.db import run_db, first_data

logger = logging.getLogger("rit.auth")
bearer_scheme = HTTPBearer()

VALID_ROLES = {"admin", "advisor", "warden", "student"}


async def _resolve_authoritative_role(user) -> str:
    """
    Resolve the user's authoritative role without trusting client-editable `user_metadata`.

    Priority:
      1. `app_metadata.role` (server-controlled in Supabase, never user-editable)
      2. Authoritative staff/student database table lookup by `auth_uid`
      3. Never elevate to admin/advisor/warden based on `user_metadata` alone.
    """
    app_meta = getattr(user, "app_metadata", None) or {}
    app_role = app_meta.get("role")
    if app_role in VALID_ROLES:
        return app_role

    uid = str(user.id)

    # Check privileged roles in authoritative database tables
    admin_row = first_data(await run_db(
        lambda: supabase_admin.table("admin")
        .select("admin_id")
        .eq("auth_uid", uid)
        .maybe_single()
        .execute()
    ))
    if admin_row:
        return "admin"

    warden_row = first_data(await run_db(
        lambda: supabase_admin.table("warden")
        .select("warden_id")
        .eq("auth_uid", uid)
        .maybe_single()
        .execute()
    ))
    if warden_row:
        return "warden"

    advisor_row = first_data(await run_db(
        lambda: supabase_admin.table("class_advisor")
        .select("advisor_id")
        .eq("auth_uid", uid)
        .maybe_single()
        .execute()
    ))
    if advisor_row:
        return "advisor"

    student_row = first_data(await run_db(
        lambda: supabase_admin.table("student")
        .select("student_id")
        .eq("auth_uid", uid)
        .maybe_single()
        .execute()
    ))
    if student_row:
        return "student"

    # Fallback: only allow lowest-privilege 'student' role if no record exists yet
    return "student"


def get_user_role(user) -> str:
    """Return the server-verified role attached by `get_current_user`."""
    resolved = getattr(user, "_resolved_role", None)
    if resolved in VALID_ROLES:
        return resolved
    app_meta = getattr(user, "app_metadata", None) or {}
    app_role = app_meta.get("role")
    if app_role in VALID_ROLES:
        return app_role
    return "student"


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)
):
    token = credentials.credentials
    try:
        response = await run_db(lambda: supabase_admin.auth.get_user(token))
        if not response or not response.user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication token",
            )

        user = response.user
        resolved_role = await _resolve_authoritative_role(user)
        try:
            setattr(user, "_resolved_role", resolved_role)
        except Exception:
            pass
        return user
    except HTTPException:
        raise
    except Exception:
        logger.warning("Authentication token verification failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        )


def require_role(allowed_roles: List[str]):
    """
    Factory that returns a FastAPI dependency enforcing role-based access
    using the server-verified role.
    """
    async def role_checker(user=Depends(get_current_user)):
        role = get_user_role(user)
        if role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden for your account role."
            )
        return user
    return role_checker


# ── Convenience dependency aliases ──────────────────────────────────────────
def admin_only(user=Depends(require_role(["admin"]))):
    return user

def advisor_or_admin(user=Depends(require_role(["advisor", "admin"]))):
    return user

def warden_or_admin(user=Depends(require_role(["warden", "admin"]))):
    return user

def student_only(user=Depends(require_role(["student"]))):
    return user
