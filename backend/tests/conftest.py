"""pytest never touches the dev database (owner, 9 Nov 2026).

Runs before any test imports the app: DATABASE_URL is replaced by TEST_DATABASE_URL (database carlens_test),
or emptied when that is not set, so database writes are skipped.
"""
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent.parent / ".env")
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
# Step 13: allowed origins come only from the environment; tests send Origin http://127.0.0.1:8000 (CI has no .env).
_TEST_ORIGIN = "http://127.0.0.1:8000"
if _TEST_ORIGIN not in os.environ.get("ALLOWED_ORIGINS", ""):
    os.environ["ALLOWED_ORIGINS"] = ",".join(o for o in (os.environ.get("ALLOWED_ORIGINS", ""), _TEST_ORIGIN) if o)

# 14 Dec 2026: config.yaml has India off / US on (production default). The tests were written for India on / US off,
# so every test reads a copy of config.yaml with that markets_on (test data only; config.yaml stays as it is).
import tempfile  # noqa: E402

import yaml  # noqa: E402

import app.config as _config_mod  # noqa: E402

_test_config = yaml.safe_load(_config_mod.CONFIG_PATH.read_text(encoding="utf-8"))
_test_config["dev"]["markets_on"] = {"in": True, "us": False}
_TEST_CONFIG_PATH = Path(tempfile.gettempdir()) / f"carlens-test-config-{os.getpid()}.yaml"
_TEST_CONFIG_PATH.write_text(yaml.safe_dump(_test_config, sort_keys=False, allow_unicode=True), encoding="utf-8")
_config_mod.CONFIG_PATH = _config_mod._CONFIG_PATH = _TEST_CONFIG_PATH


@pytest.fixture(scope="session", autouse=True)
def _fresh_test_tables():
    """Drop and recreate every table of carlens_test at the start of a test session (step 6.3): new columns and
    a config seeded from today's config.yaml, without rebuilding the database by hand. Test data only.
    Database not reachable: left alone (the app then reads config.yaml; DB tests fail on their own)."""
    if not os.environ.get("TEST_DATABASE_URL"):
        return
    from app.db import get_engine
    from app.models import Base

    engine = get_engine()
    if not (engine.url.database or "").endswith("_test"):  # never wipe a real database by a wrong .env line
        pytest.exit(f"TEST_DATABASE_URL must name a database ending in _test, not '{engine.url.database}'")
    try:
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
    except Exception:  # noqa: BLE001  database not reachable
        pass


@pytest.fixture(scope="session")
def db_engine(_fresh_test_tables):
    """Engine on carlens_test with every table created; skips the test when TEST_DATABASE_URL is not set."""
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("TEST_DATABASE_URL not set (database carlens_test)")
    from app.db import get_engine

    return get_engine()
