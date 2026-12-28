from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.core.config import settings
from app.core.database import engine, Base
import app.models  # Ensure all SQLAlchemy models are registered
from app.routes import (
    auth_router,
    students_router,
    companies_router,
    recruiters_router,
    drives_router,
    eligibility_router,
    applications_router,
    admin_router,
    interviews_router
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Enforce secret key hygiene before serving any traffic
    settings.validate_runtime_security()

    # Initialize tables on startup for local environments
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Auto-seed demo accounts ONLY in development/test when explicitly opted in
    if settings.ENVIRONMENT.strip().lower() in ("development", "test") and settings.ENABLE_DEMO_SEED:
        try:
            from scripts.seed_data import seed_database
            from sqlalchemy import select, func
            from app.core.database import AsyncSessionLocal
            from app.models.user import User

            async with AsyncSessionLocal() as session:
                res = await session.execute(
                    select(func.count(User.id)).where(User.email == "amazon.recruiter@amazon.com")
                )
                count = res.scalar() or 0
                if count == 0:
                    print("[Startup] Demo recruiter missing; initializing seed data...")
                    seed_database()
        except Exception as e:
            print(f"[Startup] Note on auto-seeding: {e}")

    yield
    await engine.dispose()


_is_prod = settings.ENVIRONMENT.strip().lower() == "production"

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="CampusConnect Centralized University Placement & Recruitment Management API",
    version="1.0.0",
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
    lifespan=lifespan
)

# Strict CORS Middleware (explicit methods/headers, no wildcard fallback with credentials)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS if isinstance(settings.ALLOWED_ORIGINS, list) else [],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


# Security Response Headers Middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/auth/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


# Global Exception Handling (never leak exception details to clients)
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "InternalServerError",
            "message": "An unexpected error occurred. Please contact support.",
            "path": request.url.path
        }
    )


# Health Check
@app.get("/", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "environment": settings.ENVIRONMENT,
        "version": "1.0.0"
    }


# Include Modular Routers
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(students_router, prefix=settings.API_V1_STR)
app.include_router(companies_router, prefix=settings.API_V1_STR)
app.include_router(recruiters_router, prefix=settings.API_V1_STR)
app.include_router(drives_router, prefix=settings.API_V1_STR)
app.include_router(eligibility_router, prefix=settings.API_V1_STR)
app.include_router(applications_router, prefix=settings.API_V1_STR)
app.include_router(admin_router, prefix=settings.API_V1_STR)
app.include_router(interviews_router, prefix=settings.API_V1_STR)
