"""專案狀態機持久化（state.json 原子寫入），支援斷點續傳與頁面重整復原。"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def move_path_to_trash(target: Path) -> None:
    """安全移入回收筒（Windows 走 SHFileOperationW；非 Windows 移至 _trash 目錄）。"""
    resolved = Path(target).resolve()
    if not resolved.exists():
        return

    if os.name == "nt":
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_uint16),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        FO_DELETE = 3
        FOF_SILENT = 0x0004
        FOF_NOCONFIRMATION = 0x0010
        FOF_ALLOWUNDO = 0x0040
        FOF_NOERRORUI = 0x0400

        op = SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = FO_DELETE
        op.pFrom = f"{resolved}\0\0"
        op.pTo = None
        op.fFlags = FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI
        op.fAnyOperationsAborted = False
        op.hNameMappings = None
        op.lpszProgressTitle = None

        ret = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if ret != 0 or op.fAnyOperationsAborted:
            raise OSError(f"無法將資料夾移入 Windows 回收筒（錯誤碼：{ret}）：{resolved}")
        return

    trash_dir = resolved.parent.parent / "_trash"
    trash_dir.mkdir(parents=True, exist_ok=True)
    dest = trash_dir / resolved.name
    if dest.exists():
        dest = trash_dir / f"{resolved.name}_{uuid.uuid4().hex[:6]}"
    shutil.move(str(resolved), str(dest))


class ProjectStateStore:
    """以原子寫入（.tmp -> os.replace）管理 data/projects/<project_id>/state.json。"""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _state_path(self, project_id: str) -> Path:
        safe_id = Path(project_id).name
        return self.base_dir / safe_id / "state.json"

    def create(self, title: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
        project_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        now = datetime.now(timezone.utc).isoformat()
        state = {
            "project_id": project_id,
            "title": title.strip() or "未命名簡報專案",
            "stage": "setup",
            "created_at": now,
            "updated_at": now,
            "notebook_id": None,
            "source_ids": [],
            "config": config or {},
            "batches": [],
            "slides": [],
            "patches": {},
            "narration_text": "",
        }
        self.save(project_id, state)
        return state

    def save(self, project_id: str, state: dict[str, Any]) -> None:
        path = self._state_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, path)

    def load(self, project_id: str) -> dict[str, Any] | None:
        path = self._state_path(project_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list_projects(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        if not self.base_dir.exists():
            return results
        for child in sorted(self.base_dir.iterdir(), reverse=True):
            state_file = child / "state.json"
            if child.is_dir() and state_file.exists():
                try:
                    data = json.loads(state_file.read_text(encoding="utf-8"))
                    results.append(
                        {
                            "project_id": data.get("project_id", child.name),
                            "title": data.get("title", child.name),
                            "stage": data.get("stage", "setup"),
                            "updated_at": data.get("updated_at"),
                        }
                    )
                except (OSError, json.JSONDecodeError):
                    continue
        return results

    def delete_project(
        self,
        project_id: str,
        trash_fn: Callable[[Path], None] = move_path_to_trash,
    ) -> bool:
        """將單一專案資料夾安全移入回收筒（不影響 NotebookLM 雲端資料）。"""
        safe_id = Path(project_id).name
        proj_dir = self.base_dir / safe_id
        if not proj_dir.exists() or not proj_dir.is_dir():
            return False
        trash_fn(proj_dir)
        return True

    def clear_all_projects(
        self,
        skip_ids: set[str] | None = None,
        trash_fn: Callable[[Path], None] = move_path_to_trash,
    ) -> dict[str, list[str]]:
        """批次清除所有非執行中歷史專案（移入回收筒）。"""
        skip = skip_ids or set()
        deleted: list[str] = []
        skipped: list[str] = []
        for item in self.list_projects():
            pid = item["project_id"]
            if pid in skip:
                skipped.append(pid)
                continue
            if self.delete_project(pid, trash_fn=trash_fn):
                deleted.append(pid)
        return {"deleted": deleted, "skipped": skipped}
