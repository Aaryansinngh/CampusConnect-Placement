import asyncio
import logging
import os
from app.core.config import settings

logger = logging.getLogger(__name__)


def _sync_firebase_password_sync(email: str, new_password: str) -> bool:
    """Update Firebase Auth password and revoke refresh tokens if a Firebase user exists."""
    try:
        import firebase_admin
        from firebase_admin import auth as fb_auth, credentials
    except ImportError:
        logger.debug("firebase_admin is not installed; skipping Firebase Auth password sync.")
        return False

    if not firebase_admin._apps:
        cred_path = (settings.FIREBASE_CREDENTIALS_PATH or "").strip()
        if cred_path and os.path.isfile(cred_path):
            firebase_admin.initialize_app(credentials.Certificate(cred_path))
        elif os.environ.get("FIREBASE_AUTH_EMULATOR_HOST") or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
            firebase_admin.initialize_app()
        else:
            logger.debug("Firebase Admin credentials not configured; skipping Firebase Auth password sync.")
            return False

    try:
        fb_user = fb_auth.get_user_by_email(email)
    except fb_auth.UserNotFoundError:
        return False
    except Exception as exc:
        logger.warning("Failed to look up Firebase Auth user for password sync: %s", exc)
        return False

    fb_auth.update_user(fb_user.uid, password=new_password)
    fb_auth.revoke_refresh_tokens(fb_user.uid)
    return True


async def sync_firebase_password(email: str, new_password: str) -> bool:
    """Best-effort async wrapper to keep Firebase Auth password and sessions in sync."""
    try:
        return await asyncio.to_thread(_sync_firebase_password_sync, email, new_password)
    except Exception as exc:
        logger.warning("Failed to sync password with Firebase Auth: %s", exc)
        return False
