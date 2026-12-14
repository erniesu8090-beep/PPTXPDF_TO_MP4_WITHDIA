"""本機工作台設定持久化（data/settings.json 原子寫入）與影片製作工坊路徑檢查。"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any


def clean_path_str(raw: str | None) -> str:
    """去除使用者貼上路徑時常見的前後空白與單／雙引號（如 Windows「複製路徑」）。"""
    text = (raw or "").strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
        text = text[1:-1].strip()
    return text.strip('"').strip("'").strip()


def resolve_workshop_python(workshop_dir: Path) -> tuple[str | None, bool]:
    """比照工坊啟動器依序尋找 Python：.venv → core/.venv → 系統 python。

    回傳 (python_cmd, has_venv_python)。
    """
    candidates = [
        workshop_dir / ".venv" / "Scripts" / "python.exe",
        workshop_dir / "core" / ".venv" / "Scripts" / "python.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate), True

    sys_python = shutil.which("python")
    if sys_python:
        return sys_python, False
    return None, False


class SettingsStore:
    """以原子寫入管理工作台本機設定（影片製作工坊路徑與服務網址）。"""

    def __init__(
        self,
        settings_path: Path,
        default_workshop_dir: Path,
        default_workshop_url: str,
    ) -> None:
        self.settings_path = Path(settings_path)
        self.default_workshop_dir = Path(default_workshop_dir)
        self.default_workshop_url = default_workshop_url.rstrip("/")

    def _defaults(self) -> dict[str, str]:
        return {
            "workshop_dir": str(self.default_workshop_dir),
            "workshop_url": self.default_workshop_url,
        }

    def load(self) -> dict[str, str]:
        defaults = self._defaults()
        if not self.settings_path.exists():
            return defaults
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return defaults

        workshop_dir = clean_path_str(str(raw.get("workshop_dir") or "")) or defaults["workshop_dir"]
        workshop_url = (
            str(raw.get("workshop_url") or "").strip().rstrip("/") or defaults["workshop_url"]
        )
        return {
            "workshop_dir": workshop_dir,
            "workshop_url": workshop_url,
        }

    def save(
        self,
        workshop_dir: str | None = None,
        workshop_url: str | None = None,
    ) -> dict[str, str]:
        current = self.load()
        defaults = self._defaults()

        if workshop_dir is not None:
            cleaned_dir = clean_path_str(workshop_dir)
            current["workshop_dir"] = cleaned_dir or defaults["workshop_dir"]
        if workshop_url is not None:
            cleaned_url = workshop_url.strip().rstrip("/")
            current["workshop_url"] = cleaned_url or defaults["workshop_url"]

        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.settings_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.settings_path)
        return current

    @staticmethod
    def inspect_workshop_dir(path_str: str) -> dict[str, Any]:
        """檢查指定的影片製作工坊資料夾是否有效（含 core/app.py 與可用 Python）。"""
        cleaned = clean_path_str(path_str)
        if not cleaned:
            return {
                "exists": False,
                "has_venv_python": False,
                "has_app_py": False,
                "valid": False,
                "resolved_path": "",
                "python_cmd": "",
            }
        target = Path(cleaned)
        exists = target.exists() and target.is_dir()
        has_app_py = (target / "core" / "app.py").exists() if exists else False
        python_cmd, has_venv_python = resolve_workshop_python(target) if exists else (None, False)
        return {
            "exists": exists,
            "has_venv_python": has_venv_python,
            "has_app_py": has_app_py,
            "valid": bool(exists and has_app_py and python_cmd),
            "resolved_path": str(target.resolve()) if exists else str(target),
            "python_cmd": python_cmd or "",
        }
