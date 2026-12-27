import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import TestingSessionLocal
from app.models.company import Company, CompanyVerificationStatus


async def _login(client: AsyncClient, email: str, password: str) -> dict:
    res = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.asyncio
async def test_company_verification_super_admin_only(client: AsyncClient, seeded_test_data):
    async with TestingSessionLocal() as s:
        comp = Company(
            id=str(uuid.uuid4()),
            name=f"VerifyMe-{uuid.uuid4().hex[:6]}",
            verification_status=CompanyVerificationStatus.PENDING.value,
        )
        s.add(comp)
        await s.commit()
        comp_id = comp.id

    tpo_tok = (await _login(client, "test_tpo@test.edu", "TpoSecure123!"))["access_token"]
    sup_tok = (await _login(client, "test_super@test.edu", "SuperSecure123!"))["access_token"]

    res = await client.put(
        f"/api/companies/{comp_id}/verification",
        json={"verification_status": "VERIFIED"},
        headers={"Authorization": f"Bearer {tpo_tok}"},
    )
    assert res.status_code == 403

    res = await client.put(
        f"/api/companies/{comp_id}/verification",
        json={"verification_status": "VERIFIED"},
        headers={"Authorization": f"Bearer {sup_tok}"},
    )
    assert res.status_code == 200


@pytest.mark.asyncio
async def test_logout_revokes_access_and_refresh_tokens_in_db(client: AsyncClient, seeded_test_data):
    tokens = await _login(client, "eligible.student@test.edu", "StudentPass123!")
    access_tok = tokens["access_token"]
    refresh_tok = tokens["refresh_token"]

    # Logout with access token header + optional refresh token body
    logout_res = await client.post(
        "/api/auth/logout",
        json={"refresh_token": refresh_tok},
        headers={"Authorization": f"Bearer {access_tok}"},
    )
    assert logout_res.status_code == 200

    # Access token must be rejected after logout
    me_res = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_tok}"})
    assert me_res.status_code == 401

    # Refresh token must be rejected after logout
    ref_res = await client.post("/api/auth/refresh", json={"refresh_token": refresh_tok})
    assert ref_res.status_code == 401


@pytest.mark.asyncio
async def test_refresh_rotation_revokes_old_refresh_token(client: AsyncClient, seeded_test_data):
    tokens = await _login(client, "eligible.student@test.edu", "StudentPass123!")
    old_refresh = tokens["refresh_token"]

    # First rotation succeeds
    r1 = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert r1.status_code == 200
    assert r1.json()["refresh_token"] != old_refresh

    # Replaying old refresh token must fail with 401
    r2 = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert r2.status_code == 401


@pytest.mark.asyncio
async def test_duplicate_email_case_insensitive_returns_400(client: AsyncClient, seeded_test_data):
    res = await client.post("/api/auth/register/student", json={
        "email": "ELIGIBLE.STUDENT@TEST.EDU",
        "password": "Password123!",
        "full_name": "Dup Case",
        "university_code": "TEST_UNIV",
        "department_code": "CSE",
        "registration_number": f"DUP-{uuid.uuid4().hex[:6]}",
        "graduation_year": 2026,
        "current_cgpa": 8.0,
    })
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_auth_rate_limiting_returns_429(client: AsyncClient, seeded_test_data):
    from app.core.config import settings

    # Exceed login rate limit
    codes = []
    for _ in range(settings.AUTH_RATE_LIMIT_PER_MINUTE + 3):
        r = await client.post("/api/auth/login", json={
            "email": "nobody@test.edu",
            "password": "WrongPassword123!",
        })
        codes.append(r.status_code)
    assert 429 in codes, f"Expected 429 after exceeding rate limit, got {set(codes)}"
