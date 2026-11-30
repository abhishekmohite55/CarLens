"""Step 13 (owner, 30 Nov): allowed origins, the client-IP header and the root admin's email come only from the
environment (Parameter Store on AWS, .env on the laptop); config.yaml and the Config page no longer have them.
Pure: no database."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import yaml

from app import config as config_mod
from app.auth import origin_allowed
from app.config import CONFIG_PATH, allowed_origins, env_origins
from app.settings_store import ENV_ONLY_KEYS, check_config, without_env_keys

NODES = ["locate", "frames", "verify", "confirm", "photos", "plan", "search", "extract", "pricing", "report"]
AWS = "https://d12akaiorrfbtx.cloudfront.net"


def _file_data() -> dict:
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def test_config_has_no_env_only_settings():
    data = _file_data()
    assert not set(ENV_ONLY_KEYS) & set(data["auth"])
    checked, problems = check_config(data, NODES)
    assert problems == [] and not set(ENV_ONLY_KEYS) & set(checked["auth"])
    old = {"auth": {"session_hours": 24, "allowed_origins": ["x"], "client_ip_header": "", "root_admin_email": "a@b"}}
    assert without_env_keys(old) == {"auth": {"session_hours": 24}}  # older versions in the database


def test_origins_from_the_environment_only(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", f"{AWS}/, https://carlens.example.com")
    assert env_origins() == allowed_origins() == [AWS, "https://carlens.example.com"]
    assert origin_allowed(AWS, None, allowed_origins())
    assert not origin_allowed("https://evil.example", None, allowed_origins())
    monkeypatch.delenv("ALLOWED_ORIGINS")
    assert allowed_origins() == []  # not set: every change is refused


def test_client_ip_header_and_root_from_the_environment(monkeypatch):
    monkeypatch.delenv("CLIENT_IP_HEADER", raising=False)
    monkeypatch.delenv("ROOT_ADMIN_EMAIL", raising=False)
    assert config_mod.client_ip_header() == "" and config_mod.root_admin_email() == ""  # nobody is the root
    monkeypatch.setenv("CLIENT_IP_HEADER", "X-Viewer-IP")
    monkeypatch.setenv("ROOT_ADMIN_EMAIL", " Owner@Example.com ")
    assert config_mod.client_ip_header() == "X-Viewer-IP" and config_mod.root_admin_email() == "owner@example.com"
