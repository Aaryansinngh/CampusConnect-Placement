import logging
from types import SimpleNamespace
import pytest

from app.services import firebase_sync_service
from scripts.backfill_firestore_university_id import (
    _load_firebase_auth_identities,
    _resolve_university_id,
    run_backfill,
)


def test_backfill_refuses_apply_without_emulator(monkeypatch):
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    with pytest.raises(RuntimeError, match="Refusing to write to production Firestore"):
        run_backfill(dry_run=False)


def test_email_collision_leaves_firebase_unchanged_and_logs(monkeypatch, caplog):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    monkeypatch.setattr(firebase_sync_service, "ensure_firebase_app", lambda project_id=None: True)

    writes = []

    class _FakeDb:
        def collection(self, name):
            writes.append(name)
            return self

    monkeypatch.setattr(firebase_sync_service, "get_firestore_client", lambda project_id=None: _FakeDb())

    import firebase_admin.auth as fb_auth

    monkeypatch.setattr(
        fb_auth,
        "get_user_by_email",
        lambda email: SimpleNamespace(uid="existing-different-uid", email=email),
    )

    with caplog.at_level(logging.WARNING):
        ok = firebase_sync_service.sync_user_university_to_firestore(
            user_id="backend-new-uid",
            email="collision@apex.edu",
            role="STUDENT",
            university_id="univ-1",
            password="Password123!",
        )

    assert ok is False
    assert writes == []
    assert "Firebase Auth email collision" in caplog.text


def test_backfill_ignores_forged_firestore_fields_and_requires_verified_auth():
    auth_users = [
        SimpleNamespace(uid="uid-real", email="real@apex.edu", email_verified=True),
        SimpleNamespace(uid="uid-unverified", email="forged@apex.edu", email_verified=False),
    ]
    auth_info = _load_firebase_auth_identities(auth_users=auth_users)

    pg_user = SimpleNamespace(id="uid-real", email="real@apex.edu", university_id="univ-real")
    pg_student = SimpleNamespace(user_id="uid-real", university_id="univ-real")
    pg = {
        "user_by_id": {"uid-real": pg_user},
        "users_by_email": {"real@apex.edu": [pg_user]},
        "student_by_user_id": {"uid-real": pg_student},
        "app_univ_by_id": {},
    }

    # Forged email in Firestore /users/{uid-unverified} must NOT match pg_user
    univ, reason = _resolve_university_id(
        "users",
        "uid-unverified",
        {"email": "real@apex.edu", "uid": "uid-real", "backendUserId": "uid-real"},
        auth_info,
        pg,
    )
    assert univ is None
    assert "does not have a verified email" in reason

    # Forged registrationNumber / userId in /students/{unknown} must NOT match pg_student
    univ_st, reason_st = _resolve_university_id(
        "students",
        "uid-attacker",
        {"registrationNumber": "2026-CS-001", "userId": "uid-real", "backendStudentId": "stu-1"},
        auth_info,
        pg,
    )
    assert univ_st is None
    assert "not found in Firebase Auth" in reason_st

    # Forged resume storagePath pointing to another student's folder must be rejected
    univ_res, reason_res = _resolve_university_id(
        "resumes",
        "res-1",
        {"studentId": "uid-real", "storagePath": "resumes/uid-other/evil.pdf"},
        auth_info,
        pg,
    )
    assert univ_res is None
    assert "forged or mismatched" in reason_res
