import hashlib
import secrets
import uuid
from typing import Optional
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update
from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    hash_password, verify_password,
    create_access_token, create_refresh_token,
    decode_token, is_token_revoked_in_db, revoke_token_in_db
)
from app.core.rate_limit import enforce_auth_rate_limit
from app.core.dependencies import get_current_active_user, require_roles, oauth2_scheme
from app.services.firebase_sync_service import (
    sync_user_university_to_firestore,
    mark_firebase_email_verified_if_uid_matches,
)
from app.models.user import User, UserRole
from app.models.university import University
from app.models.department import Department
from app.models.student import Student
from app.models.company import Company, CompanyVerificationStatus
from app.models.recruiter import Recruiter
from app.models.password_reset_token import PasswordResetToken
from app.models.email_verification_token import EmailVerificationToken
from app.schemas.auth import (
    TokenResponse, RefreshTokenRequest, LoginRequest,
    StudentRegisterRequest, RecruiterRegisterRequest, TPOCreateRequest, UserResponse,
    ForgotPasswordRequest, ResetPasswordRequest, MessageResponse,
    ResendVerificationRequest, VerifyEmailRequest,
)
from app.services.email_service import send_password_reset_email, send_email_verification_email
from app.services.firebase_auth_sync import sync_firebase_password

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register/student", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register_student(
    payload: StudentRegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    enforce_auth_rate_limit(request, "register_student")
    normalized_email = payload.email.lower().strip()
    # 1. Check if email already registered (case-insensitive)
    stmt = select(User).where(func.lower(User.email) == normalized_email)
    res = await db.execute(stmt)
    if res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists."
        )

    # 2. Lookup University by code
    stmt = select(University).where(University.code == payload.university_code.upper())
    res = await db.execute(stmt)
    university = res.scalar_one_or_none()
    if not university:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"University with code '{payload.university_code}' not found."
        )

    # 3. Lookup Department by code within university
    stmt = select(Department).where(
        Department.university_id == university.id,
        Department.code == payload.department_code.upper()
    )
    res = await db.execute(stmt)
    department = res.scalar_one_or_none()
    if not department:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Department with code '{payload.department_code}' not found in {university.name}."
        )

    # 4. Check registration number uniqueness per university
    stmt = select(Student).where(
        Student.university_id == university.id,
        Student.registration_number == payload.registration_number.strip()
    )
    res = await db.execute(stmt)
    if res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Registration number '{payload.registration_number}' is already registered in this university."
        )

    # 5. Create User account (Strictly ROLE_STUDENT)
    new_user = User(
        id=str(uuid.uuid4()),
        university_id=university.id,
        email=payload.email.lower().strip(),
        hashed_password=hash_password(payload.password),
        role=UserRole.STUDENT.value,
        is_active=True,
        is_verified=False
    )
    db.add(new_user)
    await db.flush()

    # 6. Create Student Profile
    new_student = Student(
        id=str(uuid.uuid4()),
        user_id=new_user.id,
        university_id=university.id,
        department_id=department.id,
        full_name=payload.full_name.strip(),
        registration_number=payload.registration_number.strip(),
        degree=payload.degree,
        graduation_year=payload.graduation_year,
        current_cgpa=payload.current_cgpa,
        active_backlogs=payload.active_backlogs,
        skills=payload.skills,
        phone_number=payload.phone_number,
        is_verified=False
    )
    db.add(new_student)
    await db.commit()
    await db.refresh(new_user)

    sync_user_university_to_firestore(
        user_id=new_user.id,
        email=new_user.email,
        role=new_user.role,
        university_id=university.id,
        password=payload.password,
        student_id=new_student.id,
        full_name=new_student.full_name,
        email_verified=False,
    )
    await _issue_and_send_verification_email(db, new_user)

    return new_user


