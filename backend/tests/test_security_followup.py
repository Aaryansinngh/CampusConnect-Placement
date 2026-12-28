import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
import pytest
from httpx import AsyncClient
from starlette.requests import Request

from tests.conftest import TestingSessionLocal
from app.core.security import hash_password
from app.core.rate_limit import enforce_auth_rate_limit, reset_rate_limits
from app.models.company import Company, CompanyVerificationStatus
from app.models.user import User, UserRole
from app.models.recruiter import Recruiter
from app.models.placement_drive import PlacementDrive, DriveStatus, EmploymentType
from app.models.application import Application, ApplicationStatus
from app.models.recruitment_round import RecruitmentRound
from app.models.interview_slot import InterviewSlot
from app.models.university import University
from app.models.department import Department
from app.models.student import Student

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


async def _login(client: AsyncClient, email: str, password: str) -> str:
    res = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


@pytest.mark.asyncio
async def test_register_recruiter_rejects_wildcards_and_existing_company(client: AsyncClient, seeded_test_data):
    # Wildcard company name must not match Acme Tech Labs
    res_wild = await client.post("/api/auth/register/recruiter", json={
        "email": f"wild_{uuid.uuid4().hex[:6]}@evil.com",
        "password": "Password123!",
        "full_name": "Evil Wildcard",
        "company_name": "%Acme%",
    })
    assert res_wild.status_code in (400, 409, 422)

    # Exact existing company name must not auto-attach a new self-registered recruiter
    res_existing = await client.post("/api/auth/register/recruiter", json={
        "email": f"attach_{uuid.uuid4().hex[:6]}@evil.com",
        "password": "Password123!",
        "full_name": "Evil Attacher",
        "company_name": "acme tech labs",
    })
    assert res_existing.status_code in (400, 409)


@pytest.mark.asyncio
async def test_unapproved_recruiter_blocked_from_all_recruiter_endpoints(client: AsyncClient, seeded_test_data):
    suffix = uuid.uuid4().hex[:6]
    async with TestingSessionLocal() as s:
        from sqlalchemy import select
        comp = (await s.execute(select(Company).limit(1))).scalar_one()
        drive = (await s.execute(select(PlacementDrive).limit(1))).scalar_one()
        stu = (await s.execute(select(Student).limit(1))).scalar_one()

        app_obj = (await s.execute(select(Application).where(Application.drive_id == drive.id))).scalar_one_or_none()
        if not app_obj:
            app_obj = Application(id=str(uuid.uuid4()), drive_id=drive.id, student_id=stu.id, status=ApplicationStatus.APPLIED.value)
            s.add(app_obj)
            await s.flush()

        rnd = (await s.execute(select(RecruitmentRound).where(RecruitmentRound.drive_id == drive.id))).scalar_one_or_none()
        if not rnd:
            rnd = RecruitmentRound(id=str(uuid.uuid4()), drive_id=drive.id, round_order=1, round_name="R1", round_type="TECHNICAL_INTERVIEW")
            s.add(rnd)
            await s.flush()

        unapp_user = User(
            id=str(uuid.uuid4()),
            email=f"unapproved_{suffix}@acme.com",
            hashed_password=hash_password("Pass1234!"),
            role=UserRole.RECRUITER.value,
            is_active=True,
            is_verified=False,
        )
        s.add(unapp_user)
        await s.flush()
        s.add(Recruiter(
            id=str(uuid.uuid4()),
            user_id=unapp_user.id,
            company_id=comp.id,
            full_name="Unapproved Rec",
            is_approved=False,
        ))
        await s.commit()
        ids = {"drive_id": drive.id, "app_id": app_obj.id, "stu_id": stu.id, "round_id": rnd.id}

    tok = await _login(client, f"unapproved_{suffix}@acme.com", "Pass1234!")
    h = {"Authorization": f"Bearer {tok}"}

    assert (await client.get("/api/placement-drives", headers=h)).status_code == 403
    assert (await client.get(f"/api/placement-drives/{ids['drive_id']}", headers=h)).status_code == 403
    assert (await client.get(f"/api/applications/drive/{ids['drive_id']}", headers=h)).status_code == 403
    assert (await client.put(f"/api/applications/{ids['app_id']}/status", json={"status": "SHORTLISTED"}, headers=h)).status_code == 403
    assert (await client.get(f"/api/students/{ids['stu_id']}", headers=h)).status_code == 403
    assert (await client.get(f"/api/interviews/rounds/drive/{ids['drive_id']}", headers=h)).status_code == 403
    assert (await client.post("/api/interviews/rounds", json={"drive_id": ids["drive_id"], "round_name": "Hack"}, headers=h)).status_code == 403
    assert (await client.get(f"/api/interviews/slots/round/{ids['round_id']}", headers=h)).status_code == 403
    now = datetime.now(timezone.utc) + timedelta(days=2)
    assert (await client.post("/api/interviews/slots", json={
        "round_id": ids["round_id"],
        "start_time": now.isoformat(),
        "end_time": (now + timedelta(hours=1)).isoformat(),
        "venue_or_link": "https://meet.example.com/x",
        "total_capacity": 1,
    }, headers=h)).status_code == 403


