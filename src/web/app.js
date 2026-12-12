const state = {
  catalog: null,
  activePromptTab: "ppt",
  prompts: { ppt: "", mascot: "", narration: "" },
  selectedMascotKeys: [],
  activeProjectId: null,
  projectsList: [],
  workshopSettings: { workshop_dir: "", workshop_url: "http://127.0.0.1:8000" },
  pollTimer: null,
};

const el = (id) => document.getElementById(id);

const STAGE_LABELS = {
  setup: "草稿就緒",
  creating_notebook: "建立筆記本中…",
  uploading_sources: "上傳素材與角色圖中…",
  planning_yaml: "生成簡報 YAML 規劃中…",
  generating_slides: "平行生成簡報 PDF 中…",
  checkpoint1_ready: "檢查點 1 就緒（已取得 PDF）",
  paused_for_manual: "暫停（可重試或手動匯入）",
};

function fillSelect(selectEl, items, getValue, getLabel) {
  selectEl.innerHTML = "";
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = getValue(item);
    opt.textContent = getLabel(item);
    selectEl.appendChild(opt);
  }
}

async function checkAuthStatus() {
  const badge = el("auth-badge");
  const detail = el("auth-detail");
  badge.className = "status-pill status-checking";
  badge.textContent = "檢查 NBLM 連線中…";
  detail.textContent = "";

  try {
    const res = await fetch("/api/auth/status");
    const data = await res.json();
    if (data.authenticated) {
      badge.className = "status-pill status-ok";
      badge.textContent = "NBLM 已連線";
      detail.textContent = data.account_email ? `${data.account_email}` : (data.cli_version || "");
    } else {
      badge.className = "status-pill status-err";
      badge.textContent = data.cli_available ? "NBLM 登入已過期" : "未偵測到 CLI";
      detail.textContent = data.error_summary || "";
    }
  } catch (err) {
    badge.className = "status-pill status-err";
    badge.textContent = "連線檢查失敗";
    detail.textContent = String(err);
  }
}

async function triggerLogin() {
  const detail = el("auth-detail");
  detail.textContent = "正在啟動登入視窗…";
  try {
    const res = await fetch("/api/auth/login", { method: "POST" });
    const data = await res.json();
    detail.textContent = data.message || "已送出登入請求";
  } catch (err) {
    detail.textContent = `啟動失敗：${err}`;
  }
}

// --- 內建角色範例圖與畫風選取 ---

function updateSelectedCharSummary() {
  const builtinKeys = state.selectedMascotKeys;
  const mascotByKey = new Map((state.catalog?.mascots || []).map((m) => [m.key, m.label || m.name]));

  if (builtinKeys.length === 0) {
    el("selected-char-count").textContent = "未選角色（無角色・單人講解）";
    el("project-char-summary").textContent = "目前為無角色模式（可於上方點選 1 或 2 張範例圖）";
  } else if (builtinKeys.length === 1) {
    const nA = mascotByKey.get(builtinKeys[0]) || builtinKeys[0];
    el("selected-char-count").textContent = `單主角：${nA}（單人講解）`;
    el("project-char-summary").textContent = `將自動帶入內建角色圖：${nA}`;
  } else {
    const nA = mascotByKey.get(builtinKeys[0]) || builtinKeys[0];
    const nB = mascotByKey.get(builtinKeys[1]) || builtinKeys[1];
    el("selected-char-count").textContent = `雙主角：${nA} ＋ ${nB}（自動雙人對談）`;
    el("project-char-summary").textContent = `將自動帶入內建角色圖：${nA}、${nB}`;
  }
}

const MASCOT_STYLE_PREVIEWS = {
  "2.5D 3D Isometric 立體卡片去背風": { img: "/static/assets/mascots/female_engineer.png", short: "2.5D 立體卡片" },
  "Warm Watercolor 溫潤水彩插畫風": { img: "/static/assets/mascots/male_engineer.png", short: "溫潤水彩插畫" },
  "Minimalist Flat Vector 現代極簡扁平向量風": { img: "/static/assets/mascots/neutral_robot.png", short: "極簡扁平向量" },
  "3D Claymorphism 軟萌黏土微縮風": { img: "/static/assets/mascots/male_manager.png", short: "軟萌黏土微縮" },
};

function renderMascotStyleGallery() {
  const gallery = el("mascot-style-gallery");
  if (!gallery || !state.catalog) return;
  gallery.innerHTML = "";
  const currentStyle = el("mascot-style").value;
  for (const styleName of state.catalog.mascot_styles) {
    const meta = MASCOT_STYLE_PREVIEWS[styleName] || { img: "/static/assets/mascots/female_engineer.png", short: styleName };
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = `style-tile${currentStyle === styleName ? " active" : ""}`;
    tile.title = styleName;
    tile.innerHTML = `
      <img src="${meta.img}" alt="${meta.short}" loading="lazy" />
      <span class="style-tile-name">${meta.short}</span>
    `;
    tile.addEventListener("click", () => {
      el("mascot-style").value = styleName;
      renderMascotStyleGallery();
      refreshPrompts();
    });
    gallery.appendChild(tile);
  }
}

function applyMascotKeysToForm() {
  const keys = state.selectedMascotKeys;
  if (keys.length === 0) {
    el("mascot-mode").value = "none";
    el("speech-mode").value = "single";
  } else if (keys.length === 1) {
    el("mascot-mode").value = "single";
    el("mascot-a").value = keys[0];
    el("speech-mode").value = "single";
  } else {
    el("mascot-mode").value = "dual";
    el("mascot-a").value = keys[0];
    el("mascot-b").value = keys[1];
    el("speech-mode").value = "dialogue";
  }
  updateSelectedCharSummary();
  renderMascotGallery();
  refreshPrompts();
}

function syncMascotKeysFromForm() {
  const mode = el("mascot-mode").value;
  if (mode === "none") {
    state.selectedMascotKeys = [];
    el("speech-mode").value = "single";
  } else if (mode === "single") {
    state.selectedMascotKeys = el("mascot-a").value ? [el("mascot-a").value] : [];
    el("speech-mode").value = "single";
  } else {
    const a = el("mascot-a").value;
    const b = el("mascot-b").value;
    state.selectedMascotKeys = [a, b].filter(Boolean);
    el("speech-mode").value = "dialogue";
  }
  updateSelectedCharSummary();
  renderMascotGallery();
}

function renderMascotGallery() {
  const gallery = el("mascot-gallery");
  if (!gallery || !state.catalog) return;
  gallery.innerHTML = "";
  for (const m of state.catalog.mascots) {
    const idx = state.selectedMascotKeys.indexOf(m.key);
    const badgeHtml = idx === 0
      ? `<span class="mascot-role-badge">主角 A</span>`
      : idx === 1
      ? `<span class="mascot-role-badge">主角 B</span>`
      : "";
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = `mascot-tile${idx >= 0 ? " active" : ""}`;
    tile.innerHTML = `
      ${badgeHtml}
      <img src="${m.preview_url}" alt="${m.label || m.name}" loading="lazy" />
      <span class="mascot-tile-name">${m.label || m.name}</span>
      <span class="mascot-tile-cat">${(m.category || "").split("/")[0].trim()}</span>
    `;
    tile.addEventListener("click", () => {
      const pos = state.selectedMascotKeys.indexOf(m.key);
      if (pos >= 0) {
        state.selectedMascotKeys.splice(pos, 1);
      } else if (state.selectedMascotKeys.length < 2) {
        state.selectedMascotKeys.push(m.key);
      } else {
        // 已選滿 2 位時，替換主角 B
        state.selectedMascotKeys[1] = m.key;
      }
      applyMascotKeysToForm();
    });
    gallery.appendChild(tile);
  }
}

