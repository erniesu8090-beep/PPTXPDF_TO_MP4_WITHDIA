"""PPTXPDF_TO_MP4_WITHDIA FastAPI 本地工作台進入點（預設監聽 127.0.0.1:8080）。"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.core.nblm_client import NotebookLMClientWrapper
from src.core.pipeline import SlidePipelineRunner
from src.core.slide_processor import export_final_pdf_and_pptx, extract_slides_from_batches
from src.core.prompts import (
    DEFAULT_MASCOT_STYLE,
    NARRATION_LENGTH_OPTIONS,
    NARRATION_SPEAKER_OPTIONS,
    NARRATION_TONE_OPTIONS,
    build_global_ppt_prompt,
    build_mascot_image_prompt,
    build_narration_prompt,
    get_catalog,
)
from src.core.settings_store import SettingsStore
from src.core.state_store import ProjectStateStore
from src.core.workshop_bridge import DEFAULT_WORKSHOP_URL, check_workshop_alive, push_to_workshop
from src.core.yaml_splitter import split_yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKSHOP_DIR = ROOT_DIR.parent / "影片製作工坊_精簡版"
WEB_DIR = Path(__file__).resolve().parent / "web"
PROJECTS_DIR = ROOT_DIR / "data" / "projects"
SETTINGS_PATH = ROOT_DIR / "data" / "settings.json"
DEFAULT_PORT = int(os.environ.get("WORKBENCH_PORT", "8080"))

app = FastAPI(title="PPTXPDF_TO_MP4_WITHDIA 一體化工作台", version="0.3.0")
nblm_client = NotebookLMClientWrapper()
state_store = ProjectStateStore(PROJECTS_DIR)
settings_store = SettingsStore(SETTINGS_PATH, WORKSHOP_DIR, DEFAULT_WORKSHOP_URL)
pipeline = SlidePipelineRunner(state_store, nblm_client)


class PromptPreviewRequest(BaseModel):
    style_key: str = "auto_detect"
    mascot_mode: str = "none"
    mascot_a: str | None = None
    mascot_b: str | None = None
    mascot_style: str = DEFAULT_MASCOT_STYLE
    topic: str = ""
    speaker: str = NARRATION_SPEAKER_OPTIONS[0]
    tone: str = NARRATION_TONE_OPTIONS[0]
    length: str = NARRATION_LENGTH_OPTIONS[1]
    speech_mode: str = "single"


class YamlSplitRequest(BaseModel):
    yaml_text: str = Field(..., min_length=1)
    limit: int = Field(default=10, ge=3, le=30)


class SlidesUpdateRequest(BaseModel):
    slides: list[dict[str, Any]]
    patches: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


class NarrationGenerateRequest(BaseModel):
    topic: str = ""
    speaker: str = NARRATION_SPEAKER_OPTIONS[0]
    tone: str = NARRATION_TONE_OPTIONS[0]
    length: str = NARRATION_LENGTH_OPTIONS[1]
    speech_mode: str = "single"
    force_reupload: bool = False


class NarrationSaveRequest(BaseModel):
    narration_text: str = ""


class PushWorkshopRequest(BaseModel):
    ignore_mismatch: bool = False


class SettingsUpdateRequest(BaseModel):
    workshop_dir: str = ""
    workshop_url: str = ""


def _browse_folder_dialog(initial_dir: str = "") -> str:
    """透過獨立子行程呼叫 tkinter 資料夾挑選視窗，避免 FastAPI 主執行緒卡死。"""
    script = (
        "import ctypes, os, sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "if os.name == 'nt':\n"
        "    try:\n"
        "        ctypes.windll.shcore.SetProcessDpiAwareness(1)\n"
        "    except Exception:\n"
        "        pass\n"
        "root = tk.Tk()\n"
        "root.withdraw()\n"
        "root.attributes('-topmost', True)\n"
        "init_dir = sys.argv[1] if len(sys.argv) > 1 and os.path.isdir(sys.argv[1]) else os.getcwd()\n"
        "picked = filedialog.askdirectory(title='選擇「影片製作工坊_精簡版」資料夾', initialdir=init_dir)\n"
        "root.destroy()\n"
        "sys.stdout.write(picked or '')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script, initial_dir],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    return (proc.stdout or "").strip()


@app.get("/api/settings")
async def api_get_settings() -> dict[str, Any]:
    cfg = settings_store.load()
    dir_status = settings_store.inspect_workshop_dir(cfg["workshop_dir"])
    alive = await check_workshop_alive(cfg["workshop_url"], timeout=1.5)
    return {
        "settings": cfg,
        "dir_status": dir_status,
        "workshop_alive": alive,
    }


@app.put("/api/settings")
async def api_update_settings(req: SettingsUpdateRequest) -> dict[str, Any]:
    cfg = settings_store.save(
        workshop_dir=req.workshop_dir,
        workshop_url=req.workshop_url,
    )
    dir_status = settings_store.inspect_workshop_dir(cfg["workshop_dir"])
    alive = await check_workshop_alive(cfg["workshop_url"], timeout=1.5)
    return {
        "settings": cfg,
        "dir_status": dir_status,
        "workshop_alive": alive,
    }


@app.post("/api/settings/browse_workshop")
async def api_browse_workshop() -> dict[str, Any]:
    cfg = settings_store.load()
    current_dir = cfg.get("workshop_dir") or str(WORKSHOP_DIR)
    initial_dir = current_dir if Path(current_dir).is_dir() else str(ROOT_DIR.parent)
    try:
        selected = await asyncio.to_thread(_browse_folder_dialog, initial_dir)
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=408, detail="資料夾選擇視窗逾時，請重試。") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"無法開啟資料夾選擇視窗：{exc}") from exc
    return {"selected": selected, "cancelled": not bool(selected)}


@app.get("/api/health")
async def api_health() -> dict[str, Any]:
    return {"status": "ok", "port": DEFAULT_PORT, "milestone": 4}


@app.get("/api/auth/status")
async def api_auth_status() -> dict[str, Any]:
    return await nblm_client.check_auth_passive()


@app.post("/api/auth/login")
async def api_auth_login() -> dict[str, Any]:
    return await nblm_client.trigger_login()


@app.get("/api/catalog")
async def api_catalog() -> dict[str, Any]:
    return get_catalog()


@app.post("/api/prompts/preview")
async def api_prompts_preview(req: PromptPreviewRequest) -> dict[str, Any]:
    ppt_prompt = build_global_ppt_prompt(
        style_key=req.style_key,
        mascot_mode=req.mascot_mode,
        mascot_a=req.mascot_a,
        mascot_b=req.mascot_b,
        mascot_style=req.mascot_style,
    )
    mascot_prompt = ""
    if req.mascot_mode in ("single", "dual") and req.mascot_a:
        try:
            mascot_prompt = build_mascot_image_prompt(
                key_a=req.mascot_a,
                style=req.mascot_style,
                key_b=req.mascot_b if req.mascot_mode == "dual" else None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    narration_prompt = build_narration_prompt(
        topic=req.topic,
        speaker=req.speaker,
        tone=req.tone,
        length=req.length,
        speech_mode=req.speech_mode,
    )
    return {
        "ppt_prompt": ppt_prompt,
        "mascot_prompt": mascot_prompt,
        "narration_prompt": narration_prompt,
    }


@app.post("/api/yaml/split")
async def api_yaml_split(req: YamlSplitRequest) -> dict[str, Any]:
    try:
        parts = split_yaml(req.yaml_text, limit=req.limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"total_parts": len(parts), "parts": parts}


# --- 專案建立、背景執行、輪詢與手動降級匯入 ---


@app.get("/api/projects")
async def api_projects() -> dict[str, Any]:
    return {"projects": state_store.list_projects()}


@app.delete("/api/projects")
async def api_clear_projects() -> dict[str, Any]:
    projects = state_store.list_projects()
    skip_ids = {p["project_id"] for p in projects if pipeline.is_running(p["project_id"])}
    result = state_store.clear_all_projects(skip_ids=skip_ids)
    return {
        "deleted": result["deleted"],
        "skipped": result["skipped"],
        "deleted_count": len(result["deleted"]),
    }


@app.delete("/api/projects/{project_id}")
async def api_delete_project(project_id: str) -> dict[str, Any]:
    if pipeline.is_running(project_id):
        raise HTTPException(
            status_code=409,
            detail="該專案正在執行背景任務，請等待完成後再清除。",
        )
    deleted = state_store.delete_project(project_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    return {"deleted": project_id}


@app.post("/api/projects")
async def api_create_project(
    title: str = Form("未命名簡報專案"),
    config_json: str = Form("{}"),
    urls_json: str = Form("[]"),
    auto_start: bool = Form(False),
    files: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    try:
        config = json.loads(config_json) if config_json else {}
        urls = [u.strip() for u in json.loads(urls_json) if isinstance(u, str) and u.strip()]
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"JSON 欄位格式錯誤：{exc}") from exc

    state = state_store.create(title=title, config=config)
    project_id = state["project_id"]
    proj_dir = state_store.base_dir / project_id
    sources_dir = proj_dir / "sources"
    sources_dir.mkdir(parents=True, exist_ok=True)

    saved_files: list[str] = []
    for idx, upload in enumerate(files, start=1):
        if not upload.filename:
            continue
        safe_name = f"{idx:02d}_{Path(upload.filename).name}"
        content = await upload.read()
        (sources_dir / safe_name).write_bytes(content)
        saved_files.append(f"sources/{safe_name}")

    state["source_files"] = saved_files
    state["source_urls"] = urls
    state["sources_uploaded"] = False
    state["uploaded_source_keys"] = []
    state["last_error"] = None
    state_store.save(project_id, state)

    started = False
    if auto_start:
        started = pipeline.start_background(project_id)

    return {"project": state, "started": started}


@app.get("/api/projects/{project_id}")
async def api_get_project(project_id: str) -> dict[str, Any]:
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    return {"project": state, "running": pipeline.is_running(project_id)}


@app.post("/api/projects/{project_id}/run")
async def api_run_project(project_id: str) -> dict[str, Any]:
    if not state_store.load(project_id):
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    started = pipeline.start_background(project_id)
    return {"project_id": project_id, "started": started}


@app.post("/api/projects/{project_id}/retry_batch/{part_num}")
async def api_retry_batch(
    project_id: str, part_num: int, force_regenerate: bool = False
) -> dict[str, Any]:
    if not state_store.load(project_id):
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    started = pipeline.start_retry_batch_background(
        project_id, part_num, force_regenerate=force_regenerate
    )
    return {
        "project_id": project_id,
        "part_num": part_num,
        "force_regenerate": force_regenerate,
        "started": started,
    }


@app.post("/api/projects/{project_id}/import_pdfs")
async def api_import_pdfs(
    project_id: str,
    files: list[UploadFile] = File(...),
) -> dict[str, Any]:
    payload: list[tuple[str, bytes]] = []
    for upload in files:
        if not upload.filename:
            continue
        payload.append((upload.filename, await upload.read()))
    try:
        state = pipeline.import_manual_pdfs(project_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"project": state}


# --- 檢查點 1：拆頁縮圖、排頁、補丁與匯出 ---


@app.post("/api/projects/{project_id}/extract_slides")
async def api_extract_slides(
    project_id: str, force: bool = False, threshold: int = 16
) -> dict[str, Any]:
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    if state.get("slides") and not force:
        return {"project": state}

    clamped = max(4, min(28, threshold))
    proj_dir = state_store.base_dir / Path(project_id).name
    slides = extract_slides_from_batches(
        proj_dir, state.get("batches") or [], dhash_threshold=clamped
    )
    if not slides:
        raise HTTPException(status_code=400, detail="目前專案尚無可拆頁的 PDF 批次。")
    state["slides"] = slides
    state_store.save(project_id, state)
    return {"project": state}


@app.get("/api/projects/{project_id}/slides/{slide_id}/image")
async def api_slide_image(project_id: str, slide_id: str, kind: str = "thumb") -> FileResponse:
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    target = next((s for s in state.get("slides") or [] if s.get("slide_id") == slide_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="找不到指定投影片頁。")
    rel = target["raw_image"] if kind == "raw" else target["thumb_image"]
    abs_path = state_store.base_dir / Path(project_id).name / rel
    if not abs_path.exists():
        raise HTTPException(status_code=404, detail="投影片圖檔不存在。")
    return FileResponse(abs_path)


@app.put("/api/projects/{project_id}/slides")
async def api_update_slides(project_id: str, req: SlidesUpdateRequest) -> dict[str, Any]:
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    state["slides"] = req.slides
    state["patches"] = req.patches
    state_store.save(project_id, state)
    return {"project": state}


@app.post("/api/projects/{project_id}/export")
async def api_export_project(project_id: str) -> dict[str, Any]:
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    proj_dir = state_store.base_dir / Path(project_id).name
    try:
        exports = export_final_pdf_and_pptx(
            proj_dir,
            state.get("slides") or [],
            state.get("patches") or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    state["exports"] = exports
    state["stage"] = "checkpoint2_ready"
    state_store.save(project_id, state)
    return {"project": state, "exports": exports}


@app.get("/api/projects/{project_id}/download/{kind}")
async def api_download_export(project_id: str, kind: str) -> FileResponse:
    if kind not in ("pdf", "pptx", "narration"):
        raise HTTPException(status_code=400, detail="僅支援下載 pdf、pptx 或 narration。")
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    if kind == "narration":
        out_txt = state_store.base_dir / Path(project_id).name / "outputs" / "口白.txt"
        if not out_txt.exists():
            raise HTTPException(status_code=404, detail="尚未產出口白檔案。")
        return FileResponse(out_txt, filename=f"{state.get('title', '簡報')}_口白.txt")
    if not state.get("exports"):
        raise HTTPException(status_code=404, detail="尚未匯出成品檔案。")
    rel = state["exports"].get("pdf_path" if kind == "pdf" else "pptx_path")
    if not rel:
        raise HTTPException(status_code=404, detail="找不到對應匯出路徑。")
    abs_path = state_store.base_dir / Path(project_id).name / rel
    if not abs_path.exists():
        raise HTTPException(status_code=404, detail="匯出檔案不存在。")
    filename = f"{state.get('title', 'slides')}.{kind}"
    return FileResponse(abs_path, filename=filename)


# --- 檢查點 2：單一來源生口白、逐頁審稿與一鍵送入影片製作工坊 ---


@app.post("/api/projects/{project_id}/narration/generate")
async def api_generate_narration(project_id: str, req: NarrationGenerateRequest) -> dict[str, Any]:
    try:
        return await pipeline.generate_narration_for_project(
            project_id=project_id,
            narration_cfg=req.model_dump(),
            force_reupload=req.force_reupload,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/projects/{project_id}/narration")
async def api_save_narration(project_id: str, req: NarrationSaveRequest) -> dict[str, Any]:
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    proj_dir = state_store.base_dir / Path(project_id).name
    out_txt = proj_dir / "outputs" / "口白.txt"
    out_txt.parent.mkdir(parents=True, exist_ok=True)
    out_txt.write_text(req.narration_text, encoding="utf-8")

    state["narration_text"] = req.narration_text
    state_store.save(project_id, state)
    expected_pages = int((state.get("exports") or {}).get("page_count") or 0)
    alignment = pipeline.check_narration_alignment(req.narration_text, expected_pages)
    return {"project": state, "alignment": alignment}


@app.post("/api/projects/{project_id}/push_workshop")
async def api_push_workshop(project_id: str, req: PushWorkshopRequest) -> dict[str, Any]:
    state = state_store.load(project_id)
    if not state:
        raise HTTPException(status_code=404, detail="找不到指定專案。")
    exports = state.get("exports") or {}
    pdf_rel = exports.get("pdf_path")
    expected_pages = int(exports.get("page_count") or 0)
    if not pdf_rel:
        raise HTTPException(status_code=400, detail="尚未合成最終 PDF。")

    narration_text = (state.get("narration_text") or "").strip()
    if not narration_text:
        raise HTTPException(status_code=400, detail="口白內容為空，請先生成或貼上口白。")

    alignment = pipeline.check_narration_alignment(narration_text, expected_pages)
    if not alignment["aligned"] and not req.ignore_mismatch:
        raise HTTPException(
            status_code=400,
            detail=(
                f"口白頁數（{alignment['parsed_count']} 頁）與最終簡報頁數（{expected_pages} 頁）不符，"
                "請修正口白標頭【第 X 頁：標題】或勾選「忽略頁數差異仍強制送出」。"
            ),
        )

    pdf_abs = state_store.base_dir / Path(project_id).name / pdf_rel
    workshop_cfg = settings_store.load()
    workshop_url = workshop_cfg["workshop_url"]
    workshop_dir = Path(workshop_cfg["workshop_dir"])
    try:
        result = await push_to_workshop(
            pdf_path=pdf_abs,
            pdf_name=f"{state.get('title', '簡報')}.pdf",
            narration_text=narration_text,
            base_url=workshop_url,
            workshop_dir=workshop_dir,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    state["stage"] = "completed"
    state["workshop_result"] = result
    state_store.save(project_id, state)
    return {"project": state, "result": result}


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    return FileResponse(WEB_DIR / "assets" / "app_icon.ico")


@app.get("/slide-picker")
async def slide_picker() -> FileResponse:
    return FileResponse(WEB_DIR / "slide_picker.html")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")