def test_environment_defaults_to_production():
    env = os.environ.copy()
    env.pop("ENVIRONMENT", None)
    env["SECRET_KEY"] = "a-very-strong-random-production-secret-key-64-chars-long-123456"
    code = "from app.core.config import Settings; s = Settings(_env_file=None); assert s.ENVIRONMENT == 'production', s.ENVIRONMENT"
    res = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_seed_requires_explicit_opt_in_and_env_passwords():
    env = os.environ.copy()
    env["ENVIRONMENT"] = "development"
    env["SECRET_KEY"] = "a-very-strong-random-production-secret-key-64-chars-long-123456"
    env.pop("ENABLE_DEMO_SEED", None)
    code = "from scripts.seed_data import seed_database; seed_database()"
    res = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    assert res.returncode != 0
    assert "Refusing to seed demo accounts without explicit opt-in" in res.stderr

    # Even with ENABLE_DEMO_SEED=true, missing seed password env vars must fail with exact error
    env["ENABLE_DEMO_SEED"] = "true"
    for var in ("SEED_SUPER_ADMIN_PASSWORD", "SEED_TPO_PASSWORD", "SEED_RECRUITER_PASSWORD", "SEED_STUDENT_PASSWORD"):
        env.pop(var, None)
    res2 = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    assert res2.returncode != 0
    assert "Missing required seed password environment variable 'SEED_SUPER_ADMIN_PASSWORD'" in res2.stderr


def test_seed_succeeds_with_opt_in_and_env_passwords(tmp_path):
    db_path = tmp_path / "seed_test.db"
    env = os.environ.copy()
    env["ENVIRONMENT"] = "development"
    env["ENABLE_DEMO_SEED"] = "true"
    env["SECRET_KEY"] = "a-very-strong-random-production-secret-key-64-chars-long-123456"
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    env["DATABASE_URL_SYNC"] = f"sqlite:///{db_path.as_posix()}"
    env["SEED_SUPER_ADMIN_PASSWORD"] = "SeedSuperPass123!"
    env["SEED_TPO_PASSWORD"] = "SeedTpoPass123!"
    env["SEED_RECRUITER_PASSWORD"] = "SeedRecPass123!"
    env["SEED_STUDENT_PASSWORD"] = "SeedStuPass123!"
    code = "from scripts.seed_data import seed_database; seed_database()"
    res = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "SUCCESS: Database successfully seeded" in res.stdout


@pytest.mark.asyncio
async def test_booking_rejected_or_withdrawn_application_blocked(client: AsyncClient, seeded_test_data):
    suffix = uuid.uuid4().hex[:6]
    async with TestingSessionLocal() as s:
        from sqlalchemy import select
        univ = (await s.execute(select(University).limit(1))).scalar_one()
        dept = (await s.execute(select(Department).limit(1))).scalar_one()
        drive = (await s.execute(select(PlacementDrive).limit(1))).scalar_one()

        st_u = User(id=str(uuid.uuid4()), university_id=univ.id, email=f"rej_{suffix}@test.edu", hashed_password=hash_password("Pass1234!"), role=UserRole.STUDENT.value, is_active=True, is_verified=True)
        s.add(st_u)
        await s.flush()
        st = Student(id=str(uuid.uuid4()), user_id=st_u.id, university_id=univ.id, department_id=dept.id, full_name="Rej Stu", registration_number=f"REJ-{suffix}", degree="B.Tech", graduation_year=2026, current_cgpa=9.0, active_backlogs=0, skills=["Python"], is_verified=True)
        s.add(st)
        await s.flush()

        app_rej = Application(id=str(uuid.uuid4()), drive_id=drive.id, student_id=st.id, status=ApplicationStatus.REJECTED.value)
        s.add(app_rej)
        rnd = RecruitmentRound(id=str(uuid.uuid4()), drive_id=drive.id, round_order=2, round_name="Rej Round", round_type="TECHNICAL_INTERVIEW")
        s.add(rnd)
        await s.flush()
        slot = InterviewSlot(id=str(uuid.uuid4()), round_id=rnd.id, start_time=datetime.now(timezone.utc) + timedelta(days=3), end_time=datetime.now(timezone.utc) + timedelta(days=3, hours=1), venue_or_link="https://meet.example.com/rej", total_capacity=2, booked_count=0, is_cancelled=False)
        s.add(slot)
        await s.commit()
        ids = {"app_id": app_rej.id, "slot_id": slot.id}

    tok = await _login(client, f"rej_{suffix}@test.edu", "Pass1234!")
    res = await client.post("/api/interviews/bookings", json={"slot_id": ids["slot_id"], "application_id": ids["app_id"]}, headers={"Authorization": f"Bearer {tok}"})
    assert res.status_code in (400, 403)


