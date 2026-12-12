"""統一透過本機 notebooklm CLI subprocess 封裝的非同步介面（含登入鎖與序列生成保護）。"""

from __future__ import annotations

import asyncio
import json
import shutil
import uuid
from pathlib import Path
from typing import Any


class NotebookLMClientWrapper:
    """封裝本機 notebooklm CLI，避免混用 Python API 造成 storage_state.json 競爭。"""

    def __init__(self, cli_path: str | None = None) -> None:
        self._cli_path = cli_path
        self._auth_lock = asyncio.Lock()
        self._active_jobs = 0

    def _resolve_cli(self) -> str | None:
        if self._cli_path:
            return self._cli_path
        return shutil.which("notebooklm")

    async def _run_cli(self, *args: str, timeout: float = 30.0) -> tuple[int, str, str]:
        exe = self._resolve_cli()
        if not exe:
            return -1, "", "找不到本機 notebooklm CLI，請確認已安裝 notebooklm-py。"

        proc = await asyncio.create_subprocess_exec(
            exe,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return -2, "", f"notebooklm 指令逾時（超過 {int(timeout)} 秒）。"

        return (
            proc.returncode or 0,
            stdout_b.decode("utf-8", errors="replace"),
            stderr_b.decode("utf-8", errors="replace"),
        )

    @staticmethod
    def _parse_json_or_raise(code: int, out: str, err: str, action: str) -> dict[str, Any]:
        if code != 0:
            detail = (err or out or f"{action} 失敗（exit {code}）").strip()[:300]
            raise RuntimeError(f"{action}失敗：{detail}")
        try:
            data = json.loads(out)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{action}回傳非 JSON：{out.strip()[:200]}") from exc
        if not isinstance(data, dict):
            return {"data": data}
        return data

    async def check_auth_passive(self) -> dict[str, Any]:
        """唯讀被動檢查登入狀態，嚴格過濾所有 cookie 與 token 敏感資訊。"""
        async with self._auth_lock:
            ver_code, ver_out, _ = await self._run_cli("--version", timeout=10.0)
            cli_version = ver_out.strip() if ver_code == 0 else None

            code, out, err = await self._run_cli(
                "auth", "check", "--test", "--passive", "--json", timeout=25.0
            )
            if code == -1:
                return {
                    "authenticated": False,
                    "cli_available": False,
                    "cli_version": None,
                    "account_email": None,
                    "error_summary": err,
                }

            try:
                data = json.loads(out)
            except json.JSONDecodeError:
                return {
                    "authenticated": False,
                    "cli_available": True,
                    "cli_version": cli_version,
                    "account_email": None,
                    "error_summary": (err or out or "無法解析 notebooklm 狀態回應").strip()[:200],
                }

            checks = data.get("checks") or {}
            authenticated = data.get("status") == "ok" and checks.get("token_fetch") is True
            account = data.get("account") or {}
            details = data.get("details") or {}
            error_summary = None
            if not authenticated:
                raw_err = str(details.get("error") or "登入已過期或尚未登入，請執行重新登入。")
                error_summary = raw_err.splitlines()[0][:200]

            return {
                "authenticated": authenticated,
                "cli_available": True,
                "cli_version": cli_version,
                "account_email": account.get("email"),
                "error_summary": error_summary,
            }

    async def trigger_login(self) -> dict[str, Any]:
        """在無進行中任務時，觸發本機 notebooklm login 互動登入。"""
        if self._active_jobs > 0:
            return {
                "started": False,
                "message": "目前有背景簡報任務執行中，為避免憑證競爭，請待任務結束後再重新登入。",
            }

        async with self._auth_lock:
            exe = self._resolve_cli()
            if not exe:
                return {"started": False, "message": "找不到本機 notebooklm CLI。"}

            await asyncio.create_subprocess_exec(exe, "login")
            return {
                "started": True,
                "message": "已啟動 notebooklm 登入視窗，請在瀏覽器完成 Google 帳號登入後，按「重新檢查」更新狀態。",
            }

    async def create_notebook(self, title: str, timeout: float = 60.0) -> str:
        code, out, err = await self._run_cli("create", title, "--json", timeout=timeout)
        data = self._parse_json_or_raise(code, out, err, "建立筆記本")
        nb_id = (data.get("notebook") or {}).get("id") or data.get("id")
        if not nb_id:
            raise RuntimeError("建立筆記本成功但未回傳 notebook id。")
        return str(nb_id)

    async def add_source_file(
        self, notebook_id: str, file_path: Path, timeout: float = 120.0
    ) -> str:
        code, out, err = await self._run_cli(
            "source",
            "add",
            str(file_path),
            "-n",
            notebook_id,
            "--type",
            "file",
            "--timeout",
            str(int(timeout)),
            "--json",
            timeout=timeout + 15.0,
        )
        data = self._parse_json_or_raise(code, out, err, f"上傳檔案來源 {file_path.name}")
        src_id = (data.get("source") or {}).get("id") or data.get("id")
        if not src_id:
            raise RuntimeError(f"上傳來源 {file_path.name} 未回傳 source id。")
        return str(src_id)

    async def add_source_url(
        self, notebook_id: str, url: str, timeout: float = 120.0
    ) -> str:
        code, out, err = await self._run_cli(
            "source",
            "add",
            url,
            "-n",
            notebook_id,
            "--type",
            "url",
            "--fallback-fetch",
            "--timeout",
            str(int(timeout)),
            "--json",
            timeout=timeout + 15.0,
        )
        data = self._parse_json_or_raise(code, out, err, f"加入網址來源 {url}")
        src_id = (data.get("source") or {}).get("id") or data.get("id")
        if not src_id:
            raise RuntimeError(f"加入網址來源 {url} 未回傳 source id。")
        return str(src_id)

    async def wait_source_ready(
        self, notebook_id: str, source_id: str, timeout: float = 300.0
    ) -> dict[str, Any]:
        code, out, err = await self._run_cli(
            "source",
            "wait",
            source_id,
            "-n",
            notebook_id,
            "--timeout",
            str(int(timeout)),
            "--json",
            timeout=timeout + 15.0,
        )
        if code == 2:
            raise RuntimeError(f"來源 {source_id} 等待就緒逾時（{int(timeout)} 秒）。")
        return self._parse_json_or_raise(code, out, err, f"等待來源 {source_id} 就緒")

    async def ask_with_prompt_file(
        self,
        notebook_id: str,
        prompt_text: str,
        work_dir: Path,
        source_ids: list[str] | None = None,
        timeout: float = 180.0,
    ) -> str:
        work_dir.mkdir(parents=True, exist_ok=True)
        prompt_file = work_dir / f"ask_{uuid.uuid4().hex[:8]}.txt"
        prompt_file.write_text(prompt_text, encoding="utf-8")

        args: list[str] = [
            "ask",
            "--prompt-file",
            str(prompt_file),
            "-n",
            notebook_id,
            "--timeout",
            str(int(timeout)),
            "--json",
        ]
        for sid in source_ids or []:
            args.extend(["-s", sid])

        code, out, err = await self._run_cli(*args, timeout=timeout + 20.0)
        data = self._parse_json_or_raise(code, out, err, "NotebookLM 問答")
        answer = data.get("answer") or data.get("text") or data.get("response") or ""
        if not str(answer).strip():
            raise RuntimeError("NotebookLM 問答回傳內容為空。")
        return str(answer)

    async def start_slide_deck_generation(
        self,
        notebook_id: str,
        prompt_text: str,
        work_dir: Path,
        language: str = "zh_Hant",
        retry: int = 2,
    ) -> str:
        """送出簡報生成請求並立即回傳 artifact_id（不等待完成，方便持久化免重跑）。"""
        work_dir.mkdir(parents=True, exist_ok=True)
        prompt_file = work_dir / f"slide_{uuid.uuid4().hex[:8]}.txt"
        prompt_file.write_text(prompt_text, encoding="utf-8")

        self._active_jobs += 1
        try:
            code, out, err = await self._run_cli(
                "generate",
                "slide-deck",
                "--prompt-file",
                str(prompt_file),
                "-n",
                notebook_id,
                "--language",
                language,
                "--retry",
                str(retry),
                "--no-wait",
                "--json",
                timeout=90.0,
            )
            gen_data = self._parse_json_or_raise(code, out, err, "啟動簡報生成")
            task_id = gen_data.get("task_id") or gen_data.get("artifact_id") or gen_data.get("id")
            if not task_id:
                raise RuntimeError("啟動簡報生成未回傳 task_id。")
            return str(task_id)
        finally:
            self._active_jobs = max(0, self._active_jobs - 1)

    async def wait_and_download_slide_deck(
        self,
        notebook_id: str,
        artifact_id: str,
        output_pdf: Path,
        timeout: float = 900.0,
    ) -> dict[str, str]:
        """等待既有 artifact_id 完成並下載為 PDF（預設逾時 900 秒）。"""
        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        self._active_jobs += 1
        try:
            w_code, w_out, w_err = await self._run_cli(
                "artifact",
                "wait",
                str(artifact_id),
                "-n",
                notebook_id,
                "--timeout",
                str(int(timeout)),
                "--json",
                timeout=timeout + 20.0,
            )
            wait_data = self._parse_json_or_raise(w_code, w_out, w_err, "等待簡報生成完成")
            resolved_id = str(wait_data.get("artifact_id") or wait_data.get("id") or artifact_id)

            d_code, d_out, d_err = await self._run_cli(
                "download",
                "slide-deck",
                str(output_pdf),
                "-a",
                resolved_id,
                "-n",
                notebook_id,
                "--format",
                "pdf",
                "--force",
                "--json",
                timeout=120.0,
            )
            self._parse_json_or_raise(d_code, d_out, d_err, "下載簡報 PDF")
            return {"artifact_id": resolved_id, "pdf_path": str(output_pdf)}
        finally:
            self._active_jobs = max(0, self._active_jobs - 1)
