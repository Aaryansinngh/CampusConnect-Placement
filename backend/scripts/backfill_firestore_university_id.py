"""
Backfill missing/stale `universityId` fields in Firestore from PostgreSQL.

Security invariants:
  - Identity for users/students/resumes/notifications comes ONLY from Firebase Auth
    (verified email and Auth uid) and PostgreSQL, NEVER from user-editable Firestore fields.
  - Never matches on registration_number alone.
  - Any missing, unverified, forged, or ambiguous record is logged and reported as unmatched.
  - Dry-run by default (pass --apply to write).
  - Refuses to write to production Firestore (requires FIRESTORE_EMULATOR_HOST when --apply is used).
"""

import argparse
import logging
import os
import sys
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings
from app.core.database import SyncSessionLocal
from app.models.application import Application
from app.models.placement_drive import PlacementDrive
from app.models.student import Student
from app.models.user import User

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("backfill_university_id")


def _get_firestore_db(project_id: Optional[str] = None):
    from app.services.firebase_sync_service import get_firestore_client

    db = get_firestore_client(project_id=project_id)
    if db is None:
        raise RuntimeError("Firestore client is not configured.")
    return db


def _load_firebase_auth_identities(auth_users: Optional[Iterable[Any]] = None) -> Dict[str, Any]:
    """
    Build trusted identity maps from Firebase Auth ONLY (uid + email_verified == True).
    Detects duplicate verified emails across multiple Firebase Auth UIDs as ambiguous.
    """
    if auth_users is None:
        from firebase_admin import auth as fb_auth
        auth_users = fb_auth.list_users().iterate_all()

    verified_email_by_uid: Dict[str, str] = {}
    uids_by_verified_email: Dict[str, List[str]] = defaultdict(list)
    unverified_uids: set[str] = set()

    for user_rec in auth_users:
        uid = str(getattr(user_rec, "uid", "") or "")
        email = (getattr(user_rec, "email", None) or "").lower().strip()
        email_verified = bool(getattr(user_rec, "email_verified", False))
        if not uid:
            continue
        if email and email_verified:
            verified_email_by_uid[uid] = email
            uids_by_verified_email[email].append(uid)
        else:
            unverified_uids.add(uid)

    ambiguous_emails = {e for e, uids in uids_by_verified_email.items() if len(uids) > 1}
    return {
        "verified_email_by_uid": verified_email_by_uid,
        "ambiguous_emails": ambiguous_emails,
        "unverified_uids": unverified_uids,
    }


def _load_pg_lookups(session) -> Dict[str, Any]:
    user_by_id: Dict[str, User] = {}
    users_by_email: Dict[str, List[User]] = defaultdict(list)
    for u in session.query(User).all():
        user_by_id[str(u.id)] = u
        if u.email:
            users_by_email[u.email.lower().strip()].append(u)

    student_by_user_id: Dict[str, Student] = {}
    student_by_id: Dict[str, Student] = {}
    for st in session.query(Student).all():
        student_by_id[str(st.id)] = st
        student_by_user_id[str(st.user_id)] = st

    drive_univ_by_id: Dict[str, str] = {}
    for d in session.query(PlacementDrive).all():
        if d.university_id:
            drive_univ_by_id[str(d.id)] = str(d.university_id)

    app_univ_by_id: Dict[str, str] = {}
    for a in session.query(Application).all():
        st = student_by_id.get(str(a.student_id))
        univ_str = drive_univ_by_id.get(str(a.drive_id)) or (str(st.university_id) if st and st.university_id else None)
        if univ_str:
            app_univ_by_id[str(a.id)] = univ_str

    return {
        "user_by_id": user_by_id,
        "users_by_email": users_by_email,
        "student_by_user_id": student_by_user_id,
        "app_univ_by_id": app_univ_by_id,
    }


def _resolve_pg_user_for_uid(uid: str, auth_info: Dict[str, Any], pg: Dict[str, Any]) -> Tuple[Optional[User], str]:
    """
    Resolve a PostgreSQL User strictly from Firebase Auth uid and verified email.
    Never reads email/uid from Firestore document data.
    """
    if uid in auth_info["unverified_uids"]:
        return None, f"Firebase Auth user uid={uid!r} does not have a verified email"

    verified_email = auth_info["verified_email_by_uid"].get(uid)
    if not verified_email:
        return None, f"uid={uid!r} not found in Firebase Auth with a verified email"

    if verified_email in auth_info["ambiguous_emails"]:
        return None, f"ambiguous: multiple Firebase Auth accounts share verified email={verified_email!r}"

    pg_matches = pg["users_by_email"].get(verified_email, [])
    if len(pg_matches) > 1:
        return None, f"ambiguous: multiple PostgreSQL users share email={verified_email!r}"

    pg_by_uid = pg["user_by_id"].get(uid)
    pg_by_email = pg_matches[0] if len(pg_matches) == 1 else None

    if pg_by_uid and pg_by_email and str(pg_by_uid.id) != str(pg_by_email.id):
        return None, f"ambiguous: uid={uid!r} and verified email={verified_email!r} map to different PostgreSQL users"

    resolved_user = pg_by_uid or pg_by_email
    if not resolved_user:
        return None, f"no PostgreSQL user for verified Firebase Auth uid={uid!r}, email={verified_email!r}"
    if pg_by_uid and pg_by_uid.email and pg_by_uid.email.lower().strip() != verified_email:
        return None, f"ambiguous: PostgreSQL user email does not match Firebase Auth verified email={verified_email!r}"
    if not resolved_user.university_id:
        return None, f"PostgreSQL user id={resolved_user.id!r} has no university_id"

    return resolved_user, ""