@router.post("/register/recruiter", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register_recruiter(
    payload: RecruiterRegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    enforce_auth_rate_limit(request, "register_recruiter")
    normalized_email = payload.email.lower().strip()
    stmt = select(User).where(func.lower(User.email) == normalized_email)
    res = await db.execute(stmt)
    if res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists."
        )

    # Find or create company (exact case-insensitive match, no wildcards)
    company_name = payload.company_name.strip()
    if "%" in company_name or "_" in company_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Company name cannot contain wildcard characters."
        )
    stmt = select(Company).where(func.lower(Company.name) == company_name.lower())
    res = await db.execute(stmt)
    company = res.scalar_one_or_none()

    if company:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A company with this name already exists. Ask an administrator to invite you."
        )

    company = Company(
        id=str(uuid.uuid4()),
        name=company_name,
        website=payload.company_website,
        industry=payload.industry,
        verification_status=CompanyVerificationStatus.PENDING.value
    )
    db.add(company)
    await db.flush()

    # Create recruiter user
    new_user = User(
        id=str(uuid.uuid4()),
        university_id=None,
        email=payload.email.lower().strip(),
        hashed_password=hash_password(payload.password),
        role=UserRole.RECRUITER.value,
        is_active=True,
        is_verified=False
    )
    db.add(new_user)
    await db.flush()

    new_recruiter = Recruiter(
        id=str(uuid.uuid4()),
        user_id=new_user.id,
        company_id=company.id,
        full_name=payload.full_name.strip(),
        designation=payload.designation,
        phone_number=payload.phone_number,
        is_approved=False
    )
    db.add(new_recruiter)
    await db.commit()
    await db.refresh(new_user)

    sync_user_university_to_firestore(
        user_id=new_user.id,
        email=new_user.email,
        role=new_user.role,
        university_id=None,
        password=payload.password,
        full_name=new_recruiter.full_name,
        email_verified=False,
    )
    await _issue_and_send_verification_email(db, new_user)

    return new_user


@router.post("/create/tpo", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_tpo_account(
    payload: TPOCreateRequest,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(User).where(func.lower(User.email) == payload.email.lower().strip())
    res = await db.execute(stmt)
    if res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User email already exists."
        )

    stmt = select(University).where(University.id == payload.university_id)
    res = await db.execute(stmt)
    if not res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="University not found."
        )

    tpo_user = User(
        id=str(uuid.uuid4()),
        university_id=payload.university_id,
        email=payload.email.lower().strip(),
        hashed_password=hash_password(payload.password),
        role=UserRole.TPO_ADMIN.value,
        is_active=True,
        is_verified=True
    )
    db.add(tpo_user)
    await db.commit()
    await db.refresh(tpo_user)

    sync_user_university_to_firestore(
        user_id=tpo_user.id,
        email=tpo_user.email,
        role=tpo_user.role,
        university_id=payload.university_id,
        password=payload.password,
        email_verified=True,
    )

    return tpo_user


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    enforce_auth_rate_limit(request, "login")
    stmt = select(User).where(func.lower(User.email) == payload.email.lower().strip())
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()

    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated. Please contact your administrator."
        )

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email address is not verified. Please check your inbox and verify your email before signing in."
        )

    token_data = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "university_id": str(user.university_id) if user.university_id else None,
        "ver": user.token_version,
    }

    access_token = create_access_token(token_data)
    refresh_token = create_refresh_token({"sub": str(user.id), "ver": user.token_version})

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=60 * 60
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_access_token(payload: RefreshTokenRequest, db: AsyncSession = Depends(get_db)):
    try:
        decoded = decode_token(payload.refresh_token)
        if decoded.get("type") != "refresh":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type.")
        if await is_token_revoked_in_db(db, decoded.get("jti")):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has been revoked.")
        user_id = decoded.get("sub")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token.")

    stmt = select(User).where(User.id == user_id)
    res = await db.execute(stmt)
    user = res.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive.")
    if decoded.get("ver", 1) != user.token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has been invalidated. Please sign in again.")

    # Revoke the consumed refresh token to prevent replay
    await revoke_token_in_db(db, payload.refresh_token, decoded)

    token_data = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "university_id": str(user.university_id) if user.university_id else None,
        "ver": user.token_version,
    }
    access_token = create_access_token(token_data)
    new_refresh_token = create_refresh_token({"sub": str(user.id), "ver": user.token_version})
    await db.commit()

    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        expires_in=60 * 60
    )


@router.post("/logout", status_code=status.HTTP_200_OK)
async def logout(
    payload: Optional[RefreshTokenRequest] = None,
    token: str = Depends(oauth2_scheme),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    await revoke_token_in_db(db, token)
    if payload and payload.refresh_token:
        await revoke_token_in_db(db, payload.refresh_token)
    await db.commit()
    return {"message": "Logged out successfully."}


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@router.post("/forgot-password", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    enforce_auth_rate_limit(request, "forgot_password")

    generic_response = MessageResponse(
        message="If an account with that email exists, a password reset link has been sent."
    )
    normalized_email = payload.email.lower().strip()

    stmt = select(User).where(func.lower(User.email) == normalized_email)
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user or not user.is_active:
        return generic_response

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )

    raw_token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES)
    db.add(
        PasswordResetToken(
            id=str(uuid.uuid4()),
            user_id=user.id,
            token_hash=_hash_reset_token(raw_token),
            expires_at=expires_at,
        )
    )
    await db.commit()

    reset_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/reset-password?token={raw_token}"
    await send_password_reset_email(user.email, raw_token, reset_url)
    return generic_response


