import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config.supabase import supabase_admin
from app.middleware.auth import get_user_role, require_role
from app.utils.db import first_data, list_data, run_db
from app.utils.response import success_response

logger = logging.getLogger("rit.document")
router = APIRouter(prefix="/api/v1/document", tags=["Documents"])

ALLOWED_DOC_TYPES = {
    "Income_Certificate",
    "Distance_Proof",
    "PWD_Certificate",
    "BPL_Certificate",
    "Caste_Certificate",
    "Other",
}
ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
}
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}


def _is_valid_doc_type(doc_type: str) -> bool:
    return doc_type in ALLOWED_DOC_TYPES or bool(re.fullmatch(r"Category_[A-Za-z0-9_]{1,32}", doc_type))


def _matches_magic_bytes(contents: bytes, content_type: Optional[str]) -> bool:
    if len(contents) < 4:
        return False
    if contents.startswith(b"%PDF-"):
        return content_type in (None, "application/pdf")
    if contents.startswith(b"\xff\xd8\xff"):
        return content_type in (None, "image/jpeg", "image/jpg")
    if contents.startswith(b"\x89PNG\r\n\x1a\n"):
        return content_type in (None, "image/png")
    if contents[:4] == b"RIFF" and contents[8:12] == b"WEBP":
        return content_type in (None, "image/webp")
    return False


def _sanitize_filename(filename: Optional[str]) -> str:
    base = os.path.basename(filename or "document")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned[:100] or "document"


async def _get_student_id(user_id: str, email: Optional[str] = None) -> int:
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


# ── POST /api/v1/document/upload ─────────────────────────────────────────────
@router.post("/upload", status_code=201)
async def upload_document(
    document_type: str = Form(...),
    file: UploadFile = File(...),
    user=Depends(require_role(["student"])),
):
    if not _is_valid_doc_type(document_type):
        raise HTTPException(status_code=400, detail="Unsupported document type.")

    safe_name = _sanitize_filename(file.filename)
    _, ext = os.path.splitext(safe_name.lower())
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Invalid file extension. Allowed: PDF, JPG, PNG, WEBP.")

    if file.content_type and file.content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=400, detail="Invalid file content type.")

    MAX_SIZE = 5 * 1024 * 1024
    contents = await file.read()
    if not contents or len(contents) > MAX_SIZE:
        raise HTTPException(status_code=400, detail="File must be non-empty and under 5 MB.")

    if not _matches_magic_bytes(contents, file.content_type):
        raise HTTPException(status_code=400, detail="File signature does not match a valid PDF or image.")

    student_id = await _get_student_id(str(user.id), user.email)
    file_path = f"{student_id}/{document_type}/{int(time.time())}_{safe_name}"

    try:
        await run_db(
            lambda: supabase_admin.storage.from_("student-documents").upload(
                path=file_path,
                file=contents,
                file_options={"content-type": file.content_type or "application/octet-stream", "upsert": "true"},
            )
        )
    except Exception:
        logger.exception("Storage upload failed for student %s", student_id)
        raise HTTPException(status_code=400, detail="Storage upload failed.")

    try:
        db_resp = await run_db(
            lambda: supabase_admin.table("student_document")
            .upsert(
                {
                    "student_id": student_id,
                    "document_type": document_type,
                    "file_path": file_path,
                    "verification_status": "Pending",
                },
                on_conflict="student_id,document_type",
            )
            .execute()
        )
    except Exception:
        logger.exception("Document metadata upsert failed for student %s", student_id)
        raise HTTPException(status_code=400, detail="Failed to save document metadata.")

    rows = list_data(db_resp)
    return success_response("Document uploaded", rows[0] if rows else None)


# ── GET /api/v1/document/my ──────────────────────────────────────────────────
@router.get("/my")
async def get_my_documents(user=Depends(require_role(["student"]))):
    student_id = await _get_student_id(str(user.id), user.email)

    resp = await run_db(
        lambda: supabase_admin.table("student_document")
        .select("*")
        .eq("student_id", student_id)
        .execute()
    )
    return success_response("Documents", list_data(resp))


# ── PATCH /api/v1/document/{document_id}/verify ──────────────────────────────
@router.patch("/{document_id}/verify")
async def verify_document(
    document_id: int,
    status: str = Form(...),        # 'Verified' or 'Rejected'
    remarks: Optional[str] = Form(None),
    user=Depends(require_role(["advisor", "admin"])),
):
    if status not in ("Verified", "Rejected"):
        raise HTTPException(status_code=400, detail="Status must be 'Verified' or 'Rejected'")

    doc_row = first_data(await run_db(
        lambda: supabase_admin.table("student_document")
        .select("document_id, student_id")
        .eq("document_id", document_id)
        .maybe_single()
        .execute()
    ))
    if not doc_row:
        raise HTTPException(status_code=404, detail="Document not found")

    advisor_data = first_data(await run_db(
        lambda: supabase_admin.table("class_advisor")
        .select("advisor_id")
        .eq("auth_uid", str(user.id))
        .maybe_single()
        .execute()
    ))
    advisor_id = advisor_data["advisor_id"] if advisor_data else None

    if get_user_role(user) == "advisor":
        if not advisor_id:
            raise HTTPException(status_code=403, detail="Advisor profile not found")
        stu_row = first_data(await run_db(
            lambda: supabase_admin.table("student")
            .select("student_id, class(advisor_id)")
            .eq("student_id", doc_row["student_id"])
            .maybe_single()
            .execute()
        ))
        cls_obj = (stu_row or {}).get("class")
        if isinstance(cls_obj, list):
            cls_obj = cls_obj[0] if cls_obj else {}
        if not stu_row or (cls_obj or {}).get("advisor_id") != advisor_id:
            raise HTTPException(status_code=403, detail="Access forbidden: document belongs to another class")

    clean_remarks = remarks.strip() if remarks else None
    resp = await run_db(
        lambda: supabase_admin.table("student_document")
        .update({
            "verification_status": status,
            "verified_by": advisor_id,
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "remarks": clean_remarks,
        })
        .eq("document_id", document_id)
        .execute()
    )
    rows = list_data(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="Document not found")

    return success_response("Document status updated", rows[0])
