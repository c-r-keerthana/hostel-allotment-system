"""
Hostel Allotment Engine — RIT Kottayam
=========================================
Implements the two-phase merit-based hostel allotment algorithm.

Phase 1 — Reserved seats (configured %, default 20% of available capacity):
    Within reserved candidates, ranked by merit score descending.

Phase 2 — General seats (remaining capacity):
    All unallotted approved applicants ranked purely by merit score descending.

Merit Score Formula (0.00 - 100.00 scale, matching UI MeritScoreBar):
    income_score   = 1 - (income / max_income)      <- lower income = higher score
    distance_score = distance / max_distance         <- farther = higher score
    merit_score    = round((0.5 * income_score + 0.5 * distance_score) * 100, 2)
"""

import asyncio
import logging
import math
from datetime import date
from typing import Dict, List

import httpx

from app.config.supabase import supabase_admin
from app.utils.db import first_data, list_data, run_db

logger = logging.getLogger("rit.allotment_engine")


def _match_year(app_year, target_year) -> bool:
    ay = str(app_year or "").strip().lower()
    ty = str(target_year or "").strip().lower()
    return ay == ty or (ay in ty and len(ay) >= 4) or (ty in ay and len(ty) >= 4)


def _compute_merit_scores(applications: List[Dict]) -> List[Dict]:
    """
    Normalise income and distance across all applications and
    compute a merit score in [0.00, 100.00] for each.
    """
    if not applications:
        return []

    incomes = [a.get("family_annual_income") for a in applications if a.get("family_annual_income") is not None]
    distances = [a.get("distance_from_college") for a in applications if a.get("distance_from_college") is not None]

    max_income = max(incomes) if incomes else 1.0
    max_distance = max(distances) if distances else 1.0

    if max_income <= 0:
        max_income = 1.0
    if max_distance <= 0:
        max_distance = 1.0

    for app in applications:
        income = max(0.0, float(app.get("family_annual_income") or 0.0))
        distance = max(0.0, float(app.get("distance_from_college") or 0.0))

        income_score = max(0.0, 1.0 - (income / max_income))
        distance_score = min(1.0, distance / max_distance)
        app["merit_score"] = round((0.5 * income_score + 0.5 * distance_score) * 100.0, 2)

    return applications