def _fake_request(client_ip: str, xff: str | None = None) -> Request:
    headers = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode("latin-1")))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "headers": headers,
        "client": (client_ip, 12345),
    }
    return Request(scope)


def test_rate_limit_ignores_untrusted_xff_and_honors_trusted_proxy(monkeypatch):
    from app.core import config
    reset_rate_limits()
    monkeypatch.setattr(config.settings, "AUTH_RATE_LIMIT_PER_MINUTE", 2)
    monkeypatch.setattr(config.settings, "TRUSTED_PROXIES", ["10.0.0.1"])

    # Untrusted client spoofing different X-Forwarded-For must still share its real IP bucket
    enforce_auth_rate_limit(_fake_request("203.0.113.5", "1.1.1.1"), "login")
    enforce_auth_rate_limit(_fake_request("203.0.113.5", "2.2.2.2"), "login")
    with pytest.raises(Exception) as exc_info:
        enforce_auth_rate_limit(_fake_request("203.0.113.5", "3.3.3.3"), "login")
    assert getattr(exc_info.value, "status_code", None) == 429

    # Trusted proxy forwarding two distinct clients must isolate their buckets
    enforce_auth_rate_limit(_fake_request("10.0.0.1", "198.51.100.10"), "login")
    enforce_auth_rate_limit(_fake_request("10.0.0.1", "198.51.100.10"), "login")
    enforce_auth_rate_limit(_fake_request("10.0.0.1", "198.51.100.20"), "login")
    reset_rate_limits()


