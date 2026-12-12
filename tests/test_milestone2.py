"""Milestone 2 單元與整合測試：自動化管線、內建角色帶入、斷點重試與手動 PDF 降級匯入。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient

import src.main as main_mod
from src.core.pipeline import SlidePipelineRunner, extract_artifact_id_from_error
from src.core.state_store import ProjectStateStore


class _FakeNblmClient:
    def __init__(self, fail_part: int | None = None) -> None:
        self.fail_part = fail_part
        self.calls: list[str] = []

    async def create_notebook(self, title: str, timeout: float = 60.0) -> str:
        self.calls.append(f"create:{title}")
        return "nb-test-001"

    async def add_source_file(self, notebook_id: str, file_path: Path, timeout: float = 120.0) -> str:
        self.calls.append(f"file:{file_path.name}")
        return f"src-file-{file_path.name}"

    async def add_source_url(self, notebook_id: str, url: str, timeout: float = 120.0) -> str:
        self.calls.append(f"url:{url}")
        return "src-url-1"

    async def wait_source_ready(self, notebook_id: str, source_id: str, timeout: float = 300.0) -> dict:
        return {"status": "ready", "id": source_id}

    async def ask_with_prompt_file(self, notebook_id: str, prompt_text: str, work_dir: Path, source_ids=None, timeout: float = 180.0) -> str:
        self.calls.append("ask_yaml")
        lines = ["global_design_specification:", "  a: 1", "slide_planning:"]
        for i in range(1, 7):
            lines.append(f"  - page: {i}")
            lines.append(f'    title: "P{i}"')
        return "\n".join(lines)

    async def start_slide_deck_generation(
        self,
        notebook_id: str,
        prompt_text: str,
        work_dir: Path,
        language: str = "zh_Hant",
        retry: int = 2,
    ) -> str:
        idx = sum(1 for c in self.calls if c.startswith("start:")) + 1
        self.calls.append(f"start:{idx}")
        return f"art-uuid-0000-000{idx}"

    async def wait_and_download_slide_deck(
        self,
        notebook_id: str,
        artifact_id: str,
        output_pdf: Path,
        timeout: float = 900.0,
    ) -> dict[str, str]:
        part_tag = output_pdf.stem
        self.calls.append(f"wait:{part_tag}:{artifact_id}")
        if self.fail_part is not None and part_tag == f"part_{self.fail_part:02d}":
            raise RuntimeError(f'{{"artifact_id": "{artifact_id}", "status": "timeout", "error": "Timed out"}}')
        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        output_pdf.write_bytes(b"%PDF-1.4 mock")
        return {"artifact_id": artifact_id, "pdf_path": str(output_pdf)}


def test_pipeline_full_run_and_retry_batch(tmp_path: Path) -> None:
    state_store = ProjectStateStore(tmp_path / "projects")

    state = state_store.create(
        "自動化測試",
        {
            "style_key": "auto_detect",
            "split_limit": 4,
            "mascot_mode": "single",
            "mascot_a": "cpc_oli",
        },
    )
    pid = state["project_id"]
    src_dir = tmp_path / "projects" / pid / "sources"
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "doc.txt").write_text("hello", encoding="utf-8")
    state["source_files"] = ["sources/doc.txt"]
    state["source_urls"] = ["https://example.com"]
    state_store.save(pid, state)

    # 先模擬第 2 批逾時（但 artifact_id 已持久化）
    fake = _FakeNblmClient(fail_part=2)
    runner = SlidePipelineRunner(state_store, fake, stagger_seconds=0.0)
    res1 = asyncio.run(runner.run_project(pid))
    assert res1["stage"] == "paused_for_manual"
    assert res1["notebook_id"] == "nb-test-001"
    assert "file:cpc_oli.png" in fake.calls
    assert res1["batches"][0]["status"] == "done"
    assert res1["batches"][1]["status"] == "failed"
    saved_art_id = res1["batches"][1]["artifact_id"]
    assert saved_art_id is not None

    # 解除逾時後預設續等下載：不應重新呼叫 start_slide_deck_generation
    start_count_before = sum(1 for c in fake.calls if c.startswith("start:"))
    fake.fail_part = None
    res2 = asyncio.run(runner.retry_batch(pid, 2, force_regenerate=False))
    assert res2["stage"] == "checkpoint1_ready"
    assert all(b["status"] == "done" for b in res2["batches"])
    assert sum(1 for c in fake.calls if c.startswith("start:")) == start_count_before
    assert fake.calls.count("create:自動化測試") == 1


def test_extract_artifact_id_from_legacy_error() -> None:
    err = '等待簡報生成完成失敗：{ "artifact_id": "cb486b2a-a709-4f03-87e8-9eb0fbeb5742", "status": "timeout" }'
    assert extract_artifact_id_from_error(err) == "cb486b2a-a709-4f03-87e8-9eb0fbeb5742"


def test_api_manual_pdf_import(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(main_mod, "state_store", ProjectStateStore(tmp_path / "projects"))
    monkeypatch.setattr(
        main_mod,
        "pipeline",
        SlidePipelineRunner(main_mod.state_store, main_mod.nblm_client),
    )
    client = TestClient(main_mod.app)

    # 建立草稿專案並手動匯入 2 份 PDF
    p_res = client.post(
        "/api/projects",
        data={
            "title": "手動降級測試",
            "config_json": json.dumps({"style_key": "auto_detect"}),
            "urls_json": "[]",
            "auto_start": "false",
        },
    )
    assert p_res.status_code == 200
    pid = p_res.json()["project"]["project_id"]

    imp_res = client.post(
        f"/api/projects/{pid}/import_pdfs",
        files=[
            ("files", ("part1.pdf", b"%PDF-1.4 p1", "application/pdf")),
            ("files", ("part2.pdf", b"%PDF-1.4 p2", "application/pdf")),
        ],
    )
    assert imp_res.status_code == 200
    proj = imp_res.json()["project"]
    assert proj["stage"] == "checkpoint1_ready"
    assert len(proj["batches"]) == 2
    assert proj["batches"][1]["duplicate_indices"] == [0, 1]
