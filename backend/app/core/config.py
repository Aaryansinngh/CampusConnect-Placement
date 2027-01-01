import os
from typing import List, Union
from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


INSECURE_SECRET_KEYS = {
    "",
    "campusconnect-ultra-secure-jwt-secret-key-production-ready-32-bytes",
    "replace_with_a_secure_random_secret_key_min_32_chars",
    "secret",
    "changeme",
}


class Settings(BaseSettings):
    PROJECT_NAME: str = "CampusConnect"
    API_V1_STR: str = "/api"
    ENVIRONMENT: str = "production"
    DEBUG: bool = False
    ENABLE_DEMO_SEED: bool = False

    # Security & Tokens (must be provided via environment outside tests)
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./campusconnect.db"
    DATABASE_URL_SYNC: str = "sqlite:///./campusconnect.db"

    # CORS
    ALLOWED_ORIGINS: Union[List[str], str] = [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000"
    ]

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            return [i.strip() for i in v.split(",") if i.strip()]
        return v

    # Cloudinary & Storage
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""

    # Firebase
    FIREBASE_CREDENTIALS_PATH: str = "./firebase-service-account.json"

    # Email / SMTP & Password Reset
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_FROM_NAME: str = "CampusConnect"
    SMTP_USE_TLS: bool = True
    SMTP_USE_SSL: bool = False
    FRONTEND_BASE_URL: str = "http://localhost:3000"
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 30
    EMAIL_VERIFICATION_TOKEN_EXPIRE_MINUTES: int = 1440

    # Rate Limiting & Trusted Proxies
    AUTH_RATE_LIMIT_PER_MINUTE: int = 30
    TRUSTED_PROXIES: Union[List[str], str] = []

    @field_validator("TRUSTED_PROXIES", mode="before")
    @classmethod
    def assemble_trusted_proxies(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            return [i.strip() for i in v.split(",") if i.strip()]
        return v

    def validate_runtime_security(self) -> None:
        """Refuse to start outside tests if SECRET_KEY is missing, default, or weak."""
        if self.ENVIRONMENT.strip().lower() == "test":
            return
        key = (self.SECRET_KEY or "").strip()
        if key in INSECURE_SECRET_KEYS or len(key) < 32:
            raise RuntimeError(
                "Insecure or missing SECRET_KEY. Set a random SECRET_KEY (>= 32 characters) "
                "in your environment before starting CampusConnect."
            )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