@pytest.mark.asyncio
async def test_booking_later_round_while_interview_scheduled_and_rebook_after_cancel(client: AsyncClient, seeded_test_data):
    suffix = uuid.uuid4().hex[:6]
    async with TestingSessionLocal() as s:
        from sqlalchemy import select
        univ = (await s.execute(select(University).limit(1))).scalar_one()
        dept = (await s.execute(select(Department).limit(1))).scalar_one()
        drive = (await s.execute(select(PlacementDrive).limit(1))).scalar_one()

        st_u = User(id=str(uuid.uuid4()), university_id=univ.id, email=f"multi_{suffix}@test.edu", hashed_password=hash_password("Pass1234!"), role=UserRole.STUDENT.value, is_active=True, is_verified=True)
        s.add(st_u)
        await s.flush()
        st = Student(id=str(uuid.uuid4()), user_id=st_u.id, university_id=univ.id, department_id=dept.id, full_name="Multi Round", registration_number=f"MR-{suffix}", degree="B.Tech", graduation_year=2026, current_cgpa=9.1, active_backlogs=0, skills=["Python"], is_verified=True)
        s.add(st)
        await s.flush()

        app_obj = Application(id=str(uuid.uuid4()), drive_id=drive.id, student_id=st.id, status=ApplicationStatus.SHORTLISTED.value)
        s.add(app_obj)
        r1 = RecruitmentRound(id=str(uuid.uuid4()), drive_id=drive.id, round_order=10, round_name="Tech R1", round_type="TECHNICAL_INTERVIEW")
        r2 = RecruitmentRound(id=str(uuid.uuid4()), drive_id=drive.id, round_order=11, round_name="HR R2", round_type="HR_INTERVIEW")
        s.add_all([r1, r2])
        await s.flush()

        now = datetime.now(timezone.utc) + timedelta(days=4)
        s1_a = InterviewSlot(id=str(uuid.uuid4()), round_id=r1.id, start_time=now, end_time=now + timedelta(hours=1), venue_or_link="https://meet.example.com/1a", total_capacity=2, booked_count=0, is_cancelled=False)
        s1_b = InterviewSlot(id=str(uuid.uuid4()), round_id=r1.id, start_time=now + timedelta(hours=2), end_time=now + timedelta(hours=3), venue_or_link="https://meet.example.com/1b", total_capacity=2, booked_count=0, is_cancelled=False)
        s2_a = InterviewSlot(id=str(uuid.uuid4()), round_id=r2.id, start_time=now + timedelta(days=1), end_time=now + timedelta(days=1, hours=1), venue_or_link="https://meet.example.com/2a", total_capacity=2, booked_count=0, is_cancelled=False)
        s.add_all([s1_a, s1_b, s2_a])
        await s.commit()
        ids = {"app_id": app_obj.id, "s1_a": s1_a.id, "s1_b": s1_b.id, "s2_a": s2_a.id}

    tok = await _login(client, f"multi_{suffix}@test.edu", "Pass1234!")
    h = {"Authorization": f"Bearer {tok}"}

    # 1. Book Round 1 -> sets application.status = INTERVIEW_SCHEDULED
    b1 = await client.post("/api/interviews/bookings", json={"slot_id": ids["s1_a"], "application_id": ids["app_id"]}, headers=h)
    assert b1.status_code == 201, b1.text
    booking_id = b1.json()["id"]

    # 2. Book Round 2 while application.status == INTERVIEW_SCHEDULED -> must succeed
    b2 = await client.post("/api/interviews/bookings", json={"slot_id": ids["s2_a"], "application_id": ids["app_id"]}, headers=h)
    assert b2.status_code == 201, b2.text

    # 3. Cancel Round 1 booking and rebook another slot in Round 1 -> must succeed
    c1 = await client.delete(f"/api/interviews/bookings/{booking_id}", headers=h)
    assert c1.status_code == 200, c1.text
    b1_rebook = await client.post("/api/interviews/bookings", json={"slot_id": ids["s1_b"], "application_id": ids["app_id"]}, headers=h)
    assert b1_rebook.status_code == 201, b1_rebook.text


@pytest.mark.asyncio
async def test_admin_link_recruiter_to_existing_company(client: AsyncClient, seeded_test_data):
    suffix = uuid.uuid4().hex[:6]
    async with TestingSessionLocal() as s:
        from sqlalchemy import select
        comp = (await s.execute(select(Company).limit(1))).scalar_one()
        other_comp = Company(id=str(uuid.uuid4()), name=f"PendingCo-{suffix}", verification_status=CompanyVerificationStatus.PENDING.value)
        s.add(other_comp)
        await s.flush()
        rec_u = User(id=str(uuid.uuid4()), email=f"linkrec_{suffix}@co.com", hashed_password=hash_password("Pass1234!"), role=UserRole.RECRUITER.value, is_active=True, is_verified=False)
        s.add(rec_u)
        await s.flush()
        rec = Recruiter(id=str(uuid.uuid4()), user_id=rec_u.id, company_id=other_comp.id, full_name="Link Rec", is_approved=False)
        s.add(rec)
        await s.commit()
        ids = {"rec_id": rec.id, "target_comp": comp.id}

    tpo_tok = await _login(client, "test_tpo@test.edu", "TpoSecure123!")
    sup_tok = await _login(client, "test_super@test.edu", "SuperSecure123!")

    # TPO_ADMIN cannot link recruiters -> 403
    res_tpo = await client.put(
        f"/api/recruiters/{ids['rec_id']}/company",
        json={"company_id": ids["target_comp"], "is_approved": True},
        headers={"Authorization": f"Bearer {tpo_tok}"},
    )
    assert res_tpo.status_code == 403

    # SUPER_ADMIN can link recruiter to existing company -> 200
    res_sup = await client.put(
        f"/api/recruiters/{ids['rec_id']}/company",
        json={"company_id": ids["target_comp"], "is_approved": True},
        headers={"Authorization": f"Bearer {sup_tok}"},
    )
    assert res_sup.status_code == 200, res_sup.text
    assert res_sup.json()["company_id"] == ids["target_comp"]
    assert res_sup.json()["is_approved"] is True
