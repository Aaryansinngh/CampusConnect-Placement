import os
import pytest

from scripts.backfill_firestore_university_id import run_backfill


def test_backfill_refuses_apply_without_emulator(monkeypatch):
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    with pytest.raises(RuntimeError, match="Refusing to write to production Firestore"):
        run_backfill(dry_run=False)
