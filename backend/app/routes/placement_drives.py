import uuid
from typing import List, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.core.dependencies import get_current_active_user, get_current_recruiter, require_roles
from app.models.user import User, UserRole
from app.models.recruiter import Recruiter
from app.models.company import Company, CompanyVerificationStatus
from app.models.placement_drive import PlacementDrive, DriveStatus
from app.models.eligibility import EligibilityCriteria
from app.schemas.placement_drive import (
    PlacementDriveCreate, PlacementDriveUpdate, DriveStatusUpdate, PlacementDriveResponse
)

router = APIRouter(prefix="/placement-drives", tags=["Placement Drives"])


def _drive_to_response(drive: PlacementDrive) -> PlacementDriveResponse:
    """Build a PlacementDriveResponse that includes company display fields."""
    data = {
        "id": drive.id,
        "university_id": drive.university_id,
        "company_id": drive.company_id,
        "created_by_recruiter_id": drive.created_by_recruiter_id,
        "company_name": drive.company.name if drive.company else "Unknown Company",
        "company_logo_url": drive.company.logo_url if drive.company else None,
        "job_title": drive.job_title,
        "job_description": drive.job_description,
        "salary_package_ctc": drive.salary_package_ctc,
        "job_location": drive.job_location,
        "employment_type": drive.employment_type,
        "vacancies": drive.vacancies,
        "status": drive.status,
        "application_deadline": drive.application_deadline,
        "eligibility_criteria": drive.eligibility_criteria,
    }
    return PlacementDriveResponse.model_validate(data)


@router.get("", response_model=List[PlacementDriveResponse])
@router.get("/", response_model=List[PlacementDriveResponse])
async def list_placement_drives(
    status_filter: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db)
):
    stmt = (
        select(PlacementDrive)
        .options(
            selectinload(PlacementDrive.eligibility_criteria),
            selectinload(PlacementDrive.company),
        )
    )

    # University multi-tenant filter: Users can only see drives for their university
    if current_user.university_id:
        stmt = stmt.where(PlacementDrive.university_id == current_user.university_id)

    # Recruiters may only see their own company's drives
    if current_user.role == UserRole.RECRUITER.value:
        rec = (await db.execute(select(Recruiter).where(Recruiter.user_id == current_user.id))).scalar_one_or_none()
        if not rec:
            return []
        stmt = stmt.where(PlacementDrive.company_id == rec.company_id)

    # Students only see APPROVED or ACTIVE drives
    if current_user.role == UserRole.STUDENT.value:
        stmt = stmt.where(PlacementDrive.status.in_([DriveStatus.APPROVED.value, DriveStatus.ACTIVE.value]))
    elif status_filter:
        stmt = stmt.where(PlacementDrive.status == status_filter.upper())

    stmt = stmt.order_by(PlacementDrive.created_at.desc())
    res = await db.execute(stmt)
    drives = res.scalars().all()
    return [_drive_to_response(d) for d in drives]


