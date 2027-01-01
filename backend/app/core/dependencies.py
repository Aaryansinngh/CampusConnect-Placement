from typing import List, Callable, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.core.security import decode_token, is_token_revoked_in_db
from app.models.user import User, UserRole
from app.models.student import Student
from app.models.recruiter import Recruiter

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
optional_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


async def get_optional_current_user(
    token: Optional[str] = Depends(optional_oauth2_scheme),
    db: AsyncSession = Depends(get_db)
) -> Optional[User]:
    """Return active User when a valid access token is provided, otherwise None."""
    if not token:
        return None
    try:
        payload = decode_token(token)
        user_id: str = payload.get("sub")
        token_type: str = payload.get("type")
        if user_id is None or token_type != "access":
            return None
        if await is_token_revoked_in_db(db, payload.get("jti")):
            return None
    except Exception:
        return None

    stmt = select(User).where(User.id == user_id)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if user is None or not user.is_active or not user.is_verified:
        return None
    if payload.get("ver", 1) != user.token_version:
        return None
    return user


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db)
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials or token expired.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        user_id: str = payload.get("sub")
        token_type: str = payload.get("type")
        if user_id is None or token_type != "access":
            raise credentials_exception
        if await is_token_revoked_in_db(db, payload.get("jti")):
            raise credentials_exception
    except Exception:
        raise credentials_exception

    stmt = select(User).where(User.id == user_id)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if user is None:
        raise credentials_exception
    if payload.get("ver", 1) != user.token_version:
        raise credentials_exception
    return user


async def get_current_active_user(
    current_user: User = Depends(get_current_user)
) -> User:
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive or disabled."
        )
    if not current_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email address is not verified. Please check your inbox and verify your email before signing in."
        )
    return current_user


def require_roles(*allowed_roles: UserRole) -> Callable:
    """RBAC dependency checking if user's role is in allowed_roles."""
    allowed_values = [role.value if isinstance(role, UserRole) else role for role in allowed_roles]

    async def role_checker(current_user: User = Depends(get_current_active_user)) -> User:
        if current_user.role not in allowed_values and current_user.role != UserRole.SUPER_ADMIN.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required role(s): {', '.join(allowed_values)}."
            )
        return current_user

    return role_checker


async def get_current_student(
    current_user: User = Depends(require_roles(UserRole.STUDENT)),
    db: AsyncSession = Depends(get_db)
) -> Student:
    stmt = select(Student).where(Student.user_id == current_user.id)
    result = await db.execute(stmt)
    student = result.scalar_one_or_none()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found for this user account."
        )
    return student


async def get_current_recruiter(
    current_user: User = Depends(require_roles(UserRole.RECRUITER)),
    db: AsyncSession = Depends(get_db)
) -> Recruiter:
    stmt = select(Recruiter).where(Recruiter.user_id == current_user.id)
    result = await db.execute(stmt)
    recruiter = result.scalar_one_or_none()
    if not recruiter:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recruiter profile not found for this user account."
        )
    if not recruiter.is_approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your recruiter account is pending administrator approval."
        )
    return recruiter


# --- Shared Authorization & Ownership Helpers ---

async def get_recruiter_or_403(db: AsyncSession, current_user: User) -> Recruiter:
    rec = (await db.execute(select(Recruiter).where(Recruiter.user_id == current_user.id))).scalar_one_or_none()
    if not rec:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recruiter profile not found."
        )
    if not rec.is_approved:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your recruiter account is pending administrator approval."
        )
    return rec


def assert_same_university(current_user: User, target_university_id: str, resource: str = "resource") -> None:
    if current_user.role == UserRole.SUPER_ADMIN.value:
        return
    if not current_user.university_id or str(current_user.university_id) != str(target_university_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied to {resource} from another university."
        )


async def assert_drive_access(
    db: AsyncSession,
    drive_id: str,
    current_user: User,
    write: bool = False,
    load_options: Optional[List] = None,
):
    from app.models.placement_drive import PlacementDrive, DriveStatus

    stmt = select(PlacementDrive).where(PlacementDrive.id == drive_id)
    if load_options:
        stmt = stmt.options(*load_options)
    drive = (await db.execute(stmt)).scalar_one_or_none()
    if not drive:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Placement drive not found.")

    if current_user.role == UserRole.SUPER_ADMIN.value:
        return drive
    if current_user.role == UserRole.RECRUITER.value:
        rec = await get_recruiter_or_403(db, current_user)
        if str(drive.company_id) != str(rec.company_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied to another company's placement drive."
            )
    elif current_user.role == UserRole.TPO_ADMIN.value:
        assert_same_university(current_user, drive.university_id, "drive")
    elif current_user.role == UserRole.STUDENT.value:
        if write:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to modify placement drive.")
        assert_same_university(current_user, drive.university_id, "drive")
        if drive.status not in [DriveStatus.APPROVED.value, DriveStatus.ACTIVE.value]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This placement drive is not visible to students."
            )
    return drive


async def assert_round_access(
    db: AsyncSession,
    round_id: str,
    current_user: User,
    write: bool = False,
):
    from app.models.recruitment_round import RecruitmentRound

    round_obj = (await db.execute(select(RecruitmentRound).where(RecruitmentRound.id == round_id))).scalar_one_or_none()
    if not round_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recruitment round not found.")
    drive = await assert_drive_access(db, round_obj.drive_id, current_user, write=write)
    return round_obj, drive


async def assert_student_read_access(db: AsyncSession, student: Student, current_user: User) -> None:
    if current_user.role == UserRole.SUPER_ADMIN.value:
        return
    if current_user.role == UserRole.TPO_ADMIN.value:
        assert_same_university(current_user, student.university_id, "student")
        return
    if current_user.role == UserRole.RECRUITER.value:
        from app.models.application import Application
        from app.models.placement_drive import PlacementDrive

        rec = await get_recruiter_or_403(db, current_user)
        applied_stmt = (
            select(Application.id)
            .join(PlacementDrive, Application.drive_id == PlacementDrive.id)
            .where(
                Application.student_id == student.id,
                PlacementDrive.company_id == rec.company_id
            )
            .limit(1)
        )
        if (await db.execute(applied_stmt)).scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied. Recruiters can only view students who applied to their company's drives."
            )
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