// --- 專案建立、輪詢與降級匯入 ---

function stopPolling() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function startPolling(projectId) {
  stopPolling();
  state.pollTimer = setInterval(() => loadProjectDetail(projectId), 2000);
}

async function loadProjectsList(selectId = null) {
  const res = await fetch("/api/projects");
  const data = await res.json();
  const list = data.projects || [];
  state.projectsList = list;
  const switcher = el("project-switcher");
  switcher.innerHTML = "";
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = list.length ? "切換歷史專案…" : "尚無歷史專案";
  switcher.appendChild(placeholder);

  for (const p of list) {
    const opt = document.createElement("option");
    opt.value = p.project_id;
    opt.textContent = `${p.title}（${STAGE_LABELS[p.stage] || p.stage}）`;
    switcher.appendChild(opt);
  }
  if (selectId) {
    switcher.value = selectId;
    state.activeProjectId = selectId;
  }
}

function renderProjectDetail(project, running) {
  el("active-project-empty").hidden = true;
  el("active-project-panel").hidden = false;

  const badge = el("proj-stage-badge");
  badge.textContent = STAGE_LABELS[project.stage] || project.stage;
  if (project.stage === "checkpoint1_ready") badge.className = "status-pill status-ok";
  else if (project.stage === "paused_for_manual") badge.className = "status-pill status-err";
  else badge.className = "status-pill status-checking";

  el("proj-nb-id").textContent = project.notebook_id ? `Notebook ID: ${project.notebook_id}` : "尚未建立 Notebook";
  el("btn-resume-project").disabled = running;

  const errBox = el("proj-error");
  if (project.last_error) {
    errBox.textContent = project.last_error;
    errBox.hidden = false;
  } else {
    errBox.hidden = true;
  }

  const listEl = el("batch-list");
  listEl.innerHTML = "";
  const batches = project.batches || [];
  if (!batches.length) {
    listEl.innerHTML = `<p class="helper-text">尚無簡報批次（等待 YAML 分段或使用下方手動匯入 PDF）。</p>`;
  } else {
    for (const b of batches) {
      const item = document.createElement("div");
      item.className = "batch-item";
      const pillClass = b.status === "done" ? "status-ok" : b.status === "failed" ? "status-err" : "status-checking";
      const hasArtifact = Boolean(b.artifact_id || (b.error && b.error.includes("artifact_id")));
      const artTag = b.artifact_id ? `<span class="tag-muted">雲端任務 ${b.artifact_id.slice(0, 8)}</span>` : "";
      item.innerHTML = `
        <div>
          <strong>第 ${b.part_num} 批</strong>（${b.page_range || ""}） ${artTag}
          ${b.pdf_file ? `<span class="helper-text"> → ${b.pdf_file}</span>` : ""}
          ${b.error ? `<div class="helper-text" style="color:var(--status-err-ink)">${b.error}</div>` : ""}
        </div>
        <div class="inline-controls">
          <span class="status-pill ${pillClass}">${b.status}</span>
          ${b.status === "failed" ? `
            <button class="btn btn-sm btn-primary" data-retry-part="${b.part_num}" data-force="false" type="button">
              ${hasArtifact ? "續等下載（免重生）" : "重試此批"}
            </button>
            ${hasArtifact ? `<button class="btn btn-sm btn-secondary" data-retry-part="${b.part_num}" data-force="true" type="button">強制重生</button>` : ""}
          ` : ""}
        </div>
      `;
      listEl.appendChild(item);
    }
    listEl.querySelectorAll("[data-retry-part]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const partNum = Number(btn.dataset.retryPart);
        const force = btn.dataset.force === "true";
        await fetch(
          `/api/projects/${encodeURIComponent(project.project_id)}/retry_batch/${partNum}?force_regenerate=${force}`,
          { method: "POST" }
        );
        startPolling(project.project_id);
        await loadProjectDetail(project.project_id);
      });
    });
  }

  if (running) startPolling(project.project_id);
  else stopPolling();
}

async function loadProjectDetail(projectId) {
  if (!projectId) return;
  const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}`);
  if (!res.ok) return;
  const data = await res.json();
  state.activeProjectId = projectId;
  renderProjectDetail(data.project, Boolean(data.running));
}

let manualImportHighlightTimer = null;

async function createProject(autoStart) {
  const errBox = el("project-create-error");
  const okBox = el("project-create-success");
  const btnAuto = el("btn-create-auto");
  const btnDraft = el("btn-create-draft");
  errBox.hidden = true;
  if (okBox) okBox.hidden = true;

  if (btnAuto) btnAuto.disabled = true;
  if (btnDraft) btnDraft.disabled = true;

  try {
    const title = el("project-title").value.trim() || "未命名簡報專案";
    const urls = el("source-urls").value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    const config = {
      style_key: el("style-select").value,
      mascot_mode: el("mascot-mode").value,
      mascot_a: el("mascot-a").value || null,
      mascot_b: el("mascot-b").value || null,
      mascot_style: el("mascot-style").value,
      split_limit: Number(el("project-split-limit").value),
      max_concurrency: Number(el("project-max-concurrency").value),
    };

    const fd = new FormData();
    fd.append("title", title);
    fd.append("config_json", JSON.stringify(config));
    fd.append("urls_json", JSON.stringify(urls));
    fd.append("auto_start", String(autoStart));
    for (const f of el("source-files").files) {
      fd.append("files", f);
    }

    const res = await fetch("/api/projects", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) {
      errBox.textContent = data.detail || "建立專案失敗";
      errBox.hidden = false;
      return;
    }

    const pid = data.project.project_id;
    await loadProjectsList(pid);
    renderProjectDetail(data.project, Boolean(data.started));

    if (okBox) {
      okBox.textContent = autoStart
        ? `已建立專案「${data.project.title}」並啟動 NBLM 自動生成，可於下方「步驟 2」查看進度。`
        : `已建立草稿「${data.project.title}」，請於下方「步驟 2」手動匯入 PDF。`;
      okBox.hidden = false;
    }

    if (!autoStart) {
      const importBox = el("manual-import-box");
      const target = importBox || el("step2-section");
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      if (importBox) {
        importBox.classList.add("highlight-focus");
        if (manualImportHighlightTimer) clearTimeout(manualImportHighlightTimer);
        manualImportHighlightTimer = setTimeout(() => {
          importBox.classList.remove("highlight-focus");
          manualImportHighlightTimer = null;
        }, 2600);
      }
      const fileInput = el("manual-pdf-files");
      if (fileInput) {
        fileInput.focus({ preventScroll: true });
      }
    } else {
      const step2 = el("step2-section");
      if (step2) {
        step2.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }
  } catch (err) {
    errBox.textContent = `建立專案發生錯誤：${err}`;
    errBox.hidden = false;
  } finally {
    if (btnAuto) btnAuto.disabled = false;
    if (btnDraft) btnDraft.disabled = false;
  }
}

async function importManualPdfs() {
  if (!state.activeProjectId) return;
  const files = el("manual-pdf-files").files;
  if (!files.length) return;
  const fd = new FormData();
  for (const f of files) fd.append("files", f);

  const res = await fetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/import_pdfs`, {
    method: "POST",
    body: fd,
  });
  const data = await res.json();
  if (!res.ok) {
    el("proj-error").textContent = data.detail || "匯入 PDF 失敗";
    el("proj-error").hidden = false;
    return;
  }
  el("manual-pdf-files").value = "";
  await loadProjectsList(state.activeProjectId);
  renderProjectDetail(data.project, false);
}

