from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.routes.auth import _hash_reset_token
from tests.conftest import TestingSessionLocal


@pytest.mark.asyncio
async def test_forgot_password_same_response_for_existing_and_nonexistent_email(
    client: AsyncClient, seeded_test_data
):
    res_existing = await client.post(
        "/api/auth/forgot-password",
        json={"email": "eligible.student@test.edu"},
    )
    res_missing = await client.post(
        "/api/auth/forgot-password",
        json={"email": "nobody.here@test.edu"},
    )
    assert res_existing.status_code == 200
    assert res_missing.status_code == 200
    assert res_existing.json() == res_missing.json()


@pytest.mark.asyncio
async def test_password_reset_single_use_and_revokes_old_sessions(
    client: AsyncClient, seeded_test_data, monkeypatch
):
    # Login to obtain active access + refresh tokens BEFORE reset
    login_res = await client.post(
        "/api/auth/login",
        json={"email": "eligible.student@test.edu", "password": "StudentPass123!"},
    )
    assert login_res.status_code == 200
    old_access = login_res.json()["access_token"]
    old_refresh = login_res.json()["refresh_token"]

    # Sanity check: old access token works before reset
    me_before = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {old_access}"}
    )
    assert me_before.status_code == 200

    captured = {}

    async def fake_send_email(to_email: str, reset_token: str, reset_url: str):
        captured["email"] = to_email
        captured["token"] = reset_token
        captured["url"] = reset_url

    monkeypatch.setattr("app.routes.auth.send_password_reset_email", fake_send_email)

    fb_sync_calls = []

    async def fake_fb_sync(email: str, new_password: str):
        fb_sync_calls.append((email, new_password))
        return True

    monkeypatch.setattr("app.routes.auth.sync_firebase_password", fake_fb_sync)

    forgot_res = await client.post(
        "/api/auth/forgot-password",
        json={"email": "eligible.student@test.edu"},
    )
    assert forgot_res.status_code == 200
    assert captured["email"] == "eligible.student@test.edu"
    raw_token = captured["token"]
    assert raw_token in captured["url"]

    # Reset password
    reset_res = await client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "NewStrongPassword!99"},
    )
    assert reset_res.status_code == 200
    assert fb_sync_calls == [("eligible.student@test.edu", "NewStrongPassword!99")]

    # Token is single-use: replaying it must fail
    replay_res = await client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "AnotherPassword!99"},
    )
    assert replay_res.status_code == 400

    # Old access token and old refresh token must be revoked
    me_after = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {old_access}"}
    )
    assert me_after.status_code == 401

    refresh_after = await client.post(
        "/api/auth/refresh", json={"refresh_token": old_refresh}
    )
    assert refresh_after.status_code == 401

    # Old password fails, new password succeeds
    old_pw_login = await client.post(
        "/api/auth/login",
        json={"email": "eligible.student@test.edu", "password": "StudentPass123!"},
    )
    assert old_pw_login.status_code == 401

    new_pw_login = await client.post(
        "/api/auth/login",
        json={"email": "eligible.student@test.edu", "password": "NewStrongPassword!99"},
    )
    assert new_pw_login.status_code == 200
    new_access = new_pw_login.json()["access_token"]
    me_new = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {new_access}"}
    )
    assert me_new.status_code == 200

    # Restore original password for subsequent tests in the session
    async with TestingSessionLocal() as session:
        user = (
            await session.execute(
                select(User).where(User.email == "eligible.student@test.edu")
            )
        ).scalar_one()
        from app.core.security import hash_password
        user.hashed_password = hash_password("StudentPass123!")
        await session.commit()


@pytest.mark.asyncio
async def test_password_reset_expired_token_rejected(client: AsyncClient, seeded_test_data):
    raw_token = "expired-token-value-1234567890"
    async with TestingSessionLocal() as session:
        user = (
            await session.execute(
                select(User).where(User.email == "eligible.student@test.edu")
            )
        ).scalar_one()
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=_hash_reset_token(raw_token),
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None)
                - timedelta(minutes=5),
            )
        )
        await session.commit()

    res = await client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "ValidNewPassword123!"},
    )
    assert res.status_code == 400
    assert "Invalid or expired" in res.json()["detail"]


