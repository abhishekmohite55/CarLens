"""Owner 28 Nov: the server's own address and client-IP header from Parameter Store (environment), so a config save or
"Import config.yaml" (laptop values) can never lock the admin out on AWS. Pure: no database."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import yaml

from app import config as config_mod
from app.auth import origin_allowed
from app.config import CONFIG_PATH, env_origins
from app.settings_store import check_config

NODES = ["locate", "frames", "verify", "confirm", "photos", "plan", "search", "extract", "pricing", "report"]
AWS = "https://d12akaiorrfbtx.cloudfront.net"


def _file_data() -> dict:
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def test_laptop_has_no_server_origins(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    assert env_origins() == []
    problems = check_config(_file_data(), NODES, keep_origin=AWS)[1]
    assert any(p["field"] == "auth.allowed_origins" for p in problems)  # laptop rule unchanged: the lockout guard


def test_import_on_aws_keeps_the_server_address(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", f"{AWS}/, https://carlens.example.com")
    assert env_origins() == [AWS, "https://carlens.example.com"]
    assert check_config(_file_data(), NODES, keep_origin=AWS)[1] == []  # config.yaml has only localhost: still saves
    allowed = [*_file_data()["auth"]["allowed_origins"], *env_origins()]
    assert origin_allowed(AWS, None, allowed) and origin_allowed("http://localhost:5173", None, allowed)
    assert not origin_allowed("https://evil.example", None, allowed)


def test_client_ip_header_from_the_environment_wins(monkeypatch):
    monkeypatch.setattr(config_mod, "get_config", lambda: config_mod.AppConfig(**_file_data()))
    monkeypatch.delenv("CLIENT_IP_HEADER", raising=False)
    assert config_mod.client_ip_header() == ""
    monkeypatch.setenv("CLIENT_IP_HEADER", "X-Viewer-IP")
    assert config_mod.client_ip_header() == "X-Viewer-IP"