// --- 提示詞與 YAML 分段 ---

function updateStyleDesc() {
  if (!state.catalog) return;
  const key = el("style-select").value;
  const found = state.catalog.styles.find((s) => s.key === key);
  el("style-desc").textContent = found ? `${found.tag ? `[${found.tag}] ` : ""}${found.desc || ""}` : "";
}

function syncMascotVisibility() {
  const mode = el("mascot-mode").value;
  el("mascot-pickers").hidden = mode === "none";
  el("mascot-b-wrap").hidden = mode !== "dual";
}

function renderActivePrompt() {
  const box = el("prompt-preview");
  const content = state.prompts[state.activePromptTab] || "";
  box.value = content || (state.activePromptTab === "mascot" ? "（請先在左側選擇單主角或雙主角模式以產生角色定裝生圖提示詞）" : "");
}

async function refreshPrompts() {
  updateStyleDesc();
  syncMascotVisibility();
  const payload = {
    style_key: el("style-select").value,
    mascot_mode: el("mascot-mode").value,
    mascot_a: el("mascot-a").value || null,
    mascot_b: el("mascot-b").value || null,
    mascot_style: el("mascot-style").value,
    topic: el("narration-topic").value,
    speaker: el("narration-speaker").value,
    tone: el("narration-tone").value,
    length: el("narration-length").value,
    speech_mode: el("speech-mode").value,
  };
  try {
    const res = await fetch("/api/prompts/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) return;
    const data = await res.json();
    state.prompts.ppt = data.ppt_prompt || "";
    state.prompts.mascot = data.mascot_prompt || "";
    state.prompts.narration = data.narration_prompt || "";
    renderActivePrompt();
  } catch (err) {
    console.error("refreshPrompts failed:", err);
  }
}

async function runYamlSplit() {
  const errBox = el("split-error");
  const resultsBox = el("split-results");
  errBox.hidden = true;
  resultsBox.innerHTML = "";

  const yamlText = el("yaml-input").value.trim();
  if (!yamlText) {
    errBox.textContent = "請先貼上 YAML 內容再執行分段。";
    errBox.hidden = false;
    return;
  }

  const res = await fetch("/api/yaml/split", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ yaml_text: yamlText, limit: Number(el("split-limit").value) }),
  });
  const data = await res.json();
  if (!res.ok) {
    errBox.textContent = data.detail || "YAML 分段失敗。";
    errBox.hidden = false;
    return;
  }

  for (const part of data.parts) {
    const card = document.createElement("div");
    card.className = "split-card";
    const dupText = part.duplicate_indices.length
      ? `含重複錨點頁索引：${part.duplicate_indices.join(", ")}`
      : "首組（無重複錨點頁）";
    card.innerHTML = `
      <div class="split-card-head">
        <span>第 ${part.part_num} 組（${part.page_range}）</span>
        <span class="tag-muted">${dupText}</span>
      </div>
      <textarea class="code-box" rows="6" readonly></textarea>
    `;
    card.querySelector("textarea").value = part.yaml;
    resultsBox.appendChild(card);
  }
}

function applyTheme(theme) {
  const mode = theme === "paper" ? "paper" : "forest";
  document.documentElement.dataset.theme = mode;
  localStorage.setItem("workbench_theme", mode);
  const label = el("theme-toggle-label");
  if (label) {
    label.textContent = mode === "forest" ? "切換暖米白" : "切換深森林";
  }
}

function initTheme() {
  const saved = localStorage.getItem("workbench_theme") || "forest";
  applyTheme(saved);
  const btn = el("btn-toggle-theme");
  if (btn) {
    btn.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "forest" ? "paper" : "forest";
      applyTheme(next);
    });
  }
}

