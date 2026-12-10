import asyncio
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from app.config.supabase import supabase_admin
from app.middleware.auth import get_user_role, require_role
from app.schemas.application import ApplicationResubmitRequest, ApplicationSubmitRequest
from app.utils.db import first_data, list_data, run_db
from app.utils.response import success_response

logger = logging.getLogger("rit.application")
router = APIRouter(prefix="/api/v1/application", tags=["Application"])


def _calculate_merit_score(income: float, distance: float) -> float:
    income_pts = max(0.0, 50.0 - (max(0.0, income) / 100000.0) * 5.0)
    dist_pts = min(50.0, (max(0.0, distance) / 500.0) * 50.0)
    return round(income_pts + dist_pts, 2)


def _is_deadline_passed(deadline_str: Optional[str]) -> bool:
    if not deadline_str or not isinstance(deadline_str, str):
        return False
    try:
        if "Z" in deadline_str:
            deadline = datetime.fromisoformat(deadline_str.replace("Z", "+00:00"))
        else:
            deadline = datetime.fromisoformat(deadline_str)
        return datetime.now().astimezone() > deadline.astimezone()
    except (ValueError, TypeError):
        return False


def _validate_doc_ownership(doc_path: str, auth_uid: str, student_id: int) -> None:
    if not (doc_path.startswith(f"{auth_uid}/") or doc_path.startswith(f"{student_id}/")):
        raise HTTPException(status_code=403, detail="Invalid document ownership reference")


async def _get_student_id(user_id: str, email: str = None) -> int:
    data = first_data(await run_db(
        lambda: supabase_admin.table("student")
        .select("student_id")
        .eq("auth_uid", user_id)
        .maybe_single()
        .execute()
    ))

    if not data and email:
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


# ── POST /api/v1/application ─────────────────────────────────────────────────
@router.post("", status_code=201)
async def submit_application(
    body: ApplicationSubmitRequest,
    user=Depends(require_role(["student"])),
):
    uid = str(user.id)
    student_res, config_res = await asyncio.gather(
        run_db(lambda: supabase_admin.table("student").select("student_id, class(advisor_id)").eq("auth_uid", uid).maybe_single().execute()),
        run_db(lambda: supabase_admin.table("system_config").select("config_value").eq("config_key", "application_deadline").maybe_single().execute()),
    )

    student_data = first_data(student_res)
    if not student_data and user.email:
        fallback_res = await run_db(
            lambda: supabase_admin.table("student")
            .select("student_id, class(advisor_id)")
            .ilike("email", user.email)
            .maybe_single()
            .execute()
        )
        student_data = first_data(fallback_res)

    if not student_data:
        raise HTTPException(status_code=404, detail="Student record not found. Please contact the office.")

    student_id = student_data.get("student_id")
    cls_obj = student_data.get("class")
    if isinstance(cls_obj, list):
        cls_obj = cls_obj[0] if cls_obj else {}
    advisor_id = (cls_obj or {}).get("advisor_id")

    if not student_id:
        raise HTTPException(status_code=400, detail="Profile incomplete: student record not found.")
    if not advisor_id:
        raise HTTPException(
            status_code=400,
            detail="Your profile is not assigned to a Class/Advisor. Please contact the office.",
        )

    cfg_data = first_data(config_res)
    if cfg_data and _is_deadline_passed(cfg_data.get("config_value")):
        raise HTTPException(status_code=403, detail="Application deadline has passed.")

    existing = first_data(await run_db(
        lambda: supabase_admin.table("application")
        .select("application_id")
        .eq("student_id", student_id)
        .eq("academic_year", body.academic_year)
        .maybe_single()
        .execute()
    ))
    if existing:
        raise HTTPException(status_code=409, detail="Already applied for this academic year.")

    if body.documents:
        for doc in body.documents:
            _validate_doc_ownership(doc.path, uid, student_id)

    merit_score = _calculate_merit_score(body.family_annual_income, body.distance_from_college)
    app_vals = {
        "student_id": student_id,
        "advisor_id": advisor_id,
        "academic_year": body.academic_year,
        "family_annual_income": body.family_annual_income,
        "distance_from_college": body.distance_from_college,
        "bpl_status": body.bpl_status,
        "pwd_status": body.pwd_status,
        "sc_st_status": body.sc_st_status,
        "home_address": body.home_address,
        "guardian_name": body.guardian_name,
        "guardian_contact": body.guardian_contact,
        "merit_score": merit_score,
        "status": "Pending",
        "selected_category_ids": body.selected_category_ids,
    }

    a_task = run_db(lambda: supabase_admin.table("application").insert(app_vals).execute())
    p_task = run_db(lambda: supabase_admin.table("student_academics").upsert({
        "student_id": student_id,
        "family_annual_income": body.family_annual_income,
        "distance_from_college": body.distance_from_college,
        "bpl_status": body.bpl_status,
        "pwd_status": body.pwd_status,
        "sc_st_status": body.sc_st_status,
    }).execute())

    d_tasks = []
    if body.documents:
        for doc in body.documents:
            d_tasks.append(run_db(
                lambda p=doc.path, t=doc.docType: supabase_admin.table("student_document").upsert({
                    "student_id": student_id,
                    "document_type": t,
                    "file_path": p,
                    "verification_status": "Pending",
                }, on_conflict="student_id,document_type").execute()
            ))

    results = await asyncio.gather(a_task, p_task, *d_tasks)
    inserted = list_data(results[0])
    return success_response("Application submitted", inserted[0] if inserted else None)