@router.post("/reset-password", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    enforce_auth_rate_limit(request, "reset_password")

    token_hash = _hash_reset_token(payload.token.strip())
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    stmt = select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    reset_record = (await db.execute(stmt)).scalar_one_or_none()
    if (
        not reset_record
        or reset_record.used_at is not None
        or reset_record.expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user = (await db.execute(select(User).where(User.id == reset_record.user_id))).scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    # Atomic single-use consumption to prevent concurrent replay
    consume_res = await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.id == reset_record.id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    if consume_res.rowcount != 1:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user.hashed_password = hash_password(payload.new_password)
    user.token_version = (user.token_version or 1) + 1
    await db.commit()

    await sync_firebase_password(user.email, payload.new_password)
    return MessageResponse(
        message="Password has been reset successfully. Please sign in with your new password."
    )


async def _issue_and_send_verification_email(db: AsyncSession, user: User) -> None:
    """Invalidate prior unused verification tokens, create a new hashed token, and send email."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    await db.execute(
        update(EmailVerificationToken)
        .where(
            EmailVerificationToken.user_id == user.id,
            EmailVerificationToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    raw_token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(minutes=settings.EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES)
    db.add(
        EmailVerificationToken(
            id=str(uuid.uuid4()),
            user_id=user.id,
            token_hash=_hash_reset_token(raw_token),
            expires_at=expires_at,
        )
    )
    await db.commit()

    verification_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/verify-email?token={raw_token}"
    await send_email_verification_email(user.email, raw_token, verification_url)


@router.post("/resend-verification", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def resend_verification_email(
    payload: ResendVerificationRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    enforce_auth_rate_limit(request, "resend_verification")
    generic_response = MessageResponse(
        message="If an unverified account with that email exists, a verification email has been sent."
    )
    normalized_email = payload.email.lower().strip()
    user = (
        await db.execute(select(User).where(func.lower(User.email) == normalized_email))
    ).scalar_one_or_none()
    if not user or not user.is_active or user.is_verified:
        return generic_response

    await _issue_and_send_verification_email(db, user)
    return generic_response


@router.post("/verify-email", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    enforce_auth_rate_limit(request, "verify_email")
    token_hash = _hash_reset_token(payload.token.strip())
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    stmt = select(EmailVerificationToken).where(EmailVerificationToken.token_hash == token_hash)
    record = (await db.execute(stmt)).scalar_one_or_none()
    if not record or record.used_at is not None or record.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired email verification token.",
        )

    user = (await db.execute(select(User).where(User.id == record.user_id))).scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired email verification token.",
        )

    consume_res = await db.execute(
        update(EmailVerificationToken)
        .where(
            EmailVerificationToken.id == record.id,
            EmailVerificationToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    if consume_res.rowcount != 1:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired email verification token.",
        )

    user.is_verified = True
    await db.commit()

    mark_firebase_email_verified_if_uid_matches(str(user.id), user.email)
    return MessageResponse(message="Email verified successfully. You may now sign in.")


@router.get("/me")
async def get_current_user_profile(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db)
):
    profile_data = {
        "id": str(current_user.id),
        "email": current_user.email,
        "role": current_user.role,
        "university_id": str(current_user.university_id) if current_user.university_id else None,
        "is_active": current_user.is_active,
        "is_verified": current_user.is_verified
    }

    if current_user.role == UserRole.STUDENT.value:
        stmt = select(Student).where(Student.user_id == current_user.id)
        res = await db.execute(stmt)
        student = res.scalar_one_or_none()
        if student:
            profile_data["student"] = {
                "id": str(student.id),
                "full_name": student.full_name,
                "registration_number": student.registration_number,
                "department_id": str(student.department_id),
                "degree": student.degree,
                "graduation_year": student.graduation_year,
                "current_cgpa": student.current_cgpa,
                "active_backlogs": student.active_backlogs,
                "skills": student.skills,
                "phone_number": student.phone_number,
                "resume_url": student.resume_url,
                "is_verified": student.is_verified
            }
    elif current_user.role == UserRole.RECRUITER.value:
        stmt = select(Recruiter).where(Recruiter.user_id == current_user.id)
        res = await db.execute(stmt)
        recruiter = res.scalar_one_or_none()
        if recruiter:
            profile_data["recruiter"] = {
                "id": str(recruiter.id),
                "company_id": str(recruiter.company_id),
                "full_name": recruiter.full_name,
                "designation": recruiter.designation,
                "phone_number": recruiter.phone_number,
                "is_approved": recruiter.is_approved
            }

    return profile_data