async function init() {
  initTheme();
  const res = await fetch("/api/catalog");
  state.catalog = await res.json();

  el("style-count-label").textContent = `已載入 ${state.catalog.styles.length} 款風格 / ${state.catalog.mascots.length} 種角色`;
  fillSelect(el("style-select"), state.catalog.styles, (s) => s.key, (s) => `${s.icon ? s.icon + " " : ""}${s.name}`);
  fillSelect(el("mascot-style"), state.catalog.mascot_styles, (v) => v, (v) => v);
  fillSelect(el("mascot-a"), state.catalog.mascots, (m) => m.key, (m) => m.name);
  fillSelect(el("mascot-b"), state.catalog.mascots, (m) => m.key, (m) => m.name);
  renderMascotGallery();
  updateSelectedCharSummary();
  fillSelect(el("narration-speaker"), state.catalog.narration_speakers, (v) => v, (v) => v);
  fillSelect(el("narration-tone"), state.catalog.narration_tones, (v) => v, (v) => v);
  fillSelect(el("narration-length"), state.catalog.narration_lengths, (v) => v, (v) => v);
  if (state.catalog.narration_lengths.includes("50-300字 (結構適中)")) {
    el("narration-length").value = "50-300字 (結構適中)";
  }

  el("mascot-mode").addEventListener("change", syncMascotKeysFromForm);
  el("mascot-a").addEventListener("change", syncMascotKeysFromForm);
  el("mascot-b").addEventListener("change", syncMascotKeysFromForm);
  el("mascot-style").addEventListener("change", renderMascotStyleGallery);
  renderMascotStyleGallery();

  for (const id of [
    "style-select", "mascot-mode", "mascot-style", "mascot-a", "mascot-b",
    "narration-topic", "speech-mode", "narration-speaker", "narration-tone", "narration-length",
  ]) {
    el(id).addEventListener("change", refreshPrompts);
    if (id === "narration-topic") el(id).addEventListener("input", refreshPrompts);
  }

  document.querySelectorAll("[data-prompt-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-prompt-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.activePromptTab = btn.dataset.promptTab;
      renderActivePrompt();
    });
  });

  el("btn-copy-prompt").addEventListener("click", async () => {
    const text = el("prompt-preview").value;
    if (!text) return;
    await navigator.clipboard.writeText(text);
    el("copy-feedback").textContent = "已複製到剪貼簿";
    setTimeout(() => { el("copy-feedback").textContent = ""; }, 2000);
  });

  el("btn-create-auto").addEventListener("click", () => createProject(true));
  el("btn-create-draft").addEventListener("click", () => createProject(false));
  el("project-switcher").addEventListener("change", (e) => loadProjectDetail(e.target.value));
  el("btn-refresh-project").addEventListener("click", () => loadProjectDetail(state.activeProjectId));
  el("btn-resume-project").addEventListener("click", async () => {
    if (!state.activeProjectId) return;
    await fetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/run`, { method: "POST" });
    startPolling(state.activeProjectId);
    await loadProjectDetail(state.activeProjectId);
  });
  el("btn-import-pdfs").addEventListener("click", importManualPdfs);
  el("btn-check-auth").addEventListener("click", checkAuthStatus);
  el("btn-login-auth").addEventListener("click", triggerLogin);
  el("btn-split-yaml").addEventListener("click", runYamlSplit);

  initWorkshopSettingsUI();
  initClearProjectsUI();
  initCrossTabSync();

  await Promise.all([refreshPrompts(), checkAuthStatus(), loadProjectsList(), loadWorkshopSettings()]);
}

init();

// --- Milestone 3：檢查點 1 縮圖排頁牆與 Canvas 錯字補丁編輯器 ---

const cp1 = {
  slides: [],
  patches: {},
  dragIndex: null,
  editingSlideId: null,
  selectedPatchId: null,
  tool: "draw", // "draw" | "eyedropper"
  pickedBgColor: "#FFFFFF",
  img: null,
  dragMode: null, // "draw" | "move" | "resize"
  dragStart: null,
  dragCurrent: null,
  dragOrigRect: null,
  hideGuides: false,
};

function rgbToHex(r, g, b) {
  return "#" + [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("").toUpperCase();
}

function renderCheckpoint1(project) {
  const sec = el("checkpoint1-section");
  const hasBatches = (project.batches || []).some((b) => b.status === "done");
  sec.hidden = !hasBatches;
  if (!hasBatches) return;

  cp1.slides = (project.slides || []).map((s) => ({ ...s }));
  cp1.patches = JSON.parse(JSON.stringify(project.patches || {}));

  const exportBar = el("cp1-export-bar");
  if (project.exports && project.exports.pdf_path) {
    exportBar.hidden = false;
    el("cp1-export-msg").textContent = `已匯出 ${project.exports.page_count} 頁成品`;
    el("link-download-pdf").onclick = () => {
      window.location.href = `/api/projects/${encodeURIComponent(project.project_id)}/download/pdf`;
    };
    el("link-download-pptx").onclick = () => {
      window.location.href = `/api/projects/${encodeURIComponent(project.project_id)}/download/pptx`;
    };
  } else {
    exportBar.hidden = true;
  }

  renderSlideGrid();
}

function renderSlideGrid() {
  const grid = el("slide-grid");
  grid.innerHTML = "";
  const keptCount = cp1.slides.filter((s) => !s.excluded).length;
  el("cp1-summary").textContent = cp1.slides.length
    ? `保留 ${keptCount} / 共 ${cp1.slides.length} 頁`
    : "尚未拆頁（請點右側「載入／重新拆頁縮圖」）";

  let displayNum = 0;
  cp1.slides.forEach((slide, idx) => {
    if (!slide.excluded) displayNum += 1;
    const pCount = (cp1.patches[slide.slide_id] || []).length;
    const card = document.createElement("div");
    card.className = `slide-card${slide.excluded ? " excluded" : ""}`;
    card.draggable = true;
    card.dataset.idx = String(idx);

    const badge = slide.excluded
      ? `<span class="status-pill status-err">已剔除</span>`
      : `<span class="status-pill status-ok">第 ${displayNum} 頁</span>`;

    const simNote =
      slide.closest_slide_id && slide.closest_distance !== null && slide.closest_distance !== undefined && slide.closest_distance <= 24
        ? `與 ${slide.closest_slide_id} 相似（差異 ${slide.closest_distance}）`
        : "";
    const subNote = slide.duplicate_reason || simNote || (pCount ? `已套用 ${pCount} 個錯字補丁` : "正常頁");

    card.innerHTML = `
      <div class="slide-card-head">
        ${badge}
        <span class="helper-text">第${slide.batch_num}批 P.${slide.orig_page}</span>
      </div>
      <img class="slide-thumb" src="/api/projects/${encodeURIComponent(state.activeProjectId)}/slides/${encodeURIComponent(slide.slide_id)}/image?kind=thumb" alt="${slide.slide_id}" />
      <div class="helper-text">${subNote}</div>
      <div class="slide-card-actions">
        <div class="inline-controls">
          <button class="btn btn-sm btn-secondary" data-move-left="${idx}" type="button" title="往前移">←</button>
          <button class="btn btn-sm btn-secondary" data-move-right="${idx}" type="button" title="往後移">→</button>
        </div>
        <div class="inline-controls">
          <button class="btn btn-sm btn-secondary" data-toggle-excl="${idx}" type="button">${slide.excluded ? "救回" : "剔除"}</button>
          <button class="btn btn-sm btn-primary" data-edit-patch="${slide.slide_id}" type="button">補錯字${pCount ? `(${pCount})` : ""}</button>
        </div>
      </div>
    `;

    card.addEventListener("dragstart", () => { cp1.dragIndex = idx; });
    card.addEventListener("dragover", (e) => { e.preventDefault(); card.classList.add("drag-over"); });
    card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
    card.addEventListener("drop", (e) => {
      e.preventDefault();
      card.classList.remove("drag-over");
      if (cp1.dragIndex === null || cp1.dragIndex === idx) return;
      const [moved] = cp1.slides.splice(cp1.dragIndex, 1);
      cp1.slides.splice(idx, 0, moved);
      cp1.dragIndex = null;
      renderSlideGrid();
    });

    grid.appendChild(card);
  });

  grid.querySelectorAll("[data-move-left]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.moveLeft);
      if (i <= 0) return;
      [cp1.slides[i - 1], cp1.slides[i]] = [cp1.slides[i], cp1.slides[i - 1]];
      renderSlideGrid();
    });
  });

  grid.querySelectorAll("[data-move-right]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.moveRight);
      if (i >= cp1.slides.length - 1) return;
      [cp1.slides[i + 1], cp1.slides[i]] = [cp1.slides[i], cp1.slides[i + 1]];
      renderSlideGrid();
    });
  });

  grid.querySelectorAll("[data-toggle-excl]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.toggleExcl);
      cp1.slides[i].excluded = !cp1.slides[i].excluded;
      renderSlideGrid();
    });
  });

  grid.querySelectorAll("[data-edit-patch]").forEach((btn) => {
    btn.addEventListener("click", () => openPatchModal(btn.dataset.editPatch));
  });
}

function setCp1Loading(active, message = "處理中，請稍候…") {
  el("cp1-loading").hidden = !active;
  el("cp1-loading-text").textContent = message;
  for (const id of ["btn-extract-slides", "btn-save-slides", "btn-export-final"]) {
    el(id).disabled = active;
  }
}

async function extractSlides(force = false) {
  if (!state.activeProjectId) return;
  el("cp1-error").hidden = true;
  setCp1Loading(true, "正在拆頁並計算跨 PDF 重複相似度，請稍候…");
  try {
    const threshold = Number(el("cp1-dedup-threshold").value || 16);
    const res = await fetch(
      `/api/projects/${encodeURIComponent(state.activeProjectId)}/extract_slides?force=${force}&threshold=${threshold}`,
      { method: "POST" }
    );
    const data = await res.json();
    if (!res.ok) {
      el("cp1-error").textContent = data.detail || "拆頁失敗";
      el("cp1-error").hidden = false;
      return;
    }
    renderCheckpoint1(data.project);
  } catch (err) {
    el("cp1-error").textContent = `拆頁發生錯誤：${err}`;
    el("cp1-error").hidden = false;
  } finally {
    setCp1Loading(false);
  }
}

async function saveSlidesAndPatches(showSpinner = true) {
  if (!state.activeProjectId) return;
  el("cp1-error").hidden = true;
  if (showSpinner) setCp1Loading(true, "正在儲存頁次順序與錯字補丁…");
  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/slides`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slides: cp1.slides, patches: cp1.patches }),
    });
    if (!res.ok) {
      const data = await res.json();
      el("cp1-error").textContent = data.detail || "儲存失敗";
      el("cp1-error").hidden = false;
    }
  } finally {
    if (showSpinner) setCp1Loading(false);
  }
}

