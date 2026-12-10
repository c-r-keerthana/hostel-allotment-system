from fastapi import APIRouter, Depends, HTTPException

from app.config.supabase import supabase_admin
from app.middleware.auth import get_current_user
from app.utils.db import first_data, list_data, run_db
from app.utils.response import success_response

router = APIRouter(prefix="/api/v1/hostel", tags=["Hostel"])


# ── GET /api/v1/hostel ───────────────────────────────────────────────────────
@router.get("/")
async def get_all_hostels(user=Depends(get_current_user)):
    hostels = list_data(await run_db(
        lambda: supabase_admin.table("v_hostel_occupancy").select("*").execute()
    ))

    res_percent = 20
    try:
        cfg_data = first_data(await run_db(
            lambda: supabase_admin.table("system_config")
            .select("config_value")
            .eq("config_key", "reservation_percentage")
            .maybe_single()
            .execute()
        ))
        if cfg_data and cfg_data.get("config_value") is not None:
            res_percent = max(0, min(100, int(cfg_data["config_value"])))
    except Exception:
        pass

    wardens_resp = await run_db(
        lambda: supabase_admin.table("warden")
        .select("warden_id, name, contact_no, hostel_id")
        .execute()
    )
    warden_map = {}
    for w in list_data(wardens_resp):
        if w.get("hostel_id"):
            warden_map[w["hostel_id"]] = w

    for h in hostels:
        cap = h.get("total_capacity") or 0
        h["reserved_seats"] = round(cap * res_percent / 100)
        warden = warden_map.get(h["hostel_id"])
        h["warden_name"] = warden["name"] if warden else None
        h["warden_contact_no"] = warden["contact_no"] if warden else None
        h["warden_id"] = warden["warden_id"] if warden else None

    return success_response("Hostels", hostels)


# ── GET /api/v1/hostel/{hostel_id} ───────────────────────────────────────────
@router.get("/{hostel_id}")
async def get_hostel_by_id(hostel_id: int, user=Depends(get_current_user)):
    data = first_data(await run_db(
        lambda: supabase_admin.table("hostel")
        .select("*, warden(warden_id, name, contact_no, hostel_id)")
        .eq("hostel_id", hostel_id)
        .maybe_single()
        .execute()
    ))
    if not data:
        raise HTTPException(status_code=404, detail="Hostel not found")
    return success_response("Hostel", data)


# ── GET /api/v1/hostel/{hostel_id}/occupancy ─────────────────────────────────
@router.get("/{hostel_id}/occupancy")
async def get_hostel_occupancy(hostel_id: int, user=Depends(get_current_user)):
    data = first_data(await run_db(
        lambda: supabase_admin.table("v_hostel_occupancy")
        .select("*")
        .eq("hostel_id", hostel_id)
        .maybe_single()
        .execute()
    ))
    if not data:
        raise HTTPException(status_code=404, detail="Hostel not found")
    return success_response("Hostel occupancy", data)
