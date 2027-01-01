import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_student_registration_success(client: AsyncClient, seeded_test_data):
    payload = {
        "email": "new.student@test.edu",
        "password": "StrongPassword123!",
        "full_name": "Charlie Brown",
        "university_code": "TEST_UNIV",
        "department_code": "CSE",
        "registration_number": "REG-NEW-999",
        "degree": "B.Tech",
        "graduation_year": 2026,
        "current_cgpa": 8.5,
        "active_backlogs": 0,
        "skills": ["Python", "SQL"],
        "phone_number": "+91 91234 56789"
    }
    response = await client.post("/api/auth/register/student", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "new.student@test.edu"
    assert data["role"] == "STUDENT"


@pytest.mark.asyncio
async def test_student_registration_duplicate_email(client: AsyncClient, seeded_test_data):
    payload = {
        "email": "eligible.student@test.edu",  # Already seeded
        "password": "Password123!",
        "full_name": "Duplicate Tester",
        "university_code": "TEST_UNIV",
        "department_code": "CSE",
        "registration_number": "REG-DUP-01",
        "degree": "B.Tech",
        "graduation_year": 2026,
        "current_cgpa": 8.0,
        "active_backlogs": 0
    }
    response = await client.post("/api/auth/register/student", json=payload)
    assert response.status_code == 400
    assert "already exists" in response.json()["detail"]


@pytest.mark.asyncio
async def test_recruiter_registration(client: AsyncClient, seeded_test_data):
    payload = {
        "email": "recruiter.new@startup.io",
        "password": "RecruiterPass2026!",
        "full_name": "Dave Recruiter",
        "company_name": "Startup Inc",
        "industry": "FinTech",
        "designation": "Talent Lead"
    }
    response = await client.post("/api/auth/register/recruiter", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "recruiter.new@startup.io"
    assert data["role"] == "RECRUITER"


@pytest.mark.asyncio
async def test_login_success_and_jwt_issuance(client: AsyncClient, seeded_test_data):
    response = await client.post("/api/auth/login", json={
        "email": "eligible.student@test.edu",
        "password": "StudentPass123!"
    })
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_login_invalid_password(client: AsyncClient, seeded_test_data):
    response = await client.post("/api/auth/login", json={
        "email": "eligible.student@test.edu",
        "password": "WrongPassword!"
    })
    assert response.status_code == 401
    assert "Invalid email or password" in response.json()["detail"]


@pytest.mark.asyncio
async def test_get_current_user_profile(client: AsyncClient, seeded_test_data):
    # Login first
    login_res = await client.post("/api/auth/login", json={
        "email": "eligible.student@test.edu",
        "password": "StudentPass123!"
    })
    token = login_res.json()["access_token"]

    response = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "eligible.student@test.edu"
    assert data["role"] == "STUDENT"
    assert "student" in data
    assert data["student"]["registration_number"] == "REG-001"
    assert data["student"]["current_cgpa"] == 9.2


@pytest.mark.asyncio
async def test_public_university_and_department_lookup_for_signup(client: AsyncClient, seeded_test_data):
    univ_res = await client.get("/api/admin/universities")
    assert univ_res.status_code == 200
    universities = univ_res.json()
    assert any(u["code"] == "TEST_UNIV" for u in universities)

    dept_res = await client.get("/api/admin/departments", params={"university_code": "TEST_UNIV"})
    assert dept_res.status_code == 200
    departments = dept_res.json()
    assert any(d["code"] == "CSE" for d in departments)

    bad_dept_res = await client.get("/api/admin/departments", params={"university_code": "UNKNOWN_UNIV"})
    assert bad_dept_res.status_code == 404


@pytest.mark.asyncio
async def test_student_registration_then_login_and_me(client: AsyncClient, seeded_test_data, monkeypatch):
    captured = {}

    async def fake_send_verify(to_email: str, verification_token: str, verification_url: str):
        captured["email"] = to_email
        captured["token"] = verification_token
        captured["url"] = verification_url

    monkeypatch.setattr("app.routes.auth.send_email_verification_email", fake_send_verify)

    reg_payload = {
        "email": "fresh.student@test.edu",
        "password": "FreshPassword123!",
        "full_name": "Fresh Student",
        "university_code": "TEST_UNIV",
        "department_code": "CSE",
        "registration_number": "REG-FRESH-01",
        "degree": "B.Tech",
        "graduation_year": 2026,
        "current_cgpa": 8.9,
        "active_backlogs": 0
    }
    reg_res = await client.post("/api/auth/register/student", json=reg_payload)
    assert reg_res.status_code == 201
    assert reg_res.json()["is_verified"] is False
    assert "access_token" not in reg_res.json()

    # Unverified student cannot log in yet
    unverified_login = await client.post("/api/auth/login", json={
        "email": "fresh.student@test.edu",
        "password": "FreshPassword123!"
    })
    assert unverified_login.status_code == 403

    # Verify via backend token
    verify_res = await client.post("/api/auth/verify-email", json={"token": captured["token"]})
    assert verify_res.status_code == 200

    login_res = await client.post("/api/auth/login", json={
        "email": "fresh.student@test.edu",
        "password": "FreshPassword123!"
    })
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    me_res = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    me = me_res.json()
    assert me["email"] == "fresh.student@test.edu"
    assert me["role"] == "STUDENT"
    assert me["is_verified"] is True
    assert me["student"]["registration_number"] == "REG-FRESH-01"
    assert me["student"]["current_cgpa"] == 8.9


@pytest.mark.asyncio
async def test_student_registration_invalid_data_and_unknown_university(client: AsyncClient, seeded_test_data):
    # Invalid CGPA (> 10.0) -> 422
    invalid_res = await client.post("/api/auth/register/student", json={
        "email": "bad.cgpa@test.edu",
        "password": "Password123!",
        "full_name": "Bad Cgpa",
        "university_code": "TEST_UNIV",
        "department_code": "CSE",
        "registration_number": "REG-BAD-01",
        "graduation_year": 2026,
        "current_cgpa": 12.5
    })
    assert invalid_res.status_code == 422

    # Unknown university -> 404
    missing_univ_res = await client.post("/api/auth/register/student", json={
        "email": "bad.univ@test.edu",
        "password": "Password123!",
        "full_name": "Bad Univ",
        "university_code": "NO_SUCH_UNIV",
        "department_code": "CSE",
        "registration_number": "REG-BAD-02",
        "graduation_year": 2026,
        "current_cgpa": 8.0
    })
    assert missing_univ_res.status_code == 404


@pytest.mark.asyncio
async def test_refresh_token_rotation_and_rejection(client: AsyncClient, seeded_test_data):
    login_res = await client.post("/api/auth/login", json={
        "email": "eligible.student@test.edu",
        "password": "StudentPass123!"
    })
    assert login_res.status_code == 200
    tokens = login_res.json()
    access_token = tokens["access_token"]
    refresh_token = tokens["refresh_token"]

    # Valid refresh rotates tokens and keeps /auth/me working
    refresh_res = await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_res.status_code == 200
    rotated = refresh_res.json()
    assert rotated["token_type"] == "bearer"
    assert rotated["expires_in"] == 3600
    assert rotated["access_token"]
    assert rotated["refresh_token"]

    me_res = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {rotated['access_token']}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "eligible.student@test.edu"

    # Using access token as refresh token must fail with 401
    wrong_type_res = await client.post("/api/auth/refresh", json={"refresh_token": access_token})
    assert wrong_type_res.status_code == 401

    # Invalid refresh token must fail with 401
    invalid_res = await client.post("/api/auth/refresh", json={"refresh_token": "not.a.valid.jwt"})
    assert invalid_res.status_code == 401