async function exportFinalOutputs() {
  if (!state.activeProjectId) return;
  el("cp1-error").hidden = true;
  setCp1Loading(true, "正在壓製錯字補丁並合成最終高解析 PDF ＆ PPTX 備份，請稍候…");
  try {
    await saveSlidesAndPatches(false);
    const res = await fetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/export`, {
      method: "POST",
    });
    const data = await res.json();
    if (!res.ok) {
      el("cp1-error").textContent = data.detail || "匯出失敗";
      el("cp1-error").hidden = false;
      return;
    }
    renderCheckpoint1(data.project);
    renderCheckpoint2(data.project);
    await loadProjectsList(state.activeProjectId);
  } catch (err) {
    el("cp1-error").textContent = `匯出發生錯誤：${err}`;
    el("cp1-error").hidden = false;
  } finally {
    setCp1Loading(false);
  }
}

// --- Canvas 補丁彈窗 ---

function setPatchTool(tool) {
  cp1.tool = tool;
  el("tool-draw-box").className = `btn btn-sm ${tool === "draw" ? "btn-primary" : "btn-secondary"}`;
  el("tool-eyedropper").className = `btn btn-sm ${tool === "eyedropper" ? "btn-primary" : "btn-secondary"}`;
}

function getCurrentPatches() {
  if (!cp1.editingSlideId) return [];
  if (!cp1.patches[cp1.editingSlideId]) cp1.patches[cp1.editingSlideId] = [];
  return cp1.patches[cp1.editingSlideId];
}

function drawPatchCanvas() {
  const canvas = el("patch-canvas");
  const ctx = canvas.getContext("2d");
  if (!cp1.img) return;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(cp1.img, 0, 0, canvas.width, canvas.height);

  const patches = getCurrentPatches();
  for (const p of patches) {
    const x = p.x * canvas.width;
    const y = p.y * canvas.height;
    const w = p.w * canvas.width;
    const h = p.h * canvas.height;

    ctx.fillStyle = p.bg_color || "#FFFFFF";
    ctx.fillRect(x, y, w, h);

    if (p.id === cp1.selectedPatchId && !cp1.hideGuides) {
      ctx.save();
      ctx.setLineDash([6, 4]);
      ctx.strokeStyle = "#3A6B54";
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, w, h);
      ctx.setLineDash([]);
      // 右下角縮放控點
      const hs = 12;
      ctx.fillStyle = "#3A6B54";
      ctx.fillRect(x + w - hs / 2, y + h - hs / 2, hs, hs);
      ctx.restore();
    }

    if (p.text) {
      const fontPx = Math.max(12, Math.round((p.font_size_ratio || 0.032) * canvas.height));
      const family = p.font_family || "Microsoft JhengHei";
      ctx.font = `${p.font_weight === "bold" ? "bold " : ""}${fontPx}px "${family}", "Microsoft JhengHei", sans-serif`;
      ctx.fillStyle = p.text_color || "#1E2022";
      ctx.textBaseline = "top";
      const lines = p.text.split("\n");
      const step = fontPx * 1.25;
      let curY = y + Math.max(2, (h - step * lines.length) / 2);
      for (const line of lines) {
        const metrics = ctx.measureText(line);
        let curX = x + 4;
        if (p.align === "center") curX = x + Math.max(0, (w - metrics.width) / 2);
        else if (p.align === "right") curX = Math.max(x, x + w - metrics.width - 4);
        ctx.fillText(line, curX, curY);
        curY += step;
      }
    }
  }

  if (cp1.dragMode === "draw" && cp1.dragStart && cp1.dragCurrent) {
    const rx = Math.min(cp1.dragStart.x, cp1.dragCurrent.x) * canvas.width;
    const ry = Math.min(cp1.dragStart.y, cp1.dragCurrent.y) * canvas.height;
    const rw = Math.abs(cp1.dragCurrent.x - cp1.dragStart.x) * canvas.width;
    const rh = Math.abs(cp1.dragCurrent.y - cp1.dragStart.y) * canvas.height;
    ctx.strokeStyle = "#9B2C24";
    ctx.lineWidth = 2;
    ctx.strokeRect(rx, ry, rw, rh);
  }
}

function renderPatchSidebar() {
  const list = el("patch-items");
  const patches = getCurrentPatches();
  list.innerHTML = "";
  if (!patches.length) {
    list.innerHTML = `<p class="helper-text">在左側畫面拖拉方塊即可新增錯字遮罩補丁。</p>`;
    el("patch-editor-form").hidden = true;
    return;
  }

  patches.forEach((p, i) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `patch-item-btn${p.id === cp1.selectedPatchId ? " active" : ""}`;
    btn.textContent = `#${i + 1} ${p.text ? p.text.slice(0, 14) : "（純色遮罩）"}`;
    btn.addEventListener("click", () => {
      cp1.selectedPatchId = p.id;
      renderPatchSidebar();
      drawPatchCanvas();
    });
    list.appendChild(btn);
  });

  const active = patches.find((p) => p.id === cp1.selectedPatchId);
  if (!active) {
    el("patch-editor-form").hidden = true;
    return;
  }
  el("patch-editor-form").hidden = false;
  el("patch-text").value = active.text || "";
  el("patch-bg-color").value = active.bg_color || "#FFFFFF";
  el("patch-text-color").value = active.text_color || "#1E2022";
  el("patch-font-family").value = active.font_family || "Microsoft JhengHei";
  el("patch-font-size").value = String(active.font_size_ratio || 0.032);
  el("patch-align").value = active.align || "left";
  el("patch-bold").checked = active.font_weight === "bold";
}

function openPatchModal(slideId) {
  cp1.editingSlideId = slideId;
  cp1.selectedPatchId = null;
  setPatchTool("draw");
  el("patch-modal-title").textContent = `錯字補丁編輯：${slideId}`;
  el("patch-modal").hidden = false;

  const img = new Image();
  img.onload = () => {
    cp1.img = img;
    const canvas = el("patch-canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    renderPatchSidebar();
    drawPatchCanvas();
  };
  img.src = `/api/projects/${encodeURIComponent(state.activeProjectId)}/slides/${encodeURIComponent(slideId)}/image?kind=raw`;
}

function canvasNormPoint(evt) {
  const canvas = el("patch-canvas");
  const rect = canvas.getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(1, (evt.clientX - rect.left) / rect.width)),
    y: Math.max(0, Math.min(1, (evt.clientY - rect.top) / rect.height)),
  };
}

function hitTestPatch(pt) {
  const patches = getCurrentPatches();
  const handleTol = 0.018;
  // 先檢查目前選中補丁的右下角縮放點
  if (cp1.selectedPatchId && !cp1.hideGuides) {
    const sel = patches.find((p) => p.id === cp1.selectedPatchId);
    if (sel) {
      const rx = sel.x + sel.w;
      const ry = sel.y + sel.h;
      if (Math.abs(pt.x - rx) <= handleTol && Math.abs(pt.y - ry) <= handleTol) {
        return { mode: "resize", patch: sel };
      }
    }
  }
  // 由上層往下層檢查是否點在既有補丁內部
  for (let i = patches.length - 1; i >= 0; i--) {
    const p = patches[i];
    if (pt.x >= p.x && pt.x <= p.x + p.w && pt.y >= p.y && pt.y <= p.y + p.h) {
      return { mode: "move", patch: p };
    }
  }
  return null;
}

