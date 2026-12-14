"""v1.1 工作台強化功能測試：清除歷史專案、工坊路徑設定與大視窗挑頁路由。"""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

import src.core.state_store as state_store_mod
import src.main as main_mod
from src.core.settings_store import SettingsStore
from src.core.state_store import ProjectStateStore


def _make_fake_trash(tmp_path: Path):
    trash_dir = tmp_path / "_test_trash"
    trash_dir.mkdir(parents=True, exist_ok=True)
    trashed: list[Path] = []

    def _fake_move(target: Path) -> None:
        trashed.append(target)
        shutil.move(str(target), str(trash_dir / target.name))

    return trashed, _fake_move


def test_settings_store_read_write_and_inspect(tmp_path: Path) -> None:
    fake_workshop = tmp_path / "workshop_ok"
    (fake_workshop / ".venv" / "Scripts").mkdir(parents=True)
    (fake_workshop / ".venv" / "Scripts" / "python.exe").write_text("", encoding="utf-8")
    (fake_workshop / "core").mkdir(parents=True)
    (fake_workshop / "core" / "app.py").write_text("", encoding="utf-8")

    store = SettingsStore(
        settings_path=tmp_path / "settings.json",
        default_workshop_dir=tmp_path / "default_ws",
        default_workshop_url="http://127.0.0.1:8000/",
    )

    defaults = store.load()
    assert defaults["workshop_url"] == "http://127.0.0.1:8000"
    assert defaults["workshop_dir"] == str(tmp_path / "default_ws")

    saved = store.save(workshop_dir=str(fake_workshop), workshop_url="http://127.0.0.1:8123/")
    assert saved["workshop_dir"] == str(fake_workshop)
    assert saved["workshop_url"] == "http://127.0.0.1:8123"
    assert store.load() == saved

    ok_status = store.inspect_workshop_dir(str(fake_workshop))
    assert ok_status["valid"] is True
    assert ok_status["has_venv_python"] is True
    assert ok_status["has_app_py"] is True

    bad_status = store.inspect_workshop_dir(str(tmp_path / "missing"))
    assert bad_status["valid"] is False
    assert bad_status["exists"] is False


def test_settings_store_strips_quotes_and_supports_fallback_python(tmp_path: Path) -> None:
    # 1. 貼上帶雙引號的路徑（Windows「複製路徑」）且工坊只有 core/app.py、沒有 .venv
    no_venv_workshop = tmp_path / "workshop_no_venv"
    (no_venv_workshop / "core").mkdir(parents=True)
    (no_venv_workshop / "core" / "app.py").write_text("", encoding="utf-8")

    store = SettingsStore(
        settings_path=tmp_path / "settings_quotes.json",
        default_workshop_dir=tmp_path / "default_ws",
        default_workshop_url="http://127.0.0.1:8000",
    )

    quoted_input = f'  "{no_venv_workshop}"  '
    saved = store.save(workshop_dir=quoted_input)
    assert saved["workshop_dir"] == str(no_venv_workshop)
    assert store.load()["workshop_dir"] == str(no_venv_workshop)

    status = store.inspect_workshop_dir(quoted_input)
    assert status["exists"] is True
    assert status["has_app_py"] is True
    assert status["has_venv_python"] is False
    assert status["valid"] is True
    assert bool(status["python_cmd"]) is True

    # 2. 工坊把 .venv 放在 core/.venv 下也能偵測
    core_venv_workshop = tmp_path / "workshop_core_venv"
    (core_venv_workshop / "core" / ".venv" / "Scripts").mkdir(parents=True)
    (core_venv_workshop / "core" / ".venv" / "Scripts" / "python.exe").write_text("", encoding="utf-8")
    (core_venv_workshop / "core" / "app.py").write_text("", encoding="utf-8")

    status_core = store.inspect_workshop_dir(f"'{core_venv_workshop}'")
    assert status_core["valid"] is True
    assert status_core["has_venv_python"] is True
    assert status_core["python_cmd"].endswith(str(Path("core") / ".venv" / "Scripts" / "python.exe"))


def test_api_settings_and_slide_picker_route(tmp_path: Path, monkeypatch) -> None:
    store = SettingsStore(
        settings_path=tmp_path / "settings.json",
        default_workshop_dir=tmp_path / "default_ws",
        default_workshop_url="http://127.0.0.1:8000",
    )
    monkeypatch.setattr(main_mod, "settings_store", store)

    async def _fake_alive(base_url: str, timeout: float = 1.5) -> bool:
        return base_url.endswith(":8009")

    monkeypatch.setattr(main_mod, "check_workshop_alive", _fake_alive)

    client = TestClient(main_mod.app)
    res_get = client.get("/api/settings")
    assert res_get.status_code == 200
    assert res_get.json()["workshop_alive"] is False

    res_put = client.put(
        "/api/settings",
        json={"workshop_dir": str(tmp_path / "custom_ws"), "workshop_url": "http://127.0.0.1:8009/"},
    )
    assert res_put.status_code == 200
    body = res_put.json()
    assert body["settings"]["workshop_url"] == "http://127.0.0.1:8009"
    assert body["workshop_alive"] is True

    res_picker = client.get("/slide-picker")
    assert res_picker.status_code == 200
    assert "大視窗挑頁" in res_picker.text


def test_api_delete_single_and_clear_all_projects(tmp_path: Path, monkeypatch) -> None:
    store = ProjectStateStore(tmp_path / "projects")
    p1 = store.create("專案一")
    p2 = store.create("專案二（執行中）")
    p3 = store.create("專案三")

    trashed, fake_move = _make_fake_trash(tmp_path)
    monkeypatch.setattr(state_store_mod, "move_path_to_trash", fake_move)
    monkeypatch.setattr(main_mod, "state_store", store)
    monkeypatch.setattr(main_mod.pipeline, "is_running", lambda pid: pid == p2["project_id"])

    # 讓 delete_project / clear_all_projects 預設使用 monkeypatch 後的 move_path_to_trash
    orig_delete = store.delete_project
    monkeypatch.setattr(store, "delete_project", lambda pid, trash_fn=fake_move: orig_delete(pid, trash_fn=fake_move))

    client = TestClient(main_mod.app)

    # 1. 不存在的專案回傳 404
    assert client.delete("/api/projects/not-exist").status_code == 404

    # 2. 執行中專案回傳 409
    assert client.delete(f"/api/projects/{p2['project_id']}").status_code == 409

    # 3. 刪除單一非執行中專案成功
    res_del = client.delete(f"/api/projects/{p1['project_id']}")
    assert res_del.status_code == 200
    assert res_del.json()["deleted"] == p1["project_id"]
    assert store.load(p1["project_id"]) is None

    # 4. 清除全部歷史專案：刪掉 p3，略過執行中的 p2
    res_clear = client.delete("/api/projects")
    assert res_clear.status_code == 200
    data = res_clear.json()
    assert data["deleted"] == [p3["project_id"]]
    assert data["skipped"] == [p2["project_id"]]
    assert data["deleted_count"] == 1
    assert len(trashed) == 2
    assert store.load(p2["project_id"]) is not None
