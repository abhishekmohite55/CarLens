"""409 when 02_frames/manifest.json is missing."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient


def test_verify_409_without_manifest(tmp_path, monkeypatch):
    run_id = "r_verify000001"
    rd = tmp_path / run_id
    rd.mkdir()
    (rd / "meta.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")

    import app.runs as runs_mod
    import app.main as main_mod
    monkeypatch.setattr(runs_mod, "run_dir", lambda rid: tmp_path / rid)
    monkeypatch.setattr(main_mod, "run_dir", lambda rid: tmp_path / rid)

    from app.auth import SignedIn, require_admin, require_approved
    from app.main import app
    root = SignedIn(1, "admin@test", "admin", "approved", 0, root=True)  # step 13: the root admin (sees India)
    app.dependency_overrides[require_admin] = lambda: root
    app.dependency_overrides[require_approved] = lambda: root  # step 13: dev re-runs check run access too
    try:
        client = TestClient(app)
        resp = client.post(f"/api/runs/{run_id}/verify")
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "no_frames_result"
