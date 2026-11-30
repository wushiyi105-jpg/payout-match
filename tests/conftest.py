from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

_TMP = Path(tempfile.mkdtemp(prefix="payout-match-tests-"))
os.environ["PAYOUT_MATCH_DB"] = str(_TMP / "test.db")
os.environ["PAYOUT_MATCH_SECRET"] = Fernet.generate_key().decode("utf-8")
os.environ["PAYOUT_MATCH_SETTINGS"] = str(_TMP / "settings.json")

from fastapi.testclient import TestClient  # noqa: E402

from payout_match.adapters.db import reset_db  # noqa: E402
from payout_match.iface.web import app  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database():
    reset_db()
    yield


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app, follow_redirects=False)
