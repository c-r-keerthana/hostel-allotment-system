import logging
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.config.supabase import supabase_admin
from app.middleware.auth import get_user_role, require_role
from app.schemas.application import AdvisorActionRequest
from app.services.email_service import send_application_status_email
from app.utils.db import first_data, list_data, run_db
from app.utils.response import success_response

logger = logging.getLogger("rit.advisor")
router = APIRouter(prefix="/api/v1/advisor", tags=["Advisor"])

_advisor = Depends(require_role(["advisor"]))
_any_staff = Depends(require_role(["advisor", "admin", "warden"]))


async def _get_advisor_id(user_id: str) -> int:
    data = first_data(await run_db(
        lambda: supabase_admin.table("class_advisor")
        .select("advisor_id")
        .eq("auth_uid", user_id)
        .maybe_single()
        .execute()
    ))
    if not data:
        raise HTTPException(status_code=404, detail="Advisor record not found")
    return data["advisor_id"]


async def _verify_staff_application_access(application_id: int, user) -> dict:
    """Fetch application + student and enforce advisor/warden scoping."""
    resp = await run_db(
        lambda: supabase_admin.table("application")
        .select("""
            *,
            student (
                student_id, college_id, first_name, middle_name, last_name, gender, date_of_birth, email, contact_number,
                class ( degree_program, department, year, division )
            )
        """)
        .eq("application_id", application_id)
        .maybe_single()
        .execute()
    )
    app_data = first_data(resp)
    if not app_data:
        raise HTTPException(status_code=404, detail="Application not found")

    if not app_data.get("student"):
        s_resp = await run_db(
            lambda: supabase_admin.table("student")
            .select("*, class(*)")
            .eq("student_id", app_data["student_id"])
            .maybe_single()
            .execute()
        )
        app_data["student"] = first_data(s_resp)

    role = get_user_role(user)
    if role == "advisor":
        advisor_id = await _get_advisor_id(str(user.id))
        if app_data.get("advisor_id") != advisor_id:
            raise HTTPException(status_code=403, detail="Access forbidden: application belongs to another class advisor")
    elif role == "warden":
        warden_data = first_data(await run_db(
            lambda: supabase_admin.table("warden")
            .select("hostel_id, hostel(hostel_type)")
            .eq("auth_uid", str(user.id))
            .maybe_single()
            .execute()
        ))
        hostel_info = (warden_data or {}).get("hostel")
        if isinstance(hostel_info, list):
            hostel_info = hostel_info[0] if hostel_info else None
        if not warden_data or not hostel_info:
            raise HTTPException(status_code=403, detail="Access forbidden: warden has no assigned hostel")
        expected_gender = "Female" if hostel_info.get("hostel_type") == "LH" else "Male"
        student_info = app_data.get("student")
        if isinstance(student_info, list):
            student_info = student_info[0] if student_info else None
        student_gender = ((student_info or {}).get("gender") or "").strip().capitalize()
        if student_gender != expected_gender:
            raise HTTPException(status_code=403, detail="Access forbidden: applicant is outside your hostel gender category")

    return app_data


# ── GET /api/v1/advisor/applications ────────────────────────────────────────
@router.get("/applications")
async def get_my_applications(
    status: Optional[str] = None,
    academic_year: Optional[str] = None,
    user=_advisor,
):
    advisor_id = await _get_advisor_id(str(user.id))

    def _query():
        q = (
            supabase_admin.table("application")
            .select("""
                *,
                student (
                    college_id, first_name, middle_name, last_name, gender, email, contact_number,
                    class ( degree_program, department, year, division )
                )
            """)
            .eq("advisor_id", advisor_id)
            .order("submitted_at", desc=True)
        )
        if status:
            q = q.eq("status", status)
        if academic_year:
            q = q.eq("academic_year", academic_year)
        return q.execute()

    apps = list_data(await run_db(_query))

    missing_ids = [a["student_id"] for a in apps if not a.get("student")]
    if missing_ids:
        students_resp = await run_db(
            lambda: supabase_admin.table("student")
            .select("*, class(*)")
            .in_("student_id", missing_ids)
            .execute()
        )
        student_map = {s["student_id"]: s for s in list_data(students_resp)}
        for a in apps:
            if not a.get("student"):
                a["student"] = student_map.get(a["student_id"])

    return success_response("Applications", apps)


# ── GET /api/v1/advisor/application/{application_id} ───────────────────────
@router.get("/application/{application_id}")
async def get_application_detail(application_id: int, user=_any_staff):
    app_data = await _verify_staff_application_access(application_id, user)
    return success_response("Application", app_data)


