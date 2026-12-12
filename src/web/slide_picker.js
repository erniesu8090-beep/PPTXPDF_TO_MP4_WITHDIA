const el = (id) => document.getElementById(id);

const picker = {
  projectId: new URLSearchParams(window.location.search).get("project_id") || "",
  slides: [],
  patches: {},
  dragIndex: null,
  editingSlideId: null,
  selectedPatchId: null,
  tool: "draw",
  pickedBgColor: "#FAF7F2",
  img: null,
  dragMode: null,
  dragStart: null,
  dragCurrent: null,
  dragOrigRect: null,
  hideGuides: false,
};

function applyTheme(theme) {
  const mode = theme === "paper" ? "paper" : "forest";
  document.documentElement.dataset.theme = mode;
  localStorage.setItem("workbench_theme", mode);
  const label = el("theme-toggle-label");
  if (label) label.textContent = mode === "forest" ? "切換暖米白" : "切換深森林";
}

function initTheme() {
  applyTheme(localStorage.getItem("workbench_theme") || "forest");
  el("btn-toggle-theme").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "forest" ? "paper" : "forest";
    applyTheme(next);
  });
}

function showError(msg) {
  const box = el("picker-error");
  if (!msg) {
    box.hidden = true;
    box.textContent = "";
    return;
  }
  box.textContent = msg;
  box.hidden = false;
}

function notifyMainWindow() {
  if (typeof BroadcastChannel !== "undefined") {
    const ch = new BroadcastChannel("workbench_sync");
    ch.postMessage({ type: "slides_updated", projectId: picker.projectId });
    ch.close();
  }
  try {
    localStorage.setItem(
      "workbench_slides_sync",
      JSON.stringify({ projectId: picker.projectId, ts: Date.now() })
    );
  } catch (_) {
    // 忽略 storage 寫入限制
  }
}

function renderPickerGrid() {
  const grid = el("picker-grid");
  grid.innerHTML = "";
  const keptCount = picker.slides.filter((s) => !s.excluded).length;
  el("picker-summary").textContent = picker.slides.length
    ? `保留 ${keptCount} / 共 ${picker.slides.length} 頁`
    : "尚未拆頁";

  let displayNum = 0;
  picker.slides.forEach((slide, idx) => {
    if (!slide.excluded) displayNum += 1;
    const pCount = (picker.patches[slide.slide_id] || []).length;
    const card = document.createElement("div");
    card.className = `picker-card${slide.excluded ? " excluded" : ""}`;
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
    const rawUrl = `/api/projects/${encodeURIComponent(picker.projectId)}/slides/${encodeURIComponent(slide.slide_id)}/image?kind=raw`;

    card.innerHTML = `
      <div class="slide-card-head">
        ${badge}
        <span class="helper-text">第${slide.batch_num}批 P.${slide.orig_page}</span>
      </div>
      <img class="picker-img" src="${rawUrl}" alt="${slide.slide_id}" loading="lazy" data-toggle-excl="${idx}" title="點擊圖片可快速剔除或救回" />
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

    card.addEventListener("dragstart", () => { picker.dragIndex = idx; });
    card.addEventListener("dragover", (e) => { e.preventDefault(); card.classList.add("drag-over"); });
    card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
    card.addEventListener("drop", (e) => {
      e.preventDefault();
      card.classList.remove("drag-over");
      if (picker.dragIndex === null || picker.dragIndex === idx) return;
      const [moved] = picker.slides.splice(picker.dragIndex, 1);
      picker.slides.splice(idx, 0, moved);
      picker.dragIndex = null;
      renderPickerGrid();
    });

    grid.appendChild(card);
  });

  grid.querySelectorAll("[data-move-left]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.moveLeft);
      if (i <= 0) return;
      [picker.slides[i - 1], picker.slides[i]] = [picker.slides[i], picker.slides[i - 1]];
      renderPickerGrid();
    });
  });

  grid.querySelectorAll("[data-move-right]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const i = Number(btn.dataset.moveRight);
      if (i >= picker.slides.length - 1) return;
      [picker.slides[i + 1], picker.slides[i]] = [picker.slides[i], picker.slides[i + 1]];
      renderPickerGrid();
    });
  });

  grid.querySelectorAll("[data-toggle-excl]").forEach((node) => {
    node.addEventListener("click", () => {
      const i = Number(node.dataset.toggleExcl);
      picker.slides[i].excluded = !picker.slides[i].excluded;
      renderPickerGrid();
    });
  });

  grid.querySelectorAll("[data-edit-patch]").forEach((btn) => {
    btn.addEventListener("click", () => openPatchModal(btn.dataset.editPatch));
  });
}

async function savePickerChanges() {
  if (!picker.projectId) return;
  showError("");
  const btn = el("btn-picker-save");
  const msg = el("picker-sync-msg");
  btn.disabled = true;
  msg.textContent = "儲存中…";
  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(picker.projectId)}/slides`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slides: picker.slides, patches: picker.patches }),
    });
    const data = await res.json();
    if (!res.ok) {
      showError(data.detail || "儲存失敗");
      msg.textContent = "";
      return;
    }
    notifyMainWindow();
    msg.textContent = "已儲存並同步回主頁";
  } catch (err) {
    showError(`儲存發生錯誤：${err}`);
    msg.textContent = "";
  } finally {
    btn.disabled = false;
  }
}

