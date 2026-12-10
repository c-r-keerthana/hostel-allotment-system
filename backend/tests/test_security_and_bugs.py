import asyncio
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from pydantic import ValidationError  # noqa: E402

import main  # noqa: E402
from app.middleware import auth as auth_mw  # noqa: E402
from app.middleware.rate_limit import InMemoryRateLimiter  # noqa: E402
from app.schemas.admin import CreateClassRequest, CreateHostelRequest  # noqa: E402
from app.schemas.application import ApplicationSubmitRequest  # noqa: E402
from app.services import allotment_engine, email_service  # noqa: E402


def _fake_user(uid: str, email: str = "u@rit.ac.in", app_meta=None, user_meta=None):
    return SimpleNamespace(
        id=uid,
        email=email,
        app_metadata=app_meta or {},
        user_metadata=user_meta or {},
    )


class SecurityAndBugFixTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def tearDown(self):
        main.app.dependency_overrides.clear()

    def test_unhandled_500_includes_cors_and_generic_message(self):
        with patch("app.routers.student.supabase_admin.table", side_effect=RuntimeError("secret db failure")):
            c = TestClient(main.app, raise_server_exceptions=False)
            resp = c.get("/api/v1/student/classes", headers={"Origin": "http://localhost:5173"})
            self.assertEqual(resp.status_code, 500)
            self.assertEqual(resp.headers.get("access-control-allow-origin"), "http://localhost:5173")
            self.assertNotIn("secret db failure", resp.text)
            self.assertIn("Service temporarily unavailable", resp.json()["detail"])

    def test_security_headers_present(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(resp.headers.get("x-frame-options"), "DENY")
        self.assertEqual(resp.headers.get("referrer-policy"), "strict-origin-when-cross-origin")

        # Auth check returns 401/403 with Cache-Control: no-store on /api/*
        api_resp = self.client.get("/api/v1/auth/me")
        self.assertIn(api_resp.status_code, (401, 403))
        self.assertEqual(api_resp.headers.get("cache-control"), "no-store")

    def test_privilege_escalation_via_user_metadata_blocked(self):
        """A user with user_metadata.role='admin' but only a student DB row must resolve as 'student'."""
        spoofed_user = _fake_user(
            "uid-spoof",
            app_meta={},
            user_meta={"role": "admin"},
        )

        async def _check():
            def fake_table(name):
                tbl = MagicMock()
                tbl.select.return_value = tbl
                tbl.eq.return_value = tbl
                tbl.maybe_single.return_value = tbl
                if name == "student":
                    tbl.execute.return_value = SimpleNamespace(data={"student_id": 42})
                else:
                    tbl.execute.return_value = SimpleNamespace(data=None)
                return tbl

            with patch.object(auth_mw.supabase_admin, "table", side_effect=fake_table):
                role = await auth_mw._resolve_authoritative_role(spoofed_user)
                self.assertEqual(role, "student")

        asyncio.run(_check())

    def test_advisor_idor_blocked_on_application_and_documents(self):
        """Advisor 1 cannot view Advisor 2's application or documents."""
        advisor_user = _fake_user("adv-uid-1", app_meta={"role": "advisor"})
        advisor_user._resolved_role = "advisor"
        main.app.dependency_overrides[auth_mw.get_current_user] = lambda: advisor_user

        def fake_table(name):
            tbl = MagicMock()
            tbl.select.return_value = tbl
            tbl.eq.return_value = tbl
            tbl.maybe_single.return_value = tbl
            if name == "application":
                tbl.execute.return_value = SimpleNamespace(
                    data={
                        "application_id": 99,
                        "student_id": 55,
                        "advisor_id": 2,  # belongs to advisor 2!
                        "student": {"gender": "Male", "first_name": "Test"},
                    }
                )
            elif name == "class_advisor":
                tbl.execute.return_value = SimpleNamespace(data={"advisor_id": 1})
            else:
                tbl.execute.return_value = SimpleNamespace(data=None)
            return tbl

        with patch("app.routers.advisor.supabase_admin.table", side_effect=fake_table):
            r1 = self.client.get("/api/v1/advisor/application/99")
            r2 = self.client.get("/api/v1/advisor/application/99/documents")
            self.assertEqual(r1.status_code, 403)
            self.assertEqual(r2.status_code, 403)

    def test_warden_idor_blocked_on_other_hostel_allotment(self):
        """Warden assigned to hostel 1 cannot trigger or read allotment for hostel 2."""
        warden_user = _fake_user("warden-uid-1", app_meta={"role": "warden"})
        warden_user._resolved_role = "warden"
        main.app.dependency_overrides[auth_mw.get_current_user] = lambda: warden_user

        def fake_table(name):
            tbl = MagicMock()
            tbl.select.return_value = tbl
            tbl.eq.return_value = tbl
            tbl.in_.return_value = tbl
            tbl.maybe_single.return_value = tbl
            if name == "warden":
                tbl.execute.return_value = SimpleNamespace(data={"hostel_id": 1})
            elif name == "allocation":
                tbl.execute.return_value = SimpleNamespace(data=[{"allocation_id": 10, "hostel_id": 2}])
            else:
                tbl.execute.return_value = SimpleNamespace(data=None)
            return tbl

        with patch("app.routers.allotment.supabase_admin.table", side_effect=fake_table):
            r_run = self.client.post("/api/v1/allotment/run", json={"hostel_id": 2, "academic_year": "2026-2027"})
            r_res = self.client.get("/api/v1/allotment/hostel/2")
            r_vac = self.client.post("/api/v1/allotment/vacate", json=[10])
            self.assertEqual(r_run.status_code, 403)
            self.assertEqual(r_res.status_code, 403)
            self.assertEqual(r_vac.status_code, 403)

    def test_document_upload_rejects_forged_magic_bytes(self):
        student_user = _fake_user("stu-uid-1", app_meta={"role": "student"})
        student_user._resolved_role = "student"
        main.app.dependency_overrides[auth_mw.get_current_user] = lambda: student_user

        files = {"file": ("evil.pdf", b"<script>alert(1)</script>", "application/pdf")}
        data = {"document_type": "Income_Certificate"}
        resp = self.client.post("/api/v1/document/upload", data=data, files=files)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("signature", resp.json()["detail"].lower())

    def test_schema_validation_and_create_hostel_optional_reserved_seats(self):
        # CreateHostelRequest without reserved_seats must succeed
        req = CreateHostelRequest(hostel_name="MH 1", hostel_type="MH", total_capacity=120)
        self.assertIsNone(req.reserved_seats)

        # Negative income & path traversal must fail validation
        with self.assertRaises(ValidationError):
            ApplicationSubmitRequest(
                academic_year="2026-2027",
                family_annual_income=-5000,
                distance_from_college=50,
                home_address="123 College Road, Kottayam",
                guardian_name="Guardian Name",
                guardian_contact="9876543210",
            )
        with self.assertRaises(ValidationError):
            ApplicationSubmitRequest(
                academic_year="2026-2027",
                family_annual_income=100000,
                distance_from_college=50,
                home_address="123 College Road, Kottayam",
                guardian_name="Guardian Name",
                guardian_contact="9876543210",
                documents=[{"path": "../secret/file.pdf", "docType": "Income_Certificate"}],
            )

    def test_cs_only_batch_division_rule(self):
        cs_ok = CreateClassRequest(
            degree_program="BTech",
            department="Computer Science",
            year=3,
            division="b",
            advisor_id=1,
            academic_year="2026-2027",
        )
        self.assertEqual(cs_ok.division, "B")

        with self.assertRaises(ValidationError):
            CreateClassRequest(
                degree_program="BTech",
                department="Computer Science",
                year=3,
                division=None,
                advisor_id=1,
                academic_year="2026-2027",
            )

        mech_ok = CreateClassRequest(
            degree_program="BTech",
            department="Mechanical",
            year=3,
            division="A",  # should be cleared to None for non-CS
            advisor_id=1,
            academic_year="2026-2027",
        )
        self.assertIsNone(mech_ok.division)

    def test_merit_score_scale_is_0_to_100(self):
        apps = [
            {"application_id": 1, "family_annual_income": 0, "distance_from_college": 500},
            {"application_id": 2, "family_annual_income": 100000, "distance_from_college": 250},
        ]
        scored = allotment_engine._compute_merit_scores(apps)
        self.assertEqual(scored[0]["merit_score"], 100.0)
        self.assertEqual(scored[1]["merit_score"], 25.0)

    def test_email_html_escaping_prevents_xss(self):
        captured = {}

        async def fake_send(to_email, subject, html_content):
            captured["html"] = html_content

        with patch.object(email_service, "send_smtp_email", side_effect=fake_send):
            asyncio.run(
                email_service.send_application_status_email(
                    "student@rit.ac.in",
                    "<script>alert(1)</script>",
                    "Returned",
                    "<img src=x onerror=alert(2)>",
                )
            )
        self.assertNotIn("<script>", captured["html"])
        self.assertNotIn("<img src=x", captured["html"])
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", captured["html"])

    def test_rate_limiter_enforces_limit(self):
        limiter = InMemoryRateLimiter(max_requests=2, window_seconds=60)
        limiter.check("k1")
        limiter.check("k1")
        with self.assertRaises(Exception) as ctx:
            limiter.check("k1")
        self.assertEqual(getattr(ctx.exception, "status_code", None), 429)


if __name__ == "__main__":
    unittest.main()
