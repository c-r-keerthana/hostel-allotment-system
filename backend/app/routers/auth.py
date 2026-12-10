import logging
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from app.config.supabase import supabase_admin
from app.middleware.auth import get_current_user, get_user_role
from app.middleware.rate_limit import rate_limit
from app.schemas.auth import StudentRegisterRequest
from app.services.email_service import send_password_reset_email
from app.utils.db import first_data, run_db
from app.utils.response import success_response

logger = logging.getLogger("rit.auth.router")
router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


class ResetRequest(BaseModel):
    email: EmailStr


# ── GET /api/v1/auth/me ──────────────────────────────────────────────────────
@router.get("/me")
async def get_authenticated_identity(user=Depends(get_current_user)):
    """Returns the server-verified identity and role for the current session."""
    role = get_user_role(user)
    return success_response("Authenticated identity", {
        "uid": str(user.id),
        "email": user.email,
        "role": role,
    })


# ── POST /api/v1/auth/register/student ─────────────────────────────────────────
@router.post("/register/student", dependencies=[Depends(rate_limit(max_requests=10, window_seconds=300))])
async def register_student(req: StudentRegisterRequest):
    """
    Registers a new student by creating a Supabase Auth User
    and inserting primary records into public.student and public.student_academics.
    """
    auth_uid = None
    try:
        # Verify class exists before creating auth account
        cls_row = first_data(await run_db(
            lambda: supabase_admin.table("class")
            .select("class_id, department")
            .eq("class_id", req.class_id)
            .maybe_single()
            .execute()
        ))
        if not cls_row:
            raise HTTPException(status_code=400, detail="Selected class does not exist.")

        # 1. Create Supabase Auth User with authoritative role in app_metadata
        auth_user = await run_db(
            lambda: supabase_admin.auth.admin.create_user({
                "email": req.email,
                "password": req.password,
                "app_metadata": {"role": "student"},
                "user_metadata": {
                    "role": "student",
                    "full_name": f"{req.first_name} {req.last_name}"
                },
                "email_confirm": True,
            })
        )

        if not auth_user or not auth_user.user:
            raise HTTPException(status_code=400, detail="Failed to create institutional auth record.")

        auth_uid = str(auth_user.user.id)

        # 2. Insert into public.student table
        student_data = {
            "auth_uid": auth_uid,
            "email": req.email,
            "first_name": req.first_name,
            "middle_name": req.middle_name or "",
            "last_name": req.last_name,
            "college_id": req.college_id,
            "gender": req.gender,
            "date_of_birth": req.date_of_birth,
            "contact_number": req.contact_number,
            "class_id": req.class_id,
            "department": req.department or cls_row.get("department"),
        }

        db_resp = await run_db(
            lambda: supabase_admin.table("student").insert(student_data).execute()
        )
        if not db_resp or not db_resp.data:
            raise HTTPException(status_code=500, detail="Student profile creation failed.")

        student_id = db_resp.data[0]["student_id"]

        # 3. Create initial academics record
        academics_data = {
            "student_id": student_id,
            "year_of_study": req.year_of_study or 1,
            "family_annual_income": req.family_annual_income or 0,
            "distance_from_college": req.distance_from_college or 0,
            "bpl_status": req.bpl_status,
            "pwd_status": req.pwd_status,
            "sc_st_status": req.sc_st_status,
        }
        await run_db(
            lambda: supabase_admin.table("student_academics").insert(academics_data).execute()
        )

        return success_response("Student registration successful", {"uid": auth_uid})

    except HTTPException:
        if auth_uid:
            try:
                await run_db(lambda: supabase_admin.auth.admin.delete_user(auth_uid))
            except Exception:
                logger.exception("Failed to roll back auth user after registration error")
        raise
    except Exception as exc:
        if auth_uid:
            try:
                await run_db(lambda: supabase_admin.auth.admin.delete_user(auth_uid))
            except Exception:
                logger.exception("Failed to roll back auth user after registration error")
        err_text = str(exc)
        logger.warning("Student registration failed: %s", err_text)
        if "already been registered" in err_text.lower() or "23505" in err_text or "duplicate" in err_text.lower():
            raise HTTPException(
                status_code=409,
                detail="An account with this email or College ID already exists.",
            )
        raise HTTPException(
            status_code=400,
            detail="Registration could not be completed. Please verify your details.",
        )


# ── POST /api/v1/auth/request-reset ───────────────────────────────────────────
@router.post("/request-reset", dependencies=[Depends(rate_limit(max_requests=5, window_seconds=300))])
async def request_password_reset(request: ResetRequest, background_tasks: BackgroundTasks):
    """
    Generates a secure recovery link via Supabase Admin and
    dispatches a branded institutional email.
    """
    try:
        resp = await run_db(
            lambda: supabase_admin.auth.admin.generate_link(
                {"type": "recovery", "email": request.email}
            )
        )

        link = getattr(getattr(resp, "properties", None), "action_link", None)
        if not link:
            return {"message": "Success"}

        background_tasks.add_task(
            send_password_reset_email,
            request.email,
            link,
        )

        return {"message": "Success"}
    except Exception:
        logger.warning("Password reset link generation skipped/failed")
        return {"message": "Success"}