// --- Canvas 錯字補丁編輯器 ---

function rgbToHex(r, g, b) {
  return "#" + [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("").toUpperCase();
}

function getCurrentPatches() {
  if (!picker.editingSlideId) return [];
  if (!picker.patches[picker.editingSlideId]) picker.patches[picker.editingSlideId] = [];
  return picker.patches[picker.editingSlideId];
}

function setPatchTool(mode) {
  picker.tool = mode;
  el("tool-draw-box").className = `btn btn-sm ${mode === "draw" ? "btn-primary" : "btn-secondary"}`;
  el("tool-eyedropper").className = `btn btn-sm ${mode === "eyedropper" ? "btn-primary" : "btn-secondary"}`;
  el("patch-canvas").style.cursor = mode === "eyedropper" ? "cell" : "crosshair";
}

function drawPatchCanvas() {
  const canvas = el("patch-canvas");
  if (!canvas || !picker.img) return;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(picker.img, 0, 0, canvas.width, canvas.height);

  for (const p of getCurrentPatches()) {
    const x = p.x * canvas.width;
    const y = p.y * canvas.height;
    const w = p.w * canvas.width;
    const h = p.h * canvas.height;

    ctx.fillStyle = p.bg_color || "#FAF7F2";
    ctx.fillRect(x, y, w, h);

    const fontPx = Math.max(12, Math.round((p.font_size_ratio || 0.032) * canvas.height));
    const fontFamily = p.font_family || "Microsoft JhengHei";
    ctx.font = `${p.font_weight === "bold" ? "700" : "400"} ${fontPx}px "${fontFamily}", "Microsoft JhengHei", sans-serif`;
    ctx.fillStyle = p.text_color || "#1E2022";
    ctx.textBaseline = "middle";
    const align = p.align || "left";
    ctx.textAlign = align;
    const tx = align === "center" ? x + w / 2 : align === "right" ? x + w - 4 : x + 4;
    const lines = String(p.text || "").split(/\r?\n/);
    const lineH = fontPx * 1.2;
    const startY = y + h / 2 - ((lines.length - 1) * lineH) / 2;
    lines.forEach((line, i) => ctx.fillText(line, tx, startY + i * lineH));

    if (!picker.hideGuides) {
      const isSel = p.id === picker.selectedPatchId;
      ctx.save();
      ctx.setLineDash(isSel ? [] : [4, 4]);
      ctx.strokeStyle = isSel ? "#2E6F40" : "rgba(30, 32, 34, 0.35)";
      ctx.lineWidth = isSel ? 2 : 1;
      ctx.strokeRect(x, y, w, h);
      ctx.restore();
      if (isSel) {
        const hs = 9;
        ctx.fillStyle = "#2E6F40";
        ctx.fillRect(x + w - hs, y + h - hs, hs, hs);
      }
    }
  }

  if (picker.dragMode === "draw" && picker.dragStart && picker.dragCurrent) {
    const x = Math.min(picker.dragStart.x, picker.dragCurrent.x) * canvas.width;
    const y = Math.min(picker.dragStart.y, picker.dragCurrent.y) * canvas.height;
    const w = Math.abs(picker.dragCurrent.x - picker.dragStart.x) * canvas.width;
    const h = Math.abs(picker.dragCurrent.y - picker.dragStart.y) * canvas.height;
    ctx.strokeStyle = "#2E6F40";
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);
  }
}

