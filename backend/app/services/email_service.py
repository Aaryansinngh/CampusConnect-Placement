import asyncio
import logging
import smtplib
from email.message import EmailMessage
from app.core.config import settings

logger = logging.getLogger(__name__)


def is_email_configured() -> bool:
    """Return True when SMTP host and sender address are configured."""
    has_host = bool((settings.SMTP_HOST or "").strip())
    has_sender = bool((settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME or "").strip())
    return has_host and has_sender


def _send_smtp_sync(message: EmailMessage) -> None:
    host = settings.SMTP_HOST.strip()
    port = settings.SMTP_PORT
    username = (settings.SMTP_USERNAME or "").strip()
    password = settings.SMTP_PASSWORD or ""

    if settings.SMTP_USE_SSL:
        with smtplib.SMTP_SSL(host, port, timeout=15) as server:
            if username:
                server.login(username, password)
            server.send_message(message)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            if username:
                server.login(username, password)
            server.send_message(message)


async def send_password_reset_email(to_email: str, reset_token: str, reset_url: str) -> None:
    """Send password reset email via SMTP, or print link in development only when unconfigured."""
    if not is_email_configured():
        if settings.ENVIRONMENT.strip().lower() == "development":
            print(f"[DEV PASSWORD RESET] Email: {to_email} | Reset link: {reset_url}")
        else:
            logger.warning("SMTP is not configured; password reset email was not sent.")
        return

    from_email = (settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME).strip()
    from_name = (settings.SMTP_FROM_NAME or "CampusConnect").strip()
    expire_minutes = settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES

    msg = EmailMessage()
    msg["Subject"] = "Reset your CampusConnect password"
    msg["From"] = f"{from_name} <{from_email}>" if from_name else from_email
    msg["To"] = to_email
    msg.set_content(
        f"You requested a password reset for your CampusConnect account.\n\n"
        f"Reset link: {reset_url}\n"
        f"Reset token (for mobile app): {reset_token}\n\n"
        f"This link expires in {expire_minutes} minutes and can only be used once.\n"
        f"If you did not request this, you can safely ignore this email."
    )
    msg.add_alternative(
        f"""
        <html>
          <body style="font-family: Arial, sans-serif; color: #1e293b; line-height: 1.5;">
            <h2>Reset your CampusConnect password</h2>
            <p>You requested a password reset for your CampusConnect account.</p>
            <p>
              <a href="{reset_url}" style="display: inline-block; padding: 10px 18px; background: #4f46e5; color: #ffffff; text-decoration: none; border-radius: 6px;">
                Reset Password
              </a>
            </p>
            <p>Or paste this reset token into the app: <code>{reset_token}</code></p>
            <p style="color: #64748b; font-size: 13px;">
              This link expires in {expire_minutes} minutes and can only be used once.
              If you did not request this, you can safely ignore this email.
            </p>
          </body>
        </html>
        """,
        subtype="html",
    )

    await asyncio.to_thread(_send_smtp_sync, msg)


async def send_email_verification_email(
    to_email: str,
    verification_token: str,
    verification_url: str,
) -> None:
    """Send email verification link via SMTP, or print link in development only when unconfigured."""
    if not is_email_configured():
        if settings.ENVIRONMENT.strip().lower() == "development":
            print(f"[DEV EMAIL VERIFICATION] Email: {to_email} | Verification link: {verification_url}")
        else:
            logger.warning("SMTP is not configured; email verification email was not sent.")
        return

    from_email = (settings.SMTP_FROM_EMAIL or settings.SMTP_USERNAME).strip()
    from_name = (settings.SMTP_FROM_NAME or "CampusConnect").strip()
    expire_minutes = settings.EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES

    msg = EmailMessage()
    msg["Subject"] = "Verify your CampusConnect email address"
    msg["From"] = f"{from_name} <{from_email}>" if from_name else from_email
    msg["To"] = to_email
    msg.set_content(
        f"Welcome to CampusConnect!\n\n"
        f"Verify your email address by opening this link:\n{verification_url}\n"
        f"Verification token (for mobile app): {verification_token}\n\n"
        f"This link expires in {expire_minutes} minutes and can only be used once.\n"
        f"If you did not create this account, you can safely ignore this email."
    )
    msg.add_alternative(
        f"""
        <html>
          <body style="font-family: Arial, sans-serif; color: #1e293b; line-height: 1.5;">
            <h2>Verify your CampusConnect email address</h2>
            <p>Welcome to CampusConnect! Please confirm you own this email address to sign in.</p>
            <p>
              <a href="{verification_url}" style="display: inline-block; padding: 10px 18px; background: #4f46e5; color: #ffffff; text-decoration: none; border-radius: 6px;">
                Verify Email
              </a>
            </p>
            <p>Or paste this verification token into the app: <code>{verification_token}</code></p>
            <p style="color: #64748b; font-size: 13px;">
              This link expires in {expire_minutes} minutes and can only be used once.
              If you did not create this account, you can safely ignore this email.
            </p>
          </body>
        </html>
        """,
        subtype="html",
    )

    await asyncio.to_thread(_send_smtp_sync, msg)
