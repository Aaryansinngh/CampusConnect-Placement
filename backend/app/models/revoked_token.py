from sqlalchemy import Column, String, DateTime
from app.models.base import TimeStampedModel


class RevokedToken(TimeStampedModel):
    __tablename__ = "revoked_tokens"

    jti = Column(String(64), unique=True, index=True, nullable=False)
    token_type = Column(String(20), nullable=False)  # "access" or "refresh"
    user_id = Column(String(64), nullable=True, index=True)
    expires_at = Column(DateTime, nullable=True, index=True)
