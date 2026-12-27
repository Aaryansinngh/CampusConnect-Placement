import uuid
from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import TestingSessionLocal
from app.core.security import hash_password
from app.models.university import University
from app.models.department import Department
from app.models.user import User, UserRole
from app.models.student import Student
from app.models.company import Company, CompanyVerificationStatus
from app.models.recruiter import Recruiter
from app.models.placement_drive import PlacementDrive, DriveStatus, EmploymentType
from app.models.application import Application, ApplicationStatus
from app.models.recruitment_round import RecruitmentRound
from app.models.interview_slot import InterviewSlot


async def _login(client: AsyncClient, email: str, password: str) -> str:
    res = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


@pytest_asyncio.fixture
async def idor_world():
    suffix = uuid.uuid4().hex[:8]
    async with TestingSessionLocal() as s:
        u1 = University(id=str(uuid.uuid4()), name=f"Univ One {suffix}", code=f"U1{suffix}".upper(), domain=f"u1-{suffix}.edu")
        u2 = University(id=str(uuid.uuid4()), name=f"Univ Two {suffix}", code=f"U2{suffix}".upper(), domain=f"u2-{suffix}.edu")
        s.add_all([u1, u2])
        await s.flush()

        d1 = Department(id=str(uuid.uuid4()), university_id=u1.id, code="CSE", name="CS")
        d2 = Department(id=str(uuid.uuid4()), university_id=u2.id, code="CSE", name="CS")
        s.add_all([d1, d2])
        await s.flush()

        tpo1_u = User(id=str(uuid.uuid4()), university_id=u1.id, email=f"tpo1_{suffix}@u1.edu", hashed_password=hash_password("Pass1234!"), role=UserRole.TPO_ADMIN.value, is_active=True, is_verified=True)
        tpo2_u = User(id=str(uuid.uuid4()), university_id=u2.id, email=f"tpo2_{suffix}@u2.edu", hashed_password=hash_password("Pass1234!"), role=UserRole.TPO_ADMIN.value, is_active=True, is_verified=True)
        super_u = User(id=str(uuid.uuid4()), university_id=None, email=f"super_{suffix}@sys.edu", hashed_password=hash_password("Pass1234!"), role=UserRole.SUPER_ADMIN.value, is_active=True, is_verified=True)

        c1 = Company(id=str(uuid.uuid4()), name=f"AlphaCorp {suffix}", verification_status=CompanyVerificationStatus.VERIFIED.value)
        c2 = Company(id=str(uuid.uuid4()), name=f"BetaCorp {suffix}", verification_status=CompanyVerificationStatus.VERIFIED.value)
        c_pending = Company(id=str(uuid.uuid4()), name=f"PendingCorp {suffix}", verification_status=CompanyVerificationStatus.PENDING.value)
        s.add_all([tpo1_u, tpo2_u, super_u, c1, c2, c_pending])
        await s.flush()

        rec1_u = User(id=str(uuid.uuid4()), email=f"rec1_{suffix}@alpha.com", hashed_password=hash_password("Pass1234!"), role=UserRole.RECRUITER.value, is_active=True, is_verified=True)
        rec2_u = User(id=str(uuid.uuid4()), email=f"rec2_{suffix}@beta.com", hashed_password=hash_password("Pass1234!"), role=UserRole.RECRUITER.value, is_active=True, is_verified=True)
        stu1_u = User(id=str(uuid.uuid4()), university_id=u1.id, email=f"stu1_{suffix}@u1.edu", hashed_password=hash_password("Pass1234!"), role=UserRole.STUDENT.value, is_active=True, is_verified=True)
        stu2_u = User(id=str(uuid.uuid4()), university_id=u2.id, email=f"stu2_{suffix}@u2.edu", hashed_password=hash_password("Pass1234!"), role=UserRole.STUDENT.value, is_active=True, is_verified=True)
        s.add_all([rec1_u, rec2_u, stu1_u, stu2_u])
        await s.flush()

        rec1 = Recruiter(id=str(uuid.uuid4()), user_id=rec1_u.id, company_id=c1.id, full_name="Rec Alpha", is_approved=True)
        rec2 = Recruiter(id=str(uuid.uuid4()), user_id=rec2_u.id, company_id=c2.id, full_name="Rec Beta", is_approved=True)
        stu1 = Student(id=str(uuid.uuid4()), user_id=stu1_u.id, university_id=u1.id, department_id=d1.id, full_name="Stu One", registration_number=f"R1-{suffix}", degree="B.Tech", graduation_year=2026, current_cgpa=8.5, active_backlogs=0, skills=["Python"], is_verified=True)
        stu2 = Student(id=str(uuid.uuid4()), user_id=stu2_u.id, university_id=u2.id, department_id=d2.id, full_name="Stu Two", registration_number=f"R2-{suffix}", degree="B.Tech", graduation_year=2026, current_cgpa=8.5, active_backlogs=0, skills=["Python"], is_verified=True)
        s.add_all([rec1, rec2, stu1, stu2])
        await s.flush()

        dl = datetime.now(timezone.utc) + timedelta(days=10)
        drive1 = PlacementDrive(id=str(uuid.uuid4()), university_id=u1.id, company_id=c1.id, created_by_recruiter_id=rec1.id, job_title="Alpha SDE", job_description="Alpha backend engineering role.", salary_package_ctc="20 LPA", job_location="BLR", employment_type=EmploymentType.FULL_TIME.value, vacancies=2, status=DriveStatus.ACTIVE.value, application_deadline=dl)
        drive1_pending = PlacementDrive(id=str(uuid.uuid4()), university_id=u1.id, company_id=c1.id, created_by_recruiter_id=rec1.id, job_title="Alpha Draft", job_description="Draft backend engineering role.", salary_package_ctc="20 LPA", job_location="BLR", employment_type=EmploymentType.FULL_TIME.value, vacancies=1, status=DriveStatus.PENDING_APPROVAL.value, application_deadline=dl)
        drive2 = PlacementDrive(id=str(uuid.uuid4()), university_id=u2.id, company_id=c2.id, created_by_recruiter_id=rec2.id, job_title="Beta SRE", job_description="Beta site reliability engineering role.", salary_package_ctc="22 LPA", job_location="HYD", employment_type=EmploymentType.FULL_TIME.value, vacancies=2, status=DriveStatus.ACTIVE.value, application_deadline=dl)
        s.add_all([drive1, drive1_pending, drive2])
        await s.flush()

        app1 = Application(id=str(uuid.uuid4()), drive_id=drive1.id, student_id=stu1.id, status=ApplicationStatus.APPLIED.value)
        app2 = Application(id=str(uuid.uuid4()), drive_id=drive2.id, student_id=stu2.id, status=ApplicationStatus.SELECTED.value)
        s.add_all([app1, app2])
        await s.flush()

        r1 = RecruitmentRound(id=str(uuid.uuid4()), drive_id=drive1.id, round_order=1, round_name="Tech 1", round_type="TECHNICAL_INTERVIEW")
        r2 = RecruitmentRound(id=str(uuid.uuid4()), drive_id=drive2.id, round_order=1, round_name="Beta 1", round_type="TECHNICAL_INTERVIEW")
        s.add_all([r1, r2])
        await s.flush()

        slot2 = InterviewSlot(id=str(uuid.uuid4()), round_id=r2.id, recruiter_id=rec2.id, start_time=datetime.now(timezone.utc) + timedelta(days=2), end_time=datetime.now(timezone.utc) + timedelta(days=2, hours=1), venue_or_link="https://meet.example.com/secret", total_capacity=1, booked_count=0, is_cancelled=False)
        s.add(slot2)
        await s.commit()

        return {
            "u1": u1.id, "u2": u2.id,
            "c1": c1.id, "c2": c2.id, "c_pending": c_pending.id,
            "rec1_id": rec1.id, "rec2_id": rec2.id,
            "stu1_id": stu1.id, "stu2_id": stu2.id,
            "drive1_id": drive1.id, "drive1_pending_id": drive1_pending.id, "drive2_id": drive2.id,
            "app1_id": app1.id, "app2_id": app2.id,
            "round1_id": r1.id, "round2_id": r2.id,
            "slot2_id": slot2.id,
            "tpo1_email": tpo1_u.email, "tpo2_email": tpo2_u.email,
            "super_email": super_u.email,
            "rec1_email": rec1_u.email, "rec2_email": rec2_u.email,
            "stu1_email": stu1_u.email, "stu2_email": stu2_u.email,
        }


