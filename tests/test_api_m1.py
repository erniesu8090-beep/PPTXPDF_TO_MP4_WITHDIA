"""Milestone 1 FastAPI 路由與 ProjectStateStore 原子寫入整合測試。"""

from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

import src.main as main_mod
from src.core.state_store import ProjectStateStore

client = TestClient(main_mod.app)


def test_health_and_catalog() -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["milestone"] >= 1

    c = client.get("/api/catalog")
    assert c.status_code == 200
    body = c.json()
    assert len(body["styles"]) == 17
    assert len(body["mascots"]) == 14


def test_prompts_preview_and_yaml_split() -> None:
    res = client.post(
        "/api/prompts/preview",
        json={
            "style_key": "auto_detect",
            "mascot_mode": "single",
            "mascot_a": "male_engineer",
            "topic": "自動化流程",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert "slide_planning:" in data["ppt_prompt"]
    assert "CHARACTER IDENTITY" in data["mascot_prompt"]
    assert "自動化流程" in data["narration_prompt"]

    split_ok = client.post(
        "/api/yaml/split",
        json={"yaml_text": "slide_planning:\n  - page: 1\n    t: a\n", "limit": 10},
    )
    assert split_ok.status_code == 200
    assert split_ok.json()["total_parts"] == 1

    split_bad = client.post(
        "/api/yaml/split",
        json={"yaml_text": "no_planning: true", "limit": 10},
    )
    assert split_bad.status_code == 400


def test_auth_status_mocked(monkeypatch) -> None:
    mock_fn = AsyncMock(
        return_value={
            "authenticated": True,
            "cli_available": True,
            "cli_version": "0.8.7",
            "account_email": "test@example.com",
            "error_summary": None,
        }
    )
    monkeypatch.setattr(main_mod.nblm_client, "check_auth_passive", mock_fn)
    res = client.get("/api/auth/status")
    assert res.status_code == 200
    assert res.json()["authenticated"] is True


def test_state_store_atomic_write(tmp_path: Path) -> None:
    store = ProjectStateStore(tmp_path)
    created = store.create("測試專案", {"style_key": "auto_detect"})
    pid = created["project_id"]
    loaded = store.load(pid)
    assert loaded is not None
    assert loaded["title"] == "測試專案"
    assert len(store.list_projects()) == 1
