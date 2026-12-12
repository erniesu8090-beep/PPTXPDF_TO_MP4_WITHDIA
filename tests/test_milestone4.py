"""Milestone 4 測試：單一來源生口白、口白頁數對齊校驗與影片製作工坊對接。"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pymupdf as fitz
from fastapi.testclient import TestClient

import src.main as main_mod
from src.core.pipeline import SlidePipelineRunner
from src.core.state_store import ProjectStateStore


class _FakeNarrationNblmClient:
    def __init__(self) -> None:
        self.last_source_ids: list[str] | None = None

    async def create_notebook(self, title: str, timeout: float = 60.0) -> str:
        return "nb-narration-01"

    async def add_source_file(self, notebook_id: str, file_path: Path, timeout: float = 120.0) -> str:
        return "src-final-pdf-999"

    async def wait_source_ready(self, notebook_id: str, source_id: str, timeout: float = 300.0) -> dict:
        return {"status": "ready", "id": source_id}

    async def ask_with_prompt_file(
        self,
        notebook_id: str,
        prompt_text: str,
        work_dir: Path,
        source_ids: list[str] | None = None,
        timeout: float = 180.0,
    ) -> str:
        self.last_source_ids = list(source_ids or [])
        return "【第 1 頁：開場】大家好。\n【第 2 頁：結尾】謝謝收看。"


def _make_2page_pdf(path: Path) -> None:
    doc = fitz.open()
    for i in range(2):
        page = doc.new_page(width=640, height=360)
        page.draw_rect(fitz.Rect(20 + i * 200, 40, 200 + i * 200, 200), fill=(0.2, 0.4, 0.7))
    doc.save(str(path))
    doc.close()


def test_checkpoint2_narration_and_push_workshop(tmp_path: Path, monkeypatch) -> None:
    fake_nblm = _FakeNarrationNblmClient()
    store = ProjectStateStore(tmp_path / "projects")
    runner = SlidePipelineRunner(store, fake_nblm, stagger_seconds=0.0)

    monkeypatch.setattr(main_mod, "state_store", store)
    monkeypatch.setattr(main_mod, "nblm_client", fake_nblm)
    monkeypatch.setattr(main_mod, "pipeline", runner)

    mock_push = AsyncMock(
        return_value={
            "success": True,
            "num_slides": 2,
            "backup_path": "renders/backup",
            "workshop_url": "http://127.0.0.1:8000",
            "auto_started": False,
        }
    )
    monkeypatch.setattr(main_mod, "push_to_workshop", mock_push)

    client = TestClient(main_mod.app)

    # 建立專案 → 匯入 2 頁 PDF → 拆頁 → 匯出最終 PDF
    p_res = client.post(
        "/api/projects",
        data={
            "title": "M4口白對接測試",
            "config_json": json.dumps({}),
            "urls_json": "[]",
            "auto_start": "false",
        },
    )
    pid = p_res.json()["project"]["project_id"]

    pdf_file = tmp_path / "two.pdf"
    _make_2page_pdf(pdf_file)
    client.post(
        f"/api/projects/{pid}/import_pdfs",
        files=[("files", ("two.pdf", pdf_file.read_bytes(), "application/pdf"))],
    )
    client.post(f"/api/projects/{pid}/extract_slides")
    exp = client.post(f"/api/projects/{pid}/export")
    assert exp.status_code == 200

    # 1. 自動上傳最終 PDF 並「只指定該 PDF 單一來源」生口白
    gen = client.post(
        f"/api/projects/{pid}/narration/generate",
        json={"topic": "測試主題", "speech_mode": "single"},
    )
    assert gen.status_code == 200
    assert fake_nblm.last_source_ids == ["src-final-pdf-999"]
    assert gen.json()["alignment"]["aligned"] is True
    assert client.get(f"/api/projects/{pid}/download/narration").status_code == 200

    # 2. 故意改成只有 1 頁口白 → 推影片工坊應被頁數校驗擋下（HTTP 400）
    client.put(f"/api/projects/{pid}/narration", json={"narration_text": "【第 1 頁：開場】只有一頁。"})
    bad_push = client.post(f"/api/projects/{pid}/push_workshop", json={"ignore_mismatch": False})
    assert bad_push.status_code == 400

    # 3. 補回 2 頁口白 → 成功送入影片製作工坊
    client.put(
        f"/api/projects/{pid}/narration",
        json={"narration_text": "【第 1 頁：開場】第一頁。\n【第 2 頁：結尾】第二頁。"},
    )
    ok_push = client.post(f"/api/projects/{pid}/push_workshop", json={"ignore_mismatch": False})
    assert ok_push.status_code == 200
    assert ok_push.json()["project"]["stage"] == "completed"
    assert mock_push.await_count == 1