@router.post("", response_model=PlacementDriveResponse, status_code=status.HTTP_201_CREATED)
@router.post("/", response_model=PlacementDriveResponse, status_code=status.HTTP_201_CREATED)
async def create_placement_drive(
    payload: PlacementDriveCreate,
    current_user: User = Depends(require_roles(UserRole.RECRUITER, UserRole.TPO_ADMIN, UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db)
):
    # Recruiters must be approved and can only post drives for their own company
    if current_user.role == UserRole.RECRUITER.value:
        recruiter = (await db.execute(select(Recruiter).where(Recruiter.user_id == current_user.id))).scalar_one_or_none()
        if not recruiter or not recruiter.is_approved:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your recruiter profile must be approved by a TPO before posting drives."
            )
        if str(payload.company_id) != str(recruiter.company_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only create placement drives for your own company."
            )

    # Determine university_id
    university_id = current_user.university_id
    if not university_id:
        # Find university from request header or default university
        # In a real environment, recruiters choose which university to visit
        # We fetch the first available university if not attached
        from app.models.university import University
        u_res = await db.execute(select(University))
        first_u = u_res.scalars().first()
        if not first_u:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No university configured.")
        university_id = first_u.id

    drive_id = str(uuid.uuid4())
    init_status = DriveStatus.APPROVED.value if current_user.role in [
        UserRole.TPO_ADMIN.value, UserRole.SUPER_ADMIN.value
    ] else DriveStatus.PENDING_APPROVAL.value

    new_drive = PlacementDrive(
        id=drive_id,
        university_id=university_id,
        company_id=payload.company_id,
        created_by_recruiter_id=None,
        job_title=payload.job_title.strip(),
        job_description=payload.job_description.strip(),
        salary_package_ctc=payload.salary_package_ctc.strip(),
        job_location=payload.job_location.strip(),
        employment_type=payload.employment_type,
        vacancies=payload.vacancies,
        status=init_status,
        application_deadline=payload.application_deadline
    )

    if current_user.role == UserRole.RECRUITER.value:
        stmt = select(Recruiter).where(Recruiter.user_id == current_user.id)
        recruiter = (await db.execute(stmt)).scalar_one_or_none()
        if recruiter:
            new_drive.created_by_recruiter_id = recruiter.id

    db.add(new_drive)
    await db.flush()

    # Create Eligibility Criteria if provided
    if payload.eligibility:
        criteria = EligibilityCriteria(
            id=str(uuid.uuid4()),
            drive_id=drive_id,
            min_cgpa=payload.eligibility.min_cgpa,
            max_backlogs=payload.eligibility.max_backlogs,
            eligible_department_ids=payload.eligibility.eligible_department_ids,
            eligible_graduation_years=payload.eligibility.eligible_graduation_years,
            required_skills=payload.eligibility.required_skills,
            min_attendance_percentage=payload.eligibility.min_attendance_percentage
        )
        db.add(criteria)

    await db.commit()

    # Re-fetch with relationships loaded
    stmt = (
        select(PlacementDrive)
        .options(
            selectinload(PlacementDrive.eligibility_criteria),
            selectinload(PlacementDrive.company),
        )
        .where(PlacementDrive.id == drive_id)
    )
    created_drive = (await db.execute(stmt)).scalar_one()
    return _drive_to_response(created_drive)


@router.get("/{drive_id}", response_model=PlacementDriveResponse)
async def get_placement_drive(
    drive_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db)
):
    stmt = (
        select(PlacementDrive)
        .options(
            selectinload(PlacementDrive.eligibility_criteria),
            selectinload(PlacementDrive.company),
        )
        .where(PlacementDrive.id == drive_id)
    )
    res = await db.execute(stmt)
    drive = res.scalar_one_or_none()
    if not drive:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Placement drive not found.")

    if current_user.university_id and str(drive.university_id) != str(current_user.university_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to drive from another university.")

    if current_user.role == UserRole.RECRUITER.value:
        rec = (await db.execute(select(Recruiter).where(Recruiter.user_id == current_user.id))).scalar_one_or_none()
        if not rec or str(drive.company_id) != str(rec.company_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to another company's placement drive.")

    if current_user.role == UserRole.STUDENT.value and drive.status not in [
        DriveStatus.APPROVED.value, DriveStatus.ACTIVE.value
    ]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This placement drive is not visible to students.")

    return _drive_to_response(drive)


@router.put("/{drive_id}/status", response_model=PlacementDriveResponse)
async def update_drive_status(
    drive_id: str,
    payload: DriveStatusUpdate,
    current_user: User = Depends(require_roles(UserRole.TPO_ADMIN, UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db)
):
    stmt = (
        select(PlacementDrive)
        .options(
            selectinload(PlacementDrive.eligibility_criteria),
            selectinload(PlacementDrive.company),
        )
        .where(PlacementDrive.id == drive_id)
    )
    res = await db.execute(stmt)
    drive = res.scalar_one_or_none()
    if not drive:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Placement drive not found.")

    if current_user.role == UserRole.TPO_ADMIN.value and (
        not current_user.university_id or str(drive.university_id) != str(current_user.university_id)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to drive from another university.")

    drive.status = payload.status.upper()
    await db.commit()
    await db.refresh(drive)

    # Refresh with relations after commit
    stmt2 = (
        select(PlacementDrive)
        .options(
            selectinload(PlacementDrive.eligibility_criteria),
            selectinload(PlacementDrive.company),
        )
        .where(PlacementDrive.id == drive_id)
    )
    updated_drive = (await db.execute(stmt2)).scalar_one()
    return _drive_to_response(updated_drive)
