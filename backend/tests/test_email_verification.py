from datetime import datetime, timedelta, timezone
import os
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.models.email_verification_token import EmailVerificationToken
from app.models.user import User
from app.routes.auth import _hash_reset_token
from app.services import firebase_sync_service
from tests.conftest import TestingSessionLocal


@pytest.mark.asyncio
async def test_register_verify_and_login_without_firebase_configured(
    client: AsyncClient, seeded_test_data, monkeypatch
):
    # Explicitly ensure no Firebase credentials or emulators are configured
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    monkeypatch.setattr(settings, "FIREBASE_CREDENTIALS_PATH", "")

    sent = []

    async def fake_send_verify(to_email: str, verification_token: str, verification_url: str):
        sent.append((to_email, verification_token, verification_url))

    monkeypatch.setattr("app.routes.auth.send_email_verification_email", fake_send_verify)

    # 1. Student registers with no Firebase configured
    reg_student = await client.post(
        "/api/auth/register/student",
        json={
            "email": "nofb.student@test.edu",
            "password": "StrongPassword123!",
            "full_name": "No Firebase Student",
            "university_code": "TEST_UNIV",
            "department_code": "CSE",
            "registration_number": "REG-NOFB-01",
            "degree": "B.Tech",
            "graduation_year": 2026,
            "current_cgpa": 8.6,
            "active_backlogs": 0,
        },
    )
    assert reg_student.status_code == 201
    assert reg_student.json()["is_verified"] is False
    assert len(sent) == 1
    stu_email, stu_token, stu_url = sent[0]
    assert stu_email == "nofb.student@test.edu"
    assert f"/verify-email?token={stu_token}" in stu_url

    # Cannot log in before verifying
    blocked_login = await client.post(
        "/api/auth/login",
        json={"email": "nofb.student@test.edu", "password": "StrongPassword123!"},
    )
    assert blocked_login.status_code == 403

    # Verify using backend token
    verify_res = await client.post("/api/auth/verify-email", json={"token": stu_token})
    assert verify_res.status_code == 200

    # Single-use: replaying token must fail
    replay_res = await client.post("/api/auth/verify-email", json={"token": stu_token})
    assert replay_res.status_code == 400

    # Login now succeeds with no Firebase
    ok_login = await client.post(
        "/api/auth/login",
        json={"email": "nofb.student@test.edu", "password": "StrongPassword123!"},
    )
    assert ok_login.status_code == 200
    assert "access_token" in ok_login.json()

    # 2. Recruiter registers, verifies, and logs in with no Firebase
    reg_rec = await client.post(
        "/api/auth/register/recruiter",
        json={
            "email": "nofb.recruiter@acme-nofb.io",
            "password": "RecruiterPass2026!",
            "full_name": "No FB Recruiter",
            "company_name": "NoFB Labs",
            "industry": "Software",
            "designation": "Lead",
        },
    )
    assert reg_rec.status_code == 201
    assert reg_rec.json()["is_verified"] is False
    assert len(sent) == 2
    rec_token = sent[1][1]

    assert (
        await client.post(
            "/api/auth/login",
            json={"email": "nofb.recruiter@acme-nofb.io", "password": "RecruiterPass2026!"},
        )
    ).status_code == 403

    assert (
        await client.post("/api/auth/verify-email", json={"token": rec_token})
    ).status_code == 200

    assert (
        await client.post(
            "/api/auth/login",
            json={"email": "nofb.recruiter@acme-nofb.io", "password": "RecruiterPass2026!"},
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_firebase_email_verified_does_not_bypass_backend_verification(
    client: AsyncClient, seeded_test_data, monkeypatch
):
    monkeypatch.setattr(
        "app.routes.auth.send_email_verification_email",
        lambda to_email, verification_token, verification_url: None,
    )
    # Even if an async stub were awaited, make it async
    async def noop_send(*args, **kwargs):
        return None

    monkeypatch.setattr("app.routes.auth.send_email_verification_email", noop_send)

    reg = await client.post(
        "/api/auth/register/student",
        json={
            "email": "fb.bypass@test.edu",
            "password": "StrongPassword123!",
            "full_name": "Bypass Test",
            "university_code": "TEST_UNIV",
            "department_code": "CSE",
            "registration_number": "REG-BYP-01",
            "degree": "B.Tech",
            "graduation_year": 2026,
            "current_cgpa": 8.4,
            "active_backlogs": 0,
        },
    )
    assert reg.status_code == 201

    # Even if Firebase Auth reports email_verified=True for this email, backend login must still reject
    import firebase_admin.auth as fb_auth

    monkeypatch.setattr(
        fb_auth,
        "get_user_by_email",
        lambda email: SimpleNamespace(uid="some-other-uid", email=email, email_verified=True),
    )

    login_res = await client.post(
        "/api/auth/login",
        json={"email": "fb.bypass@test.edu", "password": "StrongPassword123!"},
    )
    assert login_res.status_code == 403


def test_firebase_sync_defaults_to_unverified_and_updates_only_on_uid_match(monkeypatch):
    monkeypatch.setattr(firebase_sync_service, "ensure_firebase_app", lambda project_id=None: True)
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    monkeypatch.setattr(settings, "FIREBASE_CREDENTIALS_PATH", "")

    import firebase_admin.auth as fb_auth

    created_calls = []

    def raise_not_found(email):
        raise fb_auth.UserNotFoundError("not found")

    def fake_create_user(**kwargs):
        created_calls.append(kwargs)
        return SimpleNamespace(uid=kwargs["uid"])

    monkeypatch.setattr(fb_auth, "get_user_by_email", raise_not_found)
    monkeypatch.setattr(fb_auth, "create_user", fake_create_user)

    assert (
        firebase_sync_service.sync_user_university_to_firestore(
            user_id="backend-uid-1",
            email="self@test.edu",
            role="STUDENT",
            university_id="univ-1",
            password="Password123!",
        )
        is True
    )
    assert created_calls[0]["email_verified"] is False

    # Mismatched uid must NOT be updated
    update_calls = []
    monkeypatch.setattr(
        fb_auth,
        "get_user_by_email",
        lambda email: SimpleNamespace(uid="different-uid", email=email, email_verified=False),
    )
    monkeypatch.setattr(fb_auth, "update_user", lambda uid, **kwargs: update_calls.append((uid, kwargs)))

    assert (
        firebase_sync_service.mark_firebase_email_verified_if_uid_matches(
            "backend-uid-1", "self@test.edu"
        )
        is False
    )
    assert update_calls == []

    # Matching uid MUST be updated
    monkeypatch.setattr(
        fb_auth,
        "get_user_by_email",
        lambda email: SimpleNamespace(uid="backend-uid-1", email=email, email_verified=False),
    )
    assert (
        firebase_sync_service.mark_firebase_email_verified_if_uid_matches(
            "backend-uid-1", "self@test.edu"
        )
        is True
    )
    assert update_calls == [("backend-uid-1", {"email_verified": True})]


@pytest.mark.asyncio
async def test_resend_verification_invalidates_old_token_and_rate_limits(
    client: AsyncClient, seeded_test_data, monkeypatch
):
    sent = []

    async def fake_send(to_email: str, verification_token: str, verification_url: str):
        sent.append(verification_token)

    monkeypatch.setattr("app.routes.auth.send_email_verification_email", fake_send)

    reg = await client.post(
        "/api/auth/register/student",
        json={
            "email": "resend.stu@test.edu",
            "password": "StrongPassword123!",
            "full_name": "Resend Student",
            "university_code": "TEST_UNIV",
            "department_code": "CSE",
            "registration_number": "REG-RES-01",
            "degree": "B.Tech",
            "graduation_year": 2026,
            "current_cgpa": 8.0,
            "active_backlogs": 0,
        },
    )
    assert reg.status_code == 201
    first_token = sent[0]

    # Resend generates a new token and invalidates the old one
    r_resend = await client.post(
        "/api/auth/resend-verification", json={"email": "resend.stu@test.edu"}
    )
    r_missing = await client.post(
        "/api/auth/resend-verification", json={"email": "unknown.person@test.edu"}
    )
    assert r_resend.status_code == 200
    assert r_missing.status_code == 200
    assert r_resend.json() == r_missing.json()
    second_token = sent[1]
    assert first_token != second_token

    # Old token is invalidated
    assert (
        await client.post("/api/auth/verify-email", json={"token": first_token})
    ).status_code == 400
    # New token works
    assert (
        await client.post("/api/auth/verify-email", json={"token": second_token})
    ).status_code == 200

    # Rate limit check
    from app.core.rate_limit import reset_rate_limits
    reset_rate_limits()
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_PER_MINUTE", 1)
    assert (
        await client.post(
            "/api/auth/resend-verification", json={"email": "unknown.person@test.edu"}
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/auth/resend-verification", json={"email": "unknown.person@test.edu"}
        )
    ).status_code == 429


@pytest.mark.asyncio
async def test_expired_verification_token_rejected(client: AsyncClient, seeded_test_data):
    raw_token = "expired-verify-token-1234567890"
    async with TestingSessionLocal() as session:
        user = (
            await session.execute(
                select(User).where(User.email == "eligible.student@test.edu")
            )
        ).scalar_one()
        session.add(
            EmailVerificationToken(
                user_id=user.id,
                token_hash=_hash_reset_token(raw_token),
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None)
                - timedelta(minutes=5),
            )
        )
        await session.commit()

    res = await client.post("/api/auth/verify-email", json={"token": raw_token})
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_verification_email_dev_console_only_and_smtp(monkeypatch, capsys):
    from app.services.email_service import send_email_verification_email

    monkeypatch.setattr(settings, "SMTP_HOST", "")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "")
    monkeypatch.setattr(settings, "SMTP_USERNAME", "")

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    await send_email_verification_email(
        "dev@test.edu",
        "dev-verify-tok",
        "http://localhost:3000/verify-email?token=dev-verify-tok",
    )
    assert "http://localhost:3000/verify-email?token=dev-verify-tok" in capsys.readouterr().out

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    await send_email_verification_email(
        "prod@test.edu",
        "prod-verify-tok",
        "https://app.campusconnect.edu/verify-email?token=prod-verify-tok",
    )
    prod_cap = capsys.readouterr()
    assert "prod-verify-tok" not in prod_cap.out
    assert "prod-verify-tok" not in prod_cap.err

    # SMTP path
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "mailer@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "smtp-secret")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "noreply@campusconnect.edu")
    monkeypatch.setattr(settings, "SMTP_USE_TLS", True)
    monkeypatch.setattr(settings, "SMTP_USE_SSL", False)

    mock_smtp = MagicMock()
    mock_ctx = MagicMock()
    mock_ctx.__enter__.return_value = mock_smtp
    mock_ctx.__exit__.return_value = False

    with patch("app.services.email_service.smtplib.SMTP", return_value=mock_ctx) as smtp_cls:
        await send_email_verification_email(
            "student@test.edu",
            "tok999",
            "http://localhost:3000/verify-email?token=tok999",
        )
    smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=15)
    mock_smtp.send_message.assert_called_once()
    sent_msg = mock_smtp.send_message.call_args[0][0]
    assert "http://localhost:3000/verify-email?token=tok999" in sent_msg.get_body(preferencelist=("plain",)).get_content()


def test_alembic_upgrade_head_creates_email_verification_tokens(tmp_path):
    db_path = tmp_path / "fresh_verify.db"
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    env["ENVIRONMENT"] = "development"
    env["SECRET_KEY"] = "test-only-jwt-secret-key-with-at-least-32-bytes"
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    env["DATABASE_URL_SYNC"] = f"sqlite:///{db_path.as_posix()}"

    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "email_verification_tokens" in tables
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_seeded_and_already_verified_users_still_login(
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
