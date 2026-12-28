import logging
import os
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

_firestore_client = None


def get_firestore_client(project_id: Optional[str] = None):
    """Initialize and cache a firebase-admin Firestore client when configured."""
    global _firestore_client
    if _firestore_client is not None:
        return _firestore_client

    emulator_host = os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
    creds_path = (settings.FIREBASE_CREDENTIALS_PATH or "").strip()

    if not emulator_host and (not creds_path or not os.path.exists(creds_path)):
        return None

    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError:
        logger.warning("firebase-admin not installed; skipping server-side Firestore sync.")
        return None

    if not firebase_admin._apps:
        target_project = project_id or os.environ.get("FIREBASE_PROJECT_ID") or "campusconnect-b895f"
        if emulator_host:
            from google.auth.credentials import AnonymousCredentials

            class _EmulatorCredential(credentials.Base):
                def get_credential(self):
                    return AnonymousCredentials()

            firebase_admin.initialize_app(_EmulatorCredential(), options={"projectId": target_project})
        else:
            cred = credentials.Certificate(creds_path)
            firebase_admin.initialize_app(cred, options={"projectId": target_project})

    _firestore_client = firestore.client()
    return _firestore_client


def sync_user_university_to_firestore(
    *,
    user_id: str,
    email: str,
    role: str,
    university_id: Optional[str],
    student_id: Optional[str] = None,
    full_name: Optional[str] = None,
) -> bool:
    """
    Trusted server-side sync: writes authoritative universityId, role, and verification
    fields to Firestore using firebase-admin (bypasses client-side security rules).
    Returns True if synced, False if Firestore is not configured/unavailable.
    """
    if not university_id:
        return False

    db = get_firestore_client()
    if db is None:
        return False

    try:
        # Resolve Firebase Auth UID by email if user exists in Firebase Auth; fallback to backend user_id
        target_uid = str(user_id)
        try:
            from firebase_admin import auth as fb_auth
            fb_user = fb_auth.get_user_by_email(email)
            if fb_user and fb_user.uid:
                target_uid = fb_user.uid
        except Exception:
            pass

        user_payload = {
            "uid": target_uid,
            "backendUserId": str(user_id),
            "email": email.lower().strip(),
            "role": role,
            "universityId": str(university_id),
        }
        db.collection("users").document(target_uid).set(user_payload, merge=True)

        if role == "STUDENT":
            student_payload = {
                "userId": target_uid,
                "universityId": str(university_id),
            }
            if student_id:
                student_payload["backendStudentId"] = str(student_id)
            if full_name:
                student_payload["fullName"] = full_name
            db.collection("students").document(target_uid).set(student_payload, merge=True)

        return True
    except Exception as exc:
        logger.warning("Failed server-side Firestore universityId sync for %s: %s", email, exc)
        return False
