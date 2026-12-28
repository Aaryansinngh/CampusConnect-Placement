"""
Backfill missing/stale `universityId` fields in Firestore from PostgreSQL.

Collections updated:
  - users
  - students
  - applications
  - resumes
  - notifications

Safety defaults:
  - Dry-run by default (pass --apply to write).
  - Refuses to write to production Firestore (requires FIRESTORE_EMULATOR_HOST when --apply is used).
"""

import argparse
import logging
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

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
    import firebase_admin
    from firebase_admin import credentials, firestore

    emulator_host = os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
    target_project = project_id or os.environ.get("FIREBASE_PROJECT_ID") or "campusconnect-b895f"

    if not firebase_admin._apps:
        if emulator_host:
            from google.auth.credentials import AnonymousCredentials

            class _EmulatorCredential(credentials.Base):
                def get_credential(self):
                    return AnonymousCredentials()

            firebase_admin.initialize_app(_EmulatorCredential(), options={"projectId": target_project})
        else:
            creds_path = (settings.FIREBASE_CREDENTIALS_PATH or "").strip()
            if creds_path and os.path.exists(creds_path):
                cred = credentials.Certificate(creds_path)
                firebase_admin.initialize_app(cred, options={"projectId": target_project})
            else:
                firebase_admin.initialize_app(options={"projectId": target_project})
    return firestore.client()


def _load_pg_lookups(session) -> Dict[str, Dict[str, str]]:
    user_univ_by_id: Dict[str, str] = {}
    user_univ_by_email: Dict[str, str] = {}
    for u in session.query(User).all():
        if u.university_id:
            uid_str = str(u.university_id)
            user_univ_by_id[str(u.id)] = uid_str
            if u.email:
                user_univ_by_email[u.email.lower().strip()] = uid_str

    student_univ_by_id: Dict[str, str] = {}
    student_univ_by_user_id: Dict[str, str] = {}
    student_univ_by_reg: Dict[str, str] = {}
    for st in session.query(Student).all():
        if st.university_id:
            univ_str = str(st.university_id)
            student_univ_by_id[str(st.id)] = univ_str
            student_univ_by_user_id[str(st.user_id)] = univ_str
            if st.registration_number:
                student_univ_by_reg[st.registration_number.strip()] = univ_str

    drive_univ_by_id: Dict[str, str] = {}
    for d in session.query(PlacementDrive).all():
        if d.university_id:
            drive_univ_by_id[str(d.id)] = str(d.university_id)

    app_univ_by_id: Dict[str, str] = {}
    for a in session.query(Application).all():
        univ_str = drive_univ_by_id.get(str(a.drive_id)) or student_univ_by_id.get(str(a.student_id))
        if univ_str:
            app_univ_by_id[str(a.id)] = univ_str

    return {
        "user_by_id": user_univ_by_id,
        "user_by_email": user_univ_by_email,
        "student_by_id": student_univ_by_id,
        "student_by_user_id": student_univ_by_user_id,
        "student_by_reg": student_univ_by_reg,
        "drive_by_id": drive_univ_by_id,
        "app_by_id": app_univ_by_id,
    }


def _resolve_university_id(collection: str, doc_id: str, data: Dict[str, Any], lookups: Dict[str, Dict[str, str]]) -> Tuple[Optional[str], str]:
    if collection == "users":
        uid = str(data.get("backendUserId") or data.get("uid") or doc_id)
        email = str(data.get("email") or "").lower().strip()
        resolved = lookups["user_by_id"].get(uid) or lookups["user_by_email"].get(email)
        return resolved, f"no PostgreSQL user with university_id for uid={uid!r}, email={email!r}"

    if collection == "students":
        sid = str(data.get("backendStudentId") or data.get("id") or doc_id)
        uid = str(data.get("userId") or doc_id)
        reg = str(data.get("registrationNumber") or "").strip()
        resolved = (
            lookups["student_by_id"].get(sid)
            or lookups["student_by_user_id"].get(uid)
            or lookups["student_by_reg"].get(reg)
        )
        return resolved, f"no PostgreSQL student for id={sid!r}, userId={uid!r}, reg={reg!r}"

    if collection == "applications":
        app_id = str(data.get("id") or doc_id)
        drive_id = str(data.get("driveId") or "")
        stu_id = str(data.get("studentId") or "")
        resolved = (
            lookups["app_by_id"].get(app_id)
            or lookups["drive_by_id"].get(drive_id)
            or lookups["student_by_id"].get(stu_id)
            or lookups["student_by_user_id"].get(stu_id)
        )
        return resolved, f"no PostgreSQL drive/student for app={app_id!r}, driveId={drive_id!r}, studentId={stu_id!r}"

    if collection == "resumes":
        stu_id = str(data.get("studentId") or "")
        resolved = lookups["student_by_id"].get(stu_id) or lookups["student_by_user_id"].get(stu_id)
        return resolved, f"no PostgreSQL student for studentId={stu_id!r}"

    if collection == "notifications":
        user_id = str(data.get("userId") or "")
        resolved = (
            lookups["user_by_id"].get(user_id)
            or lookups["student_by_id"].get(user_id)
            or lookups["student_by_user_id"].get(user_id)
        )
        return resolved, f"no PostgreSQL user/student for userId={user_id!r}"

    return None, f"unsupported collection {collection!r}"


def run_backfill(
    *,
    dry_run: bool = True,
    project_id: Optional[str] = None,
    session=None,
    firestore_db=None,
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
        lookups = _load_pg_lookups(session)
    finally:
        if own_session:
            session.close()

    db = firestore_db or _get_firestore_db(project_id=project_id)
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
            resolved_univ, reason = _resolve_university_id(col, snap.id, data, lookups)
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