@pytest.mark.asyncio
async def test_recruiter_cannot_access_other_company_applications_or_students(client: AsyncClient, idor_world):
    rec1_tok = await _login(client, idor_world["rec1_email"], "Pass1234!")
    rec2_tok = await _login(client, idor_world["rec2_email"], "Pass1234!")

    # Recruiter 2 CANNOT list applications on Recruiter 1's drive
    res = await client.get(f"/api/applications/drive/{idor_world['drive1_id']}", headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 403

    # Recruiter 2 CANNOT mutate status of application on Recruiter 1's drive
    res = await client.put(f"/api/applications/{idor_world['app1_id']}/status", json={"status": "REJECTED"}, headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 403

    # Recruiter 2 CANNOT read student 1 (who only applied to company 1)
    res = await client.get(f"/api/students/{idor_world['stu1_id']}", headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 403

    # Recruiter 1 CAN read student 1 (applied to company 1's drive)
    res = await client.get(f"/api/students/{idor_world['stu1_id']}", headers={"Authorization": f"Bearer {rec1_tok}"})
    assert res.status_code == 200


@pytest.mark.asyncio
async def test_recruiter_scoped_to_own_company_drives(client: AsyncClient, idor_world):
    rec2_tok = await _login(client, idor_world["rec2_email"], "Pass1234!")

    # List returns only company 2 drives
    res = await client.get("/api/placement-drives", headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 200
    assert all(d["company_id"] == idor_world["c2"] for d in res.json())

    # Get drive from company 1 -> 403
    res = await client.get(f"/api/placement-drives/{idor_world['drive1_id']}", headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 403

    # Cannot create drive claiming company 1
    res = await client.post("/api/placement-drives", json={
        "company_id": idor_world["c1"],
        "job_title": "Spoofed Drive",
        "job_description": "Spoofed drive description text.",
        "salary_package_ctc": "10 LPA",
        "job_location": "Remote",
        "employment_type": "FULL_TIME",
        "vacancies": 1,
        "application_deadline": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
    }, headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_tpo_cannot_mutate_other_university_drives_or_recruiters(client: AsyncClient, idor_world):
    tpo2_tok = await _login(client, idor_world["tpo2_email"], "Pass1234!")

    # TPO 2 cannot approve/reject Univ 1 drive
    res = await client.put(f"/api/placement-drives/{idor_world['drive1_pending_id']}/status", json={"status": "APPROVED"}, headers={"Authorization": f"Bearer {tpo2_tok}"})
    assert res.status_code == 403

    # TPO 2 cannot list applications for Univ 1 drive
    res = await client.get(f"/api/applications/drive/{idor_world['drive1_id']}", headers={"Authorization": f"Bearer {tpo2_tok}"})
    assert res.status_code == 403

    # TPO 2 cannot update status of application for Univ 1 drive
    res = await client.put(f"/api/applications/{idor_world['app1_id']}/status", json={"status": "REJECTED"}, headers={"Authorization": f"Bearer {tpo2_tok}"})
    assert res.status_code == 403

    # TPO_ADMIN cannot globally list/approve recruiters (SUPER_ADMIN only)
    res = await client.get("/api/recruiters", headers={"Authorization": f"Bearer {tpo2_tok}"})
    assert res.status_code == 403
    res = await client.put(f"/api/recruiters/{idor_world['rec1_id']}/approval", json={"is_approved": False}, headers={"Authorization": f"Bearer {tpo2_tok}"})
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_interviews_auth_and_ownership(client: AsyncClient, idor_world):
    rec2_tok = await _login(client, idor_world["rec2_email"], "Pass1234!")
    stu1_tok = await _login(client, idor_world["stu1_email"], "Pass1234!")

    # Unauthenticated read blocked
    assert (await client.get(f"/api/interviews/rounds/drive/{idor_world['drive1_id']}")).status_code == 401
    assert (await client.get(f"/api/interviews/slots/round/{idor_world['round2_id']}")).status_code == 401
    assert (await client.get(f"/api/companies/{idor_world['c_pending']}")).status_code == 401

    # Recruiter 2 cannot create round or slot on Recruiter 1's drive
    res = await client.post("/api/interviews/rounds", json={
        "drive_id": idor_world["drive1_id"],
        "round_name": "Evil Round",
    }, headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 403

    now = datetime.now(timezone.utc) + timedelta(days=3)
    res = await client.post("/api/interviews/slots", json={
        "round_id": idor_world["round1_id"],
        "start_time": now.isoformat(),
        "end_time": (now + timedelta(hours=1)).isoformat(),
        "venue_or_link": "https://evil.example",
        "total_capacity": 1,
    }, headers={"Authorization": f"Bearer {rec2_tok}"})
    assert res.status_code == 403

    # Student 1 cannot book a slot from Drive 2 using application from Drive 1
    res = await client.post("/api/interviews/bookings", json={
        "slot_id": idor_world["slot2_id"],
        "application_id": idor_world["app1_id"],
    }, headers={"Authorization": f"Bearer {stu1_tok}"})
    assert res.status_code in (400, 403)


@pytest.mark.asyncio
async def test_student_cross_university_and_pending_drive_blocked(client: AsyncClient, idor_world):
    stu1_tok = await _login(client, idor_world["stu1_email"], "Pass1234!")

    # Student 1 cannot view PENDING_APPROVAL drive by ID
    res = await client.get(f"/api/placement-drives/{idor_world['drive1_pending_id']}", headers={"Authorization": f"Bearer {stu1_tok}"})
    assert res.status_code == 403

    # Student 1 cannot apply to Univ 2 drive
    res = await client.post("/api/applications", json={"drive_id": idor_world["drive2_id"]}, headers={"Authorization": f"Bearer {stu1_tok}"})
    assert res.status_code == 403

    # Student 1 cannot check eligibility for Univ 2 drive
    res = await client.get(f"/api/eligibility/check/{idor_world['drive2_id']}", headers={"Authorization": f"Bearer {stu1_tok}"})
    assert res.status_code == 403

    # Student 1 cannot view unverified company by ID
    res = await client.get(f"/api/companies/{idor_world['c_pending']}", headers={"Authorization": f"Bearer {stu1_tok}"})
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_tpo_stats_scoped_to_university(client: AsyncClient, idor_world):
    tpo1_tok = await _login(client, idor_world["tpo1_email"], "Pass1234!")
    res = await client.get("/api/admin/stats", headers={"Authorization": f"Bearer {tpo1_tok}"})
    assert res.status_code == 200
    data = res.json()
    # Univ 1 has 1 application (APPLIED) and 0 SELECTED (Univ 2 has the SELECTED app)
    assert data["total_applications"] == 1
    assert data["students_placed"] == 0


@pytest.mark.asyncio
async def test_departments_auth_and_university_isolation(client: AsyncClient, idor_world):
    # Unauthenticated unscoped and university_id queries are rejected
    assert (await client.get("/api/admin/departments")).status_code == 401
    assert (await client.get("/api/admin/departments", params={"university_id": idor_world["u1"]})).status_code == 401

    # TPO 2 cannot list Univ 1 departments by university_id
    tpo2_tok = await _login(client, idor_world["tpo2_email"], "Pass1234!")
    res = await client.get(
        "/api/admin/departments",
        params={"university_id": idor_world["u1"]},
        headers={"Authorization": f"Bearer {tpo2_tok}"},
    )
    assert res.status_code == 403
