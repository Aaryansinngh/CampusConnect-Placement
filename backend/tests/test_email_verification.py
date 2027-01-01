import os
from types import SimpleNamespace
import pytest
from httpx import AsyncClient

from app.core.config import settings
from app.services import firebase_sync_service


def test_firebase_sync_creates_unverified_user_by_default(monkeypatch):
    monkeypatch.setattr(firebase_sync_service, "ensure_firebase_app", lambda project_id=None: True)
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    monkeypatch.setattr(settings, "FIREBASE_CREDENTIALS_PATH", "")

    import firebase_admin.auth as fb_auth

    def raise_not_found(email):
        raise fb_auth.UserNotFoundError("not found")

    created_calls = []

    def fake_create_user(**kwargs):
        created_calls.append(kwargs)
        return SimpleNamespace(uid=kwargs["uid"])

    monkeypatch.setattr(fb_auth, "get_user_by_email", raise_not_found)
    monkeypatch.setattr(fb_auth, "create_user", fake_create_user)

    ok = firebase_sync_service.sync_user_university_to_firestore(
        user_id="user-self-1",
        email="self.reg@test.edu",
        role="STUDENT",
        university_id="univ-1",
        password="StrongPassword123!",
    )
    assert ok is True
    assert len(created_calls) == 1
    assert created_calls[0]["email_verified"] is False


@pytest.mark.asyncio
async def test_self_registered_recruiter_blocked_until_firebase_verified(
    client: AsyncClient, seeded_test_data, monkeypatch
):
    sync_calls = []

    def fake_sync(**kwargs):
        sync_calls.append(kwargs)
        return True

    monkeypatch.setattr("app.routes.auth.sync_user_university_to_firestore", fake_sync)
    monkeypatch.setattr("app.routes.auth.generate_firebase_verification_link", lambda email: "https://firebase.test/verify?oobCode=abc")

    sent_links = []

    async def fake_send_verify(to_email: str, verification_url: str):
        sent_links.append((to_email, verification_url))

    monkeypatch.setattr("app.routes.auth.send_email_verification_email", fake_send_verify)

    reg_res = await client.post(
        "/api/auth/register/recruiter",
        json={
            "email": "unverified.rec@verifyco.com",
            "password": "RecruiterPass2026!",
            "full_name": "Verify Recruiter",
            "company_name": "VerifyCo Labs",
            "industry": "Software",
            "designation": "Lead",
        },
    )
    assert reg_res.status_code == 201
    assert reg_res.json()["is_verified"] is False
    assert sync_calls[0]["email_verified"] is False
    assert sent_links == [
        ("unverified.rec@verifyco.com", "https://firebase.test/verify?oobCode=abc")
    ]

    # Login must fail with 403 while unverified
    login_unverified = await client.post(
        "/api/auth/login",
        json={"email": "unverified.rec@verifyco.com", "password": "RecruiterPass2026!"},
    )
    assert login_unverified.status_code == 403
    assert "not verified" in login_unverified.json()["detail"].lower()

    # Verify via /api/auth/verify-email: rejects while Firebase says False
    monkeypatch.setattr("app.routes.auth.is_firebase_email_verified", lambda email: False)
    verify_fail = await client.post(
        "/api/auth/verify-email",
        json={"email": "unverified.rec@verifyco.com"},
    )
    assert verify_fail.status_code == 400

    # Succeeds once Firebase ID token confirms email_verified=True
    monkeypatch.setattr(
        "app.routes.auth.verify_firebase_id_token_email",
        lambda token: "unverified.rec@verifyco.com" if token == "valid-fb-id-token" else None,
    )
    verify_ok = await client.post(
        "/api/auth/verify-email",
        json={"id_token": "valid-fb-id-token"},
    )
    assert verify_ok.status_code == 200

    login_ok = await client.post(
        "/api/auth/login",
        json={"email": "unverified.rec@verifyco.com", "password": "RecruiterPass2026!"},
    )
    assert login_ok.status_code == 200


@pytest.mark.asyncio
async def test_resend_verification_generic_response_and_rate_limit(
    client: AsyncClient, seeded_test_data, monkeypatch
):
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_PER_MINUTE", 2)

    r1 = await client.post(
        "/api/auth/resend-verification",
        json={"email": "eligible.student@test.edu"},
    )
    r2 = await client.post(
        "/api/auth/resend-verification",
        json={"email": "nonexistent.person@test.edu"},
    )
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json() == r2.json()

    blocked = await client.post(
        "/api/auth/resend-verification",
        json={"email": "nonexistent.person@test.edu"},
    )
    assert blocked.status_code == 429


@pytest.mark.asyncio
async def test_existing_verified_and_seeded_users_still_login(
    client: AsyncClient, seeded_test_data
):
    res = await client.post(
        "/api/auth/login",
        json={"email": "eligible.student@test.edu", "password": "StudentPass123!"},
    )
    assert res.status_code == 200
    assert "access_token" in res.json()


def test_firestore_and_storage_rules_require_email_verified():
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(repo_root, "firestore.rules"), "r", encoding="utf-8") as f:
        fs_rules = f.read()
    with open(os.path.join(repo_root, "storage.rules"), "r", encoding="utf-8") as f:
        st_rules = f.read()

    assert "request.auth.token.email_verified == true" in fs_rules
    assert "request.auth.token.email_verified == true" in st_rules