@pytest.mark.asyncio
async def test_forgot_and_reset_password_rate_limiting(
    client: AsyncClient, seeded_test_data, monkeypatch
):
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_PER_MINUTE", 2)

    for _ in range(2):
        r = await client.post(
            "/api/auth/forgot-password", json={"email": "nobody@test.edu"}
        )
        assert r.status_code == 200

    blocked = await client.post(
        "/api/auth/forgot-password", json={"email": "nobody@test.edu"}
    )
    assert blocked.status_code == 429

    for _ in range(2):
        r = await client.post(
            "/api/auth/reset-password",
            json={"token": "nonexistent-token-1234567890", "new_password": "NewPassword123!"},
        )
        assert r.status_code == 400

    blocked_reset = await client.post(
        "/api/auth/reset-password",
        json={"token": "nonexistent-token-1234567890", "new_password": "NewPassword123!"},
    )
    assert blocked_reset.status_code == 429


@pytest.mark.asyncio
async def test_email_console_fallback_only_in_development_never_production(
    monkeypatch, capsys
):
    from app.services.email_service import send_password_reset_email

    monkeypatch.setattr(settings, "SMTP_HOST", "")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "")
    monkeypatch.setattr(settings, "SMTP_USERNAME", "")

    # Development: prints reset link
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    await send_password_reset_email(
        "dev.user@test.edu",
        "secret-dev-token",
        "http://localhost:5173/reset-password?token=secret-dev-token",
    )
    out_dev = capsys.readouterr().out
    assert "http://localhost:5173/reset-password?token=secret-dev-token" in out_dev

    # Production: NEVER prints reset link or token
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    await send_password_reset_email(
        "prod.user@test.edu",
        "secret-prod-token",
        "https://app.campusconnect.edu/reset-password?token=secret-prod-token",
    )
    captured_prod = capsys.readouterr()
    assert "secret-prod-token" not in captured_prod.out
    assert "secret-prod-token" not in captured_prod.err


@pytest.mark.asyncio
async def test_email_smtp_sending_uses_env_settings(monkeypatch):
    from app.services.email_service import send_password_reset_email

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
        await send_password_reset_email(
            "student@test.edu",
            "tok123",
            "http://localhost:5173/reset-password?token=tok123",
        )

    smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=15)
    mock_smtp.starttls.assert_called_once()
    mock_smtp.login.assert_called_once_with("mailer@example.com", "smtp-secret")
    mock_smtp.send_message.assert_called_once()
    sent_msg = mock_smtp.send_message.call_args[0][0]
    assert sent_msg["To"] == "student@test.edu"
    plain_body = sent_msg.get_body(preferencelist=("plain",)).get_content()
    assert "http://localhost:5173/reset-password?token=tok123" in plain_body


@pytest.mark.asyncio
async def test_firebase_password_sync_updates_and_revokes_tokens(monkeypatch):
    from app.services.firebase_auth_sync import sync_firebase_password
    import firebase_admin
    from firebase_admin import auth as fb_auth

    monkeypatch.setattr(firebase_admin, "_apps", {"[DEFAULT]": object()})
    monkeypatch.setattr(
        fb_auth, "get_user_by_email", lambda email: SimpleNamespace(uid="fb-uid-123")
    )
    update_mock = MagicMock()
    revoke_mock = MagicMock()
    monkeypatch.setattr(fb_auth, "update_user", update_mock)
    monkeypatch.setattr(fb_auth, "revoke_refresh_tokens", revoke_mock)

    synced = await sync_firebase_password("student@test.edu", "NewFirebasePass!1")
    assert synced is True
    update_mock.assert_called_once_with("fb-uid-123", password="NewFirebasePass!1")
    revoke_mock.assert_called_once_with("fb-uid-123")


def test_frontend_base_url_defaults_to_port_3000():
    from app.core.config import Settings

    fresh = Settings(_env_file=None)
    assert fresh.FRONTEND_BASE_URL == "http://localhost:3000"


def test_alembic_upgrade_head_on_fresh_empty_database(tmp_path):
    import os
    import sqlite3
    import subprocess
    import sys

    db_path = tmp_path / "fresh_alembic.db"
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
        assert "alembic_version" in tables
        assert "users" in tables
        assert "companies" in tables
        assert "password_reset_tokens" in tables
        user_cols = {
            row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        assert "token_version" in user_cols
    finally:
        conn.close()

