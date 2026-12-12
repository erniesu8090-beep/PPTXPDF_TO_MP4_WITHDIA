# PROGRESS.md

## 最後更新
- 日期：2026-12-12
- 機器：`home`

## v1.0 完工紀錄
- [x] **Milestone 1**：建立 `.venv`（Python 3.12）、17 款風格與角色資料抽取、YAML 分段、提示詞與口白解析、NBLM 連線檢查。
- [x] **Milestone 2**：NBLM CLI 非同步自動化管線、平行 1～5 批生成、900 秒逾時、持久化 `artifact_id` 續等下載、手動多檔 PDF 降級匯入。
- [x] **Milestone 3（檢查點 1）**：跨不同 PDF 專用 `dHash` 去重（同 PDF 不互比）＋即時靈敏度滑桿、縮圖拖曳排頁、Canvas 錯字補丁（吸色滴管、移動縮放、無框線預覽、6 款本機繁中字體）、匯出高解析 PDF 與含可編輯文字方塊的 PPTX 備份。
- [x] **Milestone 4（檢查點 2）**：單一來源上傳最終 PDF 生口白、逐頁縮圖對照與頁數強校驗、靜默無黑窗背景啟動並匯入 `../影片製作工坊_精簡版` `/api/upload_project`。
- [x] **UI 翻新與完工收尾**：
  - 納入「中油歐力」為首位內建角色（共 14 種內建定裝圖＋4 種角色畫風實圖卡），移除衝突的自訂上傳區塊，點 1/2 張角色自動雙向同步單／雙人口白。
  - 完成 `frontend-suite` Mode C 9-Pass Redesign 與 **深森林松綠（Deep Forest Canopy）** 暗色主題（預設啟用，右上角可一鍵切換暖米白紙感）。
  - 已依 `SPEC.md` 搬移表將架構與契約整併至 `AGENTS.md`、`README.md` 與本檔，並將 `SPEC.md` 移入 Windows 回收筒完成完工收納。
  - 清理前後端已停用之自訂角色上傳殘留程式碼（`app.js`、`styles.css`、`main.py`、`pipeline.py`、`character_store.py` 移入回收筒）與 `nblm_client.py` 未用函式，並將 `data/characters/` 列入 `.gitignore` 完成 GitHub 首次推送。
  - 新增圖文並茂操作手冊（[簡報轉有聲影片工作台_操作手冊.pdf](簡報轉有聲影片工作台_操作手冊.pdf) 與 `docs/manual/` 暖米白實機截圖＋HTML 原檔）。
  - 驗證全數通過：`slop_lint.py --strict-reflex src\web` 與 `docs\manual`（FLOOR=0, REFLEX=0）、`node --check src/web/app.js`、`pytest`（23 passed）。

## v1.1 工作台操作強化（2026-12-12）
- [x] **清除歷史專案**：步驟 2 新增「清除歷史專案」按鈕與確認彈窗，支援「刪除目前選中專案」或「清除全部歷史專案」，僅將本機 `data/projects/<id>` 移入 Windows 回收筒（不動 NotebookLM 雲端），並自動保護正在執行背景任務的專案。
- [x] **檢查點 1 獨立大視窗挑頁**：新增「另開大視窗挑頁」按鈕與獨立頁面 `/slide-picker`（`slide_picker.html` / `slide_picker.js`），支援每排 2 張／3 張／單頁高解析大圖切換、點擊圖片快速剔除／救回、拖曳調頁次與內建補錯字編輯器，儲存後透過 `BroadcastChannel` 與 `storage` 事件自動同步回主頁。
- [x] **連結影片製作工坊路徑設定**：於步驟 1C 按鈕下方新增本機資料夾路徑（含系統「瀏覽…」視窗）與服務網址 URL 設定（持久化至 `data/settings.json`），支援即時檢查資料夾有效度與連線狀態，檢查點 2 送出時自動套用。
- [x] **建立專案介面回饋優化**：點擊「僅建立草稿（走手動匯入 PDF）」或「建立並自動生成簡報（NBLM）」時防連點、顯示成功狀態提示，並自動平滑捲動至步驟 2（草稿模式額外短暫高亮手動匯入 PDF 區塊並聚焦選檔控制項）。
- [x] **操作手冊與文件升級至 v1.1**：同步更新 `docs/manual/index.html`、`README.md` 與無頭 Edge 重轉根目錄 [簡報轉有聲影片工作台_操作手冊.pdf](簡報轉有聲影片工作台_操作手冊.pdf)。
- [x] **驗證通過**：`pytest -q`（26 passed）、`node --check`（`app.js`、`slide_picker.js` 零錯誤）、`slop_lint.py --strict-reflex`（`src\web` 與 `docs\manual` 皆 FLOOR=0, REFLEX=0）。

## 後續可選擴充（v1.2+）
- 如未來有跨機獨立攜帶需求，再評估是否將 `影片製作工坊_精簡版` 渲染引擎整併打包。