function renderPatchSidebar() {
  const list = el("patch-items");
  const form = el("patch-editor-form");
  const patches = getCurrentPatches();
  list.innerHTML = "";
  if (!patches.length) {
    list.innerHTML = `<p class="helper-text">尚未建立補丁。請在左側圖面按住拖曳拉出遮罩方塊。</p>`;
    form.hidden = true;
    return;
  }

  patches.forEach((p, i) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `patch-item-btn${p.id === picker.selectedPatchId ? " active" : ""}`;
    btn.textContent = `#${i + 1} ${p.text ? p.text.slice(0, 16) : "（純遮罩）"}`;
    btn.addEventListener("click", () => {
      picker.selectedPatchId = p.id;
      renderPatchSidebar();
      drawPatchCanvas();
    });
    list.appendChild(btn);
  });

  const active = patches.find((p) => p.id === picker.selectedPatchId);
  if (!active) {
    form.hidden = true;
    return;
  }
  form.hidden = false;
  el("patch-text").value = active.text || "";
  el("patch-bg-color").value = active.bg_color || "#FAF7F2";
  el("patch-text-color").value = active.text_color || "#1E2022";
  el("patch-font-family").value = active.font_family || "Microsoft JhengHei";
  el("patch-font-size").value = String(active.font_size_ratio || 0.032);
  el("patch-align").value = active.align || "left";
  el("patch-bold").checked = active.font_weight === "bold";
}

function openPatchModal(slideId) {
  picker.editingSlideId = slideId;
  const patches = getCurrentPatches();
  picker.selectedPatchId = patches.length ? patches[0].id : null;
  el("patch-modal-title").textContent = `錯字補丁編輯：${slideId}`;
  el("picked-color-preview").style.background = picker.pickedBgColor;
  setPatchTool("draw");
  el("patch-modal").hidden = false;

  const img = new Image();
  img.crossOrigin = "anonymous";
  img.onload = () => {
    picker.img = img;
    const canvas = el("patch-canvas");
    const maxW = 920;
    const scale = Math.min(1, maxW / img.naturalWidth);
    canvas.width = Math.round(img.naturalWidth * scale);
    canvas.height = Math.round(img.naturalHeight * scale);
    renderPatchSidebar();
    drawPatchCanvas();
  };
  img.src = `/api/projects/${encodeURIComponent(picker.projectId)}/slides/${encodeURIComponent(slideId)}/image?kind=raw`;
}