# ── GET /api/v1/application/my ───────────────────────────────────────────────
@router.get("/my")
async def get_my_application(user=Depends(require_role(["student"]))):
    student_id = await _get_student_id(str(user.id), user.email)

    data = first_data(await run_db(
        lambda: supabase_admin.table("application")
        .select("""
            *,
            student (
                first_name, middle_name, last_name, college_id,
                class ( degree_program, department, year, division )
            ),
            allocation (
                allocation_id, allocation_date, status, category,
                hostel ( hostel_name, hostel_type )
            )
        """)
        .eq("student_id", student_id)
        .order("academic_year", desc=True)
        .limit(1)
        .maybe_single()
        .execute()
    ))
    if not data:
        raise HTTPException(status_code=404, detail="No application found")
    return success_response("Application", data)


# ── PUT /api/v1/application/my ───────────────────────────────────────────────
@router.put("/my")
async def resubmit_application(
    body: ApplicationResubmitRequest,
    user=Depends(require_role(["student"])),
):
    uid = str(user.id)
    student_id = await _get_student_id(uid, user.email)

    existing = first_data(await run_db(
        lambda: supabase_admin.table("application")
        .select("application_id, status")
        .eq("student_id", student_id)
        .eq("academic_year", body.academic_year)
        .in_("status", ["Pending", "Returned"])
        .maybe_single()
        .execute()
    ))
    if not existing:
        raise HTTPException(status_code=404, detail="No editable application found for this year")

    cfg_data = first_data(await run_db(
        lambda: supabase_admin.table("system_config")
        .select("config_value")
        .eq("config_key", "application_deadline")
        .maybe_single()
        .execute()
    ))
    # Allow editing a 'Returned' application even after the initial submission deadline
    if existing.get("status") != "Returned" and cfg_data and _is_deadline_passed(cfg_data.get("config_value")):
        raise HTTPException(
            status_code=403,
            detail="The deadline for editing applications has passed.",
        )

    if body.documents:
        for doc in body.documents:
            _validate_doc_ownership(doc.path, uid, student_id)

    merit_score = _calculate_merit_score(body.family_annual_income, body.distance_from_college)
    updates = {
        "family_annual_income": body.family_annual_income,
        "distance_from_college": body.distance_from_college,
        "merit_score": merit_score,
        "status": "Pending",
        "remarks": None,
    }
    if body.home_address:
        updates["home_address"] = body.home_address
    if body.guardian_name:
        updates["guardian_name"] = body.guardian_name
    if body.guardian_contact:
        updates["guardian_contact"] = body.guardian_contact
    if body.bpl_status is not None:
        updates["bpl_status"] = body.bpl_status
    if body.pwd_status is not None:
        updates["pwd_status"] = body.pwd_status
    if body.sc_st_status is not None:
        updates["sc_st_status"] = body.sc_st_status
    if body.selected_category_ids is not None:
        updates["selected_category_ids"] = body.selected_category_ids

    resp = await run_db(
        lambda: supabase_admin.table("application")
        .update(updates)
        .eq("application_id", existing["application_id"])
        .execute()
    )

    if body.documents:
        d_tasks = [
            run_db(
                lambda p=doc.path, t=doc.docType: supabase_admin.table("student_document").upsert({
                    "student_id": student_id,
                    "document_type": t,
                    "file_path": p,
                    "verification_status": "Pending",
                }, on_conflict="student_id,document_type").execute()
            )
            for doc in body.documents
        ]
        if d_tasks:
            await asyncio.gather(*d_tasks)

    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="No application found to update")
    return success_response("Application resubmitted", rows[0])


# ── GET /api/v1/application/{application_id} ────────────────────────────────
@router.get("/{application_id}")
async def get_application_by_id(
    application_id: int,
    user=Depends(require_role(["admin", "advisor"])),
):
    data = first_data(await run_db(
        lambda: supabase_admin.table("application")
        .select("""
            *,
            student (
                college_id, first_name, middle_name, last_name, gender,
                class ( degree_program, department, year, division )
            )
        """)
        .eq("application_id", application_id)
        .maybe_single()
        .execute()
    ))
    if not data:
        raise HTTPException(status_code=404, detail="Application not found")

    if get_user_role(user) == "advisor":
        adv_data = first_data(await run_db(
            lambda: supabase_admin.table("class_advisor")
            .select("advisor_id")
            .eq("auth_uid", str(user.id))
            .maybe_single()
            .execute()
        ))
        if not adv_data or data.get("advisor_id") != adv_data.get("advisor_id"):
            raise HTTPException(status_code=403, detail="Access forbidden: application belongs to another class advisor")

    return success_response("Application", data)


# ── GET /api/v1/application ──────────────────────────────────────────────────
@router.get("/")
async def get_all_applications(
    status: Optional[str] = None,
    academic_year: Optional[str] = None,
    gender: Optional[str] = None,
    department: Optional[str] = None,
    user=Depends(require_role(["admin"])),
):
    def _query():
        q = (
            supabase_admin.table("v_application_dashboard")
            .select("*")
            .order("merit_score", desc=True)
        )
        if status:
            q = q.eq("status", status)
        if academic_year:
            q = q.eq("academic_year", academic_year)
        if gender:
            q = q.eq("gender", gender)
        if department:
            q = q.eq("department", department)
        return q.execute()

    resp = await run_db(_query)
    return success_response("All Applications", list_data(resp))
