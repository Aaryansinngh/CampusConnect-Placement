from typing import Optional
from pydantic import BaseModel, Field, field_validator
from app.utils.validators import validate_safe_http_url


class CompanyCreate(BaseModel):
    name: str = Field(..., min_length=2)
    logo_url: Optional[str] = None
    website: Optional[str] = None
    industry: Optional[str] = None
    description: Optional[str] = None

    @field_validator("logo_url", "website")
    @classmethod
    def check_urls(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_http_url(v)


class CompanyUpdate(BaseModel):
    name: Optional[str] = None
    logo_url: Optional[str] = None
    website: Optional[str] = None
    industry: Optional[str] = None
    description: Optional[str] = None
    verification_status: Optional[str] = None

    @field_validator("logo_url", "website")
    @classmethod
    def check_urls(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_http_url(v)


class CompanyResponse(BaseModel):
    id: str
    name: str
    logo_url: Optional[str] = None
    website: Optional[str] = None
    industry: Optional[str] = None
    description: Optional[str] = None
    verification_status: str

    class Config:
        from_attributes = True