function bindPatchEditorEvents() {
  const canvas = el("patch-canvas");
  canvas.addEventListener("mousedown", (evt) => {
    const pt = canvasNormPoint(evt);
    if (cp1.tool === "eyedropper") {
      const ctx = canvas.getContext("2d");
      const px = Math.floor(pt.x * canvas.width);
      const py = Math.floor(pt.y * canvas.height);
      const data = ctx.getImageData(px, py, 1, 1).data;
      cp1.pickedBgColor = rgbToHex(data[0], data[1], data[2]);
      el("picked-color-preview").style.background = cp1.pickedBgColor;
      const active = getCurrentPatches().find((p) => p.id === cp1.selectedPatchId);
      if (active) {
        active.bg_color = cp1.pickedBgColor;
        el("patch-bg-color").value = cp1.pickedBgColor;
        drawPatchCanvas();
      }
      setPatchTool("draw");
      return;
    }

    const hit = hitTestPatch(pt);
    if (hit) {
      cp1.selectedPatchId = hit.patch.id;
      cp1.dragMode = hit.mode;
      cp1.dragStart = pt;
      cp1.dragOrigRect = { x: hit.patch.x, y: hit.patch.y, w: hit.patch.w, h: hit.patch.h };
      renderPatchSidebar();
      drawPatchCanvas();
      return;
    }

    cp1.dragMode = "draw";
    cp1.dragStart = pt;
    cp1.dragCurrent = pt;
  });

  canvas.addEventListener("mousemove", (evt) => {
    const pt = canvasNormPoint(evt);
    if (!cp1.dragMode) {
      if (cp1.tool === "eyedropper") {
        canvas.style.cursor = "cell";
      } else {
        const hit = hitTestPatch(pt);
        canvas.style.cursor = hit ? (hit.mode === "resize" ? "nwse-resize" : "move") : "crosshair";
      }
      return;
    }

    if (cp1.dragMode === "move" && cp1.dragStart && cp1.dragOrigRect) {
      const active = getCurrentPatches().find((p) => p.id === cp1.selectedPatchId);
      if (!active) return;
      const dx = pt.x - cp1.dragStart.x;
      const dy = pt.y - cp1.dragStart.y;
      active.x = Math.max(0, Math.min(1 - active.w, cp1.dragOrigRect.x + dx));
      active.y = Math.max(0, Math.min(1 - active.h, cp1.dragOrigRect.y + dy));
      drawPatchCanvas();
      return;
    }

    if (cp1.dragMode === "resize" && cp1.dragStart && cp1.dragOrigRect) {
      const active = getCurrentPatches().find((p) => p.id === cp1.selectedPatchId);
      if (!active) return;
      const dx = pt.x - cp1.dragStart.x;
      const dy = pt.y - cp1.dragStart.y;
      active.w = Math.max(0.02, Math.min(1 - active.x, cp1.dragOrigRect.w + dx));
      active.h = Math.max(0.02, Math.min(1 - active.y, cp1.dragOrigRect.h + dy));
      drawPatchCanvas();
      return;
    }

    if (cp1.dragMode === "draw") {
      cp1.dragCurrent = pt;
      drawPatchCanvas();
    }
  });

  canvas.addEventListener("mouseup", () => {
    const mode = cp1.dragMode;
    cp1.dragMode = null;
    if (mode !== "draw" || !cp1.dragStart || !cp1.dragCurrent) {
      drawPatchCanvas();
      return;
    }
    const x = Math.min(cp1.dragStart.x, cp1.dragCurrent.x);
    const y = Math.min(cp1.dragStart.y, cp1.dragCurrent.y);
    const w = Math.abs(cp1.dragCurrent.x - cp1.dragStart.x);
    const h = Math.abs(cp1.dragCurrent.y - cp1.dragStart.y);
    if (w >= 0.01 && h >= 0.01) {
      const id = "p_" + Date.now().toString(36);
      getCurrentPatches().push({
        id,
        x,
        y,
        w,
        h,
        bg_color: cp1.pickedBgColor,
        text: "修正文字",
        text_color: "#1E2022",
        font_family: el("patch-font-family").value || "Microsoft JhengHei",
        font_size_ratio: 0.032,
        font_weight: "normal",
        align: "left",
      });
      cp1.selectedPatchId = id;
      renderPatchSidebar();
    } else {
      // 點擊空白處取消選取，讓使用者直接看無框線效果
      cp1.selectedPatchId = null;
      renderPatchSidebar();
    }
    drawPatchCanvas();
  });

  const syncActiveField = () => {
    const active = getCurrentPatches().find((p) => p.id === cp1.selectedPatchId);
    if (!active) return;
    active.text = el("patch-text").value;
    active.bg_color = el("patch-bg-color").value;
    active.text_color = el("patch-text-color").value;
    active.font_family = el("patch-font-family").value;
    active.font_size_ratio = Number(el("patch-font-size").value);
    active.align = el("patch-align").value;
    active.font_weight = el("patch-bold").checked ? "bold" : "normal";
    drawPatchCanvas();
  };

  for (const id of ["patch-text", "patch-bg-color", "patch-text-color", "patch-font-family", "patch-font-size", "patch-align", "patch-bold"]) {
    el(id).addEventListener("input", syncActiveField);
    el(id).addEventListener("change", syncActiveField);
  }

  el("toggle-hide-guides").addEventListener("change", () => {
    cp1.hideGuides = el("toggle-hide-guides").checked;
    drawPatchCanvas();
  });

  el("btn-patch-delete").addEventListener("click", () => {
    const arr = getCurrentPatches();
    const idx = arr.findIndex((p) => p.id === cp1.selectedPatchId);
    if (idx >= 0) arr.splice(idx, 1);
    cp1.selectedPatchId = null;
    renderPatchSidebar();
    drawPatchCanvas();
  });

  el("tool-draw-box").addEventListener("click", () => setPatchTool("draw"));
  el("tool-eyedropper").addEventListener("click", () => setPatchTool("eyedropper"));
  el("btn-patch-close").addEventListener("click", () => { el("patch-modal").hidden = true; });
  el("btn-patch-save").addEventListener("click", async () => {
    el("patch-modal").hidden = true;
    renderSlideGrid();
    await saveSlidesAndPatches();
  });
  el("btn-extract-slides").addEventListener("click", () => extractSlides(true));
  el("btn-open-slide-picker").addEventListener("click", async () => {
    if (!state.activeProjectId) return;
    if (cp1.slides.length) {
      await saveSlidesAndPatches(false);
    }
    const url = `/slide-picker?project_id=${encodeURIComponent(state.activeProjectId)}`;
    window.open(url, "_blank");
  });
  el("cp1-dedup-threshold").addEventListener("input", () => {
    const threshold = Number(el("cp1-dedup-threshold").value || 16);
    el("cp1-dedup-val").textContent = String(threshold);
    for (const s of cp1.slides) {
      if (s.is_anchor_dup) {
        s.is_duplicate = true;
        s.excluded = true;
        s.duplicate_reason = "組別風格錨點／銜接參考頁";
      } else if (s.closest_distance !== null && s.closest_distance !== undefined && s.closest_distance <= threshold) {
        s.is_duplicate = true;
        s.excluded = true;
        s.duplicate_reason = `疑似與 ${s.closest_slide_id} 重複（差異 ${s.closest_distance}）`;
      } else {
        s.is_duplicate = false;
        s.excluded = false;
        s.duplicate_reason = "";
      }
    }
    renderSlideGrid();
  });
  el("btn-save-slides").addEventListener("click", saveSlidesAndPatches);
  el("btn-export-final").addEventListener("click", exportFinalOutputs);
}

