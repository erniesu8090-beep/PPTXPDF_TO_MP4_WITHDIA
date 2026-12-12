"""專案狀態機持久化（state.json 原子寫入），支援斷點續傳與頁面重整復原。"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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
