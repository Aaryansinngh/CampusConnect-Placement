from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.core.dependencies import require_roles
from app.models.user import User, UserRole
from app.models.recruiter import Recruiter
from app.models.company import Company
from app.schemas.recruiter import RecruiterResponse, RecruiterApproval, RecruiterCompanyLink

router = APIRouter(prefix="/recruiters", tags=["Recruiters"])


@router.get("", response_model=List[RecruiterResponse])
@router.get("/", response_model=List[RecruiterResponse])
async def list_recruiters(
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Recruiter)
    res = await db.execute(stmt)
    return res.scalars().all()


@router.put("/{recruiter_id}/approval", response_model=RecruiterResponse)
async def approve_recruiter(
    recruiter_id: str,
    payload: RecruiterApproval,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(Recruiter).where(Recruiter.id == recruiter_id)
    res = await db.execute(stmt)
    recruiter = res.scalar_one_or_none()
    if not recruiter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recruiter not found.")

    recruiter.is_approved = payload.is_approved
    await db.commit()
    await db.refresh(recruiter)
    return recruiter


@router.put("/{recruiter_id}/company", response_model=RecruiterResponse)
async def link_recruiter_to_company(
    recruiter_id: str,
    payload: RecruiterCompanyLink,
    current_user: User = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: AsyncSession = Depends(get_db)
):
    """Admin-only endpoint to link a recruiter to an existing company."""
    recruiter = (await db.execute(select(Recruiter).where(Recruiter.id == recruiter_id))).scalar_one_or_none()
    if not recruiter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recruiter not found.")

    company = (await db.execute(select(Company).where(Company.id == payload.company_id))).scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found.")

    recruiter.company_id = company.id
    if payload.is_approved is not None:
        recruiter.is_approved = payload.is_approved
    await db.commit()
    await db.refresh(recruiter)
    return recruiter
