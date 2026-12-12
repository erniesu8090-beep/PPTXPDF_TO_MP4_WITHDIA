"""Milestone 3 測試：PDF 拆頁、dHash 重複偵測、補丁壓圖合成與 PDF/PPTX 匯出。"""

from __future__ import annotations

import json
from pathlib import Path

import fitz
from fastapi.testclient import TestClient
from pptx import Presentation

import src.main as main_mod
from src.core.pipeline import SlidePipelineRunner
from src.core.slide_processor import export_final_pdf_and_pptx, extract_slides_from_batches
from src.core.state_store import ProjectStateStore


def _create_sample_pdf(path: Path, layouts: list[tuple[float, float, float, int]]) -> None:
    doc = fitz.open()
    for r, g, b, quadrant in layouts:
        page = doc.new_page(width=640, height=360)
        page.draw_rect(fitz.Rect(0, 0, 640, 360), fill=(r, g, b), color=(r, g, b))
        qx = 40 if quadrant % 2 == 0 else 360
        qy = 30 if quadrant < 2 else 190
        page.draw_rect(fitz.Rect(qx, qy, qx + 220, qy + 130), fill=(0.1, 0.1, 0.1))
    doc.save(str(path))
    doc.close()


def test_extract_patch_and_export_pdf_pptx(tmp_path: Path) -> None:
    proj_dir = tmp_path / "proj"
    batches_dir = proj_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    _create_sample_pdf(batches_dir / "p1.pdf", [(0.9, 0.2, 0.2, 0), (0.2, 0.8, 0.2, 1)])
    # 第 2 批第 1 頁與第 1 批第 1 頁相同（重複錨點），第 2 頁為新頁（象限 3）
    _create_sample_pdf(batches_dir / "p2.pdf", [(0.9, 0.2, 0.2, 0), (0.2, 0.3, 0.9, 3)])

    batches = [
        {"part_num": 1, "status": "done", "pdf_file": "batches/p1.pdf", "duplicate_indices": []},
        {"part_num": 2, "status": "done", "pdf_file": "batches/p2.pdf", "duplicate_indices": [0]},
    ]
    slides = extract_slides_from_batches(proj_dir, batches)
    assert len(slides) == 4
    assert slides[0]["excluded"] is False
    assert slides[2]["is_duplicate"] is True
    assert slides[2]["excluded"] is True

    # 加上一筆中文錯字覆蓋補丁並匯出
    patches = {
        slides[0]["slide_id"]: [
            {
                "id": "p1",
                "x": 0.1,
                "y": 0.1,
                "w": 0.4,
                "h": 0.12,
                "bg_color": "#FAF7F2",
                "text": "修正後標題",
                "text_color": "#1E2022",
                "font_family": "DFKai-SB",
                "font_size_ratio": 0.04,
                "font_weight": "bold",
                "align": "center",
            }
        ]
    }
    res = export_final_pdf_and_pptx(proj_dir, slides, patches)
    assert res["page_count"] == 3

    with fitz.open(str(proj_dir / res["pdf_path"])) as out_pdf:
        assert len(out_pdf) == 3

    prs = Presentation(str(proj_dir / res["pptx_path"]))
    assert len(prs.slides) == 3
    texts = [sh.text for sh in prs.slides[0].shapes if sh.has_text_frame]
    assert "修正後標題" in texts


def test_api_checkpoint1_end_to_end(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(main_mod, "state_store", ProjectStateStore(tmp_path / "projects"))
    monkeypatch.setattr(
        main_mod,
        "pipeline",
        SlidePipelineRunner(main_mod.state_store, main_mod.nblm_client),
    )
    client = TestClient(main_mod.app)

    p_res = client.post(
        "/api/projects",
        data={
            "title": "M3端對端測試",
            "config_json": json.dumps({}),
            "urls_json": "[]",
            "auto_start": "false",
        },
    )
    pid = p_res.json()["project"]["project_id"]

    pdf_file = tmp_path / "sample.pdf"
    _create_sample_pdf(pdf_file, [(0.8, 0.8, 0.2, 0), (0.2, 0.7, 0.8, 2)])
    client.post(
        f"/api/projects/{pid}/import_pdfs",
        files=[("files", ("sample.pdf", pdf_file.read_bytes(), "application/pdf"))],
    )

    ext = client.post(f"/api/projects/{pid}/extract_slides")
    assert ext.status_code == 200
    slides = ext.json()["project"]["slides"]
    assert len(slides) == 2

    img_res = client.get(f"/api/projects/{pid}/slides/{slides[0]['slide_id']}/image?kind=thumb")
    assert img_res.status_code == 200

    # 互換兩頁順序並儲存補丁
    reordered = [slides[1], slides[0]]
    put_res = client.put(
        f"/api/projects/{pid}/slides",
        json={"slides": reordered, "patches": {}},
    )
    assert put_res.status_code == 200

    exp_res = client.post(f"/api/projects/{pid}/export")
    assert exp_res.status_code == 200
    assert exp_res.json()["exports"]["page_count"] == 2
    assert client.get(f"/api/projects/{pid}/download/pdf").status_code == 200
    assert client.get(f"/api/projects/{pid}/download/pptx").status_code == 200


def test_dedup_only_compares_across_different_pdfs(tmp_path: Path) -> None:
    """同一份 PDF 內即使兩頁完全一樣也不互比；只與前面不同 PDF 比對。"""
    proj_dir = tmp_path / "proj_cross"
    batches_dir = proj_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    # 第 1 份 PDF 內含兩張完全相同的頁面
    _create_sample_pdf(batches_dir / "b1.pdf", [(0.9, 0.2, 0.2, 0), (0.9, 0.2, 0.2, 0)])
    # 第 2 份 PDF 含一張與第 1 份相同的頁面
    _create_sample_pdf(batches_dir / "b2.pdf", [(0.9, 0.2, 0.2, 0)])

    batches = [
        {"part_num": 1, "status": "done", "pdf_file": "batches/b1.pdf", "duplicate_indices": []},
        {"part_num": 2, "status": "done", "pdf_file": "batches/b2.pdf", "duplicate_indices": []},
    ]
    slides = extract_slides_from_batches(proj_dir, batches)
    assert slides[0]["is_duplicate"] is False
    assert slides[1]["is_duplicate"] is False  # 同 PDF 內不跟自己比
    assert slides[2]["is_duplicate"] is True   # 跨 PDF 才標記重複
    assert slides[2]["closest_slide_id"] == "b01_p01"
