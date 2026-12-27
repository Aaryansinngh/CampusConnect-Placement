import os
import subprocess
import sys
import uuid
import pytest
from httpx import AsyncClient

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


async def _login(client: AsyncClient, email: str, password: str) -> str:
    res = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


@pytest.mark.asyncio
async def test_resume_url_rejects_unsafe_schemes(client: AsyncClient, seeded_test_data):
    tok = await _login(client, "eligible.student@test.edu", "StudentPass123!")
    for bad in ["javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "vbscript:msgbox(1)", "file:///etc/passwd"]:
        res = await client.put("/api/students/profile", json={"resume_url": bad}, headers={"Authorization": f"Bearer {tok}"})
        assert res.status_code == 422, f"Expected 422 for {bad}, got {res.status_code}"

    ok = await client.put("/api/students/profile", json={"resume_url": "https://res.cloudinary.com/demo/resume.pdf"}, headers={"Authorization": f"Bearer {tok}"})
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_company_urls_reject_unsafe_schemes(client: AsyncClient, seeded_test_data):
    sup_tok = await _login(client, "test_super@test.edu", "SuperSecure123!")
    for field in ("website", "logo_url"):
        res = await client.post("/api/companies/", json={
            "name": f"BadCo-{uuid.uuid4().hex[:6]}",
            field: "javascript:alert(document.domain)",
        }, headers={"Authorization": f"Bearer {sup_tok}"})
        assert res.status_code == 422, f"Expected 422 for {field}, got {res.status_code}"


def test_debug_defaults_false():
    env = os.environ.copy()
    env.pop("DEBUG", None)
    env["ENVIRONMENT"] = "production"
    env["SECRET_KEY"] = "a-very-strong-random-production-secret-key-64-chars-long-123456"
    code = "from app.core.config import Settings; s = Settings(_env_file=None); assert s.DEBUG is False, f'DEBUG={s.DEBUG}'"
    res = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_docs_disabled_in_production():
    env = os.environ.copy()
    env["ENVIRONMENT"] = "production"
    env["DEBUG"] = "false"
    env["SECRET_KEY"] = "a-very-strong-random-production-secret-key-64-chars-long-123456"
    code = "from app.main import app; assert app.docs_url is None and app.redoc_url is None and app.openapi_url is None"
    res = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


@pytest.mark.asyncio
async def test_security_headers_present(client: AsyncClient, seeded_test_data):
    res = await client.get("/api/health")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    auth_res = await client.post("/api/auth/login", json={"email": "nobody@test.edu", "password": "WrongPassword123!"})
    assert "no-store" in (auth_res.headers.get("cache-control") or "")
