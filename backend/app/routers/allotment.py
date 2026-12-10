import logging
from typing import List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException

from app.config.supabase import supabase_admin
from app.middleware.auth import get_user_role, require_role
from app.schemas.allotment import AllotmentRequest, ComputeScoresRequest
from app.services.allotment_engine import run_hostel_allotment
from app.utils.db import first_data, list_data, run_db
from app.utils.response import success_response

logger = logging.getLogger("rit.allotment")
router = APIRouter(prefix="/api/v1/allotment", tags=["Allotment"])

_warden_admin = Depends(require_role(["admin", "warden"]))


async def _get_warden_hostel_id(user) -> Optional[int]:
    """Return assigned hostel_id for wardens (raising 403 if missing), or None for admins."""
    if get_user_role(user) != "warden":
        return None
    w_data = first_data(await run_db(
        lambda: supabase_admin.table("warden")
        .select("hostel_id")
        .eq("auth_uid", str(user.id))
        .maybe_single()
        .execute()
    ))
    if not w_data or not w_data.get("hostel_id"):
        raise HTTPException(status_code=403, detail="Warden profile or hostel assignment not found")
    return w_data["hostel_id"]


# ── POST /api/v1/allotment/run ───────────────────────────────────────────────
@router.post("/run")
async def trigger_allotment(body: AllotmentRequest, user=_warden_admin):
    warden_hostel_id = await _get_warden_hostel_id(user)
    if warden_hostel_id is not None and body.hostel_id != warden_hostel_id:
        raise HTTPException(status_code=403, detail="Access forbidden: you may only run allotment for your assigned hostel")

    hostel_data = first_data(await run_db(
        lambda: supabase_admin.table("hostel")
        .select("hostel_id, hostel_name")
        .eq("hostel_id", body.hostel_id)
        .maybe_single()
        .execute()
    ))
    if not hostel_data:
        raise HTTPException(status_code=404, detail="Hostel not found")

    try:
        result = await run_hostel_allotment(body.hostel_id, body.academic_year)
    except Exception:
        logger.exception("Allotment execution failed for hostel %s", body.hostel_id)
        raise HTTPException(status_code=500, detail="Allotment engine failed. Please try again.")

    return success_response("Allotment completed", result)


# ── GET /api/v1/allotment/results ────────────────────────────────────────────
@router.get("/results")
async def get_allotment_results(
    academic_year: Optional[str] = None,
    user=_warden_admin,
):
    warden_hostel_id = await _get_warden_hostel_id(user)

    def _query():
        q = (
            supabase_admin.table("v_allocation_result")
            .select("*")
            .order("allocation_date", desc=True)
        )
        if warden_hostel_id is not None:
            q = q.eq("hostel_id", warden_hostel_id)
        if academic_year:
            q = q.eq("academic_year", academic_year)
        return q.execute()

    resp = await run_db(_query)
    return success_response("Allotment results", list_data(resp))


# ── GET /api/v1/allotment/hostel/{hostel_id} ─────────────────────────────────
@router.get("/hostel/{hostel_id}")
async def get_hostel_allotment_results(
    hostel_id: int,
    academic_year: Optional[str] = None,
    user=_warden_admin,
):
    warden_hostel_id = await _get_warden_hostel_id(user)
    if warden_hostel_id is not None and hostel_id != warden_hostel_id:
        raise HTTPException(status_code=403, detail="Access forbidden: results belong to another hostel")

    def _query():
        q = (
            supabase_admin.table("v_allocation_result")
            .select("*")
            .eq("hostel_id", hostel_id)
            .order("allocation_date", desc=True)
        )
        if academic_year:
            q = q.eq("academic_year", academic_year)
        return q.execute()

    resp = await run_db(_query)
    return success_response("Hostel allotment results", list_data(resp))


# ── PATCH /api/v1/allotment/{allocation_id}/cancel ───────────────────────────
@router.patch("/{allocation_id}/cancel")
async def cancel_allocation(allocation_id: int, user=_warden_admin):
    warden_hostel_id = await _get_warden_hostel_id(user)

    existing = first_data(await run_db(
        lambda: supabase_admin.table("allocation")
        .select("allocation_id, hostel_id")
        .eq("allocation_id", allocation_id)
        .maybe_single()
        .execute()
    ))
    if not existing:
        raise HTTPException(status_code=404, detail="Allocation not found")

    if warden_hostel_id is not None and existing.get("hostel_id") != warden_hostel_id:
        raise HTTPException(status_code=403, detail="Access forbidden: allocation belongs to another hostel")

    resp = await run_db(
        lambda: supabase_admin.table("allocation")
        .update({"status": "Cancelled"})
        .eq("allocation_id", allocation_id)
        .execute()
    )
    rows = list_data(resp)
    return success_response("Allocation cancelled", rows[0] if rows else None)


# ── GET /api/v1/allotment/residents ──────────────────────────────────────────
@router.get("/residents")
async def get_residents(
    hostel_id: Optional[int] = None,
    academic_year: Optional[str] = None,
    user=_warden_admin,
):
    warden_hostel_id = await _get_warden_hostel_id(user)
    target_hostel_id = warden_hostel_id if warden_hostel_id is not None else hostel_id

    def _query():
        q = (
            supabase_admin.table("allocation")
            .select(
                "allocation_id, status, allocation_date, category, hostel_id, "
                "application(application_id, academic_year, student(student_id, first_name, middle_name, last_name, college_id, gender))"
            )
            .eq("status", "Active")
            .order("allocation_date", desc=True)
        )
        if target_hostel_id:
            q = q.eq("hostel_id", target_hostel_id)
        return q.execute()

    rows = list_data(await run_db(_query))
    if academic_year:
        def _year(row):
            app = row.get("application")
            if isinstance(app, list):
                app = app[0] if app else {}
            return str((app or {}).get("academic_year", "")).strip()
        rows = [r for r in rows if _year(r) == academic_year.strip()]

    return success_response("Residents fetched", rows)


# ── POST /api/v1/allotment/vacate ─────────────────────────────────────────────
@router.post("/vacate")
async def vacate_allocations(allocation_ids: List[int] = Body(...), user=_warden_admin):
    if not allocation_ids:
        raise HTTPException(status_code=400, detail="No allocation IDs provided")

    warden_hostel_id = await _get_warden_hostel_id(user)
    if warden_hostel_id is not None:
        allocs = list_data(await run_db(
            lambda: supabase_admin.table("allocation")
            .select("allocation_id, hostel_id")
            .in_("allocation_id", allocation_ids)
            .execute()
        ))
        if not allocs or any(a.get("hostel_id") != warden_hostel_id for a in allocs):
            raise HTTPException(status_code=403, detail="Access forbidden: one or more allocations belong to another hostel")

    resp = await run_db(
        lambda: supabase_admin.table("allocation")
        .update({"status": "Vacated"})
        .in_("allocation_id", allocation_ids)
        .execute()
    )
    rows = list_data(resp)
    return success_response(f"Vacated {len(rows)} allocations", rows)


# ── POST /api/v1/allotment/compute-scores ────────────────────────────────────
@router.post("/compute-scores")
async def compute_merit_scores(body: ComputeScoresRequest, user=Depends(require_role(["admin"]))):
    await run_db(
        lambda: supabase_admin.rpc("compute_merit_scores", {"p_academic_year": body.academic_year}).execute()
    )
    return success_response("Merit scores computed")