def _resolve_university_id(
    collection: str,
    doc_id: str,
    data: Dict[str, Any],
    auth_info: Dict[str, Any],
    pg: Dict[str, Any],
) -> Tuple[Optional[str], str]:
    if collection == "users":
        user, reason = _resolve_pg_user_for_uid(doc_id, auth_info, pg)
        if not user:
            return None, reason
        return str(user.university_id), ""

    if collection == "students":
        user, reason = _resolve_pg_user_for_uid(doc_id, auth_info, pg)
        if not user:
            return None, reason
        st = pg["student_by_user_id"].get(str(user.id))
        if not st or not st.university_id:
            return None, f"no PostgreSQL student profile for verified user id={user.id!r}"
        return str(st.university_id), ""

    if collection == "applications":
        # Match strictly by Firestore document ID == PostgreSQL Application.id
        resolved = pg["app_univ_by_id"].get(doc_id)
        if not resolved:
            return None, f"no PostgreSQL application for doc_id={doc_id!r}"
        return resolved, ""

    if collection == "resumes":
        stu_uid = str(data.get("studentId") or "")
        storage_path = str(data.get("storagePath") or "")
        if not stu_uid or not storage_path.startswith(f"resumes/{stu_uid}/"):
            return None, f"forged or mismatched resume storagePath={storage_path!r} for studentId={stu_uid!r}"
        user, reason = _resolve_pg_user_for_uid(stu_uid, auth_info, pg)
        if not user:
            return None, reason
        st = pg["student_by_user_id"].get(str(user.id))
        if not st or not st.university_id:
            return None, f"no PostgreSQL student for verified resume owner uid={stu_uid!r}"
        return str(st.university_id), ""

    if collection == "notifications":
        user_uid = str(data.get("userId") or "")
        if not user_uid:
            return None, "missing userId on notification"
        user, reason = _resolve_pg_user_for_uid(user_uid, auth_info, pg)
        if not user:
            return None, reason
        return str(user.university_id), ""

    return None, f"unsupported collection {collection!r}"


def run_backfill(
    *,
    dry_run: bool = True,
    project_id: Optional[str] = None,
    session=None,
    firestore_db=None,
    auth_users: Optional[Iterable[Any]] = None,
) -> Dict[str, Any]:
    if not dry_run:
        emulator_host = os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
        if not emulator_host:
            raise RuntimeError(
                "Refusing to write to production Firestore. Set FIRESTORE_EMULATOR_HOST or run without --apply for dry-run."
            )
        if settings.ENVIRONMENT.strip().lower() == "production":
            raise RuntimeError("Refusing to run backfill writes when ENVIRONMENT='production'.")

    own_session = session is None
    if own_session:
        session = SyncSessionLocal()

    try:
        pg = _load_pg_lookups(session)
    finally:
        if own_session:
            session.close()

    db = firestore_db or _get_firestore_db(project_id=project_id)
    auth_info = _load_firebase_auth_identities(auth_users=auth_users)
    collections = ["users", "students", "applications", "resumes", "notifications"]
    summary: Dict[str, Dict[str, int]] = {}
    unmatched_records: List[str] = []

    for col in collections:
        stats = {"scanned": 0, "updated": 0, "already_set": 0, "unmatched": 0}
        batch = db.batch()
        batch_ops = 0

        for snap in db.collection(col).stream():
            stats["scanned"] += 1
            data = snap.to_dict() or {}
            resolved_univ, reason = _resolve_university_id(col, snap.id, data, auth_info, pg)
            if not resolved_univ:
                stats["unmatched"] += 1
                msg = f"{col}/{snap.id}: {reason}"
                unmatched_records.append(msg)
                logger.warning("[UNMATCHED] %s", msg)
                continue

            if str(data.get("universityId") or "") == resolved_univ:
                stats["already_set"] += 1
                continue

            stats["updated"] += 1
            if dry_run:
                logger.info("[DRY-RUN] Would set %s/%s universityId=%s", col, snap.id, resolved_univ)
            else:
                batch.set(snap.reference, {"universityId": resolved_univ}, merge=True)
                batch_ops += 1
                if batch_ops >= 400:
                    batch.commit()
                    batch = db.batch()
                    batch_ops = 0

        if not dry_run and batch_ops > 0:
            batch.commit()

        summary[col] = stats
        logger.info(
            "[%s] scanned=%d updated=%d already_set=%d unmatched=%d",
            col,
            stats["scanned"],
            stats["updated"],
            stats["already_set"],
            stats["unmatched"],
        )

    return {"dry_run": dry_run, "collections": summary, "unmatched": unmatched_records}


def main():
    parser = argparse.ArgumentParser(description="Backfill Firestore universityId from PostgreSQL (dry-run by default).")
    parser.add_argument("--apply", action="store_true", help="Apply writes (refused unless FIRESTORE_EMULATOR_HOST is set).")
    parser.add_argument("--project-id", default=None, help="Firebase project ID override.")
    args = parser.parse_args()

    run_backfill(dry_run=not args.apply, project_id=args.project_id)


if __name__ == "__main__":
    main()