async def run_hostel_allotment(hostel_id: int, academic_year: str) -> Dict:
    """
    Main entry point called by the allotment route.
    Returns a summary dict.
    """
    # 1. Fetch hostel and system configuration in parallel
    hostel_resp, config_resp = await asyncio.gather(
        run_db(lambda: supabase_admin.table("hostel").select("*").eq("hostel_id", hostel_id).maybe_single().execute()),
        run_db(lambda: supabase_admin.table("system_config").select("config_value").eq("config_key", "reservation_percentage").maybe_single().execute()),
    )

    hostel = first_data(hostel_resp)
    if not hostel:
        raise ValueError(f"Hostel {hostel_id} not found")

    res_percent = 20
    cfg_data = first_data(config_resp)
    if cfg_data and cfg_data.get("config_value") is not None:
        try:
            res_percent = max(0, min(100, int(cfg_data["config_value"])))
        except (ValueError, TypeError):
            pass

    hostel_type = hostel.get("hostel_type", "MH")
    total_capacity = int(hostel.get("total_capacity") or 0)

    # 2. Count seats occupied by other years & clean up stale allocations for target academic_year
    existing_active_resp = await run_db(
        lambda: supabase_admin.table("allocation")
        .select("allocation_id, application_id, application(academic_year)")
        .eq("hostel_id", hostel_id)
        .eq("status", "Active")
        .execute()
    )

    occupied_by_others = 0
    ids_to_del = []
    for item in list_data(existing_active_resp):
        app_data = item.get("application")
        if isinstance(app_data, list):
            app_data = app_data[0] if app_data else None
        if isinstance(app_data, dict):
            ay = app_data.get("academic_year")
            if _match_year(ay, academic_year):
                ids_to_del.append(item["allocation_id"])
            else:
                occupied_by_others += 1

    available_capacity = max(0, total_capacity - occupied_by_others)
    logger.info(
        "Hostel %s capacity: total=%s occupied_other=%s available=%s",
        hostel_id, total_capacity, occupied_by_others, available_capacity,
    )

    if ids_to_del:
        await run_db(
            lambda: supabase_admin.table("allocation")
            .delete()
            .in_("allocation_id", ids_to_del)
            .execute()
        )
        logger.info("Cleaned up %d existing allocations for %s", len(ids_to_del), academic_year)

    reserved_seats = math.floor(available_capacity * (res_percent / 100))
    gender_filter = "Female" if hostel_type == "LH" else "Male"

    # 3. Fetch all approved applications for the matching academic year and hostel gender
    apps_resp = await run_db(
        lambda: supabase_admin.table("application")
        .select("*, student (*)")
        .eq("status", "Approved")
        .execute()
    )

    def _get_gender(app_data):
        student = app_data.get("student")
        if not student:
            return None
        if isinstance(student, list):
            student = student[0] if student else None
        if isinstance(student, dict):
            g = student.get("gender")
            return g.strip().capitalize() if g else None
        return None

    all_apps: List[Dict] = [
        a for a in list_data(apps_resp)
        if _match_year(a.get("academic_year"), academic_year) and _get_gender(a) == gender_filter
    ]

    if not all_apps:
        return {
            "hostel_id": hostel_id,
            "hostel_name": hostel.get("hostel_name", "Unknown"),
            "academic_year": academic_year,
            "total_allocated": 0,
            "reserved_allocated": 0,
            "general_allocated": 0,
            "message": f"No approved {gender_filter} applications found for {academic_year}.",
        }

    # 4. Compute merit scores (0-100 scale) and sync to DB concurrently
    all_apps = _compute_merit_scores(all_apps)

    supabase_url = supabase_admin.supabase_url
    supabase_key = supabase_admin.supabase_key
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }

    async def update_app(client: httpx.AsyncClient, a_to_update: Dict):
        app_id = a_to_update["application_id"]
        url = f"{supabase_url}/rest/v1/application?application_id=eq.{app_id}"
        payload = {"merit_score": a_to_update["merit_score"]}
        try:
            await client.patch(url, headers=headers, json=payload, timeout=20.0)
        except Exception:
            logger.warning("Failed to update merit score for application %s", app_id)

    chunk_size = 100
    async with httpx.AsyncClient() as client:
        for i in range(0, len(all_apps), chunk_size):
            chunk = all_apps[i:i + chunk_size]
            tasks = [update_app(client, a) for a in chunk if a.get("application_id")]
            if tasks:
                await asyncio.gather(*tasks)

    # 5. Exclude students already allotted in ANY hostel for this academic year
    raw_active = await run_db(
        lambda: supabase_admin.table("allocation")
        .select("allocation_id, application_id, application(student_id, academic_year)")
        .eq("status", "Active")
        .execute()
    )

    already_allotted_student_ids = set()
    for item in list_data(raw_active):
        app_data = item.get("application")
        if isinstance(app_data, list):
            app_data = app_data[0] if app_data else None
        if isinstance(app_data, dict):
            if _match_year(app_data.get("academic_year"), academic_year):
                already_allotted_student_ids.add(app_data.get("student_id"))

    unallotted = [a for a in all_apps if a["student_id"] not in already_allotted_student_ids]

    total_allocated = 0
    reserved_allocated = 0
    general_allocated = 0
    today_str = str(date.today())

    # 6. PHASE 1 — Reserved seat allocation
    cat_resp = await run_db(
        lambda: supabase_admin.table("benefit_category").select("*").eq("is_active", True).execute()
    )
    active_categories = list_data(cat_resp)
    active_cat_map = {c["id"]: c for c in active_categories}

    reserved_candidates = []
    for app in unallotted:
        selected_ids = app.get("selected_category_ids") or []
        has_benefit = any(cid in active_cat_map for cid in selected_ids) or bool(
            app.get("pwd_status") or app.get("bpl_status") or app.get("sc_st_status")
        )
        if has_benefit:
            reserved_candidates.append(app)

    reserved_candidates.sort(key=lambda a: -a.get("merit_score", 0))
    allocations_to_insert = []

    for app in reserved_candidates:
        if total_allocated >= reserved_seats:
            break

        category_enum = "General"
        selected_ids = app.get("selected_category_ids") or []
        matched_cat = next((active_cat_map[cid] for cid in selected_ids if cid in active_cat_map), None)
        if matched_cat:
            category_enum = f"Reserved_{matched_cat['code']}"
        elif app.get("pwd_status"):
            category_enum = "Reserved_PWD"
        elif app.get("bpl_status"):
            category_enum = "Reserved_BPL"
        elif app.get("sc_st_status"):
            category_enum = "Reserved_SCST"

        allocations_to_insert.append({
            "application_id": app["application_id"],
            "hostel_id": hostel_id,
            "allocation_date": today_str,
            "status": "Active",
            "category": category_enum,
        })
        already_allotted_student_ids.add(app["student_id"])
        total_allocated += 1
        reserved_allocated += 1

    # 7. PHASE 2 — General seat allocation
    remaining_seats = max(0, available_capacity - total_allocated)
    general_candidates = sorted(
        [a for a in unallotted if a["student_id"] not in already_allotted_student_ids],
        key=lambda a: -a.get("merit_score", 0),
    )

    for app in general_candidates:
        if remaining_seats <= 0:
            break
        allocations_to_insert.append({
            "application_id": app["application_id"],
            "hostel_id": hostel_id,
            "allocation_date": today_str,
            "status": "Active",
            "category": "General",
        })
        total_allocated += 1
        general_allocated += 1
        remaining_seats -= 1

    # 8. Finalize insertions in bulk
    if allocations_to_insert:
        app_ids = [a["application_id"] for a in allocations_to_insert]
        await run_db(
            lambda: supabase_admin.table("allocation").delete().in_("application_id", app_ids).execute()
        )
        await run_db(
            lambda: supabase_admin.table("allocation").insert(allocations_to_insert).execute()
        )

    return {
        "hostel_id": hostel_id,
        "hostel_name": hostel.get("hostel_name"),
        "academic_year": academic_year,
        "total_allocated": total_allocated,
        "reserved_allocated": reserved_allocated,
        "general_allocated": general_allocated,
        "message": f"Successfully processed {total_allocated} allotments.",
    }
