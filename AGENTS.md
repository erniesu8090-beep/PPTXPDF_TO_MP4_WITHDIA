# AGENTS.md

> **接手工作前先讀 `PROGRESS.md`**。

## 目標執行環境
- **開發與執行環境**：個人開發機（`home`，Windows 11）。
- **Python 環境**：Python 3.12 獨立虛擬環境 `.venv`（嚴禁全域安裝第三方套件）。
- **本機相依工具**：`notebooklm` CLI（`notebooklm-py` v0.8.7+）、`ffmpeg`。
- **監聽埠位**：本工作台固定監聽 `127.0.0.1:8080`（可由 `WORKBENCH_PORT` 覆寫），與 `../影片製作工坊_精簡版` 的 `8000` 埠隔離。

## 專案定位與外部相依邊界（不可更動項）
1. **嚴禁修改相鄰既有專案**：
   - `../NBLM簡報輔助工具`（僅唯讀參考，不得改動原檔）。
   - `../影片製作工坊_精簡版`（並排放置於同上層目錄，透過既有 HTTP API `POST http://127.0.0.1:8000/api/upload_project` 對接，不得改動原檔）。
2. **憑證與資安邊界**：
   - `notebooklm-py` 的 `master_token.json`、`storage_state.json` 與任何憑證嚴禁印出、寫入日誌（`logs/`）或納入 Git 版控。
   - `notebooklm` 統一透過本機 CLI subprocess（`--json`、`--prompt-file`、`-s/--source`）非同步呼叫，不混用 Python API 造成 `storage_state.json` 競爭。
3. **前端美學規範**：
   - 支援「深森林松綠（`#101A15` / `#182720` / `#5FA081`）」與「暖米白紙感（`#FAF7F2` / `#FDFBF7` / `#3A6B54`）」雙主題，嚴禁科技深藍、紫藍漸層、純白刺眼底或按鈕 Emoji；維持 `slop_lint.py --strict-reflex` **FLOOR=0、REFLEX=0**。

## 技術選擇與目錄結構
- **後端**：FastAPI + Uvicorn + `pymupdf`（拆頁與最終 PDF 合成）+ `Pillow`（`dHash` 跨 PDF 去重與壓圖補丁）+ `python-pptx`（含原生可編輯文字方塊的 PPTX 備份）+ `httpx`。
- **目錄結構**：
  - `src/main.py`：FastAPI 路由與靜態檔掛載。
  - `src/core/`：`catalog_data.json`（17 風格＋14 角色含中油歐力）、`prompts.py`、`yaml_splitter.py`、`nblm_client.py`、`pipeline.py`、`slide_processor.py`、`state_store.py`、`settings_store.py`、`workshop_bridge.py`。
  - `src/web/`：`index.html`、`slide_picker.html`、`styles.css`、`app.js`、`slide_picker.js`、`assets/mascots/`（14 張角色定裝圖）。
  - `data/projects/`：各專案 `state.json`（原子寫入）與階段產出；`tests/`：`pytest` 測試套件。

## REST API 最小契約（`127.0.0.1:8080`）
- `GET /api/health`、`GET /api/auth/status`、`POST /api/auth/login`、`GET /api/catalog`、`GET /api/settings`、`PUT /api/settings`、`POST /api/settings/browse_workshop`
- `POST /api/prompts/preview`、`POST /api/yaml/split`
- `GET /api/projects`、`POST /api/projects`、`DELETE /api/projects`、`GET /api/projects/{id}`、`DELETE /api/projects/{id}`、`POST /api/projects/{id}/run`、`POST /api/projects/{id}/retry_batch/{part_num}?force_regenerate=false`、`POST /api/projects/{id}/import_pdfs`
- `GET /slide-picker`、`POST /api/projects/{id}/extract_slides?force=false&threshold=16`、`GET /api/projects/{id}/slides/{slide_id}/image`、`PUT /api/projects/{id}/slides`、`POST /api/projects/{id}/export`、`GET /api/projects/{id}/download/{pdf|pptx|narration}`
- `POST /api/projects/{id}/narration/generate`、`PUT /api/projects/{id}/narration`、`POST /api/projects/{id}/push_workshop`

## 驗證方式
- **Python 單元／整合測試**：`.venv\Scripts\python.exe -m pytest -q`
- **前端 JS 語法檢查**：`node --check src/web/app.js`
- **反 AI 味靜態掃描**：`.venv\Scripts\python.exe .agents\skills\frontend-suite\scripts\slop_lint.py --strict-reflex src\web`
- **編碼規範**：所有程式碼與文字檔一律 UTF-8（`.bat` 採純 ASCII）；路徑一律使用 `pathlib.Path`。