// 掛鉤至原本的 renderProjectDetail
const _origRenderProjectDetail = renderProjectDetail;
renderProjectDetail = function (project, running) {
  _origRenderProjectDetail(project, running);
  renderCheckpoint1(project);
};

bindPatchEditorEvents();

// --- Milestone 4：檢查點 2 單一來源生口白、逐頁對照審稿與一鍵送入影片工坊 ---

const _NARRATION_HEADER_RE = /[【\[（(]第\s*([一二三四五六七八九十\d]+)\s*頁(?:\s*[:：]\s*([^】\]）)\n]+))?[】\]）)]/g;

function parseNarrationClient(text) {
  const matches = [...(text || "").matchAll(_NARRATION_HEADER_RE)];
  return matches.map((m, idx) => {
    const start = m.index + m[0].length;
    const end = idx + 1 < matches.length ? matches[idx + 1].index : text.length;
    return {
      pageLabel: m[1],
      title: (m[2] || "").trim(),
      text: text.slice(start, end).trim(),
    };
  });
}

function renderCheckpoint2(project) {
  const sec = el("checkpoint2-section");
  const hasExport = Boolean(project.exports && project.exports.pdf_path);
  sec.hidden = !hasExport;
  if (!hasExport) return;

  el("link-download-narration").onclick = () => {
    window.location.href = `/api/projects/${encodeURIComponent(project.project_id)}/download/narration`;
  };
  const editor = el("narration-editor");
  if (document.activeElement !== editor) {
    editor.value = project.narration_text || "";
  }

  if (project.workshop_result && project.workshop_result.success) {
    el("link-open-workshop").hidden = false;
    el("link-open-workshop").href = project.workshop_result.workshop_url || "http://127.0.0.1:8000";
    el("cp2-push-msg").textContent = `已匯入影片製作工坊（共 ${project.workshop_result.num_slides} 頁）`;
  }

  renderNarrationPreview(project);
}

function renderNarrationPreview(project) {
  const keptSlides = (project.slides || []).filter((s) => !s.excluded);
  const expected = (project.exports && project.exports.page_count) || keptSlides.length;
  const parsed = parseNarrationClient(el("narration-editor").value);

  const badge = el("cp2-align-badge");
  if (expected > 0 && parsed.length === expected) {
    badge.className = "status-pill status-ok";
    badge.textContent = `頁數完全對齊（${parsed.length} / ${expected} 頁）`;
  } else {
    badge.className = "status-pill status-err";
    badge.textContent = `口白 ${parsed.length} 頁 ≠ 簡報 ${expected} 頁`;
  }

  const list = el("cp2-preview-list");
  list.innerHTML = "";
  keptSlides.forEach((slide, i) => {
    const p = parsed[i];
    const row = document.createElement("div");
    row.className = `cp2-row${p ? "" : " missing"}`;
    const thumbUrl = `/api/projects/${encodeURIComponent(project.project_id)}/slides/${encodeURIComponent(slide.slide_id)}/image?kind=thumb`;
    row.innerHTML = `
      <img src="${thumbUrl}" alt="${slide.slide_id}" />
      <div>
        <strong>第 ${i + 1} 頁${p && p.title ? `：${p.title}` : ""}</strong>
        <div class="helper-text">${p ? (p.text.slice(0, 120) + (p.text.length > 120 ? "…" : "")) : "缺少對應口白段落，請補齊【第 " + (i + 1) + " 頁：標題】"}</div>
      </div>
    `;
    list.appendChild(row);
  });
}

function setCp2Loading(active, message = "處理中，請稍候…") {
  el("cp2-loading").hidden = !active;
  el("cp2-loading-text").textContent = message;
  for (const id of ["btn-gen-narration", "btn-save-narration", "btn-push-workshop"]) {
    el(id).disabled = active;
  }
}

async function generateNarration() {
  if (!state.activeProjectId) return;
  const errBox = el("cp2-error");
  errBox.hidden = true;
  setCp2Loading(true, "正在上傳最終 PDF 至 NotebookLM 並只勾選該 PDF 生成口白（約 15~60 秒）…");

  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/narration/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        topic: el("narration-topic").value,
        speaker: el("narration-speaker").value,
        tone: el("narration-tone").value,
        length: el("narration-length").value,
        speech_mode: el("speech-mode").value,
        force_reupload: false,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      errBox.textContent = data.detail || "生成口白失敗";
      errBox.hidden = false;
      return;
    }
    el("narration-editor").value = data.project.narration_text || "";
    renderCheckpoint2(data.project);
  } catch (err) {
    errBox.textContent = `生成口白發生錯誤：${err}`;
    errBox.hidden = false;
  } finally {
    setCp2Loading(false);
  }
}

async function saveNarration() {
  if (!state.activeProjectId) return null;
  const errBox = el("cp2-error");
  errBox.hidden = true;
  const res = await fetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/narration`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ narration_text: el("narration-editor").value }),
  });
  const data = await res.json();
  if (!res.ok) {
    errBox.textContent = data.detail || "儲存口白失敗";
    errBox.hidden = false;
    return null;
  }
  renderCheckpoint2(data.project);
  return data;
}

async function pushToWorkshop() {
  if (!state.activeProjectId) return;
  const errBox = el("cp2-error");
  errBox.hidden = true;
  setCp2Loading(true, "正在偵測／啟動影片製作工坊並匯入最終 PDF 與口白，請稍候…");

  try {
    await saveNarration();
    const res = await fetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/push_workshop`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ignore_mismatch: el("cp2-ignore-mismatch").checked }),
    });
    const data = await res.json();
    if (!res.ok) {
      errBox.textContent = data.detail || "送入影片製作工坊失敗";
      errBox.hidden = false;
      return;
    }
    renderCheckpoint2(data.project);
    await loadProjectsList(state.activeProjectId);
    const url = (data.result && data.result.workshop_url) || "http://127.0.0.1:8000";
    window.open(url, "_blank");
  } catch (err) {
    errBox.textContent = `送入影片製作工坊失敗：${err}`;
    errBox.hidden = false;
  } finally {
    setCp2Loading(false);
  }
}

el("btn-gen-narration").addEventListener("click", generateNarration);
el("btn-save-narration").addEventListener("click", saveNarration);
el("btn-push-workshop").addEventListener("click", pushToWorkshop);
el("narration-editor").addEventListener("input", () => {
  if (state.activeProjectId && cp1.slides.length) {
    renderNarrationPreview({
      project_id: state.activeProjectId,
      slides: cp1.slides,
      exports: { page_count: cp1.slides.filter((s) => !s.excluded).length },
    });
  }
});

STAGE_LABELS.checkpoint2_ready = "檢查點 2 就緒（審口白）";
STAGE_LABELS.completed = "已完成並送入影片工坊";

const _origRenderProjectDetailM3 = renderProjectDetail;
renderProjectDetail = function (project, running) {
  _origRenderProjectDetailM3(project, running);
  renderCheckpoint2(project);
};

