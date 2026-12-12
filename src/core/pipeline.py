"""背景自動化簡報生成管線（支援平行多批生成、artifact_id 持久化續等下載與手動 PDF 降級匯入）。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from src.core.nblm_client import NotebookLMClientWrapper
from src.core.prompts import (
    DEFAULT_MASCOT_STYLE,
    build_global_ppt_prompt,
    build_narration_prompt,
    parse_narration_pages,
)
from src.core.state_store import ProjectStateStore
from src.core.yaml_splitter import split_yaml

_ARTIFACT_ID_RE = re.compile(r'"artifact_id"\s*:\s*"([0-9a-fA-F-]{8,})"')


def extract_artifact_id_from_error(error_text: str | None) -> str | None:
    """從舊版逾時錯誤訊息中救回已建立的 artifact_id，避免重跑浪費配額。"""
    if not error_text:
        return None
    match = _ARTIFACT_ID_RE.search(error_text)
    return match.group(1) if match else None


class SlidePipelineRunner:
    """協調 NBLM 自動化步驟並以 ProjectStateStore 原子保存進度。"""

    def __init__(
        self,
        state_store: ProjectStateStore,
        nblm_client: NotebookLMClientWrapper,
        stagger_seconds: float = 2.0,
    ) -> None:
        self.state_store = state_store
        self.nblm_client = nblm_client
        self.stagger_seconds = stagger_seconds
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._state_lock = asyncio.Lock()

    def _project_dir(self, project_id: str) -> Path:
        return self.state_store.base_dir / Path(project_id).name

    def is_running(self, project_id: str) -> bool:
        task = self._tasks.get(project_id)
        return task is not None and not task.done()

    def start_background(self, project_id: str) -> bool:
        if self.is_running(project_id):
            return False
        task = asyncio.create_task(self.run_project(project_id))
        self._tasks[project_id] = task
        return True

    def start_retry_batch_background(
        self, project_id: str, part_num: int, force_regenerate: bool = False
    ) -> bool:
        if self.is_running(project_id):
            return False
        task = asyncio.create_task(
            self.retry_batch(project_id, part_num, force_regenerate=force_regenerate)
        )
        self._tasks[project_id] = task
        return True

    async def _update_batch(
        self, project_id: str, part_num: int, updates: dict[str, Any]
    ) -> dict[str, Any]:
        async with self._state_lock:
            state = self.state_store.load(project_id)
            if not state:
                raise ValueError(f"找不到專案：{project_id}")
            for b in state.get("batches") or []:
                if b["part_num"] == part_num:
                    b.update(updates)
                    break
            self.state_store.save(project_id, state)
            return state

    async def _run_single_batch(
        self,
        project_id: str,
        nb_id: str,
        part_num: int,
        yaml_text: str,
        existing_artifact_id: str | None,
        existing_error: str | None,
        sem: asyncio.Semaphore,
        delay: float = 0.0,
        force_regenerate: bool = False,
    ) -> bool:
        proj_dir = self._project_dir(project_id)
        prompts_dir = proj_dir / "prompts"
        prompts_dir.mkdir(parents=True, exist_ok=True)
        pdf_rel = f"batches/part_{part_num:02d}.pdf"

        artifact_id = None if force_regenerate else (
            existing_artifact_id or extract_artifact_id_from_error(existing_error)
        )

        if delay > 0:
            await asyncio.sleep(delay)

        async with sem:
            await self._update_batch(
                project_id,
                part_num,
                {"status": "running", "error": None, "artifact_id": artifact_id},
            )
            try:
                if not artifact_id:
                    artifact_id = await self.nblm_client.start_slide_deck_generation(
                        notebook_id=nb_id,
                        prompt_text=yaml_text,
                        work_dir=prompts_dir,
                    )
                    # 立即持久化 artifact_id，後續即使逾時也可直接續等免重生
                    await self._update_batch(
                        project_id, part_num, {"artifact_id": artifact_id}
                    )

                res = await self.nblm_client.wait_and_download_slide_deck(
                    notebook_id=nb_id,
                    artifact_id=artifact_id,
                    output_pdf=proj_dir / pdf_rel,
                    timeout=900.0,
                )
                await self._update_batch(
                    project_id,
                    part_num,
                    {
                        "status": "done",
                        "artifact_id": res.get("artifact_id") or artifact_id,
                        "pdf_file": pdf_rel,
                        "error": None,
                    },
                )
                return True
            except Exception as exc:
                await self._update_batch(
                    project_id,
                    part_num,
                    {
                        "status": "failed",
                        "artifact_id": artifact_id,
                        "error": str(exc),
                    },
                )
                return False

    async def run_project(self, project_id: str) -> dict[str, Any]:
        """依序建本、上傳來源、生 YAML 分段，並以可調並發數平行生成各批 PDF。"""
        state = self.state_store.load(project_id)
        if not state:
            raise ValueError(f"找不到專案：{project_id}")

        proj_dir = self._project_dir(project_id)
        prompts_dir = proj_dir / "prompts"
        batches_dir = proj_dir / "batches"
        prompts_dir.mkdir(parents=True, exist_ok=True)
        batches_dir.mkdir(parents=True, exist_ok=True)

        state["last_error"] = None
        try:
            # 1. 建立筆記本
            if not state.get("notebook_id"):
                state["stage"] = "creating_notebook"
                self.state_store.save(project_id, state)
                nb_id = await self.nblm_client.create_notebook(state["title"])
                state["notebook_id"] = nb_id
                self.state_store.save(project_id, state)

            nb_id = state["notebook_id"]

            # 2. 上傳素材檔、網址與角色定裝圖
            if not state.get("sources_uploaded"):
                state["stage"] = "uploading_sources"
                self.state_store.save(project_id, state)

                uploaded_ids: list[str] = list(state.get("source_ids") or [])
                uploaded_keys: set[str] = set(state.get("uploaded_source_keys") or [])

                for rel_file in state.get("source_files") or []:
                    key = f"file:{rel_file}"
                    if key in uploaded_keys:
                        continue
                    sid = await self.nblm_client.add_source_file(nb_id, proj_dir / rel_file)
                    await self.nblm_client.wait_source_ready(nb_id, sid)
                    uploaded_ids.append(sid)
                    uploaded_keys.add(key)
                    state["source_ids"] = uploaded_ids
                    state["uploaded_source_keys"] = sorted(uploaded_keys)
                    self.state_store.save(project_id, state)

                for url in state.get("source_urls") or []:
                    key = f"url:{url}"
                    if key in uploaded_keys:
                        continue
                    sid = await self.nblm_client.add_source_url(nb_id, url)
                    await self.nblm_client.wait_source_ready(nb_id, sid)
                    uploaded_ids.append(sid)
                    uploaded_keys.add(key)
                    state["source_ids"] = uploaded_ids
                    state["uploaded_source_keys"] = sorted(uploaded_keys)
                    self.state_store.save(project_id, state)

                # 若有勾選內建單/雙主角，自動上傳內建角色範例圖鎖定畫風
                cfg = state.get("config") or {}
                mode = cfg.get("mascot_mode", "none")
                builtin_keys: list[str] = []
                if mode in ("single", "dual") and cfg.get("mascot_a"):
                    builtin_keys.append(str(cfg["mascot_a"]))
                if mode == "dual" and cfg.get("mascot_b") and cfg.get("mascot_b") != cfg.get("mascot_a"):
                    builtin_keys.append(str(cfg["mascot_b"]))
                mascots_dir = Path(__file__).resolve().parent.parent / "web" / "assets" / "mascots"
                for m_key in builtin_keys:
                    key = f"builtin_char:{m_key}"
                    if key in uploaded_keys:
                        continue
                    img_path = mascots_dir / f"{m_key}.png"
                    if img_path.exists():
                        sid = await self.nblm_client.add_source_file(nb_id, img_path)
                        await self.nblm_client.wait_source_ready(nb_id, sid)
                        uploaded_ids.append(sid)
                        uploaded_keys.add(key)
                        state["source_ids"] = uploaded_ids
                        state["uploaded_source_keys"] = sorted(uploaded_keys)
                        self.state_store.save(project_id, state)

                state["sources_uploaded"] = True
                self.state_store.save(project_id, state)

            # 3. 產出全域 YAML 並分段
            if not state.get("batches"):
                state["stage"] = "planning_yaml"
                self.state_store.save(project_id, state)
                cfg = state.get("config") or {}
                ppt_prompt = build_global_ppt_prompt(
                    style_key=cfg.get("style_key", "auto_detect"),
                    mascot_mode=cfg.get("mascot_mode", "none"),
                    mascot_a=cfg.get("mascot_a"),
                    mascot_b=cfg.get("mascot_b"),
                    mascot_style=cfg.get("mascot_style", DEFAULT_MASCOT_STYLE),
                )
                yaml_raw = await self.nblm_client.ask_with_prompt_file(
                    nb_id, ppt_prompt, prompts_dir
                )
                state["yaml_plan"] = yaml_raw
                limit = int(cfg.get("split_limit", 10))
                parts = split_yaml(yaml_raw, limit=limit)
                state["batches"] = [
                    {
                        "part_num": p["part_num"],
                        "page_range": p["page_range"],
                        "page_numbers": p["page_numbers"],
                        "duplicate_indices": p["duplicate_indices"],
                        "yaml": p["yaml"],
                        "status": "pending",
                        "source": "nblm",
                        "artifact_id": None,
                        "pdf_file": None,
                        "error": None,
                    }
                    for p in parts
                ]
                self.state_store.save(project_id, state)

            # 4. 平行生成各批簡報並下載 PDF
            state["stage"] = "generating_slides"
            self.state_store.save(project_id, state)

            cfg = state.get("config") or {}
            max_conc = max(1, min(5, int(cfg.get("max_concurrency", 3))))
            sem = asyncio.Semaphore(max_conc)

            pending_batches = [b for b in state["batches"] if b.get("status") != "done"]
            tasks = [
                self._run_single_batch(
                    project_id=project_id,
                    nb_id=nb_id,
                    part_num=b["part_num"],
                    yaml_text=b["yaml"],
                    existing_artifact_id=b.get("artifact_id"),
                    existing_error=b.get("error"),
                    sem=sem,
                    delay=idx * self.stagger_seconds,
                    force_regenerate=False,
                )
                for idx, b in enumerate(pending_batches)
            ]
            if tasks:
                await asyncio.gather(*tasks)

            async with self._state_lock:
                final_state = self.state_store.load(project_id)
                assert final_state is not None
                any_failed = any(b.get("status") != "done" for b in final_state.get("batches") or [])
                final_state["stage"] = "paused_for_manual" if any_failed else "checkpoint1_ready"
                if any_failed:
                    final_state["last_error"] = "部分批次尚未完成，可按「續等下載（免重生）」或改用手動匯入 PDF。"
                self.state_store.save(project_id, final_state)
                return final_state

        except Exception as exc:
            state["stage"] = "paused_for_manual"
            state["last_error"] = str(exc)
            self.state_store.save(project_id, state)
            return state

    async def retry_batch(
        self, project_id: str, part_num: int, force_regenerate: bool = False
    ) -> dict[str, Any]:
        """單獨重試指定批次：預設直接續等既有 artifact_id 下載，不浪費配額。"""
        state = self.state_store.load(project_id)
        if not state:
            raise ValueError(f"找不到專案：{project_id}")
        nb_id = state.get("notebook_id")
        if not nb_id:
            raise ValueError("此專案尚未建立 NotebookLM 筆記本，無法單批重試。")

        target = next((b for b in state.get("batches") or [] if b["part_num"] == part_num), None)
        if target is None:
            raise ValueError(f"找不到第 {part_num} 批。")

        state["stage"] = "generating_slides"
        state["last_error"] = None
        self.state_store.save(project_id, state)

        sem = asyncio.Semaphore(1)
        await self._run_single_batch(
            project_id=project_id,
            nb_id=nb_id,
            part_num=part_num,
            yaml_text=target["yaml"],
            existing_artifact_id=target.get("artifact_id"),
            existing_error=target.get("error"),
            sem=sem,
            delay=0.0,
            force_regenerate=force_regenerate,
        )

        async with self._state_lock:
            final_state = self.state_store.load(project_id)
            assert final_state is not None
            all_done = all(b.get("status") == "done" for b in final_state.get("batches") or [])
            final_state["stage"] = "checkpoint1_ready" if all_done else "paused_for_manual"
            self.state_store.save(project_id, final_state)
            return final_state

    def import_manual_pdfs(
        self, project_id: str, files: list[tuple[str, bytes]]
    ) -> dict[str, Any]:
        """降級備案：手動匯入多份 PDF，直接推進至 checkpoint1_ready。"""
        state = self.state_store.load(project_id)
        if not state:
            raise ValueError(f"找不到專案：{project_id}")
        if not files:
            raise ValueError("請至少選擇一份 PDF 檔案。")

        proj_dir = self._project_dir(project_id)
        batches_dir = proj_dir / "batches"
        batches_dir.mkdir(parents=True, exist_ok=True)

        batches: list[dict[str, Any]] = []
        for idx, (filename, content) in enumerate(files, start=1):
            if Path(filename).suffix.lower() != ".pdf":
                raise ValueError(f"僅支援匯入 PDF 檔案，不支援：{filename}")
            safe_name = Path(filename).name
            pdf_rel = f"batches/manual_{idx:02d}_{safe_name}"
            (proj_dir / pdf_rel).write_bytes(content)
            batches.append(
                {
                    "part_num": idx,
                    "page_range": safe_name,
                    "page_numbers": [],
                    "duplicate_indices": [0, 1] if idx > 1 else [],
                    "yaml": "",
                    "status": "done",
                    "source": "manual",
                    "artifact_id": None,
                    "pdf_file": pdf_rel,
                    "error": None,
                }
            )

        state["batches"] = batches
        state["stage"] = "checkpoint1_ready"
        state["last_error"] = None
        self.state_store.save(project_id, state)
        return state

    @staticmethod
    def check_narration_alignment(narration_text: str, expected_pages: int) -> dict[str, Any]:
        """解析口白分頁並與最終 PDF 頁數強比對，避免音畫錯位。"""
        pages = parse_narration_pages(narration_text or "")
        return {
            "parsed_pages": pages,
            "parsed_count": len(pages),
            "expected_pages": expected_pages,
            "aligned": expected_pages > 0 and len(pages) == expected_pages,
        }

    async def generate_narration_for_project(
        self,
        project_id: str,
        narration_cfg: dict[str, Any],
        force_reupload: bool = False,
    ) -> dict[str, Any]:
        """將最終 PDF 上傳回 NBLM，只指定該 PDF 單一來源生成口白並存成 outputs/口白.txt。"""
        state = self.state_store.load(project_id)
        if not state:
            raise ValueError(f"找不到專案：{project_id}")

        exports = state.get("exports") or {}
        pdf_rel = exports.get("pdf_path")
        expected_pages = int(exports.get("page_count") or 0)
        if not pdf_rel:
            raise ValueError("尚未合成最終 PDF，請先於檢查點 1 點選「合成最終 PDF ＆ PPTX 備份」。")

        proj_dir = self._project_dir(project_id)
        pdf_abs = proj_dir / pdf_rel
        if not pdf_abs.exists():
            raise ValueError("找不到最終 PDF 檔案，請重新匯出。")

        prompts_dir = proj_dir / "prompts"
        prompts_dir.mkdir(parents=True, exist_ok=True)

        # 若為手動匯入草稿尚未建本，自動建立筆記本
        nb_id = state.get("notebook_id")
        if not nb_id:
            nb_id = await self.nblm_client.create_notebook(state["title"])
            state["notebook_id"] = nb_id
            self.state_store.save(project_id, state)

        # 上傳最終 PDF 並等待就緒
        final_src_id = state.get("final_pdf_source_id")
        if force_reupload or not final_src_id:
            final_src_id = await self.nblm_client.add_source_file(nb_id, pdf_abs)
            await self.nblm_client.wait_source_ready(nb_id, final_src_id)
            state["final_pdf_source_id"] = final_src_id
            self.state_store.save(project_id, state)

        prompt_text = build_narration_prompt(
            topic=str(narration_cfg.get("topic") or state.get("title") or "未設定簡報主題"),
            speaker=str(narration_cfg.get("speaker") or "技術專家 (工程師/科學家)"),
            tone=str(narration_cfg.get("tone") or "專業嚴謹、邏輯清晰、用語精確"),
            length=str(narration_cfg.get("length") or "50-300字 (結構適中)"),
            speech_mode=str(narration_cfg.get("speech_mode") or "single"),
        )
        narration_text = await self.nblm_client.ask_with_prompt_file(
            notebook_id=nb_id,
            prompt_text=prompt_text,
            work_dir=prompts_dir,
            source_ids=[final_src_id],
        )

        out_txt = proj_dir / "outputs" / "口白.txt"
        out_txt.parent.mkdir(parents=True, exist_ok=True)
        out_txt.write_text(narration_text, encoding="utf-8")

        state["narration_text"] = narration_text
        state["stage"] = "checkpoint2_ready"
        self.state_store.save(project_id, state)

        alignment = self.check_narration_alignment(narration_text, expected_pages)
        return {"project": state, "alignment": alignment}
