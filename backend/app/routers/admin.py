import logging
import re
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException

from app.config.supabase import supabase_admin
from app.middleware.auth import get_user_role, require_role
from app.schemas.admin import (
    AssignWardenRequest,
    CreateAdvisorRequest,
    CreateClassRequest,
    CreateHostelRequest,
    CreateWardenRequest,
    UpdateAdvisorRequest,
    UpdateClassRequest,
    UpdateHostelRequest,
    UpdateWardenRequest,
)
from app.schemas.benefit_category import BenefitCategoryUpsert
from app.schemas.config import SystemConfigRequest
from app.utils.db import first_data, list_data, run_db
from app.utils.response import success_response

logger = logging.getLogger("rit.admin")
router = APIRouter(prefix="/api/v1/admin", tags=["Admin"])

_admin = Depends(require_role(["admin"]))
_admin_warden = Depends(require_role(["admin", "warden"]))


# ── POST /api/v1/admin/advisor ───────────────────────────────────────────────
@router.post("/advisor", status_code=201)
async def create_advisor(body: CreateAdvisorRequest, user=_admin):
    admin_row = first_data(await run_db(
        lambda: supabase_admin.table("admin")
        .select("admin_id")
        .eq("auth_uid", str(user.id))
        .maybe_single()
        .execute()
    ))
    if not admin_row:
        raise HTTPException(status_code=404, detail="Admin record not found")

    try:
        auth_resp = await run_db(lambda: supabase_admin.auth.admin.create_user({
            "email": body.email,
            "password": body.temp_password,
            "app_metadata": {"role": "advisor"},
            "user_metadata": {"role": "advisor", "name": body.name},
            "email_confirm": True,
        }))
    except Exception as exc:
        logger.warning("Failed to create advisor auth user: %s", exc)
        raise HTTPException(status_code=400, detail="Could not create advisor account. Email may already exist.")

    auth_uid = str(auth_resp.user.id)
    try:
        db_resp = await run_db(
            lambda: supabase_admin.table("class_advisor")
            .insert({
                "name": body.name,
                "department": body.department,
                "email": body.email,
                "contact_no": body.contact_no,
                "admin_id": admin_row["admin_id"],
                "auth_uid": auth_uid,
            })
            .execute()
        )
    except Exception as exc:
        logger.warning("Failed to insert advisor row, rolling back auth user: %s", exc)
        await run_db(lambda: supabase_admin.auth.admin.delete_user(auth_uid))
        raise HTTPException(status_code=400, detail="Failed to save advisor profile.")

    return success_response("Advisor created", list_data(db_resp)[0] if list_data(db_resp) else None)


# ── GET /api/v1/admin/advisors ───────────────────────────────────────────────
@router.get("/advisors")
async def get_all_advisors(user=_admin):
    adv_resp = await run_db(lambda: supabase_admin.table("class_advisor").select("*").order("name").execute())
    advisors_list = list_data(adv_resp)

    cls_resp = await run_db(
        lambda: supabase_admin.table("class")
        .select("class_id, degree_program, department, year, division, advisor_id")
        .execute()
    )
    classes_list = list_data(cls_resp)

    for adv in advisors_list:
        adv["classes"] = [c for c in classes_list if c.get("advisor_id") == adv.get("advisor_id")]

    return success_response("Advisors", advisors_list)