// --- v1.1 強化：影片製作工坊路徑設定、清除歷史專案與跨分頁同步 ---

function renderWorkshopSettingsState(data) {
  const settings = data.settings || {};
  const dirStatus = data.dir_status || {};
  const alive = Boolean(data.workshop_alive);

  state.workshopSettings = {
    workshop_dir: settings.workshop_dir || "",
    workshop_url: settings.workshop_url || "http://127.0.0.1:8000",
  };

  if (el("setting-workshop-dir")) {
    el("setting-workshop-dir").value = state.workshopSettings.workshop_dir;
  }
  if (el("setting-workshop-url")) {
    el("setting-workshop-url").value = state.workshopSettings.workshop_url;
  }

  const pill = el("workshop-status-pill");
  const msg = el("workshop-setting-msg");
  if (pill) {
    if (alive) {
      pill.className = "status-pill status-ok";
      pill.textContent = "工坊已連線";
    } else if (dirStatus.valid) {
      pill.className = "status-pill status-ok";
      pill.textContent = "路徑有效（送出時自動啟動）";
    } else {
      pill.className = "status-pill status-err";
      pill.textContent = "尚未偵測到工坊";
    }
  }

  if (msg) {
    const parts = [];
    if (dirStatus.valid) {
      parts.push("本機路徑有效（含 .venv 與 core/app.py）");
    } else if (dirStatus.exists) {
      parts.push("資料夾存在，但缺少 .venv/Scripts/python.exe 或 core/app.py");
    } else {
      parts.push("找不到指定資料夾，請按「瀏覽…」重新選取");
    }
    parts.push(alive ? "服務運行中" : "服務目前未啟動");
    msg.textContent = parts.join("；");
  }

  const openLink = el("link-open-workshop");
  if (openLink) {
    openLink.href = state.workshopSettings.workshop_url;
  }
}

async function loadWorkshopSettings() {
  try {
    const res = await fetch("/api/settings");
    if (!res.ok) return;
    const data = await res.json();
    renderWorkshopSettingsState(data);
  } catch (err) {
    console.error("loadWorkshopSettings failed:", err);
  }
}

function initWorkshopSettingsUI() {
  const btnBrowse = el("btn-browse-workshop");
  const btnSave = el("btn-save-workshop-settings");
  if (btnBrowse) {
    btnBrowse.addEventListener("click", async () => {
      btnBrowse.disabled = true;
      const msg = el("workshop-setting-msg");
      if (msg) msg.textContent = "正在開啟本機資料夾選擇視窗…";
      try {
        const res = await fetch("/api/settings/browse_workshop", { method: "POST" });
        const data = await res.json();
        if (res.ok && data.selected) {
          el("setting-workshop-dir").value = data.selected;
          await saveWorkshopSettings();
        } else if (msg) {
          msg.textContent = data.detail || "已取消選取資料夾。";
        }
      } catch (err) {
        if (msg) msg.textContent = `開啟資料夾選擇視窗失敗：${err}`;
      } finally {
        btnBrowse.disabled = false;
      }
    });
  }
  if (btnSave) {
    btnSave.addEventListener("click", saveWorkshopSettings);
  }
}

async function saveWorkshopSettings() {
  const btnSave = el("btn-save-workshop-settings");
  if (btnSave) btnSave.disabled = true;
  try {
    const res = await fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        workshop_dir: el("setting-workshop-dir").value.trim(),
        workshop_url: el("setting-workshop-url").value.trim(),
      }),
    });
    const data = await res.json();
    if (res.ok) {
      renderWorkshopSettingsState(data);
    } else if (el("workshop-setting-msg")) {
      el("workshop-setting-msg").textContent = data.detail || "儲存設定失敗";
    }
  } catch (err) {
    if (el("workshop-setting-msg")) {
      el("workshop-setting-msg").textContent = `儲存設定失敗：${err}`;
    }
  } finally {
    if (btnSave) btnSave.disabled = false;
  }
}

function resetActiveProjectView() {
  stopPolling();
  state.activeProjectId = null;
  cp1.slides = [];
  cp1.patches = {};
  el("project-switcher").value = "";
  el("active-project-panel").hidden = true;
  el("active-project-empty").hidden = false;
  el("checkpoint1-section").hidden = true;
  el("checkpoint2-section").hidden = true;
}

function openClearProjectsModal() {
  const modal = el("clear-projects-modal");
  const errBox = el("clear-modal-error");
  errBox.hidden = true;

  const total = state.projectsList.length;
  const active = state.projectsList.find((p) => p.project_id === state.activeProjectId);
  el("clear-modal-status").textContent = total
    ? `目前本機共有 ${total} 筆歷史專案${active ? `；已選中「${active.title}」` : "；尚未選中特定專案"}。`
    : "目前本機尚無任何歷史專案可清除。";

  el("btn-delete-current-project").disabled = !active;
  el("btn-delete-all-projects").disabled = total === 0;
  el("btn-delete-all-projects").textContent = total ? `清除全部歷史專案（共 ${total} 筆）` : "清除全部歷史專案";
  modal.hidden = false;
}

function initClearProjectsUI() {
  const closeModal = () => { el("clear-projects-modal").hidden = true; };
  el("btn-clear-projects").addEventListener("click", openClearProjectsModal);
  el("btn-clear-modal-close").addEventListener("click", closeModal);
  el("btn-clear-modal-cancel").addEventListener("click", closeModal);

  el("btn-delete-current-project").addEventListener("click", async () => {
    if (!state.activeProjectId) return;
    const errBox = el("clear-modal-error");
    errBox.hidden = true;
    const targetId = state.activeProjectId;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(targetId)}`, { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) {
        errBox.textContent = data.detail || "刪除專案失敗";
        errBox.hidden = false;
        return;
      }
      resetActiveProjectView();
      await loadProjectsList();
      closeModal();
    } catch (err) {
      errBox.textContent = `刪除失敗：${err}`;
      errBox.hidden = false;
    }
  });

  el("btn-delete-all-projects").addEventListener("click", async () => {
    const errBox = el("clear-modal-error");
    errBox.hidden = true;
    try {
      const res = await fetch("/api/projects", { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) {
        errBox.textContent = data.detail || "清除全部歷史專案失敗";
        errBox.hidden = false;
        return;
      }
      if (state.activeProjectId && (data.deleted || []).includes(state.activeProjectId)) {
        resetActiveProjectView();
      }
      await loadProjectsList(state.activeProjectId);
      closeModal();
    } catch (err) {
      errBox.textContent = `清除失敗：${err}`;
      errBox.hidden = false;
    }
  });
}

function initCrossTabSync() {
  const handleSync = (projectId) => {
    if (projectId && projectId === state.activeProjectId) {
      loadProjectDetail(state.activeProjectId);
    }
  };
  if (typeof BroadcastChannel !== "undefined") {
    const ch = new BroadcastChannel("workbench_sync");
    ch.onmessage = (event) => {
      if (event.data && event.data.type === "slides_updated") {
        handleSync(event.data.projectId);
      }
    };
  }
  window.addEventListener("storage", (e) => {
    if (e.key === "workbench_slides_sync" && e.newValue) {
      try {
        const parsed = JSON.parse(e.newValue);
        handleSync(parsed.projectId);
      } catch (_) {
        // 忽略無效 JSON
      }
    }
  });
}