# ── PATCH /api/v1/advisor/application/{application_id}/approve ──────────────
@router.patch("/application/{application_id}/approve")
async def approve_application(
    application_id: int,
    body: AdvisorActionRequest,
    background_tasks: BackgroundTasks,
    user=_advisor,
):
    advisor_id = await _get_advisor_id(str(user.id))

    resp = await run_db(
        lambda: supabase_admin.table("application")
        .update({
            "status": "Approved",
            "reviewed_date": str(date.today()),
            "remarks": body.remarks,
        })
        .eq("application_id", application_id)
        .eq("advisor_id", advisor_id)
        .in_("status", ["Pending", "Under_Review"])
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Pending application not found for your class")

    app_data = rows[0]
    student_id = app_data["student_id"]

    try:
        await run_db(
            lambda: supabase_admin.table("student_document").update({
                "verification_status": "Verified",
                "verified_by": advisor_id,
                "verified_at": datetime.now(timezone.utc).isoformat(),
            }).eq("student_id", student_id).execute()
        )
    except Exception:
        logger.warning("Failed to bulk-verify documents for student %s", student_id)

    student_data = first_data(await run_db(
        lambda: supabase_admin.table("student")
        .select("email, first_name")
        .eq("student_id", student_id)
        .maybe_single()
        .execute()
    ))
    if student_data:
        background_tasks.add_task(
            send_application_status_email,
            student_data["email"],
            student_data["first_name"],
            "Approved",
        )

    return success_response("Application approved", app_data)


# ── PATCH /api/v1/advisor/application/{application_id}/reject ───────────────
@router.patch("/application/{application_id}/reject")
async def reject_application(
    application_id: int,
    body: AdvisorActionRequest,
    background_tasks: BackgroundTasks,
    user=_advisor,
):
    if not body.remarks:
        raise HTTPException(status_code=400, detail="Remarks are required when rejecting an application")

    advisor_id = await _get_advisor_id(str(user.id))

    resp = await run_db(
        lambda: supabase_admin.table("application")
        .update({
            "status": "Rejected",
            "reviewed_date": str(date.today()),
            "remarks": body.remarks,
        })
        .eq("application_id", application_id)
        .eq("advisor_id", advisor_id)
        .in_("status", ["Pending", "Under_Review"])
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Pending application not found for your class")

    app_data = rows[0]
    student_id = app_data["student_id"]

    try:
        await run_db(
            lambda: supabase_admin.table("student_document").update({
                "verification_status": "Rejected",
                "verified_by": advisor_id,
                "verified_at": datetime.now(timezone.utc).isoformat(),
                "remarks": body.remarks,
            }).eq("student_id", student_id).execute()
        )
    except Exception:
        logger.warning("Failed to mark documents rejected for student %s", student_id)

    student_data = first_data(await run_db(
        lambda: supabase_admin.table("student")
        .select("email, first_name")
        .eq("student_id", student_id)
        .maybe_single()
        .execute()
    ))
    if student_data:
        background_tasks.add_task(
            send_application_status_email,
            student_data["email"],
            student_data["first_name"],
            "Rejected",
            body.remarks,
        )

    return success_response("Application rejected", app_data)


# ── PATCH /api/v1/advisor/application/{application_id}/return ───────────────
@router.patch("/application/{application_id}/return")
async def return_application(
    application_id: int,
    body: AdvisorActionRequest,
    background_tasks: BackgroundTasks,
    user=_advisor,
):
    if not body.remarks:
        raise HTTPException(
            status_code=400,
            detail="Remarks are required when returning an application",
        )

    advisor_id = await _get_advisor_id(str(user.id))

    resp = await run_db(
        lambda: supabase_admin.table("application")
        .update({
            "status": "Returned",
            "remarks": body.remarks,
        })
        .eq("application_id", application_id)
        .eq("advisor_id", advisor_id)
        .in_("status", ["Pending", "Under_Review"])
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Pending application not found for your class")

    app_data = rows[0]
    student_id = app_data["student_id"]

    try:
        await run_db(
            lambda: supabase_admin.table("student_document").update({
                "verification_status": "Rejected",
                "verified_by": advisor_id,
                "verified_at": datetime.now(timezone.utc).isoformat(),
                "remarks": body.remarks,
            }).eq("student_id", student_id).execute()
        )
    except Exception:
        logger.warning("Failed to mark documents returned for student %s", student_id)

    student_data = first_data(await run_db(
        lambda: supabase_admin.table("student")
        .select("email, first_name")
        .eq("student_id", student_id)
        .maybe_single()
        .execute()
    ))
    if student_data:
        background_tasks.add_task(
            send_application_status_email,
            student_data["email"],
            student_data["first_name"],
            "Returned",
            body.remarks,
        )

    return success_response("Application returned for clarification", app_data)


# ── GET /api/v1/advisor/application/{application_id}/documents ───────────────
@router.get("/application/{application_id}/documents")
async def get_application_documents(application_id: int, user=_any_staff):
    app_data = await _verify_staff_application_access(application_id, user)

    docs_resp = await run_db(
        lambda: supabase_admin.table("student_document")
        .select("*")
        .eq("student_id", app_data["student_id"])
        .execute()
    )

    enriched = []
    for doc in list_data(docs_resp):
        try:
            res = await run_db(
                lambda p=doc["file_path"]: supabase_admin.storage.from_("student-documents").create_signed_url(p, 3600)
            )
            if isinstance(res, dict):
                doc["signed_url"] = res.get("signedURL") or res.get("signedUrl")
            else:
                doc["signed_url"] = str(res)
        except Exception:
            doc["signed_url"] = None
        enriched.append(doc)

    return success_response("Documents", enriched)