function bindPatchEditorEvents() {
  const canvas = el("patch-canvas");
  const getNormPos = (e) => {
    const rect = canvas.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
    };
  };

  const hitTestPatch = (pos) => {
    const patches = getCurrentPatches();
    const handleW = 14 / (canvas.width || 900);
    const handleH = 14 / (canvas.height || 500);
    for (let i = patches.length - 1; i >= 0; i -= 1) {
      const p = patches[i];
      if (pos.x >= p.x + p.w - handleW && pos.x <= p.x + p.w + 0.005 && pos.y >= p.y + p.h - handleH && pos.y <= p.y + p.h + 0.005) {
        return { patch: p, mode: "resize" };
      }
      if (pos.x >= p.x && pos.x <= p.x + p.w && pos.y >= p.y && pos.y <= p.y + p.h) {
        return { patch: p, mode: "move" };
      }
    }
    return null;
  };

  canvas.addEventListener("mousedown", (e) => {
    if (!picker.img) return;
    const pos = getNormPos(e);
    if (picker.tool === "eyedropper") {
      const ctx = canvas.getContext("2d");
      const px = Math.min(canvas.width - 1, Math.max(0, Math.floor(pos.x * canvas.width)));
      const py = Math.min(canvas.height - 1, Math.max(0, Math.floor(pos.y * canvas.height)));
      const [r, g, b] = ctx.getImageData(px, py, 1, 1).data;
      picker.pickedBgColor = rgbToHex(r, g, b);
      el("picked-color-preview").style.background = picker.pickedBgColor;
      const active = getCurrentPatches().find((p) => p.id === picker.selectedPatchId);
      if (active) {
        active.bg_color = picker.pickedBgColor;
        el("patch-bg-color").value = picker.pickedBgColor;
        drawPatchCanvas();
      }
      setPatchTool("draw");
      return;
    }

    const hit = hitTestPatch(pos);
    if (hit) {
      picker.selectedPatchId = hit.patch.id;
      picker.dragMode = hit.mode;
      picker.dragStart = pos;
      picker.dragOrigRect = { x: hit.patch.x, y: hit.patch.y, w: hit.patch.w, h: hit.patch.h };
      renderPatchSidebar();
      drawPatchCanvas();
      return;
    }
    picker.dragMode = "draw";
    picker.dragStart = pos;
    picker.dragCurrent = pos;
  });

  canvas.addEventListener("mousemove", (e) => {
    if (!picker.dragMode || !picker.dragStart) return;
    const pos = getNormPos(e);
    const active = getCurrentPatches().find((p) => p.id === picker.selectedPatchId);
    if (picker.dragMode === "move" && active && picker.dragOrigRect) {
      const dx = pos.x - picker.dragStart.x;
      const dy = pos.y - picker.dragStart.y;
      active.x = Math.max(0, Math.min(1 - active.w, picker.dragOrigRect.x + dx));
      active.y = Math.max(0, Math.min(1 - active.h, picker.dragOrigRect.y + dy));
      drawPatchCanvas();
      return;
    }
    if (picker.dragMode === "resize" && active && picker.dragOrigRect) {
      active.w = Math.max(0.015, Math.min(1 - active.x, picker.dragOrigRect.w + (pos.x - picker.dragStart.x)));
      active.h = Math.max(0.015, Math.min(1 - active.y, picker.dragOrigRect.h + (pos.y - picker.dragStart.y)));
      drawPatchCanvas();
      return;
    }
    picker.dragCurrent = pos;
    drawPatchCanvas();
  });

  canvas.addEventListener("mouseup", (e) => {
    if (!picker.dragMode || !picker.dragStart) return;
    const mode = picker.dragMode;
    const end = getNormPos(e);
    const start = picker.dragStart;
    picker.dragMode = null;
    picker.dragStart = null;
    picker.dragCurrent = null;
    picker.dragOrigRect = null;

    if (mode === "move" || mode === "resize") {
      drawPatchCanvas();
      return;
    }
    const w = Math.abs(end.x - start.x);
    const h = Math.abs(end.y - start.y);
    if (w >= 0.01 && h >= 0.01) {
      const newPatch = {
        id: `p_${Date.now().toString(36)}`,
        x: Math.min(start.x, end.x),
        y: Math.min(start.y, end.y),
        w,
        h,
        bg_color: picker.pickedBgColor,
        text: "",
        text_color: "#1E2022",
        font_family: "Microsoft JhengHei",
        font_size_ratio: 0.032,
        font_weight: "normal",
        align: "left",
      };
      getCurrentPatches().push(newPatch);
      picker.selectedPatchId = newPatch.id;
      renderPatchSidebar();
    } else {
      picker.selectedPatchId = null;
      renderPatchSidebar();
    }
    drawPatchCanvas();
  });

  const syncActiveField = () => {
    const active = getCurrentPatches().find((p) => p.id === picker.selectedPatchId);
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
    picker.hideGuides = el("toggle-hide-guides").checked;
    drawPatchCanvas();
  });

  el("btn-patch-delete").addEventListener("click", () => {
    const arr = getCurrentPatches();
    const idx = arr.findIndex((p) => p.id === picker.selectedPatchId);
    if (idx >= 0) arr.splice(idx, 1);
    picker.selectedPatchId = null;
    renderPatchSidebar();
    drawPatchCanvas();
  });

  el("tool-draw-box").addEventListener("click", () => setPatchTool("draw"));
  el("tool-eyedropper").addEventListener("click", () => setPatchTool("eyedropper"));
  el("btn-patch-close").addEventListener("click", () => { el("patch-modal").hidden = true; });
  el("btn-patch-save").addEventListener("click", async () => {
    el("patch-modal").hidden = true;
    renderPickerGrid();
    await savePickerChanges();
  });
}

async function init() {
  initTheme();
  bindPatchEditorEvents();

  document.querySelectorAll("[data-cols]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-cols]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const cols = btn.dataset.cols;
      const grid = el("picker-grid");
      grid.className = `picker-grid cols-${cols}`;
    });
  });

  el("picker-dedup-threshold").addEventListener("input", () => {
    const threshold = Number(el("picker-dedup-threshold").value || 16);
    el("picker-dedup-val").textContent = String(threshold);
    for (const s of picker.slides) {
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
    renderPickerGrid();
  });

  el("btn-picker-save").addEventListener("click", savePickerChanges);
  el("btn-picker-close").addEventListener("click", () => window.close());

  if (!picker.projectId) {
    showError("網址缺少 project_id 參數，請從主頁檢查點 1 點擊「另開大視窗挑頁」開啟。");
    el("picker-project-title").textContent = "未指定專案";
    return;
  }

  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(picker.projectId)}`);
    if (!res.ok) {
      showError("找不到指定專案，請確認該專案是否已被清除。");
      el("picker-project-title").textContent = "找不到專案";
      return;
    }
    const data = await res.json();
    const project = data.project;
    el("picker-project-title").textContent = project.title || picker.projectId;
    picker.slides = (project.slides || []).map((s) => ({ ...s }));
    picker.patches = JSON.parse(JSON.stringify(project.patches || {}));
    renderPickerGrid();
  } catch (err) {
    showError(`載入專案失敗：${err}`);
  }
}

init();
