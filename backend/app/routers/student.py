import logging
from fastapi import APIRouter, Depends, HTTPException

from app.config.supabase import supabase_admin
from app.middleware.auth import get_current_user, require_role
from app.schemas.student import AcademicsUpdate, StudentProfileUpdate
from app.utils.db import first_data, list_data, run_db
from app.utils.response import success_response

logger = logging.getLogger("rit.student")
router = APIRouter(prefix="/api/v1/student", tags=["Student"])


async def _get_student_id(user_id: str, email: str = None) -> int:
    data = first_data(await run_db(
        lambda: supabase_admin.table("student")
        .select("student_id")
        .eq("auth_uid", user_id)
        .maybe_single()
        .execute()
    ))

    if not data and email:
        logger.info("Student lookup fell back to institutional email for UID %s", user_id)
        data = first_data(await run_db(
            lambda: supabase_admin.table("student")
            .select("student_id")
            .ilike("email", email)
            .maybe_single()
            .execute()
        ))

    if not data:
        raise HTTPException(status_code=404, detail="Student record not found")

    return data["student_id"]


# ── GET /api/v1/student/profile ──────────────────────────────────────────────
@router.get("/profile")
async def get_my_profile(user=Depends(require_role(["student"]))):
    student_id = await _get_student_id(str(user.id), user.email)

    data = first_data(await run_db(
        lambda: supabase_admin.table("student")
        .select("""
            *,
            student_academics (*),
            class (
                degree_program, department, year, division, advisor_id,
                class_advisor ( advisor_id, name, email, contact_no )
            )
        """)
        .eq("student_id", student_id)
        .maybe_single()
        .execute()
    ))

    if not data:
        raise HTTPException(status_code=404, detail="Student profile not found")
    return success_response("Profile", data)


# ── PUT /api/v1/student/profile ──────────────────────────────────────────────
@router.put("/profile")
async def update_profile(
    body: StudentProfileUpdate,
    user=Depends(require_role(["student"])),
):
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    student_id = await _get_student_id(str(user.id), user.email)

    academic_fields = {
        "family_annual_income",
        "distance_from_college",
        "bpl_status",
        "pwd_status",
        "sc_st_status",
    }
    student_updates = {k: v for k, v in updates.items() if k not in academic_fields}
    merit_updates = {k: v for k, v in updates.items() if k in academic_fields}

    if student_updates:
        await run_db(
            lambda: supabase_admin.table("student")
            .update(student_updates)
            .eq("student_id", student_id)
            .execute()
        )

    if merit_updates:
        await run_db(
            lambda: supabase_admin.table("student_academics")
            .upsert({"student_id": student_id, **merit_updates})
            .execute()
        )

        cfg_data = first_data(await run_db(
            lambda: supabase_admin.table("system_config")
            .select("config_value")
            .eq("config_key", "academic_year")
            .maybe_single()
            .execute()
        ))
        active_year = cfg_data.get("config_value") if cfg_data else None

        if active_year:
            # Only sync merit fields onto applications that are still editable (Pending / Returned)
            await run_db(
                lambda: supabase_admin.table("application")
                .update(merit_updates)
                .eq("student_id", student_id)
                .eq("academic_year", active_year)
                .in_("status", ["Pending", "Returned"])
                .execute()
            )

    return success_response("Profile updated")


# ── PUT /api/v1/student/academics ────────────────────────────────────────────
@router.put("/academics")
async def update_academics(
    body: AcademicsUpdate,
    user=Depends(require_role(["student"])),
):
    student_id = await _get_student_id(str(user.id), user.email)
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    resp = await run_db(
        lambda: supabase_admin.table("student_academics")
        .upsert({"student_id": student_id, **updates})
        .execute()
    )
    rows = list_data(resp)
    return success_response("Academics updated", rows[0] if rows else None)


# ── GET /api/v1/student/classes ──────────────────────────────────────────────
# Public — used in the registration form dropdown
@router.get("/classes")
async def get_available_classes():
    resp = await run_db(
        lambda: supabase_admin.table("class")
        .select("""
            class_id, degree_program, department,
            year, division, academic_year,
            class_advisor ( name )
        """)
        .order("degree_program")
        .order("department")
        .order("year")
        .execute()
    )
    return success_response("Classes", list_data(resp))


# ── GET /api/v1/student/config ──────────────────────────────────────────────
@router.get("/config")
async def get_student_config(user=Depends(get_current_user)):
    resp = await run_db(lambda: supabase_admin.table("system_config").select("*").execute())
    config_dict = {item["config_key"]: item["config_value"] for item in list_data(resp)}
    return success_response("System configuration", config_dict)


# ── GET /api/v1/student/reservation-categories ──────────────────────────────
@router.get("/reservation-categories")
async def get_active_reservation_categories(user=Depends(get_current_user)):
    resp = await run_db(
        lambda: supabase_admin.table("benefit_category")
        .select("*")
        .eq("is_active", True)
        .order("id")
        .execute()
    )
    return success_response("Reservation categories", list_data(resp))