# ── PUT /api/v1/admin/advisor/{advisor_id} ───────────────────────────────────
@router.put("/advisor/{advisor_id}")
async def update_advisor(advisor_id: int, body: UpdateAdvisorRequest, user=_admin):
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    resp = await run_db(
        lambda: supabase_admin.table("class_advisor")
        .update(updates)
        .eq("advisor_id", advisor_id)
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Advisor not found")
    return success_response("Advisor updated", rows[0])


# ── DELETE /api/v1/admin/advisor/{advisor_id} ────────────────────────────────
@router.delete("/advisor/{advisor_id}")
async def delete_advisor(advisor_id: int, user=_admin):
    existing = first_data(await run_db(
        lambda: supabase_admin.table("class_advisor")
        .select("advisor_id, auth_uid")
        .eq("advisor_id", advisor_id)
        .maybe_single()
        .execute()
    ))
    if not existing:
        raise HTTPException(status_code=404, detail="Advisor not found")

    await run_db(
        lambda: supabase_admin.table("class_advisor")
        .delete()
        .eq("advisor_id", advisor_id)
        .execute()
    )

    if existing.get("auth_uid"):
        try:
            await run_db(lambda: supabase_admin.auth.admin.delete_user(existing["auth_uid"]))
        except Exception:
            logger.warning("Failed to revoke Supabase Auth account for deleted advisor %s", advisor_id)

    return success_response("Advisor deleted")


# ── POST /api/v1/admin/class ─────────────────────────────────────────────────
@router.post("/class", status_code=201)
async def create_class(body: CreateClassRequest, user=_admin):
    resp = await run_db(
        lambda: supabase_admin.table("class").insert(body.model_dump()).execute()
    )
    rows = list_data(resp)
    return success_response("Class created", rows[0] if rows else None)


# ── GET /api/v1/admin/classes ────────────────────────────────────────────────
@router.get("/classes")
async def get_all_classes(user=_admin):
    resp = await run_db(
        lambda: supabase_admin.table("class")
        .select("*, class_advisor(name, email)")
        .order("degree_program")
        .execute()
    )
    return success_response("Classes", list_data(resp))


# ── PUT /api/v1/admin/class/{class_id} ──────────────────────────────────────
@router.put("/class/{class_id}")
async def update_class(class_id: int, body: UpdateClassRequest, user=_admin):
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    existing = first_data(await run_db(
        lambda: supabase_admin.table("class")
        .select("class_id, department, division")
        .eq("class_id", class_id)
        .maybe_single()
        .execute()
    ))
    if not existing:
        raise HTTPException(status_code=404, detail="Class not found")

    effective_dept = (updates.get("department") or existing.get("department") or "").strip()
    if effective_dept == "Computer Science":
        if "division" in updates:
            div = (updates["division"] or "").strip().upper()
            if div not in ("A", "B"):
                raise HTTPException(status_code=422, detail="Computer Science classes must specify Batch A or B.")
            updates["division"] = div
        elif not existing.get("division"):
            raise HTTPException(status_code=422, detail="Computer Science classes must specify Batch A or B.")
    else:
        updates["division"] = None

    resp = await run_db(
        lambda: supabase_admin.table("class")
        .update(updates)
        .eq("class_id", class_id)
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Class not found")
    return success_response("Class updated", rows[0])


# ── DELETE /api/v1/admin/class/{class_id} ───────────────────────────────────
@router.delete("/class/{class_id}")
async def delete_class(class_id: int, user=_admin):
    resp = await run_db(
        lambda: supabase_admin.table("class")
        .delete()
        .eq("class_id", class_id)
        .execute()
    )
    if not list_data(resp):
        raise HTTPException(status_code=404, detail="Class not found")
    return success_response("Class deleted")


# ── POST /api/v1/admin/hostel ────────────────────────────────────────────────
@router.post("/hostel", status_code=201)
async def create_hostel(body: CreateHostelRequest, user=_admin):
    payload = body.model_dump()
    if payload.get("reserved_seats") is None:
        res_percent = 20
        cfg = first_data(await run_db(
            lambda: supabase_admin.table("system_config")
            .select("config_value")
            .eq("config_key", "reservation_percentage")
            .maybe_single()
            .execute()
        ))
        if cfg and cfg.get("config_value") is not None:
            try:
                res_percent = max(0, min(100, int(cfg["config_value"])))
            except (ValueError, TypeError):
                pass
        payload["reserved_seats"] = round(payload["total_capacity"] * res_percent / 100)

    resp = await run_db(lambda: supabase_admin.table("hostel").insert(payload).execute())
    rows = list_data(resp)
    return success_response("Hostel created", rows[0] if rows else None)


# ── PUT /api/v1/admin/hostel/{hostel_id} ─────────────────────────────────────
@router.put("/hostel/{hostel_id}")
async def update_hostel(hostel_id: int, body: UpdateHostelRequest, user=_admin):
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    resp = await run_db(
        lambda: supabase_admin.table("hostel")
        .update(updates)
        .eq("hostel_id", hostel_id)
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Hostel not found")
    return success_response("Hostel updated", rows[0])


# ── POST /api/v1/admin/hostel/{hostel_id}/assign-warden ──────────────────────
@router.post("/hostel/{hostel_id}/assign-warden")
async def assign_warden_to_hostel(hostel_id: int, body: AssignWardenRequest, user=_admin):
    await run_db(
        lambda: supabase_admin.table("warden").update({"hostel_id": None}).eq("hostel_id", hostel_id).execute()
    )

    if body.warden_id:
        resp = await run_db(
            lambda: supabase_admin.table("warden")
            .update({"hostel_id": hostel_id})
            .eq("warden_id", body.warden_id)
            .execute()
        )
        rows = list_data(resp)
        if not rows:
            raise HTTPException(status_code=404, detail="Warden not found")
        return success_response("Warden assigned", rows[0])

    return success_response("Warden unassigned")


# ── POST /api/v1/admin/warden ────────────────────────────────────────────────
@router.post("/warden", status_code=201)
async def create_warden(body: CreateWardenRequest, user=_admin):
    try:
        auth_resp = await run_db(lambda: supabase_admin.auth.admin.create_user({
            "email": body.email,
            "password": body.temp_password,
            "app_metadata": {"role": "warden"},
            "user_metadata": {"role": "warden", "name": body.name},
            "email_confirm": True,
        }))
    except Exception as exc:
        logger.warning("Failed to create warden auth user: %s", exc)
        raise HTTPException(status_code=400, detail="Could not create warden account. Email may already exist.")

    auth_uid = str(auth_resp.user.id)
    try:
        db_resp = await run_db(
            lambda: supabase_admin.table("warden")
            .insert({
                "name": body.name,
                "email": body.email,
                "contact_no": body.contact_no,
                "hostel_id": body.hostel_id,
                "auth_uid": auth_uid,
            })
            .execute()
        )
    except Exception as exc:
        logger.warning("Failed to insert warden row, rolling back auth user: %s", exc)
        await run_db(lambda: supabase_admin.auth.admin.delete_user(auth_uid))
        raise HTTPException(status_code=400, detail="Failed to save warden profile.")

    rows = list_data(db_resp)
    return success_response("Warden created", rows[0] if rows else None)


# ── GET /api/v1/admin/wardens ────────────────────────────────────────────────
@router.get("/wardens")
async def get_all_wardens(user=_admin):
    resp = await run_db(
        lambda: supabase_admin.table("warden")
        .select("*, hostel(*)")
        .order("name")
        .execute()
    )
    return success_response("Wardens", list_data(resp))


# ── PUT /api/v1/admin/warden/{warden_id} ─────────────────────────────────────
@router.put("/warden/{warden_id}")
async def update_warden(warden_id: int, body: UpdateWardenRequest, user=_admin):
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    resp = await run_db(
        lambda: supabase_admin.table("warden")
        .update(updates)
        .eq("warden_id", warden_id)
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Warden not found")
    return success_response("Warden updated", rows[0])


# ── DELETE /api/v1/admin/warden/{warden_id} ──────────────────────────────────
@router.delete("/warden/{warden_id}")
async def delete_warden(warden_id: int, user=_admin):
    existing = first_data(await run_db(
        lambda: supabase_admin.table("warden")
        .select("warden_id, auth_uid")
        .eq("warden_id", warden_id)
        .maybe_single()
        .execute()
    ))
    if not existing:
        raise HTTPException(status_code=404, detail="Warden not found")

    await run_db(
        lambda: supabase_admin.table("warden")
        .delete()
        .eq("warden_id", warden_id)
        .execute()
    )

    if existing.get("auth_uid"):
        try:
            await run_db(lambda: supabase_admin.auth.admin.delete_user(existing["auth_uid"]))
        except Exception:
            logger.warning("Failed to revoke Supabase Auth account for deleted warden %s", warden_id)

    return success_response("Warden deleted")


# ── GET /api/v1/admin/stats ──────────────────────────────────────────────────
@router.get("/stats")
async def get_dashboard_stats(
    status: Optional[str] = None,
    academic_year: Optional[str] = None,
    hostel_id: Optional[int] = None,
    user=_admin_warden,
):
    role = get_user_role(user)
    target_hostel_id = hostel_id
    gender_filter = None

    if role == "warden":
        warden_data = first_data(await run_db(
            lambda: supabase_admin.table("warden")
            .select("hostel_id")
            .eq("auth_uid", str(user.id))
            .maybe_single()
            .execute()
        ))
        target_hostel_id = warden_data.get("hostel_id") if warden_data else None
        if not target_hostel_id:
            return success_response("Stats", {"applications": [], "allocations": [], "hostels": []})

    if target_hostel_id:
        hostel_data = first_data(await run_db(
            lambda: supabase_admin.table("hostel")
            .select("hostel_type")
            .eq("hostel_id", target_hostel_id)
            .maybe_single()
            .execute()
        ))
        if not hostel_data:
            return success_response("Stats", {"applications": [], "allocations": [], "hostels": []})
        gender_filter = "Female" if hostel_data["hostel_type"] == "LH" else "Male"

    def _fetch_apps():
        q = supabase_admin.table("v_application_dashboard").select("*")
        if status and status != "All":
            q = q.eq("status", status)
        if academic_year:
            q = q.eq("academic_year", academic_year)
        if gender_filter:
            q = q.eq("gender", gender_filter)
        return q.order("merit_score", desc=True).execute()

    def _fetch_allocs():
        q = supabase_admin.table("allocation").select("status, hostel_id")
        if role == "warden" and target_hostel_id:
            q = q.eq("hostel_id", target_hostel_id)
        return q.execute()

    def _fetch_hostels():
        q = supabase_admin.table("v_hostel_occupancy").select("*")
        if role == "warden" and target_hostel_id:
            q = q.eq("hostel_id", target_hostel_id)
        return q.execute()

    apps_resp = await run_db(_fetch_apps)
    allocs_resp = await run_db(_fetch_allocs)
    hostels_resp = await run_db(_fetch_hostels)

    return success_response("Stats", {
        "applications": list_data(apps_resp),
        "allocations": list_data(allocs_resp),
        "hostels": list_data(hostels_resp),
    })


# ── GET /api/v1/admin/config ────────────────────────────────────────────────
@router.get("/config")
async def get_all_configs(user=_admin_warden):
    resp = await run_db(lambda: supabase_admin.table("system_config").select("*").execute())
    config_dict = {item["config_key"]: item["config_value"] for item in list_data(resp)}
    return success_response("System configurations", config_dict)


# ── POST /api/v1/admin/config ───────────────────────────────────────────────
@router.post("/config")
async def update_config(body: SystemConfigRequest, user=_admin):
    resp = await run_db(
        lambda: supabase_admin.table("system_config")
        .upsert({"config_key": body.config_key, "config_value": body.config_value})
        .execute()
    )
    rows = list_data(resp)
    return success_response("Configuration updated", rows[0] if rows else None)


# ── GET /api/v1/admin/reservation-categories ──────────────────────────────
@router.get("/reservation-categories")
async def get_all_reservation_categories(user=_admin_warden):
    resp = await run_db(lambda: supabase_admin.table("benefit_category").select("*").order("id").execute())
    return success_response("Reservation categories", list_data(resp))


# ── POST /api/v1/admin/reservation-categories ─────────────────────────────
@router.post("/reservation-categories")
async def upsert_reservation_category(body: BenefitCategoryUpsert, user=_admin):
    payload = body.model_dump(exclude_none=True)
    if not payload.get("code"):
        upper_name = payload["name"].upper()
        if "SC" in upper_name and "ST" in upper_name:
            payload["code"] = "SCST"
        else:
            payload["code"] = re.sub(r"[^a-zA-Z0-9]", "", upper_name)[:20] or "CAT"

    resp = await run_db(
        lambda: supabase_admin.table("benefit_category").upsert(payload).execute()
    )
    rows = list_data(resp)
    return success_response("Category updated", rows[0] if rows else None)


@router.delete("/reservation-categories/{cat_id}")
async def delete_reservation_category(cat_id: int, user=_admin):
    usage_check = await run_db(
        lambda: supabase_admin.table("application")
        .select("application_id", count="exact")
        .contains("selected_category_ids", [cat_id])
        .execute()
    )

    if usage_check and getattr(usage_check, "count", 0) and usage_check.count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete category: {usage_check.count} student applications are currently using it.",
        )

    await run_db(
        lambda: supabase_admin.table("benefit_category").delete().eq("id", cat_id).execute()
    )
    return success_response("Category deleted", None)


# ── GET /api/v1/admin/warden/me ──────────────────────────────────────────────
@router.get("/warden/me")
async def get_my_warden_profile(user=Depends(require_role(["warden"]))):
    data = first_data(await run_db(
        lambda: supabase_admin.table("warden")
        .select("*, hostel(*)")
        .eq("auth_uid", str(user.id))
        .maybe_single()
        .execute()
    ))
    if not data:
        raise HTTPException(status_code=404, detail="Warden profile not found")
    return success_response("Warden profile", data)
