"""對接相鄰專案「影片製作工坊_精簡版」（偵測／背景啟動與 POST /api/upload_project）。"""

from __future__ import annotations

import asyncio
import base64
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx

from src.core.settings_store import resolve_workshop_python

DEFAULT_WORKSHOP_URL = os.environ.get("WORKSHOP_URL", "http://127.0.0.1:8000").rstrip("/")


async def check_workshop_alive(base_url: str = DEFAULT_WORKSHOP_URL, timeout: float = 3.0) -> bool:
    """檢查影片製作工坊本機 HTTP 服務是否已啟動且回應有效 HTML。"""
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(f"{base_url}/")
            if res.status_code != 200:
                return False
            ctype = (res.headers.get("content-type") or "").lower()
            return "text/html" in ctype or "<html" in res.text[:300].lower()
    except Exception:
        return False


async def ensure_workshop_running(
    base_url: str = DEFAULT_WORKSHOP_URL,
    workshop_dir: Path | None = None,
    wait_timeout: float = 15.0,
) -> dict[str, Any]:
    """若影片製作工坊未啟動，嘗試呼叫其專屬 .venv 於背景啟動並輪詢等待就緒。"""
    if await check_workshop_alive(base_url):
        return {"running": True, "auto_started": False}

    if workshop_dir is None or not workshop_dir.exists():
        raise RuntimeError(
            "尚未偵測到「影片製作工坊_精簡版」運行中（http://127.0.0.1:8000），請先手動啟動後重試。"
        )

    python_cmd, _ = resolve_workshop_python(workshop_dir)
    app_py = workshop_dir / "core" / "app.py"
    if not python_cmd or not app_py.exists():
        raise RuntimeError(
            f"找不到影片製作工坊的執行檔（Python 或 {app_py}），請手動開啟「啟動影片製作工坊.bat」後重試。"
        )

    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )

    subprocess.Popen(
        [python_cmd, str(app_py)],
        cwd=str(workshop_dir / "core"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )

    elapsed = 0.0
    while elapsed < wait_timeout:
        await asyncio.sleep(1.0)
        elapsed += 1.0
        if await check_workshop_alive(base_url):
            return {"running": True, "auto_started": True}

    raise RuntimeError(
        "已嘗試啟動影片製作工坊但 15 秒內未就緒，請手動執行「啟動影片製作工坊.bat」後再點一次送出。"
    )


async def push_to_workshop(
    pdf_path: Path,
    pdf_name: str,
    narration_text: str,
    base_url: str = DEFAULT_WORKSHOP_URL,
    workshop_dir: Path | None = None,
) -> dict[str, Any]:
    """將最終 PDF 與口白文字透過 POST /api/upload_project 一鍵匯入影片製作工坊。"""
    if not pdf_path.exists():
        raise FileNotFoundError(f"找不到最終簡報 PDF：{pdf_path}")

    launch_info = await ensure_workshop_running(base_url=base_url, workshop_dir=workshop_dir)

    pdf_b64 = base64.b64encode(pdf_path.read_bytes()).decode("ascii")
    payload = {
        "slide_pdf": f"data:application/pdf;base64,{pdf_b64}",
        "slide_pdf_name": pdf_name,
        "narration_type": "text",
        "narration_data": narration_text,
    }

    async with httpx.AsyncClient(timeout=120.0) as client:
        res = await client.post(f"{base_url}/api/upload_project", json=payload)
        if res.status_code != 200:
            raise RuntimeError(f"影片製作工坊匯入失敗（HTTP {res.status_code}）：{res.text[:200]}")
        data = res.json()
        if not data.get("success"):
            raise RuntimeError(f"影片製作工坊回報錯誤：{data.get('error') or '未知錯誤'}")

    return {
        "success": True,
        "num_slides": data.get("num_slides"),
        "backup_path": data.get("backup_path"),
        "workshop_url": base_url,
        "auto_started": launch_info.get("auto_started", False),
    }
