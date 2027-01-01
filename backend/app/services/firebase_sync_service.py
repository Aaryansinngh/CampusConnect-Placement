import logging
import os
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

_firestore_client = None


def _is_firebase_configured() -> bool:
    emulator_host = (
        os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
        or os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", "").strip()
    )
    creds_path = (settings.FIREBASE_CREDENTIALS_PATH or "").strip()
    return bool(emulator_host or (creds_path and os.path.exists(creds_path)))


def ensure_firebase_app(project_id: Optional[str] = None) -> bool:
    """Initialize firebase_admin app once when credentials or emulators are configured."""
    if not _is_firebase_configured():
        return False

    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError:
        logger.warning("firebase-admin not installed; skipping server-side Firebase sync.")
        return False

    if not firebase_admin._apps:
        target_project = project_id or os.environ.get("FIREBASE_PROJECT_ID") or "campusconnect-b895f"
        emulator_host = (
            os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
            or os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", "").strip()
        )
        if emulator_host:
            from google.auth.credentials import AnonymousCredentials

            class _EmulatorCredential(credentials.Base):
                def get_credential(self):
                    return AnonymousCredentials()

            firebase_admin.initialize_app(_EmulatorCredential(), options={"projectId": target_project})
        else:
            creds_path = (settings.FIREBASE_CREDENTIALS_PATH or "").strip()
            cred = credentials.Certificate(creds_path)
            firebase_admin.initialize_app(cred, options={"projectId": target_project})

    return True


def get_firestore_client(project_id: Optional[str] = None):
    """Initialize and cache a firebase-admin Firestore client when configured."""
    global _firestore_client
    if _firestore_client is not None:
        return _firestore_client

    if not ensure_firebase_app(project_id=project_id):
        return None

    from firebase_admin import firestore

    _firestore_client = firestore.client()
    return _firestore_client


def sync_user_university_to_firestore(
    *,
    user_id: str,
    email: str,
    role: str,
    university_id: Optional[str],
    password: Optional[str] = None,
    student_id: Optional[str] = None,
    full_name: Optional[str] = None,
    email_verified: bool = False,
) -> bool:
    """
    Provision the Firebase Auth user with uid = backend user_id and sync authoritative
    role/universityId to Firestore. If the email already exists in Firebase Auth under
    a different uid, change nothing and log a warning.
    """
    if not ensure_firebase_app():
        return False

    normalized_email = email.lower().strip()
    target_uid = str(user_id)

    try:
        from firebase_admin import auth as fb_auth

        try:
            existing_fb_user = fb_auth.get_user_by_email(normalized_email)
            if existing_fb_user and existing_fb_user.uid != target_uid:
                logger.warning(
                    "Firebase Auth email collision for %s: existing uid=%s != backend user_id=%s; leaving Firebase Auth and Firestore unchanged.",
                    normalized_email,
                    existing_fb_user.uid,
                    target_uid,
                )
                return False
        except fb_auth.UserNotFoundError:
            create_kwargs = {
                "uid": target_uid,
                "email": normalized_email,
                "email_verified": bool(email_verified),
            }
            if password:
                create_kwargs["password"] = password
            if full_name:
                create_kwargs["display_name"] = full_name
            fb_auth.create_user(**create_kwargs)

        if not os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip() and not (
            (settings.FIREBASE_CREDENTIALS_PATH or "").strip() and os.path.exists(settings.FIREBASE_CREDENTIALS_PATH)
        ):
            return True

        db = get_firestore_client()
        if db is None:
            return False

        user_payload = {
            "uid": target_uid,
            "backendUserId": target_uid,
            "email": normalized_email,
            "role": role,
            "isVerified": bool(email_verified),
        }
        if university_id:
            user_payload["universityId"] = str(university_id)
        db.collection("users").document(target_uid).set(user_payload, merge=True)

        if role == "STUDENT" and university_id:
            student_payload = {
                "id": target_uid,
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
        logger.warning("Failed server-side Firebase sync for %s: %s", normalized_email, exc)
        return False


def is_firebase_email_verified(email: str) -> Optional[bool]:
    """
    Check Firebase Auth email_verified status for an email.
    Returns True/False when Firebase Admin is configured, or None when unconfigured.
    """
    if not ensure_firebase_app():
        return None
    normalized_email = email.lower().strip()
    try:
        from firebase_admin import auth as fb_auth

        fb_user = fb_auth.get_user_by_email(normalized_email)
        return bool(getattr(fb_user, "email_verified", False))
    except Exception as exc:
        logger.debug("Could not check Firebase email_verified for %s: %s", normalized_email, exc)
        return False


def verify_firebase_id_token_email(id_token: str) -> Optional[str]:
    """Verify a Firebase ID token and return its normalized email if email_verified is True."""
    if not ensure_firebase_app():
        return None
    try:
        from firebase_admin import auth as fb_auth

        decoded = fb_auth.verify_id_token(id_token)
        if decoded.get("email_verified") is True and decoded.get("email"):
            return str(decoded["email"]).lower().strip()
        return None
    except Exception as exc:
        logger.debug("Firebase ID token verification failed: %s", exc)
        return None


def generate_firebase_verification_link(email: str) -> Optional[str]:
    """Generate a Firebase email-verification link via Firebase Admin SDK."""
    if not ensure_firebase_app():
        return None
    normalized_email = email.lower().strip()
    try:
        from firebase_admin import auth as fb_auth

        return fb_auth.generate_email_verification_link(normalized_email)
    except Exception as exc:
        logger.warning("Failed to generate Firebase verification link for %s: %s", normalized_email, exc)
        return None
