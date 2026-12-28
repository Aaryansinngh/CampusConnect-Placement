import os
import subprocess
import sys
import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run_config_check(env_overrides: dict) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("SECRET_KEY", None)
    env.pop("ENVIRONMENT", None)
    env.update(env_overrides)
    code = (
        "from app.core.config import Settings; "
        "s = Settings(_env_file=None); "
        "s.validate_runtime_security()"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )


def test_refuses_missing_secret_key_outside_tests():
    res = _run_config_check({"ENVIRONMENT": "production"})
    assert res.returncode != 0
    assert "SECRET_KEY" in res.stderr


def test_refuses_default_secret_key_outside_tests():
    default_secret = "campusconnect-ultra-secure-jwt-secret-key-production-ready-32-bytes"
    res = _run_config_check({"ENVIRONMENT": "production", "SECRET_KEY": default_secret})
    assert res.returncode != 0
    assert "SECRET_KEY" in res.stderr


def test_refuses_missing_secret_key_in_development():
    res = _run_config_check({"ENVIRONMENT": "development"})
    assert res.returncode != 0
    assert "SECRET_KEY" in res.stderr


def test_allows_strong_secret_key_in_production():
    res = _run_config_check({
        "ENVIRONMENT": "production",
        "SECRET_KEY": "a-very-strong-random-production-secret-key-64-chars-long-123456",
    })
    assert res.returncode == 0, f"Valid secret key should be accepted: {res.stderr}"


def test_seed_database_refuses_production():
    env = os.environ.copy()
    env["ENVIRONMENT"] = "production"
    env["SECRET_KEY"] = "a-very-strong-random-production-secret-key-64-chars-long-123456"
    code = "from scripts.seed_data import seed_database; seed_database()"
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "Refusing to seed demo accounts in ENVIRONMENT='production'" in res.stderr
