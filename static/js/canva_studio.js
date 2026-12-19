/**
 * Inviteora Canva-Style Design Studio Engine (Fabric.js 5.3.1)
 */
(function () {
  "use strict";

  const CUSTOM_KEYS = [
    "id", "ocrRegionId", "coverPatchId",
    "layerName", "layerRole", "locked", "isFrame", "frameShape", "isVector",
    "isBackgroundArt", "isFlattenedOriginal", "cleanBackgroundApplied", "isTextCoverPatch", "isBackgroundTexture",
    "isBorderFrame", "isDecorativeElement", "isProceduralFrame", "frameStyleConfig",
    "isFramedPhoto", "framePhotoMeta", "curveRadius", "maskShape",
    "cropZoom", "cropOffsetX", "cropOffsetY", "needsReview", "ocrConfidence",
    "selectable", "evented", "lockMovementX", "lockMovementY"
  ];

  // Canva-style crisp selection handles
  fabric.Object.prototype.set({
    borderColor: "#7c3aed",
    cornerColor: "#ffffff",
    cornerStrokeColor: "#7c3aed",
    cornerStyle: "circle",
    cornerSize: 10,
    transparentCorners: false,
    borderScaleFactor: 1.5,
    padding: 4,
  });

  const bootEl = document.getElementById("studio-boot-data");
  if (!bootEl || typeof fabric === "undefined") return;
  const BOOT = JSON.parse(bootEl.textContent);

  const csrfToken = document.querySelector('[name="csrfmiddlewaretoken"]')?.value || "";

  let designId = BOOT.design_id || null;
  let docWidth = Math.max(120, Number(BOOT.width) || 500);
  let docHeight = Math.max(120, Number(BOOT.height) || 700);
  let sizePreset = BOOT.size_preset || "Wedding Invitation Portrait";
  let shareUrl = BOOT.share_url || "";
  let currentZoom = 1;
  let isPanningMode = false;
  let spacePressed = false;
  let clipboardObj = null;
  let pasteCount = 0;
  let dragPayload = null;
  let templateLoadSeq = 0;

  // Multi-page state
  let pages = [];
  let activePageIdx = 0;

  // Undo/Redo & Smart Resize state
  let historyStack = [];
  let historyIdx = -1;
  let restoringHistory = false;
  let dirtyTimer = null;
  let activeGuides = [];
  let toastTimer = null;
  let resizeMode = "scale";
  let originalDesignSnapshot = null;
  let resizeAnchorSnapshot = null;
  let isResizingCanvas = false;
  let resizePreviewCanvas = null;
  let resizePreviewSeq = 0;

  // Initialize Fabric Canvas
  const canvas = new fabric.Canvas("canva-canvas", {
    width: docWidth,
    height: docHeight,
    backgroundColor: "#fbf6ee",
    preserveObjectStacking: true,
    selection: true,
    stopContextMenu: true,
    fireRightClick: true,
  });

  const stageEl = document.getElementById("cs-canvas-stage");
  if (stageEl) stageEl.__fabricCanvas = canvas;
  const viewportEl = document.getElementById("cs-canvas-viewport");
  const saveStatusEl = document.getElementById("cs-save-status");
  const projectInput = document.getElementById("cs-project-name");
  const loadingEl = document.getElementById("cs-canvas-loading");
  const loadingTextEl = document.getElementById("cs-loading-text");
  const toastEl = document.getElementById("cs-toast");
  const tplErrorEl = document.getElementById("cs-template-error");
  const tplErrorTitleEl = document.getElementById("cs-template-error-title");
  const tplErrorMsgEl = document.getElementById("cs-template-error-msg");
  const tplErrorMetaEl = document.getElementById("cs-template-error-meta");
  const tplErrorAdminLinkEl = document.getElementById("cs-err-admin-link");

  document.getElementById("cs-err-browse-templates")?.addEventListener("click", () => {
    const tabBtn = document.querySelector('.cs-rail-btn[data-rail="templates"]');
    tabBtn?.click();
  });

  function setStatus(text) {
    if (saveStatusEl) saveStatusEl.textContent = text;
  }

  function showLoading(msg) {
    if (loadingTextEl) loadingTextEl.textContent = msg || "Loading design...";
    if (loadingEl) loadingEl.hidden = false;
  }

  function hideLoading() {
    if (loadingEl) loadingEl.hidden = true;
  }

  function showTemplateError(title, msg, cfg) {
    if (!tplErrorEl) {
      showToast(msg || title, true, 6000);
      return;
    }
    if (tplErrorTitleEl) tplErrorTitleEl.textContent = title || "Template could not be loaded";
    if (tplErrorMsgEl) {
      tplErrorMsgEl.textContent =
        msg || "This template has no valid editable Design JSON (canvas_json).";
    }
    if (tplErrorMetaEl) {
      const parts = [];
      if (cfg?.title) parts.push(`Template: ${cfg.title}`);
      if (cfg?.id) parts.push(`ID: ${cfg.id}`);
      if (cfg?.slug) parts.push(`Slug: ${cfg.slug}`);
      if (cfg?.canvas_width && cfg?.canvas_height) {
        parts.push(`Canvas: ${cfg.canvas_width}x${cfg.canvas_height}`);
      }
      tplErrorMetaEl.textContent = parts.join(" | ");
      tplErrorMetaEl.hidden = parts.length === 0;
    }
    if (tplErrorAdminLinkEl) {
      if (BOOT.is_staff && cfg?.id) {
        tplErrorAdminLinkEl.href = `/admin/studio/invitationtemplate/${cfg.id}/change/`;
        tplErrorAdminLinkEl.hidden = false;
      } else {
        tplErrorAdminLinkEl.hidden = true;
      }
    }
    tplErrorEl.hidden = false;
  }

  function hideTemplateError() {
    if (tplErrorEl) tplErrorEl.hidden = true;
  }

  function hasValidDesignJson(cfg) {
    const rawJson = cfg?.canvas_json;
    if (!rawJson || typeof rawJson !== "object") return false;
    if (Array.isArray(rawJson.objects) && rawJson.objects.length > 0) return true;
    if (
      Array.isArray(rawJson.pages) &&
      rawJson.pages.some((p) =>
        (Array.isArray(p?.objects) && p.objects.length > 0) ||
        (Array.isArray(p?.canvas_json?.objects) && p.canvas_json.objects.length > 0)
      )
    ) {
      return true;
    }
    return false;
  }

  function hasValidProceduralDefaults(cfg) {
    const defs = cfg?.defaults;
    return Boolean(defs && typeof defs === "object" && Object.keys(defs).length > 0);
  }

  function normalizeAssetUrl(u) {
    if (!u || typeof u !== "string") return u;
    const trimmed = u.trim();
    if (
      !trimmed ||
      trimmed.startsWith("/") ||
      trimmed.startsWith("http://") ||
      trimmed.startsWith("https://") ||
      trimmed.startsWith("data:") ||
      trimmed.startsWith("blob:")
    ) {
      return trimmed;
    }
    if (trimmed.startsWith("media/") || trimmed.startsWith("static/")) {
      return `/${trimmed}`;
    }
    return `/media/${trimmed.replace(/^\/+/, "")}`;
  }

  function showToast(msg, isError = false, duration = 3800) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.classList.toggle("error", Boolean(isError));
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.hidden = true; }, duration);
  }

  function svgToDataUrl(svgStr) {
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svgStr);
  }

  async function ensureFontsLoaded(fontSpecs) {
    if (!document.fonts || !document.fonts.load) return;
    const seen = new Set();
    const tasks = [];
    (fontSpecs || []).forEach((spec) => {
      const fam = typeof spec === "string" ? spec : spec?.family;
      if (!fam || fam === "sans-serif" || fam === "serif" || fam === "Georgia") return;
      const w = (typeof spec === "object" && spec?.weight) ? String(spec.weight) : "400";
      const st = (typeof spec === "object" && spec?.style) ? String(spec.style) : "normal";
      const key = `${st}|${w}|${fam}`;
      if (seen.has(key)) return;
      seen.add(key);
      tasks.push(document.fonts.load(`${st} ${w} 24px "${fam}"`).catch(() => null));
      if (w !== "700") {
        tasks.push(document.fonts.load(`${st} 700 24px "${fam}"`).catch(() => null));
      }
    });
    const timeout = new Promise((res) => setTimeout(res, 2500));
    await Promise.race([Promise.all(tasks).then(() => document.fonts.ready), timeout]);
    seen.forEach((key) => {
      const fam = key.split("|")[2];
      if (fabric.charWidthsCache && fabric.charWidthsCache[fam]) {
        delete fabric.charWidthsCache[fam];
      }
    });
  }

  function collectFontsFromJson(jsonData) {
    const fonts = [];
    const walk = (objs) => {
      if (!Array.isArray(objs)) return;
      objs.forEach((o) => {
        if (o?.fontFamily) {
          fonts.push({ family: o.fontFamily, weight: o.fontWeight || "400", style: o.fontStyle || "normal" });
        }
        if (Array.isArray(o?.objects)) walk(o.objects);
      });
    };
    walk(jsonData?.objects);
    return fonts;
  }

  function refreshAllTextDimensions() {
    const walk = (objs) => {
      (objs || []).forEach((o) => {
        if (o && (o.type === "i-text" || o.type === "textbox" || o.type === "text")) {
          if (typeof o.initDimensions === "function") o.initDimensions();
          o.setCoords();
        }
        if (o?.getObjects) walk(o.getObjects());
      });
    };
    walk(canvas.getObjects());
  }

  function loadImageAsync(url, useCors = true) {
    return new Promise((resolve, reject) => {
      if (!url) {
        reject(new Error("Missing image URL"));
        return;
      }
      const opts = useCors && !url.startsWith("data:") ? { crossOrigin: "anonymous" } : {};
      fabric.Image.fromURL(
        url,
        (img, isError) => {
          if (!img || isError || !img.width || !img.height) {
            if (useCors && !url.startsWith("data:")) {
              fabric.Image.fromURL(url, (img2, isErr2) => {
                if (!img2 || isErr2 || !img2.width) reject(new Error(`Failed to load image: ${url}`));
                else resolve(img2);
              });
            } else {
              reject(new Error(`Failed to load image: ${url.slice(0, 64)}`));
            }
          } else {
            resolve(img);
          }
        },
        opts
      );
    });
  }

  function addObjectWithLayer(obj, name) {
    if (!obj.layerName) obj.layerName = name || "Layer";
    canvas.add(obj);
    canvas.setActiveObject(obj);
    canvas.requestRenderAll();
    pushHistory();
    renderLayers();
    updateInspector();
  }

  // =========================================================================
  // SMART ALIGNMENT GUIDES & SNAPPING
  // =========================================================================
  canvas.on("object:moving", (e) => {
    const obj = e.target;
    if (!obj) return;
    activeGuides = [];
    const thresh = 6;
    const center = obj.getCenterPoint();
    const cw = docWidth / 2;
    const ch = docHeight / 2;

    if (Math.abs(center.x - cw) < thresh) {
      obj.setPositionByOrigin(new fabric.Point(cw, center.y), "center", "center");
      activeGuides.push({ x1: cw, y1: 0, x2: cw, y2: docHeight });
    }
    const newCenter = obj.getCenterPoint();
    if (Math.abs(newCenter.y - ch) < thresh) {
      obj.setPositionByOrigin(new fabric.Point(newCenter.x, ch), "center", "center");
      activeGuides.push({ x1: 0, y1: ch, x2: docWidth, y2: ch });
    }
  });

  canvas.on("mouse:up", () => {
    if (activeGuides.length) {
      activeGuides = [];
      canvas.requestRenderAll();
    }
  });

  canvas.on("after:render", () => {
    if (!activeGuides.length) return;
    const ctx = canvas.getContext();
    ctx.save();
    ctx.strokeStyle = "#d946ef";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    activeGuides.forEach((g) => {
      ctx.beginPath();
      ctx.moveTo(g.x1, g.y1);
      ctx.lineTo(g.x2, g.y2);
      ctx.stroke();
    });
    ctx.restore();
  });

  // =========================================================================
  // UNDO / REDO HISTORY (WITH CANVAS DIMENSIONS & MULTI-PAGE STATE)
  // =========================================================================
  let historyRestoreSeq = 0;

  function deepCloneJson(val) {
    return val ? JSON.parse(JSON.stringify(val)) : val;
  }

  function exportCleanCanvasJson() {
    const raw = canvas.toJSON(CUSTOM_KEYS);
    if (Array.isArray(raw.objects)) {
      raw.objects = raw.objects.filter((o) => !o?.isOcrOverlay);
    }
    return raw;
  }

  function buildCurrentPagesSnapshot(currentCanvasJson) {
    const cjson = currentCanvasJson || exportCleanCanvasJson();
    const bgVal = canvas.backgroundColor && typeof canvas.backgroundColor.toObject === "function"
      ? canvas.backgroundColor.toObject()
      : (typeof canvas.backgroundColor === "string" ? canvas.backgroundColor : "#fbf6ee");
    const bgStr = typeof bgVal === "string" ? bgVal : "#fbf6ee";
    if (!Array.isArray(pages) || !pages.length) {
      return [{ page_number: 1, name: "Page 1", background_color: bgStr, canvas_json: cjson }];
    }
    return pages.map((p, idx) => {
      if (idx === activePageIdx) {
        return { ...deepCloneJson(p), background_color: bgStr, canvas_json: cjson };
      }
      return deepCloneJson(p);
    });
  }

  function captureResizeAnchor(snapshot) {
    if (snapshot) {
      resizeAnchorSnapshot = deepCloneJson(snapshot);
      return;
    }
    const cjson = canvas.toJSON(CUSTOM_KEYS);
    resizeAnchorSnapshot = {
      width: docWidth,
      height: docHeight,
      sizePreset,
      activePageIdx,
      pages: buildCurrentPagesSnapshot(cjson),
    };
  }

  function captureOriginalDesignSnapshot(force = false) {
    if (originalDesignSnapshot && !force) return;
    const cjson = canvas.toJSON(CUSTOM_KEYS);
    originalDesignSnapshot = {
      width: docWidth,
      height: docHeight,
      sizePreset,
      activePageIdx,
      pages: buildCurrentPagesSnapshot(cjson),
    };
  }

  function updateHistoryButtons() {
    const u = document.getElementById("cs-btn-undo");
    const r = document.getElementById("cs-btn-redo");
    if (u) u.disabled = historyIdx <= 0;
    if (r) r.disabled = historyIdx >= historyStack.length - 1;
  }

  function pushHistory(isInitial = false, opts = {}) {
    if (restoringHistory || isResizingCanvas) return;
    const cjson = exportCleanCanvasJson();
    const isResizeStep = Boolean(opts && opts.isResizeStep);
    const entry = {
      width: docWidth,
      height: docHeight,
      sizePreset,
      activePageIdx,
      isResizeStep,
      canvas: cjson,
      pages: buildCurrentPagesSnapshot(cjson),
    };
    const snap = JSON.stringify(entry);
    if (historyStack[historyIdx] === snap) return;
    historyStack = historyStack.slice(0, historyIdx + 1);
    historyStack.push(snap);
    if (historyStack.length > 40) historyStack.shift();
    historyIdx = historyStack.length - 1;
    if (!isResizeStep) {
      captureResizeAnchor({
        width: docWidth,
        height: docHeight,
        sizePreset,
        activePageIdx,
        pages: entry.pages,
      });
    }
    updateHistoryButtons();
    if (!isInitial) markUnsaved();
  }

  function restoreHistory(idx) {
    if (idx < 0 || idx >= historyStack.length) return;
    const seq = ++historyRestoreSeq;
    restoringHistory = true;
    historyIdx = idx;
    const parsed = JSON.parse(historyStack[idx]);
    const canvasData = parsed.canvas || parsed;
    const targetW = Math.max(120, Math.min(4000, Number(parsed.width) || docWidth));
    const targetH = Math.max(120, Math.min(4000, Number(parsed.height) || docHeight));
    const targetPreset = parsed.sizePreset || sizePreset;

    syncDimensionUI(targetW, targetH, targetPreset);
    if (Array.isArray(parsed.pages) && parsed.pages.length) {
      pages = deepCloneJson(parsed.pages);
      activePageIdx = Math.max(0, Math.min(pages.length - 1, Number(parsed.activePageIdx) || 0));
    }

    canvas.discardActiveObject();
    canvas.loadFromJSON(canvasData, () => {
      if (seq !== historyRestoreSeq) return;
      canvas.getObjects().forEach((o) => {
        if (o.locked) o.set({ selectable: false, evented: false });
      });
      refreshAllTextDimensions();
      fitZoom();
      canvas.requestRenderAll();
      restoringHistory = false;
      // Restore resizeAnchorSnapshot from the nearest non-resize entry at or before idx
      let anchorEntry = parsed;
      for (let k = idx; k >= 0; k--) {
        try {
          const candidate = JSON.parse(historyStack[k]);
          if (!candidate.isResizeStep || k === 0) {
            anchorEntry = candidate;
            break;
          }
        } catch {}
      }
      captureResizeAnchor({
        width: clampDim(anchorEntry.width, docWidth),
        height: clampDim(anchorEntry.height, docHeight),
        sizePreset: anchorEntry.sizePreset || sizePreset,
        activePageIdx: Math.max(0, Number(anchorEntry.activePageIdx) || 0),
        pages: Array.isArray(anchorEntry.pages) && anchorEntry.pages.length
          ? anchorEntry.pages
          : buildCurrentPagesSnapshot(),
      });
      updateHistoryButtons();
      renderPageTabs();
      renderLayers();
      updateInspector();
      markUnsaved();
    });
  }

  canvas.on("object:modified", () => {
    pushHistory();
    renderLayers();
    updateInspector();
  });
  canvas.on("text:editing:exited", () => {
    pushHistory();
    renderLayers();
    updateInspector();
  });
  canvas.on("object:added", () => {
    if (!restoringHistory && !isResizingCanvas) renderLayers();
  });
  canvas.on("object:removed", () => {
    if (!restoringHistory && !isResizingCanvas) renderLayers();
  });
  canvas.on("selection:created", () => { renderLayers(); updateInspector(); });
  canvas.on("selection:updated", () => { renderLayers(); updateInspector(); });
  canvas.on("selection:cleared", () => { renderLayers(); updateInspector(); });
  canvas.on("mouse:dblclick", (opt) => {
    if (isPanningMode || manualDrawMode) return;
    const t = opt?.target;
    if (t && isTextObj(t) && !t.locked) {
      t.set({ selectable: true, evented: true, editable: true });
      canvas.setActiveObject(t);
      if (typeof t.enterEditing === "function" && !t.isEditing) {
        t.enterEditing();
        if (typeof t.selectAll === "function") t.selectAll();
      }
      canvas.requestRenderAll();
    }
  });

  // =========================================================================
  // ZOOM & PAN (NATIVE FABRIC ZOOM FOR CRISP RENDERING & ZERO CLIPPING)
  // =========================================================================
  function applyZoom(z) {
    currentZoom = Math.max(0.10, Math.min(3, Math.round(z * 100) / 100));
    const dispW = Math.max(1, Math.round(docWidth * currentZoom));
    const dispH = Math.max(1, Math.round(docHeight * currentZoom));
    canvas.setZoom(currentZoom);
    canvas.setDimensions({ width: dispW, height: dispH });
    if (stageEl) {
      stageEl.style.width = `${dispW}px`;
      stageEl.style.height = `${dispH}px`;
      stageEl.style.transform = "";
    }
    canvas.requestRenderAll();
    const lbl = document.getElementById("cs-zoom-label");
    if (lbl) lbl.textContent = `${Math.round(currentZoom * 100)}%`;
  }

  function fitZoom() {
    if (!viewportEl) return;
    const vw = Math.max(200, viewportEl.clientWidth - 64);
    const vh = Math.max(200, viewportEl.clientHeight - 64);
    const z = Math.min(1.25, vw / docWidth, vh / docHeight);
    applyZoom(Math.max(0.10, z));
  }

  async function withExportZoom(fn) {
    const prevZoom = currentZoom;
    canvas.setZoom(1);
    canvas.setDimensions({ width: docWidth, height: docHeight });
    canvas.renderAll();
    try {
      return await fn();
    } finally {
      applyZoom(prevZoom);
    }
  }

  document.getElementById("cs-btn-zoom-in")?.addEventListener("click", () => applyZoom(currentZoom + 0.1));
  document.getElementById("cs-btn-zoom-out")?.addEventListener("click", () => applyZoom(currentZoom - 0.1));
  document.getElementById("cs-btn-zoom-fit")?.addEventListener("click", fitZoom);
  window.addEventListener("resize", fitZoom);

  // Pan workspace
  const panBtn = document.getElementById("cs-btn-pan");
  function setPanMode(on) {
    isPanningMode = on;
    panBtn?.classList.toggle("active", on);
    viewportEl?.classList.toggle("panning", on);
    canvas.selection = !on;
    canvas.forEachObject((o) => { if (!o.locked) o.selectable = !on; });
  }
  panBtn?.addEventListener("click", () => setPanMode(!isPanningMode));

  let panStart = null;
  viewportEl?.addEventListener("mousedown", (e) => {
    if (!isPanningMode && !spacePressed && e.button !== 1) return;
    panStart = { x: e.clientX, y: e.clientY, sl: viewportEl.scrollLeft, st: viewportEl.scrollTop };
    e.preventDefault();
  });
  window.addEventListener("mousemove", (e) => {
    if (!panStart || !viewportEl) return;
    viewportEl.scrollLeft = panStart.sl - (e.clientX - panStart.x);
    viewportEl.scrollTop = panStart.st - (e.clientY - panStart.y);
  });
  window.addEventListener("mouseup", () => { panStart = null; });

  // =========================================================================
  // SMART CANVAS RESIZE ENGINE (PROPORTIONAL, NON-DESTRUCTIVE, TEXT-SAFE)
  // =========================================================================
  function clampDim(val, fallback) {
    return Math.max(120, Math.min(4000, Math.round(Number(val) || fallback)));
  }

  function syncDimensionUI(w, h, presetName) {
    docWidth = clampDim(w, 500);
    docHeight = clampDim(h, 700);
    sizePreset = presetName || `${docWidth} × ${docHeight}`;

    const badge = document.getElementById("cs-size-badge");
    if (badge) badge.innerHTML = `${docWidth}&times;${docHeight}`;
    const cwEl = document.getElementById("cs-custom-w");
    const chEl = document.getElementById("cs-custom-h");
    const mwEl = document.getElementById("cs-modal-w");
    const mhEl = document.getElementById("cs-modal-h");
    if (cwEl) cwEl.value = docWidth;
    if (chEl) chEl.value = docHeight;
    if (mwEl) mwEl.value = docWidth;
    if (mhEl) mhEl.value = docHeight;

    document.querySelectorAll("[data-preset-w]").forEach((btn) => {
      const match = Number(btn.dataset.presetW) === docWidth && Number(btn.dataset.presetH) === docHeight;
      btn.classList.toggle("active", match);
    });
  }

  function syncResizeModeUI(mode) {
    resizeMode = mode === "keep" ? "keep" : "scale";
    document.querySelectorAll('input[name="cs-panel-resize-mode"]').forEach((inp) => {
      inp.checked = inp.value === resizeMode;
      inp.closest(".cs-resize-mode-card")?.classList.toggle("active", inp.checked);
    });
    document.querySelectorAll('input[name="cs-modal-resize-mode"]').forEach((inp) => {
      inp.checked = inp.value === resizeMode;
      inp.closest(".cs-resize-mode-card")?.classList.toggle("active", inp.checked);
    });
  }

  function rectsOverlap(a, b, minGap = 0) {
    if (!a || !b) return false;
    return !(
      a.left + a.width + minGap <= b.left ||
      b.left + b.width + minGap <= a.left ||
      a.top + a.height + minGap <= b.top ||
      b.top + b.height + minGap <= a.top
    );
  }

  function isRectMostlyInside(rect, w, h, tolerance = 8) {
    if (!rect) return true;
    return (
      rect.left >= -tolerance &&
      rect.top >= -tolerance &&
      rect.left + rect.width <= w + tolerance &&
      rect.top + rect.height <= h + tolerance
    );
  }

  function clampObjectToCanvas(obj, canvasW, canvasH, pad = 0) {
    obj.setCoords();
    const rect = obj.getBoundingRect(true, true);
    let dx = 0;
    let dy = 0;
    const maxRight = canvasW - pad;
    const maxBottom = canvasH - pad;
    if (rect.width <= maxRight - pad) {
      if (rect.left < pad) dx = pad - rect.left;
      else if (rect.left + rect.width > maxRight) dx = maxRight - (rect.left + rect.width);
    } else {
      dx = canvasW / 2 - (rect.left + rect.width / 2);
    }
    if (rect.height <= maxBottom - pad) {
      if (rect.top < pad) dy = pad - rect.top;
      else if (rect.top + rect.height > maxBottom) dy = maxBottom - (rect.top + rect.height);
    } else {
      dy = canvasH / 2 - (rect.top + rect.height / 2);
    }
    if (Math.abs(dx) > 0.05 || Math.abs(dy) > 0.05) {
      const c = obj.getCenterPoint();
      obj.setPositionByOrigin(new fabric.Point(c.x + dx, c.y + dy), "center", "center");
      obj.setCoords();
    }
  }

  function scaleObjectShadow(obj, scaleFactor) {
    if (!obj.shadow || typeof obj.shadow !== "object") return;
    obj.shadow = new fabric.Shadow({
      color: obj.shadow.color || "rgba(0,0,0,0.35)",
      blur: Math.max(0, Math.round((obj.shadow.blur || 0) * scaleFactor * 10) / 10),
      offsetX: Math.round((obj.shadow.offsetX || 0) * scaleFactor * 10) / 10,
      offsetY: Math.round((obj.shadow.offsetY || 0) * scaleFactor * 10) / 10,
      affectStroke: Boolean(obj.shadow.affectStroke),
      nonScaling: Boolean(obj.shadow.nonScaling),
    });
  }

  function scaleTextStylesFontSizes(obj, ratio) {
    if (!obj.styles || typeof obj.styles !== "object" || !Number.isFinite(ratio) || ratio === 1) return;
    Object.keys(obj.styles).forEach((lineKey) => {
      const lineStyles = obj.styles[lineKey];
      if (!lineStyles || typeof lineStyles !== "object") return;
      Object.keys(lineStyles).forEach((charKey) => {
        const st = lineStyles[charKey];
        if (st && typeof st.fontSize === "number") {
          st.fontSize = Math.max(9, Math.round(st.fontSize * ratio * 10) / 10);
        }
      });
    });
  }

  function isFullCardBorderRect(obj, canvasW, canvasH) {
    if (!obj || obj.type !== "rect" || obj.isFrame || obj.isFramedPhoto) return false;
    const rawW = (obj.width || 0) * Math.abs(obj.scaleX || 1);
    const rawH = (obj.height || 0) * Math.abs(obj.scaleY || 1);
    return rawW >= canvasW * 0.72 && rawH >= canvasH * 0.72;
  }

  function resolveNewTextOverlaps(textEntries, preOverlapPairs, newW, newH, scaleUniform, minReadable) {
    if (textEntries.length < 2) return;
    const pad = Math.min(10, Math.max(4, Math.round(Math.min(newW, newH) * 0.015)));
    const minGap = Math.max(4, Math.round(5 * scaleUniform));

    for (let pass = 0; pass < 2; pass++) {
      // Re-sort by current top coordinate on each pass while preserving original index metadata
      const sorted = [...textEntries].sort((a, b) => {
        a.obj.setCoords();
        b.obj.setCoords();
        return a.obj.getBoundingRect(true, true).top - b.obj.getBoundingRect(true, true).top;
      });

      for (let i = 0; i < sorted.length; i++) {
        for (let j = i + 1; j < sorted.length; j++) {
          const a = sorted[i];
          const b = sorted[j];
          const pairKey = a.idx < b.idx ? `${a.idx}|${b.idx}` : `${b.idx}|${a.idx}`;
          if (preOverlapPairs.has(pairKey)) continue;

          a.obj.setCoords();
          b.obj.setCoords();
          const ra = a.obj.getBoundingRect(true, true);
          const rb = b.obj.getBoundingRect(true, true);

          const horizOverlap = Math.min(ra.left + ra.width, rb.left + rb.width) - Math.max(ra.left, rb.left);
          if (horizOverlap <= 2) continue;

          const neededTop = ra.top + ra.height + minGap;
          if (rb.top < neededTop) {
            const shift = neededTop - rb.top;
            const roomBelow = (newH - pad) - (rb.top + rb.height);
            if (roomBelow >= shift) {
              const cb = b.obj.getCenterPoint();
              b.obj.setPositionByOrigin(new fabric.Point(cb.x, cb.y + shift), "center", "center");
              b.obj.setCoords();
            } else {
              // Respect any text element strictly above `a` so pushing `a` up never introduces a new collision above
              let maxSafeTop = pad;
              for (let k = 0; k < i; k++) {
                const rk = sorted[k].obj.getBoundingRect(true, true);
                const hk = Math.min(ra.left + ra.width, rk.left + rk.width) - Math.max(ra.left, rk.left);
                if (hk > 2) maxSafeTop = Math.max(maxSafeTop, rk.top + rk.height + minGap);
              }
              const roomAbove = Math.max(0, ra.top - maxSafeTop);
              const pushDown = Math.max(0, roomBelow);
              const pushUp = Math.min(roomAbove, Math.max(0, shift - pushDown));
              if (pushDown > 0) {
                const cb = b.obj.getCenterPoint();
                b.obj.setPositionByOrigin(new fabric.Point(cb.x, cb.y + pushDown), "center", "center");
              }
              if (pushUp > 0) {
                const ca = a.obj.getCenterPoint();
                a.obj.setPositionByOrigin(new fabric.Point(ca.x, ca.y - pushUp), "center", "center");
              }
              a.obj.setCoords();
              b.obj.setCoords();

              // If still overlapping after exhausting vertical room, gently step down font size of colliding text
              const ra2 = a.obj.getBoundingRect(true, true);
              const rb2 = b.obj.getBoundingRect(true, true);
              if (rectsOverlap(ra2, rb2, 1)) {
                [a.obj, b.obj].forEach((tObj) => {
                  const nextFs = Math.max(Math.max(9, minReadable * 0.85), Math.round((tObj.fontSize || 14) * 0.88 * 10) / 10);
                  if (nextFs < (tObj.fontSize || 14)) {
                    tObj.set("fontSize", nextFs);
                    if (typeof tObj.initDimensions === "function") tObj.initDimensions();
                    tObj.setCoords();
                  }
                });
                const ra3 = a.obj.getBoundingRect(true, true);
                const rb3 = b.obj.getBoundingRect(true, true);
                const remShift = (ra3.top + ra3.height + minGap) - rb3.top;
                if (remShift > 0) {
                  const cb3 = b.obj.getCenterPoint();
                  const maxPush = Math.max(0, (newH - pad) - (rb3.top + rb3.height));
                  b.obj.setPositionByOrigin(new fabric.Point(cb3.x, cb3.y + Math.min(remShift, maxPush)), "center", "center");
                  b.obj.setCoords();
                }
              }
            }
          }
        }
      }
    }
  }

  /**
   * Scale font sizes, text box widths, curved paths, strokes, and shadows on a Fabric text object
   * while preserving font family, weight, alignment, lineHeight, charSpacing, and editability.
   */
  function applyTextResizeMetrics(obj, nextFontSize, nextBoxW, scaleUniform) {
    const origFontSize = obj.fontSize || 20;
    const prevSX = Math.abs(obj.scaleX || 1);
    const fontRatio = origFontSize > 0 ? nextFontSize / origFontSize : 1;
    scaleTextStylesFontSizes(obj, fontRatio);

    if (obj.type === "textbox") {
      const targetBoxW = Math.max(40, Math.round(nextBoxW * 10) / 10);
      obj.set({
        width: targetBoxW,
        fontSize: nextFontSize,
        scaleX: obj.scaleX < 0 ? -1 : 1,
        scaleY: obj.scaleY < 0 ? -1 : 1,
      });
    } else {
      obj.set({
        fontSize: nextFontSize,
        scaleX: obj.scaleX < 0 ? -1 : 1,
        scaleY: obj.scaleY < 0 ? -1 : 1,
      });
    }

    if (obj.curveRadius && obj.curveRadius !== 0) {
      const nextR = Math.round(obj.curveRadius * scaleUniform);
      obj.curveRadius = nextR;
      if (nextR === 0) {
        obj.set("path", null);
      } else {
        const absR = Math.abs(nextR);
        const sweep = nextR > 0 ? 1 : 0;
        obj.set({
          path: new fabric.Path(`M ${-absR} 0 A ${absR} ${absR} 0 0 ${sweep} ${absR} 0`, { visible: false }),
          pathAlign: "center",
        });
      }
    }

    if (obj.strokeWidth) {
      obj.set("strokeWidth", Math.max(0.5, Math.round(obj.strokeWidth * scaleUniform * 10) / 10));
    }
    scaleObjectShadow(obj, scaleUniform);
    if (typeof obj.initDimensions === "function") obj.initDimensions();
    obj._resizeOrigBoxW = (obj.width || 200) * prevSX;
  }

  /**
   * Ensure a text object wraps cleanly and never exceeds maxAvailW without distorting aspect ratio.
   */
  function fitTextWithinMaxWidth(obj, maxAvailW, minReadableFont) {
    obj.setCoords();
    let tRect = obj.getBoundingRect(true, true);
    if (tRect.width <= maxAvailW) return;
    if (obj.type === "textbox") {
      obj.set("width", Math.max(40, maxAvailW));
      if (typeof obj.initDimensions === "function") obj.initDimensions();
      obj.setCoords();
      tRect = obj.getBoundingRect(true, true);
    }
    if (tRect.width > maxAvailW) {
      const fitRatio = maxAvailW / tRect.width;
      const floorFs = Math.max(8, minReadableFont * 0.85);
      const fittedFs = Math.max(floorFs, Math.round((obj.fontSize || 16) * fitRatio * 10) / 10);
      obj.set("fontSize", fittedFs);
      if (typeof obj.initDimensions === "function") obj.initDimensions();
      obj.setCoords();
      tRect = obj.getBoundingRect(true, true);
      if (tRect.width > maxAvailW) {
        const sFit = maxAvailW / tRect.width;
        obj.set({ scaleX: (obj.scaleX || 1) * sFit, scaleY: (obj.scaleY || 1) * sFit });
        obj.setCoords();
      }
    }
  }

  /**
   * Classify every canvas object into background, text, corner ornament, focal visual, or divider/accent
   * so Layout Intelligence can adapt major aspect ratio changes naturally without stretching or overlap.
   */
  function classifyLayoutObject(obj, idx, oldW, oldH) {
    const center = obj.getCenterPoint();
    const rect = obj.getBoundingRect(true, true);
    const isBg = Boolean(obj.isProceduralFrame || obj.isBackgroundArt || isFullCardBorderRect(obj, oldW, oldH));
    const text = isTextObj(obj);

    let role = "accent";
    if (isBg) {
      role = "background";
    } else if (text) {
      role = "text";
    } else {
      const nearCornerX = center.x < oldW * 0.24 || center.x > oldW * 0.76;
      const nearCornerY = center.y < oldH * 0.24 || center.y > oldH * 0.76;
      const isCornerSize = rect.width <= oldW * 0.34 && rect.height <= oldH * 0.34;
      const isHeroPhoto = Boolean(obj.isFramedPhoto || obj.isFrame);
      const isLargeVisual = (obj.type === "image" || obj.type === "group") && rect.width >= oldW * 0.14 && rect.height >= oldH * 0.10;
      const isDividerLine = !isHeroPhoto && (obj.type === "line" || (rect.width >= oldW * 0.12 && rect.height <= Math.max(12, oldH * 0.025)));

      if (!isHeroPhoto && nearCornerX && nearCornerY && isCornerSize) {
        role = "corner";
      } else if (isHeroPhoto || isLargeVisual || (!isDividerLine && rect.width >= oldW * 0.16 && rect.height >= oldH * 0.12)) {
        role = "focal";
      }
    }

    return {
      obj,
      idx,
      role,
      center,
      rect,
      wasInside: isRectMostlyInside(rect, oldW, oldH, 8),
      prevSX: Math.abs(obj.scaleX || 1),
      prevSY: Math.abs(obj.scaleY || 1),
      origBoxW: (obj.width || rect.width || 200) * Math.abs(obj.scaleX || 1),
      origFontSize: obj.fontSize || 20,
    };
  }

  /**
   * Determine the cleanest Canva-style layout strategy for transforming (oldW, oldH) -> (newW, newH).
   */
  function detectLayoutStrategy(oldW, oldH, newW, newH, metas) {
    const oldAR = oldW / oldH;
    const newAR = newW / newH;
    const textMetas = metas.filter((m) => m.role === "text");
    const focalMetas = metas.filter((m) => m.role === "focal");

    // Pick strongest primary focal object (framed photo / image / main emblem)
    const primaryFocal = [...focalMetas].sort((a, b) => {
      const aPri = (a.obj.isFramedPhoto || a.obj.isFrame ? 2 : a.obj.type === "image" ? 1 : 0);
      const bPri = (b.obj.isFramedPhoto || b.obj.isFrame ? 2 : b.obj.type === "image" ? 1 : 0);
      if (aPri !== bPri) return bPri - aPri;
      return (b.rect.width * b.rect.height) - (a.rect.width * a.rect.height);
    })[0] || null;

    if (oldAR <= 0.85 && newAR >= 1.18) {
      const centeredTexts = textMetas.filter((m) => Math.abs(m.center.x - oldW / 2) <= oldW * 0.25);
      const isSingleColumn = textMetas.length === 0 || centeredTexts.length >= Math.max(1, Math.ceil(textMetas.length * 0.6));
      if (isSingleColumn && primaryFocal && textMetas.length >= 1) {
        return { type: "portrait_to_landscape_2col", primaryFocal };
      }
      if (isSingleColumn && textMetas.length >= 1) {
        return { type: "portrait_to_landscape_centered", primaryFocal: null };
      }
    }

    if (oldAR >= 0.88 && newAR <= 0.85) {
      if (primaryFocal && textMetas.length >= 2) {
        const avgTextX = textMetas.reduce((s, m) => s + m.center.x, 0) / textMetas.length;
        const focalOnSide = Math.abs(primaryFocal.center.x - oldW / 2) >= oldW * 0.12;
        const splitColumns = Math.abs(avgTextX - primaryFocal.center.x) >= oldW * 0.20;
        if (focalOnSide && splitColumns) {
          return { type: "wide_to_portrait_stack", primaryFocal };
        }
      }
      if (oldAR >= 1.05 && textMetas.length >= 1) {
        return { type: "wide_to_portrait_distribute", primaryFocal };
      }
    }

    if (oldAR <= 0.85 && newAR > 0.85 && newAR < 1.18) {
      return { type: "portrait_to_square", primaryFocal };
    }

    return { type: "proportional_anchored", primaryFocal: null };
  }

  /**
   * Place corner ornament with proportional inset from its nearest corner so it never drifts or stretches.
   */
  function positionCornerMeta(meta, oldW, oldH, newW, newH, scaleUniform, edgeScale, pad) {
    const { obj, center } = meta;
    const nearRight = center.x > oldW / 2;
    const nearBottom = center.y > oldH / 2;
    const distX = nearRight ? (oldW - center.x) : center.x;
    const distY = nearBottom ? (oldH - center.y) : center.y;
    const cx = nearRight ? newW - distX * edgeScale : distX * edgeScale;
    const cy = nearBottom ? newH - distY * edgeScale : distY * edgeScale;

    obj.set({
      scaleX: (obj.scaleX || 1) * scaleUniform,
      scaleY: (obj.scaleY || 1) * scaleUniform,
    });
    if (obj.strokeUniform && obj.strokeWidth) {
      obj.set("strokeWidth", Math.max(0.5, Math.round(obj.strokeWidth * scaleUniform * 10) / 10));
    }
    scaleObjectShadow(obj, scaleUniform);
    obj.setPositionByOrigin(new fabric.Point(cx, cy), "center", "center");
    obj.setCoords();
    if (meta.wasInside) clampObjectToCanvas(obj, newW, newH, Math.min(pad, 6));
  }

  /**
   * Position a single-column vertical flow (items sorted top-to-bottom) cleanly inside [colTop, colBottom] centered at colX.
   */
  function layoutVerticalStackColumn(columnMetas, colX, colW, colTop, colBottom, baseScale, minReadableFont, maxReadableFont, pad) {
    if (!columnMetas.length) return;
    const sorted = [...columnMetas].sort((a, b) => a.center.y - b.center.y);
    const minGap = Math.max(6, Math.round(10 * Math.min(baseScale, 1.8)));

    const savedProps = sorted.map((m) => {
      const o = m.obj;
      return {
        fontSize: o.fontSize,
        scaleX: o.scaleX,
        scaleY: o.scaleY,
        width: o.width,
        strokeWidth: o.strokeWidth,
        curveRadius: o.curveRadius,
        styles: o.styles ? deepCloneJson(o.styles) : undefined,
        shadow: o.shadow ? new fabric.Shadow(o.shadow.toObject ? o.shadow.toObject() : o.shadow) : null,
      };
    });

    // 1. Apply initial scaled dimensions & measure stacked natural height
    const preparePass = (factor) => {
      let sumH = 0;
      const items = sorted.map((m) => {
        const obj = m.obj;
        if (m.role === "text") {
          const prevAvg = (m.prevSX + m.prevSY) / 2;
          const rawFs = m.origFontSize * prevAvg;
          const fs = Math.round(Math.max(minReadableFont, Math.min(maxReadableFont, rawFs * baseScale * factor)) * 10) / 10;
          const desiredW = obj.type === "textbox"
            ? Math.min(colW, Math.max(Math.min(colW * 0.72, 160), m.origBoxW * baseScale * factor))
            : colW;
          applyTextResizeMetrics(obj, fs, desiredW, baseScale * factor);
          fitTextWithinMaxWidth(obj, colW, minReadableFont);
        } else {
          // Horizontal divider, emblem or accent shape inside column
          const baseVisualW = Math.max(10, m.rect.width);
          const baseVisualH = Math.max(4, m.rect.height);
          const maxItemH = Math.max(40, (colBottom - colTop) * 0.16);
          const s = Math.min(baseScale * factor, colW / baseVisualW, maxItemH / baseVisualH);
          obj.set({ scaleX: (obj.scaleX || 1) * s, scaleY: (obj.scaleY || 1) * s });
          scaleObjectShadow(obj, s);
          obj.setCoords();
        }
        obj.setCoords();
        const r = obj.getBoundingRect(true, true);
        sumH += r.height;
        return { meta: m, rect: r };
      });
      const gap = Math.max(4, Math.round(minGap * factor));
      const totalH = sumH + gap * Math.max(0, items.length - 1);
      return { items, totalH, gap };
    };

    let pass = preparePass(1);
    const availH = Math.max(80, colBottom - colTop);
    if (pass.totalH > availH && pass.totalH > 0) {
      const shrink = Math.max(0.58, (availH - pass.gap * Math.max(0, sorted.length - 1)) / Math.max(1, pass.totalH - pass.gap * Math.max(0, sorted.length - 1)));
      sorted.forEach((m, idx) => {
        const o = m.obj;
        const p = savedProps[idx];
        o.set({
          scaleX: p.scaleX,
          scaleY: p.scaleY,
          width: p.width,
          strokeWidth: p.strokeWidth,
          shadow: p.shadow,
        });
        if (m.role === "text") {
          o.set({ fontSize: p.fontSize });
          if (p.styles !== undefined) o.styles = deepCloneJson(p.styles);
          if (p.curveRadius !== undefined) o.curveRadius = p.curveRadius;
          if (typeof o.initDimensions === "function") o.initDimensions();
        }
        o.setCoords();
      });
      pass = preparePass(shrink);
    }

    const freeSpace = Math.max(0, availH - pass.totalH);
    const extraPerGap = pass.items.length > 1 ? Math.min(28 * baseScale, freeSpace / (pass.items.length + 1)) : 0;
    const effectiveGap = pass.gap + extraPerGap;
    const usedH = pass.items.reduce((s, it) => s + it.rect.height, 0) + effectiveGap * Math.max(0, pass.items.length - 1);
    let cursorY = colTop + Math.max(pad * 0.5, (availH - usedH) / 2);

    pass.items.forEach(({ meta: m, rect }) => {
      const cy = cursorY + rect.height / 2;
      m.obj.setPositionByOrigin(new fabric.Point(colX, cy), "center", "center");
      m.obj.setCoords();
      cursorY += rect.height + effectiveGap;
    });
  }

  /**
   * Transform all objects and background on a Fabric canvas from (oldW, oldH) to (newW, newH)
   * using pure document-space coordinates + layout intelligence (independent of editor zoom/viewport).
   */
  async function transformCanvasForResize(targetCanvas, oldW, oldH, newW, newH) {
    if (!targetCanvas || (oldW === newW && oldH === newH)) return { adjustedCount: 0, textCount: 0 };

    const scaleX = newW / oldW;
    const scaleY = newH / oldH;
    const scaleUniform = Math.min(scaleX, scaleY);
    const pad = Math.min(12, Math.max(5, Math.round(Math.min(newW, newH) * 0.016)));
    const minReadableFont = Math.max(10, Math.min(13, Math.round(Math.min(newW, newH) * 0.014)));
    const maxReadableFont = Math.max(48, Math.round(newH * 0.35));

    // Ensure viewportTransform is identity during coordinate calculations
    const prevVpt = targetCanvas.viewportTransform ? [...targetCanvas.viewportTransform] : [1, 0, 0, 1, 0, 0];
    targetCanvas.setViewportTransform([1, 0, 0, 1, 0, 0]);

    const objs = targetCanvas.getObjects();
    const metas = [];
    const textEntries = [];
    const preBounds = new Map();

    objs.forEach((obj, idx) => {
      obj.setCoords();
      const meta = classifyLayoutObject(obj, idx, oldW, oldH);
      metas.push(meta);
      if (meta.role === "text") {
        textEntries.push({ obj, idx });
        preBounds.set(idx, meta.rect);
      }
    });

    const preOverlapPairs = new Set();
    for (let i = 0; i < textEntries.length; i++) {
      for (let j = i + 1; j < textEntries.length; j++) {
        const a = textEntries[i];
        const b = textEntries[j];
        if (rectsOverlap(preBounds.get(a.idx), preBounds.get(b.idx), 2)) {
          preOverlapPairs.add(`${a.idx}|${b.idx}`);
        }
      }
    }

    // 1. Scale Gradient background coordinates if applicable
    if (targetCanvas.backgroundColor && typeof targetCanvas.backgroundColor === "object" && targetCanvas.backgroundColor.coords) {
      const grad = targetCanvas.backgroundColor;
      if (grad.gradientUnits !== "percentage") {
        const coords = { ...grad.coords };
        if (typeof coords.x1 === "number") coords.x1 *= scaleX;
        if (typeof coords.x2 === "number") coords.x2 *= scaleX;
        if (typeof coords.y1 === "number") coords.y1 *= scaleY;
        if (typeof coords.y2 === "number") coords.y2 *= scaleY;
        if (typeof coords.r1 === "number") coords.r1 *= scaleUniform;
        if (typeof coords.r2 === "number") coords.r2 *= scaleUniform;
        grad.coords = coords;
      }
    }

    // 2. Scale backgroundImage using cover fit
    if (targetCanvas.backgroundImage && typeof targetCanvas.backgroundImage === "object") {
      const bgImg = targetCanvas.backgroundImage;
      const bgW = bgImg.width || newW;
      const bgH = bgImg.height || newH;
      const cover = Math.max(newW / bgW, newH / bgH);
      bgImg.set({
        originX: "center",
        originY: "center",
        left: newW / 2,
        top: newH / 2,
        scaleX: cover,
        scaleY: cover,
      });
      bgImg.setCoords();
    }

    const strategy = detectLayoutStrategy(oldW, oldH, newW, newH, metas);

    // 3. Transform background layers, procedural frames, borders & corner ornaments uniformly across strategies
    let adjustedCount = 0;
    const remainingMetas = [];
    for (let i = 0; i < metas.length; i++) {
      const meta = metas[i];
      const obj = meta.obj;
      const newCx = meta.center.x * scaleX;
      const newCy = meta.center.y * scaleY;

      if (meta.role === "background") {
        if (
          obj.isProceduralFrame &&
          obj.frameStyleConfig &&
          window.InviteoraArtwork?.buildStudioFrameSVG &&
          Math.abs(obj.angle || 0) < 1 &&
          Math.abs(meta.center.x - oldW / 2) < oldW * 0.08 &&
          Math.abs(meta.center.y - oldH / 2) < oldH * 0.08
        ) {
          try {
            const borderSvg = window.InviteoraArtwork.buildStudioFrameSVG({ ...obj.frameStyleConfig, hide_motif: true }, newW, newH);
            const nextImg = await loadImageAsync(svgToDataUrl(borderSvg), false);
            if (typeof obj.setElement === "function" && nextImg.getElement) {
              obj.setElement(nextImg.getElement(), { width: nextImg.width || newW, height: nextImg.height || newH });
            }
            obj.set({
              left: newW / 2,
              top: newH / 2,
              originX: "center",
              originY: "center",
              scaleX: newW / (obj.width || newW),
              scaleY: newH / (obj.height || newH),
            });
            obj.setCoords();
            adjustedCount += 1;
            continue;
          } catch (err) {
            // Fallback to cover scaling below
          }
        }

        if (obj.isBackgroundArt) {
          if (obj.type === "rect") {
            const rw = (obj.width || oldW) * meta.prevSX * scaleX;
            const rh = (obj.height || oldH) * meta.prevSY * scaleY;
            obj.set({
              width: rw,
              height: rh,
              scaleX: obj.scaleX < 0 ? -1 : 1,
              scaleY: obj.scaleY < 0 ? -1 : 1,
              rx: (obj.rx || 0) * scaleUniform,
              ry: (obj.ry || 0) * scaleUniform,
              strokeWidth: obj.strokeWidth ? Math.max(1, obj.strokeWidth * scaleUniform) : 0,
            });
            obj.setPositionByOrigin(new fabric.Point(newCx, newCy), "center", "center");
          } else {
            const coverScale = Math.max(newW / (obj.width || oldW), newH / (obj.height || oldH));
            obj.set({ scaleX: coverScale, scaleY: coverScale });
            obj.setPositionByOrigin(new fabric.Point(newW / 2, newH / 2), "center", "center");
          }
          obj.setCoords();
          adjustedCount += 1;
          continue;
        }

        if (isFullCardBorderRect(obj, oldW, oldH)) {
          const marginX = Math.max(0, (oldW - meta.rect.width) / 2);
          const marginY = Math.max(0, (oldH - meta.rect.height) / 2);
          const borderEdgeScale = Math.min(scaleX, scaleY) * 1.05;
          const nextW = Math.max(20, newW - marginX * 2 * Math.min(scaleX, borderEdgeScale));
          const nextH = Math.max(20, newH - marginY * 2 * Math.min(scaleY, borderEdgeScale));
          obj.set({
            width: nextW,
            height: nextH,
            scaleX: obj.scaleX < 0 ? -1 : 1,
            scaleY: obj.scaleY < 0 ? -1 : 1,
            rx: (obj.rx || 0) * scaleUniform,
            ry: (obj.ry || 0) * scaleUniform,
            strokeWidth: obj.strokeWidth ? Math.max(1, Math.round(obj.strokeWidth * scaleUniform * 10) / 10) : 0,
          });
          obj.setPositionByOrigin(new fabric.Point(newCx, newCy), "center", "center");
          obj.setCoords();
          adjustedCount += 1;
          continue;
        }
      }

      if (meta.role === "corner") {
        const edgeScale = strategy.type === "proportional_anchored" ? Math.min(scaleX, scaleY * 1.15) : scaleUniform;
        positionCornerMeta(meta, oldW, oldH, newW, newH, scaleUniform, edgeScale, pad);
        adjustedCount += 1;
        continue;
      }

      remainingMetas.push(meta);
    }

    // 4. Execute selected Layout Strategy on foreground objects (focal visuals, text stack, dividers)
    const safeInnerX = Math.max(pad, Math.round(newW * 0.08));
    const safeInnerY = Math.max(pad, Math.round(newH * 0.10));

    if (strategy.type === "portrait_to_landscape_2col" && strategy.primaryFocal) {
      const focalMeta = strategy.primaryFocal;
      const innerW = newW - safeInnerX * 2;
      const innerH = newH - safeInnerY * 2;

      // Left column: aspect-locked hero visual (~28% X)
      const colLeftX = safeInnerX + innerW * 0.23;
      const maxFocalW = innerW * 0.36;
      const maxFocalH = innerH * 0.72;
      const focalVisualW = Math.max(10, focalMeta.rect.width);
      const focalVisualH = Math.max(10, focalMeta.rect.height);
      const fitFocal = Math.min(maxFocalW / focalVisualW, maxFocalH / focalVisualH);
      focalMeta.obj.set({
        scaleX: (focalMeta.obj.scaleX || 1) * fitFocal,
        scaleY: (focalMeta.obj.scaleY || 1) * fitFocal,
      });
      if (focalMeta.obj.strokeUniform && focalMeta.obj.strokeWidth) {
        focalMeta.obj.set("strokeWidth", Math.max(0.5, Math.round(focalMeta.obj.strokeWidth * fitFocal * 10) / 10));
      }
      scaleObjectShadow(focalMeta.obj, fitFocal);
      focalMeta.obj.setPositionByOrigin(new fabric.Point(colLeftX, newH * 0.5), "center", "center");
      focalMeta.obj.setCoords();
      if (focalMeta.wasInside) clampObjectToCanvas(focalMeta.obj, newW, newH, pad);
      adjustedCount += 1;

      // Right column: typography stack + centered secondary crests/dividers (~64% X)
      const rightStack = [];
      remainingMetas.forEach((m) => {
        if (m === focalMeta) return;
        const inOriginalCenterColumn = Math.abs(m.center.x - oldW / 2) <= oldW * 0.25;
        if (m.role === "text" || m.role === "accent" || inOriginalCenterColumn) {
          rightStack.push(m);
        } else {
          m.obj.set({
            scaleX: (m.obj.scaleX || 1) * scaleUniform,
            scaleY: (m.obj.scaleY || 1) * scaleUniform,
          });
          m.obj.setPositionByOrigin(new fabric.Point(m.center.x * scaleX, m.center.y * scaleY), "center", "center");
          m.obj.setCoords();
          if (m.wasInside) clampObjectToCanvas(m.obj, newW, newH, pad);
          adjustedCount += 1;
        }
      });

      const colRightX = safeInnerX + innerW * 0.70;
      const colRightW = Math.max(160, innerW * 0.48);
      const colScale = Math.max(scaleUniform, Math.min(scaleX * 0.72, scaleY * 1.15));
      layoutVerticalStackColumn(rightStack, colRightX, colRightW, safeInnerY, newH - safeInnerY, colScale, minReadableFont, maxReadableFont, pad);
      adjustedCount += rightStack.length;
    } else if (strategy.type === "wide_to_portrait_stack" && strategy.primaryFocal) {
      const focalMeta = strategy.primaryFocal;
      const maxFocalW = newW * 0.58;
      const maxFocalH = newH * 0.25;
      const fitFocal = Math.min(maxFocalW / Math.max(10, focalMeta.rect.width), maxFocalH / Math.max(10, focalMeta.rect.height));
      focalMeta.obj.set({
        scaleX: (focalMeta.obj.scaleX || 1) * fitFocal,
        scaleY: (focalMeta.obj.scaleY || 1) * fitFocal,
      });
      scaleObjectShadow(focalMeta.obj, fitFocal);
      focalMeta.obj.setPositionByOrigin(new fabric.Point(newW / 2, newH * 0.22), "center", "center");
      focalMeta.obj.setCoords();
      if (focalMeta.wasInside) clampObjectToCanvas(focalMeta.obj, newW, newH, pad);
      const focalRect = focalMeta.obj.getBoundingRect(true, true);
      adjustedCount += 1;

      const belowStack = [];
      remainingMetas.forEach((m) => {
        if (m === focalMeta) return;
        if (m.role === "text" || m.role === "accent") {
          belowStack.push(m);
        } else {
          m.obj.set({ scaleX: (m.obj.scaleX || 1) * scaleUniform, scaleY: (m.obj.scaleY || 1) * scaleUniform });
          m.obj.setPositionByOrigin(new fabric.Point(m.center.x * scaleX, m.center.y * scaleY), "center", "center");
          m.obj.setCoords();
          if (m.wasInside) clampObjectToCanvas(m.obj, newW, newH, pad);
          adjustedCount += 1;
        }
      });

      const stackTop = Math.max(newH * 0.36, focalRect.top + focalRect.height + Math.max(12, newH * 0.025));
      const stackColW = newW - safeInnerX * 2;
      const stackScale = Math.max(scaleUniform, Math.min(scaleX * 0.88, scaleY * 0.9));
      layoutVerticalStackColumn(belowStack, newW / 2, stackColW, stackTop, newH - safeInnerY, stackScale, minReadableFont, maxReadableFont, pad);
      adjustedCount += belowStack.length;
    } else if (strategy.type === "portrait_to_landscape_centered") {
      const colW = newW - safeInnerX * 2;
      const centeredScale = Math.max(scaleUniform, Math.min(scaleX * 0.65, scaleY * 1.12));
      layoutVerticalStackColumn(remainingMetas, newW / 2, colW, safeInnerY, newH - safeInnerY, centeredScale, minReadableFont, maxReadableFont, pad);
      adjustedCount += remainingMetas.length;
    } else if (strategy.type === "portrait_to_square" || strategy.type === "wide_to_portrait_distribute") {
      const isSq = strategy.type === "portrait_to_square";
      const textScale = scaleUniform;
      const boxWidenFactor = isSq ? Math.min(scaleX, scaleUniform * 1.25) : scaleUniform;

      remainingMetas.forEach((m) => {
        const obj = m.obj;
        const newCx = m.center.x * scaleX;
        const newCy = isSq
          ? m.center.y * scaleY
          : (newH * 0.11 + ((m.center.y / oldH) * (newH * 0.78)));

        if (m.role === "text") {
          const prevAvg = (m.prevSX + m.prevSY) / 2;
          const scaledFs = m.origFontSize * prevAvg * textScale;
          const nextFs = Math.round(Math.max(minReadableFont, Math.min(maxReadableFont, scaledFs)) * 10) / 10;
          const maxBoxW = Math.max(40, newW - safeInnerX * 2);
          const nextBoxW = Math.min(maxBoxW, Math.max(40, m.origBoxW * boxWidenFactor));
          applyTextResizeMetrics(obj, nextFs, nextBoxW, textScale);
          obj.setPositionByOrigin(new fabric.Point(newCx, newCy), "center", "center");
          fitTextWithinMaxWidth(obj, Math.max(40, newW - pad * 2), minReadableFont);
          clampObjectToCanvas(obj, newW, newH, pad);
        } else {
          obj.set({
            scaleX: (obj.scaleX || 1) * scaleUniform,
            scaleY: (obj.scaleY || 1) * scaleUniform,
          });
          if (obj.strokeUniform && obj.strokeWidth) {
            obj.set("strokeWidth", Math.max(0.5, Math.round(obj.strokeWidth * scaleUniform * 10) / 10));
          }
          scaleObjectShadow(obj, scaleUniform);
          obj.setPositionByOrigin(new fabric.Point(newCx, newCy), "center", "center");
          obj.setCoords();
          if (m.wasInside) clampObjectToCanvas(obj, newW, newH, 0);
        }
        adjustedCount += 1;
      });
    } else {
      // Proportional anchored resize (Portrait -> Instagram Story / WhatsApp Fullscreen / Poster / Print)
      remainingMetas.forEach((m) => {
        const obj = m.obj;
        const newCx = m.center.x * scaleX;
        const newCy = m.center.y * scaleY;

        if (m.role === "text") {
          const prevAvg = (m.prevSX + m.prevSY) / 2;
          const scaledFs = m.origFontSize * prevAvg * scaleUniform;
          const nextFs = Math.round(Math.max(minReadableFont, Math.min(maxReadableFont, scaledFs)) * 10) / 10;
          const bump = scaledFs > 0 ? nextFs / scaledFs : 1;
          const maxBoxW = Math.max(40, newW - pad * 2);
          const nextBoxW = Math.min(maxBoxW, Math.max(40, m.origBoxW * scaleUniform * bump));
          applyTextResizeMetrics(obj, nextFs, nextBoxW, scaleUniform);
          obj.setPositionByOrigin(new fabric.Point(newCx, newCy), "center", "center");
          fitTextWithinMaxWidth(obj, maxBoxW, minReadableFont);
          clampObjectToCanvas(obj, newW, newH, pad);
        } else {
          obj.set({
            scaleX: (obj.scaleX || 1) * scaleUniform,
            scaleY: (obj.scaleY || 1) * scaleUniform,
          });
          if (obj.strokeUniform && obj.strokeWidth) {
            obj.set("strokeWidth", Math.max(0.5, Math.round(obj.strokeWidth * scaleUniform * 10) / 10));
          }
          scaleObjectShadow(obj, scaleUniform);
          obj.setPositionByOrigin(new fabric.Point(newCx, newCy), "center", "center");
          obj.setCoords();
          if (m.wasInside) clampObjectToCanvas(obj, newW, newH, 0);
        }
        adjustedCount += 1;
      });
    }

    // 5. Anti-overlap guard & canvas-boundary protection for all text objects
    resolveNewTextOverlaps(textEntries, preOverlapPairs, newW, newH, scaleUniform, minReadableFont);
    textEntries.forEach((entry) => clampObjectToCanvas(entry.obj, newW, newH, pad));

    targetCanvas.setViewportTransform(prevVpt);
    targetCanvas.requestRenderAll();
    return { adjustedCount, textCount: textEntries.length, strategy: strategy.type };
  }

  async function transformPageSnapshotForResize(pageObj, oldW, oldH, newW, newH) {
    const srcJson = pageObj?.canvas_json;
    if (!srcJson || !Array.isArray(srcJson.objects)) return deepCloneJson(pageObj);
    const el = document.createElement("canvas");
    el.width = newW;
    el.height = newH;
    const tempCanvas = new fabric.StaticCanvas(el, { width: newW, height: newH });
    try {
      const normalized = normalizeCanvasJsonForFabric(srcJson);
      const fontsUsed = collectFontsFromJson(normalized);
      if (fontsUsed.length) await ensureFontsLoaded(fontsUsed);
      await new Promise((res) => {
        tempCanvas.loadFromJSON(normalized, () => res());
      });
      await transformCanvasForResize(tempCanvas, oldW, oldH, newW, newH);
      const outJson = tempCanvas.toJSON(CUSTOM_KEYS);
      return {
        ...deepCloneJson(pageObj),
        background_color: typeof tempCanvas.backgroundColor === "string"
          ? tempCanvas.backgroundColor
          : (pageObj.background_color || "#fbf6ee"),
        canvas_json: outJson,
      };
    } catch (err) {
      console.warn("Inactive page resize fallback:", err);
      return deepCloneJson(pageObj);
    } finally {
      tempCanvas.dispose();
    }
  }

  function loadJsonIntoCanvasAsync(targetCanvas, jsonData) {
    return new Promise((resolve) => {
      const cloned = normalizeCanvasJsonForFabric(jsonData);
      targetCanvas.discardActiveObject?.();
      targetCanvas.loadFromJSON(cloned, () => {
        targetCanvas.getObjects().forEach((o) => {
          if (o.locked) o.set({ selectable: false, evented: false });
        });
        resolve();
      });
    });
  }

  async function resizeCanvas(w, h, presetName, skipHistory = false, options = {}) {
    const newW = clampDim(w, 500);
    const newH = clampDim(h, 700);
    const mode = options.mode || resizeMode || "scale";
    const resolvedPreset = presetName || `${newW} × ${newH}`;

    if (isResizingCanvas) return;
    isResizingCanvas = true;
    try {
      canvas.discardActiveObject();

      if (mode === "keep") {
        // Option B: Change canvas dimensions only; keep object sizes and positions unchanged
        syncDimensionUI(newW, newH, resolvedPreset);
        fitZoom();
        canvas.requestRenderAll();
        isResizingCanvas = false;
        if (!skipHistory) {
          pushHistory(false, { isResizeStep: false });
        } else {
          captureResizeAnchor();
        }
        renderLayers();
        updateInspector();
        return;
      }

      // Option A: Scale Existing Design from clean anchor snapshot (prevents cumulative shrinkage)
      const anchor = resizeAnchorSnapshot || {
        width: docWidth,
        height: docHeight,
        sizePreset,
        activePageIdx,
        pages: buildCurrentPagesSnapshot(),
      };
      const srcW = anchor.width || docWidth || 500;
      const srcH = anchor.height || docHeight || 700;
      const anchorPage = anchor.pages?.[activePageIdx] || anchor.pages?.[0];

      // Restore from anchor if current canvas dimensions already diverged from anchor
      const prevRenderOnAddRemove = canvas.renderOnAddRemove;
      canvas.renderOnAddRemove = false;
      try {
        if ((docWidth !== srcW || docHeight !== srcH) && anchorPage?.canvas_json) {
          await loadJsonIntoCanvasAsync(canvas, anchorPage.canvas_json);
        }

        await transformCanvasForResize(canvas, srcW, srcH, newW, newH);
        refreshAllTextDimensions();
      } finally {
        canvas.renderOnAddRemove = prevRenderOnAddRemove;
      }

      // Transform all inactive pages cleanly as well
      if (Array.isArray(pages) && pages.length > 1) {
        const nextPages = [];
        for (let i = 0; i < pages.length; i++) {
          if (i === activePageIdx) {
            nextPages.push({
              ...deepCloneJson(pages[i]),
              background_color: typeof canvas.backgroundColor === "string"
                ? canvas.backgroundColor
                : (pages[i].background_color || "#fbf6ee"),
              canvas_json: canvas.toJSON(CUSTOM_KEYS),
            });
          } else {
            const srcP = anchor.pages?.[i] || pages[i];
            nextPages.push(await transformPageSnapshotForResize(srcP, srcW, srcH, newW, newH));
          }
        }
        pages = nextPages;
      }

      syncDimensionUI(newW, newH, resolvedPreset);
      fitZoom();
      canvas.requestRenderAll();
      isResizingCanvas = false;
      if (!skipHistory) {
        pushHistory(false, { isResizeStep: true });
      }
      renderLayers();
      updateInspector();
    } finally {
      isResizingCanvas = false;
    }
  }

  async function copyAndResizeCanvas(w, h, presetName, smartLayout = true) {
    const newW = clampDim(w, 500);
    const newH = clampDim(h, 700);
    const mode = smartLayout ? "scale" : "keep";
    syncResizeModeUI(mode);

    // Detach from any previously saved DB Design so Copy & Resize creates a brand-new design record
    designId = null;
    shareUrl = null;
    BOOT.design_id = null;
    try { localStorage.removeItem(getLocalDraftKey()); } catch (e) {}

    if (projectInput) {
      const baseTitle = (projectInput.value || "Untitled Design").replace(/\s*\(\d+\s*[×x]\s*\d+\)\s*$/i, "").trim() || "Untitled Design";
      projectInput.value = `${baseTitle} (${newW}×${newH})`;
    }

    await resizeCanvas(newW, newH, presetName || `${newW} × ${newH}`, false, { mode });

    if (BOOT.is_authenticated) {
      await saveDesign(true, true, true);
      showToast(`Created resized copy (${newW}×${newH}) — original kept unchanged.`);
    } else {
      showToast(`Resized as new unsaved copy (${newW}×${newH}). Sign in or Save to store separately.`);
    }
  }

  // Left Design panel presets & custom size -> open Smart Resize Modal (so original is never overwritten without choice)
  document.getElementById("cs-custom-swap")?.addEventListener("click", () => {
    const cw = document.getElementById("cs-custom-w");
    const ch = document.getElementById("cs-custom-h");
    if (cw && ch) {
      const tmp = cw.value;
      cw.value = ch.value;
      ch.value = tmp;
    }
  });
  document.querySelectorAll("[data-preset-w]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openResizeModal({
        width: btn.dataset.presetW,
        height: btn.dataset.presetH,
        presetName: btn.dataset.presetName,
      });
    });
  });
  document.getElementById("cs-btn-apply-custom-size")?.addEventListener("click", () => {
    openResizeModal({
      width: document.getElementById("cs-custom-w")?.value,
      height: document.getElementById("cs-custom-h")?.value,
      presetName: "Custom Dimensions",
    });
  });

  // Smart Resize Modal (non-mutating preview + Option A: Resize Design / Option B: Copy & Resize)
  const resizeModal = document.getElementById("cs-resize-modal");
  let modalTargetPresetName = "";
  let modalSelectedAction = "resize"; // "resize" | "copy"
  let modalSmartLayout = true;

  function updateModalPresetHighlight(w, h) {
    document.querySelectorAll("[data-modal-preset-w]").forEach((btn) => {
      const match = Number(btn.dataset.modalPresetW) === w && Number(btn.dataset.modalPresetH) === h;
      btn.classList.toggle("active", match);
    });
  }

  function updateModalActionUI() {
    document.querySelectorAll('input[name="cs-modal-resize-mode"]').forEach((inp) => {
      inp.checked = inp.value === modalSelectedAction;
      inp.closest(".cs-resize-mode-card")?.classList.toggle("active", inp.checked);
    });
    const smartChk = document.getElementById("cs-modal-smart-layout");
    if (smartChk) smartChk.checked = modalSmartLayout;
    const applyBtn = document.getElementById("cs-modal-apply");
    if (applyBtn) {
      applyBtn.textContent = modalSelectedAction === "copy" ? "Copy & Resize" : "Resize Design";
    }
  }

  async function renderResizeModalPreview() {
    if (!resizeModal || resizeModal.hidden) return;
    const seq = ++resizePreviewSeq;
    const mwEl = document.getElementById("cs-modal-w");
    const mhEl = document.getElementById("cs-modal-h");
    const metaEl = document.getElementById("cs-resize-preview-meta");
    const statusEl = document.getElementById("cs-resize-preview-status");
    const prevEl = document.getElementById("cs-resize-preview-canvas");
    if (!prevEl) return;

    const targetW = clampDim(mwEl?.value, docWidth);
    const targetH = clampDim(mhEl?.value, docHeight);
    updateModalPresetHighlight(targetW, targetH);

    // Determine source snapshot WITHOUT mutating live canvas or originalDesignSnapshot
    const sourceSnap = modalSmartLayout
      ? (resizeAnchorSnapshot || { width: docWidth, height: docHeight, pages: buildCurrentPagesSnapshot() })
      : { width: docWidth, height: docHeight, pages: buildCurrentPagesSnapshot() };
    const srcW = sourceSnap.width || docWidth;
    const srcH = sourceSnap.height || docHeight;
    const srcPageJson = sourceSnap.pages?.[activePageIdx]?.canvas_json || canvas.toJSON(CUSTOM_KEYS);

    const maxBox = 270;
    const dispScale = Math.min(maxBox / targetW, maxBox / targetH);
    const dispW = Math.max(40, Math.round(targetW * dispScale));
    const dispH = Math.max(40, Math.round(targetH * dispScale));

    if (!resizePreviewCanvas) {
      resizePreviewCanvas = new fabric.StaticCanvas(prevEl, { width: dispW, height: dispH });
    }
    resizePreviewCanvas.clear();
    resizePreviewCanvas.setZoom(1);
    resizePreviewCanvas.setDimensions({ width: targetW, height: targetH });

    const normalized = normalizeCanvasJsonForFabric(srcPageJson);
    const bg = normalized.background || normalized.backgroundColor || (typeof canvas.backgroundColor === "string" ? canvas.backgroundColor : "#ffffff");
    await new Promise((res) => resizePreviewCanvas.setBackgroundColor(bg, res));
    if (seq !== resizePreviewSeq) return;

    await new Promise((res) => {
      resizePreviewCanvas.loadFromJSON(normalized, () => res());
    });
    if (seq !== resizePreviewSeq) return;

    if (modalSmartLayout && (srcW !== targetW || srcH !== targetH)) {
      await transformCanvasForResize(resizePreviewCanvas, srcW, srcH, targetW, targetH);
      if (seq !== resizePreviewSeq) return;
    }

    // Check if any objects fall outside canvas when Smart Layout is off
    let outOfBoundsCount = 0;
    resizePreviewCanvas.getObjects().forEach((o) => {
      o.setCoords();
      const r = o.getBoundingRect(true, true);
      if (r.left < -2 || r.top < -2 || r.left + r.width > targetW + 2 || r.top + r.height > targetH + 2) {
        outOfBoundsCount += 1;
      }
    });

    resizePreviewCanvas.setZoom(dispScale);
    resizePreviewCanvas.setDimensions({ width: dispW, height: dispH });
    resizePreviewCanvas.renderAll();

    if (metaEl) {
      const pctX = Math.round((targetW / srcW) * 100);
      const pctY = Math.round((targetH / srcH) * 100);
      const actionLabel = modalSelectedAction === "copy" ? "Copy & Resize" : "Resize Design";
      metaEl.innerHTML = `<span>${docWidth} &times; ${docHeight} &rarr; <b>${targetW} &times; ${targetH} px</b></span><span>${modalSmartLayout ? `${actionLabel} (${Math.min(pctX, pctY)}%)` : `${actionLabel} • Raw`}</span>`;
    }
    if (statusEl) {
      if (!modalSmartLayout && outOfBoundsCount > 0) {
        statusEl.className = "cs-resize-status-pill warn";
        statusEl.textContent = `${outOfBoundsCount} element(s) extend beyond ${targetW}×${targetH} — turn on Smart Layout Intelligence or rearrange manually.`;
      } else if (modalSelectedAction === "copy") {
        statusEl.className = "cs-resize-status-pill";
        statusEl.textContent = "Preview ready — creates a separate resized copy and preserves your original design.";
      } else {
        statusEl.className = "cs-resize-status-pill";
        statusEl.textContent = "Preview ready — smart layout, text wrapping & aspect ratios preserved (undoable).";
      }
    }
  }

  function openResizeModal(opts = null) {
    if (!resizeModal) return;
    const isPresetOpts = opts && (opts.width || opts.height);
    modalSelectedAction = "resize";
    modalSmartLayout = resizeMode !== "keep";
    modalTargetPresetName = isPresetOpts ? (opts.presetName || "") : "";
    const mwEl = document.getElementById("cs-modal-w");
    const mhEl = document.getElementById("cs-modal-h");
    if (mwEl) mwEl.value = clampDim(isPresetOpts ? opts.width : docWidth, docWidth);
    if (mhEl) mhEl.value = clampDim(isPresetOpts ? opts.height : docHeight, docHeight);
    updateModalActionUI();
    resizeModal.hidden = false;
    renderResizeModalPreview();
  }

  function closeResizeModal() {
    if (resizeModal) resizeModal.hidden = true;
    resizePreviewSeq += 1;
  }

  document.getElementById("cs-btn-resize")?.addEventListener("click", () => openResizeModal());
  document.getElementById("cs-modal-close")?.addEventListener("click", closeResizeModal);
  document.getElementById("cs-modal-x")?.addEventListener("click", closeResizeModal);
  resizeModal?.addEventListener("click", (e) => {
    if (e.target === resizeModal) closeResizeModal();
  });

  document.querySelectorAll('input[name="cs-modal-resize-mode"]').forEach((inp) => {
    inp.addEventListener("change", () => {
      modalSelectedAction = inp.value === "copy" ? "copy" : "resize";
      updateModalActionUI();
      renderResizeModalPreview();
    });
  });

  document.getElementById("cs-modal-smart-layout")?.addEventListener("change", (e) => {
    modalSmartLayout = Boolean(e.target.checked);
    renderResizeModalPreview();
  });

  document.querySelectorAll("[data-modal-preset-w]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mwEl = document.getElementById("cs-modal-w");
      const mhEl = document.getElementById("cs-modal-h");
      if (mwEl) mwEl.value = btn.dataset.modalPresetW;
      if (mhEl) mhEl.value = btn.dataset.modalPresetH;
      modalTargetPresetName = btn.dataset.modalPresetName || "";
      renderResizeModalPreview();
    });
  });

  document.getElementById("cs-modal-swap")?.addEventListener("click", () => {
    const mwEl = document.getElementById("cs-modal-w");
    const mhEl = document.getElementById("cs-modal-h");
    if (mwEl && mhEl) {
      const tmp = mwEl.value;
      mwEl.value = mhEl.value;
      mhEl.value = tmp;
      modalTargetPresetName = "";
      renderResizeModalPreview();
    }
  });

  ["cs-modal-w", "cs-modal-h"].forEach((id) => {
    let tmr;
    document.getElementById(id)?.addEventListener("input", () => {
      modalTargetPresetName = "";
      clearTimeout(tmr);
      tmr = setTimeout(renderResizeModalPreview, 120);
    });
  });

  async function applyResizeFromModal(forceAction = null) {
    const targetW = clampDim(document.getElementById("cs-modal-w")?.value, docWidth);
    const targetH = clampDim(document.getElementById("cs-modal-h")?.value, docHeight);
    const action = forceAction || modalSelectedAction;
    const mode = modalSmartLayout ? "scale" : "keep";
    syncResizeModeUI(mode);
    closeResizeModal();
    if (action === "copy") {
      await copyAndResizeCanvas(targetW, targetH, modalTargetPresetName || `${targetW} × ${targetH}`, modalSmartLayout);
    } else {
      await resizeCanvas(targetW, targetH, modalTargetPresetName || `${targetW} × ${targetH}`, false, { mode });
    }
  }

  document.getElementById("cs-modal-apply")?.addEventListener("click", () => applyResizeFromModal());
  document.getElementById("cs-modal-copy-apply")?.addEventListener("click", () => applyResizeFromModal("copy"));

  document.getElementById("cs-btn-new-blank")?.addEventListener("click", () => {
    try { localStorage.removeItem(getLocalDraftKey()); } catch (e) {}
    BOOT.template_id = null;
    BOOT.template_slug = "";
    BOOT.template_config = null;
    originalDesignSnapshot = null;
    resizeAnchorSnapshot = null;
    hideTemplateError();
    canvas.clear();
    canvas.setBackgroundColor("#ffffff", () => {
      canvas.renderAll();
      pushHistory();
      renderLayers();
      updateInspector();
    });
  });

  // =========================================================================
  // LEFT RAIL & DRAWER
  // =========================================================================
  const drawer = document.getElementById("cs-drawer");
  const drawerTitle = document.getElementById("cs-drawer-title");
  document.querySelectorAll("[data-rail]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.rail;
      document.querySelectorAll("[data-rail]").forEach((b) => b.classList.toggle("active", b === btn));
      drawer.classList.remove("collapsed");
      if (drawerTitle) drawerTitle.textContent = btn.querySelector("span").textContent;
      document.querySelectorAll("[data-panel]").forEach((p) => { p.hidden = p.dataset.panel !== target; });
      onPanelOpen(target);
    });
  });
  document.getElementById("cs-drawer-close")?.addEventListener("click", () => drawer.classList.toggle("collapsed"));

  const loadedPanels = new Set();
  function onPanelOpen(name) {
    if (name === "templates" && !loadedPanels.has("templates")) { loadedPanels.add("templates"); fetchTemplates(); }
    if (name === "elements" && !loadedPanels.has("elements")) {
      loadedPanels.add("elements");
      renderRecentElements();
      fetchTrendingElements();
      fetchElements(true);
    } else if (name === "elements") {
      renderRecentElements();
    }
    if (name === "photos" && !loadedPanels.has("photos")) { loadedPanels.add("photos"); fetchPhotos(); }
    if (name === "uploads") fetchUploads();
    if (name === "backgrounds" && !loadedPanels.has("backgrounds")) { loadedPanels.add("backgrounds"); fetchBackgrounds(); }
    if (name === "frames" && !loadedPanels.has("frames")) { loadedPanels.add("frames"); fetchFrames(); }
    if (name === "stickers" && !loadedPanels.has("stickers")) { loadedPanels.add("stickers"); fetchSimpleAssets("sticker", "cs-sticker-grid", "cs-sticker-search"); }
    if (name === "graphics" && !loadedPanels.has("graphics")) { loadedPanels.add("graphics"); fetchSimpleAssets("graphic", "cs-graphic-grid", "cs-graphic-search"); }
    if (name === "mydesigns") fetchMyDesigns();
  }

  // =========================================================================
  // ADDING OBJECTS TO CANVAS (TEXT, SHAPES, SVGS, IMAGES, FRAMES, BACKGROUNDS)
  // =========================================================================
  function addTextPreset(kind, pos) {
    const x = pos ? pos.x : docWidth / 2;
    const y = pos ? pos.y : docHeight / 2;
    const presets = {
      heading: { text: "Aarav & Ananya", fontFamily: "Playfair Display", fontSize: 40, fontWeight: "700", name: "Heading" },
      subheading: { text: "Together with their families", fontFamily: "Cormorant Garamond", fontSize: 24, fontWeight: "600", name: "Subheading" },
      body: { text: "Request the honour of your presence at the celebration.", fontFamily: "DM Sans", fontSize: 15, fontWeight: "400", name: "Body Text" },
      custom: { text: "You are warmly invited", fontFamily: "Great Vibes", fontSize: 34, fontWeight: "400", name: "Script Text" },
    };
    const p = presets[kind] || presets.body;
    const txt = new fabric.IText(p.text, {
      left: x,
      top: y,
      originX: "center",
      originY: "center",
      fontFamily: p.fontFamily,
      fontSize: p.fontSize,
      fontWeight: p.fontWeight,
      fill: "#2c221b",
      textAlign: "center",
      layerName: p.name,
    });
    addObjectWithLayer(txt, p.name);
  }

  function addUnicodeText(text, fontFamily) {
    const txt = new fabric.IText(text, {
      left: docWidth / 2,
      top: docHeight / 2,
      originX: "center",
      originY: "center",
      fontFamily: fontFamily || "Noto Sans Gujarati",
      fontSize: 26,
      fill: "#5c0a14",
      textAlign: "center",
      layerName: text.slice(0, 18),
    });
    addObjectWithLayer(txt, txt.layerName);
  }

  function addShape(shape, pos) {
    const x = pos ? pos.x : docWidth / 2;
    const y = pos ? pos.y : docHeight / 2;
    const common = {
      left: x,
      top: y,
      originX: "center",
      originY: "center",
      fill: "#e5be73",
      stroke: "#8e6736",
      strokeWidth: 2,
    };
    let obj;
    if (shape === "rect") {
      obj = new fabric.Rect({ ...common, width: 140, height: 100, layerName: "Rectangle" });
    } else if (shape === "rounded") {
      obj = new fabric.Rect({ ...common, width: 140, height: 100, rx: 18, ry: 18, layerName: "Rounded Box" });
    } else if (shape === "circle") {
      obj = new fabric.Circle({ ...common, radius: 60, layerName: "Circle" });
    } else if (shape === "ellipse") {
      obj = new fabric.Ellipse({ ...common, rx: 80, ry: 52, layerName: "Oval" });
    } else if (shape === "triangle") {
      obj = new fabric.Triangle({ ...common, width: 120, height: 110, layerName: "Triangle" });
    } else if (shape === "star") {
      const pts = [];
      for (let i = 0; i < 10; i++) {
        const r = i % 2 === 0 ? 60 : 26;
        const a = (Math.PI / 5) * i - Math.PI / 2;
        pts.push({ x: r * Math.cos(a), y: r * Math.sin(a) });
      }
      obj = new fabric.Polygon(pts, { ...common, layerName: "Star" });
    } else if (shape === "diamond") {
      obj = new fabric.Polygon([{ x: 0, y: -65 }, { x: 55, y: 0 }, { x: 0, y: 65 }, { x: -55, y: 0 }], { ...common, layerName: "Diamond" });
    } else if (shape === "hexagon") {
      const pts = [];
      for (let i = 0; i < 6; i++) {
        const a = (Math.PI / 3) * i;
        pts.push({ x: 60 * Math.cos(a), y: 60 * Math.sin(a) });
      }
      obj = new fabric.Polygon(pts, { ...common, layerName: "Hexagon" });
    } else if (shape === "heart") {
      obj = new fabric.Path("M 0 30 C -45 -5 -65 -45 -35 -60 C -15 -70 0 -52 0 -42 C 0 -52 15 -70 35 -60 C 65 -45 45 -5 0 30 Z", { ...common, scaleX: 1.3, scaleY: 1.3, layerName: "Heart" });
    } else if (shape === "arch") {
      obj = new fabric.Path("M -60 75 L -60 -15 Q -60 -75 0 -75 Q 60 -75 60 -15 L 60 75 Z", { ...common, fill: "rgba(229,190,115,0.22)", layerName: "Arch Shape" });
    } else if (shape === "line") {
      obj = new fabric.Line([-100, 0, 100, 0], { left: x, top: y, originX: "center", originY: "center", stroke: "#c89d54", strokeWidth: 3, layerName: "Divider Line" });
    } else {
      obj = new fabric.Line([-100, 0, 100, 0], { left: x, top: y, originX: "center", originY: "center", stroke: "#c89d54", strokeWidth: 3, strokeDashArray: [8, 6], layerName: "Dashed Line" });
    }
    addObjectWithLayer(obj, obj.layerName);
  }

  function getVisibleCanvasCenter() {
    if (!viewportEl || !stageEl || !currentZoom) {
      return { x: docWidth / 2, y: docHeight / 2 };
    }
    const vpRect = viewportEl.getBoundingClientRect();
    const stRect = stageEl.getBoundingClientRect();
    const vpCenterX = vpRect.left + vpRect.width / 2;
    const vpCenterY = vpRect.top + vpRect.height / 2;
    const rawX = (vpCenterX - stRect.left) / currentZoom;
    const rawY = (vpCenterY - stRect.top) / currentZoom;
    if (!Number.isFinite(rawX) || !Number.isFinite(rawY)) {
      return { x: docWidth / 2, y: docHeight / 2 };
    }
    return {
      x: Math.max(docWidth * 0.15, Math.min(docWidth * 0.85, rawX)),
      y: Math.max(docHeight * 0.15, Math.min(docHeight * 0.85, rawY)),
    };
  }

  function addSvgAssetToCanvas(asset, pos) {
    const center = pos || getVisibleCanvasCenter();
    const x = center.x;
    const y = center.y;

    if (asset.asset_type === "background") {
      applyBackgroundAsset(asset);
      return;
    }
    if (asset.asset_type === "frame") {
      addPhotoFrame(asset.frame_shape || "circle", asset.name, center);
      recordRecentElement(asset);
      return;
    }

    const placeVectorGroup = (objects, options) => {
      const grp = fabric.util.groupSVGElements(objects || [], options || {});
      const maxSpan = asset.asset_type === "graphic" ? docWidth * 0.82 : Math.min(docWidth, docHeight) * 0.30;
      const w = grp.width || 150;
      const h = grp.height || 150;
      const scale = Math.min(maxSpan / w, maxSpan / h);
      grp.set({
        left: x,
        top: y,
        originX: "center",
        originY: "center",
        scaleX: scale,
        scaleY: scale,
        isVector: true,
        selectable: true,
        evented: true,
        layerName: asset.name,
      });
      addObjectWithLayer(grp, asset.name);
      recordRecentElement(asset);
    };

    if (asset.svg_content) {
      fabric.loadSVGFromString(asset.svg_content, placeVectorGroup);
    } else if (asset.file_url && /\.svg(\?|$)/i.test(asset.file_url)) {
      fabric.loadSVGFromURL(asset.file_url, placeVectorGroup);
    } else if (asset.file_url) {
      addImageUrlToCanvas(asset.file_url, asset.name, center);
      recordRecentElement(asset);
    }
  }

  function buildClipShapeForFrame(shape, size) {
    const half = size / 2;
    if (shape === "circle") return new fabric.Circle({ radius: half, originX: "center", originY: "center" });
    if (shape === "square") return new fabric.Rect({ width: size, height: size, originX: "center", originY: "center" });
    if (shape === "rounded") return new fabric.Rect({ width: size, height: size, rx: 24, ry: 24, originX: "center", originY: "center" });
    if (shape === "oval") return new fabric.Ellipse({ rx: half * 0.84, ry: half * 1.1, originX: "center", originY: "center" });
    if (shape === "royal-arch") {
      return new fabric.Path(`M ${-half * 0.82} ${half} L ${-half * 0.82} ${-half * 0.15} Q ${-half * 0.82} ${-half} 0 ${-half} Q ${half * 0.82} ${-half} ${half * 0.82} ${-half * 0.15} L ${half * 0.82} ${half} Z`, { originX: "center", originY: "center" });
    }
    if (shape === "heart-frame") {
      return new fabric.Path("M 0 65 C -55 25 -80 -22 -45 -45 C -20 -60 0 -38 0 -24 C 0 -38 20 -60 45 -45 C 80 -22 55 25 0 65 Z", {
        originX: "center", originY: "center", scaleX: size / 145, scaleY: size / 145
      });
    }
    return new fabric.Circle({ radius: half, originX: "center", originY: "center" });
  }

  function addPhotoFrame(frameShape, name, pos) {
    const size = 170;
    const x = pos ? pos.x : docWidth / 2;
    const y = pos ? pos.y : docHeight / 2;
    const shapeObj = buildClipShapeForFrame(frameShape, size);
    shapeObj.set({
      fill: "#e2e8f0",
      stroke: "#c89d54",
      strokeWidth: 4,
    });
    const label = new fabric.Text("Drop Photo Here", {
      fontSize: 13,
      fontFamily: "DM Sans",
      fill: "#64748b",
      originX: "center",
      originY: "center",
    });
    const grp = new fabric.Group([shapeObj, label], {
      left: x,
      top: y,
      originX: "center",
      originY: "center",
      isFrame: true,
      frameShape: frameShape || "circle",
      layerName: name || "Photo Frame",
    });
    addObjectWithLayer(grp, grp.layerName);
  }

  function placeImageIntoFrame(frameObj, imageUrl, title) {
    const targetPos = frameObj.getCenterPoint();
    const frameW = frameObj.getScaledWidth();
    const frameShape = frameObj.frameShape || "circle";

    fabric.Image.fromURL(imageUrl, (img) => {
      const clip = buildClipShapeForFrame(frameShape, frameW);
      const coverScale = Math.max(frameW / img.width, frameW / img.height);
      img.set({
        originX: "center",
        originY: "center",
        scaleX: coverScale,
        scaleY: coverScale,
      });

      const borderRing = buildClipShapeForFrame(frameShape, frameW);
      borderRing.set({ fill: "transparent", stroke: "#c89d54", strokeWidth: 4 });

      const container = new fabric.Group([img, borderRing], {
        left: targetPos.x,
        top: targetPos.y,
        originX: "center",
        originY: "center",
        clipPath: clip,
        isFramedPhoto: true,
        frameShape: frameShape,
        framePhotoMeta: { baseScale: coverScale, zoom: 1, panX: 0, panY: 0 },
        layerName: `Framed: ${title || "Photo"}`,
      });

      const idx = canvas.getObjects().indexOf(frameObj);
      canvas.remove(frameObj);
      canvas.add(container);
      if (idx >= 0) canvas.moveTo(container, idx);
      canvas.setActiveObject(container);
      canvas.renderAll();
      pushHistory();
      renderLayers();
      updateInspector();
    }, { crossOrigin: "anonymous" });
  }

  let pendingReplaceImageTarget = null;

  async function replaceImageObjectWithUrl(target, url, label) {
    if (!target) return;
    if (target.isFrame || target.isFramedPhoto) {
      placeImageIntoFrame(target, url, label);
      return;
    }
    const nextImg = await loadImageAsync(url, true);
    const prevW = target.getScaledWidth();
    const prevH = target.getScaledHeight();
    const idx = canvas.getObjects().indexOf(target);
    const scale = Math.min(prevW / (nextImg.width || prevW), prevH / (nextImg.height || prevH));
    nextImg.set({
      left: target.left,
      top: target.top,
      originX: target.originX,
      originY: target.originY,
      angle: target.angle || 0,
      opacity: target.opacity ?? 1,
      scaleX: scale,
      scaleY: scale,
      isBackgroundArt: target.isBackgroundArt || false,
      isFlattenedOriginal: target.isFlattenedOriginal || false,
      layerRole: target.layerRole || "",
      layerName: target.layerName || label || "Image",
    });
    if (target.maskShape && target.maskShape !== "none") {
      applyImageMaskShape(nextImg, target.maskShape);
    }
    canvas.remove(target);
    canvas.add(nextImg);
    if (idx >= 0) canvas.moveTo(nextImg, idx);
    canvas.setActiveObject(nextImg);
    canvas.requestRenderAll();
    pushHistory();
    renderLayers();
    updateInspector();
  }

  function addImageUrlToCanvas(url, title, pos, targetFrame) {
    if (pendingReplaceImageTarget && canvas.getObjects().includes(pendingReplaceImageTarget)) {
      const rep = pendingReplaceImageTarget;
      pendingReplaceImageTarget = null;
      replaceImageObjectWithUrl(rep, url, title)
        .then(() => showToast("Photo replaced."))
        .catch(() => showToast("Failed to replace image.", true));
      return;
    }
    const active = targetFrame || canvas.getActiveObject();
    if (active && (active.isFrame || active.isFramedPhoto) && targetFrame !== false) {
      placeImageIntoFrame(active, url, title);
      return;
    }
    if (active && active.type === "image" && !active.isBackgroundArt && targetFrame === undefined) {
      // keep normal add unless replace mode explicitly requested
    }
    const center = pos || getVisibleCanvasCenter();
    const x = center.x;
    const y = center.y;
    loadImageAsync(url, true)
      .then((img) => {
        const maxDim = Math.min(docWidth, docHeight) * 0.42;
        const scale = Math.min(1, maxDim / Math.max(img.width || 200, img.height || 200));
        img.set({
          left: x,
          top: y,
          originX: "center",
          originY: "center",
          scaleX: scale,
          scaleY: scale,
          selectable: true,
          evented: true,
          layerName: title || "Uploaded Photo",
        });
        addObjectWithLayer(img, img.layerName);
      })
      .catch(() => showToast("Could not load image asset.", true));
  }

  function removeReplaceableBackgroundArtLayers(keepFlattened = true) {
    const toRemove = [];
    canvas.getObjects().forEach((o) => {
      if ((o.isBackgroundArt || o.isProceduralFrame) && (!keepFlattened || !o.isFlattenedOriginal)) {
        toRemove.push(o);
      } else if (keepFlattened && (o.isFlattenedOriginal || o.isTextCoverPatch)) {
        // Hide preserved flattened backup & its cream cover patches non-destructively so new backgrounds show through cleanly
        o.set({ visible: false });
      }
    });
    if (toRemove.length) {
      toRemove.forEach((o) => canvas.remove(o));
    }
    return toRemove.length;
  }

  async function applyBackgroundAsset(asset) {
    try {
      let img;
      if (asset.svg_content) {
        img = await loadImageAsync(svgToDataUrl(asset.svg_content), false);
      } else if (asset.file_url) {
        img = await loadImageAsync(asset.file_url, true);
      } else {
        return;
      }
      removeReplaceableBackgroundArtLayers(true);
      const scale = Math.max(docWidth / (img.width || docWidth), docHeight / (img.height || docHeight));
      img.set({
        originX: "center",
        originY: "center",
        left: docWidth / 2,
        top: docHeight / 2,
        scaleX: scale,
        scaleY: scale,
      });
      canvas.setBackgroundImage(img, () => {
        canvas.requestRenderAll();
        pushHistory();
        renderLayers();
      });
    } catch (err) {
      console.warn("Background load failed:", err);
      showToast("Failed to load background asset.", true);
    }
  }

  // =========================================================================
  // LOAD INVITATION TEMPLATE INTO FULLY EDITABLE FABRIC OBJECTS
  // =========================================================================
  async function loadTemplateConfigOntoCanvas(cfg) {
    if (!cfg) {
      hideLoading();
      showTemplateError(
        "Template not found",
        "No valid template configuration was provided.",
        null
      );
      return;
    }
    const mySeq = ++templateLoadSeq;
    hideTemplateError();
    showLoading("Preparing fonts & invitation artwork...");
    const flatBanner = document.getElementById("cs-flattened-banner");
    if (flatBanner) flatBanner.hidden = !Boolean(cfg.is_flattened);

    try {
      const hasJson = hasValidDesignJson(cfg);
      const hasDefs = hasValidProceduralDefaults(cfg);
      if (!hasJson && !hasDefs) {
        canvas.discardActiveObject();
        canvas.clear();
        await new Promise((res) => canvas.setBackgroundColor("#ffffff", res));
        canvas.requestRenderAll();
        fitZoom();
        pages = [{ page_number: 1, name: "Page 1", background_color: "#ffffff", canvas_json: { version: "5.3.0", objects: [] } }];
        renderPageTabs();
        renderLayers();
        updateInspector();
        hideLoading();
        setStatus("Missing Design JSON");
        showTemplateError(
          `Missing Editable Design JSON for "${cfg.title || "Selected Template"}"`,
          "This template can still be previewed in the gallery, but it has no editable Fabric.js Design JSON or procedural design data. Upload or paste valid Design JSON (or a .zip template bundle) in Django Admin.",
          cfg
        );
        return;
      }
      if (hasJson && cfg.has_available_assets === false) {
        const missingList = Array.isArray(cfg.missing_assets) && cfg.missing_assets.length
          ? ` Missing files: ${cfg.missing_assets.join(", ")}.`
          : "";
        canvas.discardActiveObject();
        canvas.clear();
        await new Promise((res) => canvas.setBackgroundColor("#ffffff", res));
        canvas.requestRenderAll();
        fitZoom();
        pages = [{ page_number: 1, name: "Page 1", background_color: "#ffffff", canvas_json: { version: "5.3.0", objects: [] } }];
        renderPageTabs();
        renderLayers();
        updateInspector();
        hideLoading();
        setStatus("Missing Assets");
        showTemplateError(
          `Missing Asset Files for "${cfg.title || "Selected Template"}"`,
          `This template's Design JSON references asset files that are not available on the server.${missingList}`,
          cfg
        );
        return;
      }

      // Support Admin-uploaded complete Fabric.js Design JSON (single or multi-page)
      const rawJson = cfg.canvas_json;
      if (hasJson) {
        const targetW = Number(rawJson.width || cfg.canvas_width || docWidth || 500);
        const targetH = Number(rawJson.height || cfg.canvas_height || docHeight || 700);
        const urlOverrodeDims = window.location.search.includes("width=") || window.location.search.includes("height=");
        if (targetW >= 120 && targetH >= 120 && (targetW !== docWidth || targetH !== docHeight) && !urlOverrodeDims) {
          syncDimensionUI(targetW, targetH, `${cfg.orientation || "portrait"} (${targetW}×${targetH})`);
        }
        if (Array.isArray(rawJson.pages) && rawJson.pages.length) {
          pages = rawJson.pages.map((p, i) => ({
            page_number: p.page_number || i + 1,
            name: p.name || `Page ${i + 1}`,
            background_color: p.background_color || p.canvas_json?.background || cfg.theme_color || "#fbf6ee",
            canvas_json: p.canvas_json || (Array.isArray(p.objects) ? p : {}),
          }));
          activePageIdx = 0;
          if (!await loadCanvasJsonSafely(pages[0].canvas_json, pages[0].background_color, true)) {
            throw new Error("The first template page could not be loaded.");
          }
        } else {
          const bgFallback = rawJson.background || "#ffffff";
          pages = [{ page_number: 1, name: "Page 1", background_color: bgFallback, canvas_json: rawJson }];
          activePageIdx = 0;
          if (!await loadCanvasJsonSafely(rawJson, bgFallback, true)) {
            throw new Error("The template design could not be loaded.");
          }
        }
        if (urlOverrodeDims && targetW >= 120 && targetH >= 120 && (targetW !== docWidth || targetH !== docHeight)) {
          canvas.setZoom(1);
          canvas.setDimensions({ width: docWidth, height: docHeight });
          await transformCanvasForResize(canvas, targetW, targetH, docWidth, docHeight);
          refreshAllTextDimensions();
          fitZoom();
          historyStack = [];
          historyIdx = -1;
          pushHistory(true);
        }
        captureOriginalDesignSnapshot(true);
        if (Array.isArray(cfg.ocr_regions) && cfg.ocr_regions.length && typeof window.__inviteoraLoadOcrRegions === "function") {
          window.__inviteoraLoadOcrRegions(cfg.ocr_regions);
        }
        setStatus("Ready");
        return;
      }

      const bg = cfg.theme_color || "#fbf6ee";
      const accent = cfg.accent_color || "#c89d54";
      const txt = cfg.text_color || "#3c2a1e";
      const headFont = cfg.heading_font || "Playfair Display";
      const scriptFont = cfg.script_font || "Great Vibes";
      const bodyFont = cfg.font_family || "DM Sans";
      const defs = cfg.defaults || {};

      // 1. Load required fonts BEFORE creating Fabric text objects
      await ensureFontsLoaded([
        { family: headFont, weight: "700" },
        { family: headFont, weight: "400" },
        { family: scriptFont, weight: "400" },
        { family: scriptFont, weight: "600" },
        { family: bodyFont, weight: "400" },
        { family: bodyFont, weight: "600" },
        { family: bodyFont, weight: "700" },
      ]);
      if (mySeq !== templateLoadSeq) return;

      restoringHistory = true;
      canvas.discardActiveObject();
      canvas.clear();
      await new Promise((res) => canvas.setBackgroundColor(bg, res));
      if (mySeq !== templateLoadSeq) return;

      // 2. Load responsive explicit-pixel structural border frame SVG (separating corner florals/garlands)
      const borderBuilder = window.InviteoraArtwork?.buildStudioBorderOnlySVG || window.InviteoraArtwork?.buildStudioFrameSVG;
      if (borderBuilder) {
        try {
          const borderSvg = borderBuilder({ ...cfg, hide_motif: true }, docWidth, docHeight);
          const bgImg = await loadImageAsync(svgToDataUrl(borderSvg), false);
          if (mySeq !== templateLoadSeq) return;
          bgImg.set({
            left: docWidth / 2,
            top: docHeight / 2,
            originX: "center",
            originY: "center",
            scaleX: docWidth / (bgImg.width || docWidth),
            scaleY: docHeight / (bgImg.height || docHeight),
            isBorderFrame: true,
            isProceduralFrame: true,
            frameStyleConfig: {
              background_color: bg,
              secondary_color: cfg.secondary_color,
              theme_color: bg,
              accent_color: accent,
              layout_style: cfg.layout_style,
              texture_style: cfg.texture_style,
            },
            layerName: "Border Frame",
          });
          canvas.add(bgImg);
          canvas.sendToBack(bgImg);
        } catch (err) {
          console.warn("Decorative frame load failed:", err);
          showToast("Decorative border could not be loaded; using solid background.", true);
        }
      }

      // 2b. Load movable decorative elements (flowers, garlands, corner ornaments) as independent layers
      if (window.InviteoraArtwork?.buildStudioDecorLayers) {
        try {
          const decorSpecs = window.InviteoraArtwork.buildStudioDecorLayers(cfg, docWidth, docHeight) || [];
          for (const dSpec of decorSpecs) {
            const dImg = await loadImageAsync(svgToDataUrl(dSpec.svg), false);
            if (mySeq !== templateLoadSeq) return;
            dImg.set({
              left: dSpec.left,
              top: dSpec.top,
              originX: "center",
              originY: "center",
              isDecorativeElement: true,
              selectable: true,
              evented: true,
              layerName: dSpec.name || "Decorative Element",
            });
            canvas.add(dImg);
          }
        } catch (err) {
          console.warn("Decor layers load failed:", err);
        }
      }

      // 3. Load center illustration / motif (or couple photo placeholder) as its own editable layer
      const layoutScale = Math.max(0.68, Math.min(docWidth / 500, docHeight / 700));
      let motifObj = null;
      if (cfg.motif_key && cfg.motif_key !== "none" && window.InviteoraArtwork?.buildMotifSVG) {
        const motifSvg = window.InviteoraArtwork.buildMotifSVG(cfg);
        if (motifSvg) {
          try {
            const mImg = await loadImageAsync(svgToDataUrl(motifSvg), false);
            if (mySeq !== templateLoadSeq) return;
            const targetMotifSize = Math.round((docWidth > docHeight ? 78 : 94) * layoutScale);
            const mScale = targetMotifSize / (mImg.width || 120);
            mImg.set({
              left: docWidth / 2,
              top: docHeight * 0.23,
              originX: "center",
              originY: "center",
              scaleX: mScale,
              scaleY: mScale,
              layerName: cfg.category_slug === "wedding" ? "Couple Illustration" : "Center Illustration",
              layerRole: "couple_photo",
            });
            motifObj = mImg;
          } catch (err) {
            console.warn("Motif load failed:", err);
          }
        }
      }

      // 4. Create all text objects independently (Groom Name, Bride Name, Heading, Date, Time, Venue, Family, Message)
      const cx = docWidth / 2;
      const maxTextW = Math.max(180, Math.min(400, docWidth * 0.74));
      const fScale = Math.max(0.72, Math.min(docWidth / 500, docHeight / 700));

      const hostRaw = String(defs.host_names || cfg.title || "Aarav & Ananya").trim();
      const coupleParts = hostRaw.split(/\s*(?:&|\band\b|\+|♥)\s*/i).map((s) => s.trim()).filter(Boolean);
      const hasSplitCouple = (defs.groom_name && defs.bride_name) || (coupleParts.length === 2 && ["wedding", "engagement", "haldi", "mehndi", "sangeet", "reception", "save-the-date"].includes(cfg.category_slug));
      const groomTxt = defs.groom_name || (coupleParts[0] || "Aarav");
      const brideTxt = defs.bride_name || (coupleParts[1] || "Ananya");
      const headingTxt = defs.heading || (cfg.category ? `${cfg.category} Invitation` : "Wedding Invitation");

      const specs = [
        { kind: "text", weightSlot: 0.08, text: (defs.top_blessing || "YOU ARE INVITED").toUpperCase(), fontFamily: bodyFont, fontSize: Math.round(10.5 * fScale), fontWeight: "700", fill: accent, charSpacing: Math.round(140 * fScale), name: "Top Blessing", role: "top_blessing" },
      ];
      if (motifObj) {
        specs.push({ kind: "motif", weightSlot: 0.19, obj: motifObj, name: motifObj.layerName || "Center Illustration" });
      }
      specs.push(
        { kind: "text", weightSlot: motifObj ? 0.28 : 0.17, text: headingTxt, fontFamily: scriptFont, fontSize: Math.round(21 * fScale), fontWeight: "400", fill: accent, name: "Invitation Heading", role: "invitation_heading" },
        { kind: "text", weightSlot: motifObj ? 0.34 : 0.24, text: defs.invite_line || "Warmly invite you to celebrate", fontFamily: bodyFont, fontSize: Math.round(11.5 * fScale), fontWeight: "500", fill: txt, name: "Family Names / Intro", role: "family_names" }
      );
      if (hasSplitCouple) {
        specs.push(
          { kind: "text", weightSlot: motifObj ? 0.415 : 0.33, text: groomTxt, fontFamily: headFont, fontSize: Math.round(33 * fScale), fontWeight: "700", fill: txt, name: "Groom Name", role: "groom_name" },
          { kind: "text", weightSlot: motifObj ? 0.475 : 0.40, text: "&", fontFamily: scriptFont, fontSize: Math.round(20 * fScale), fontWeight: "400", fill: accent, name: "Ampersand", role: "ampersand" },
          { kind: "text", weightSlot: motifObj ? 0.535 : 0.47, text: brideTxt, fontFamily: headFont, fontSize: Math.round(33 * fScale), fontWeight: "700", fill: txt, name: "Bride Name", role: "bride_name" }
        );
      } else {
        specs.push(
          { kind: "text", weightSlot: motifObj ? 0.45 : 0.37, text: hostRaw, fontFamily: headFont, fontSize: Math.round(35 * fScale), fontWeight: "700", fill: txt, name: "Couple / Host Names", role: "host_names" }
        );
      }
      specs.push(
        { kind: "text", weightSlot: 0.59, text: "✦  ❧  ✦", fontFamily: "Georgia", fontSize: Math.round(14 * fScale), fontWeight: "400", fill: accent, name: "Ornament Divider", role: "decor_divider" },
        { kind: "text", weightSlot: 0.65, text: defs.event_date || "Sunday, 18 February 2027", fontFamily: headFont, fontSize: Math.round(17 * fScale), fontWeight: "700", fill: accent, name: "Wedding Date", role: "wedding_date" },
        { kind: "text", weightSlot: 0.71, text: defs.event_time || "7:00 PM Onwards", fontFamily: bodyFont, fontSize: Math.round(12.5 * fScale), fontWeight: "600", fill: txt, name: "Wedding Time", role: "wedding_time" },
        { kind: "text", weightSlot: 0.77, text: defs.venue || "The Grand Palace, Jaipur", fontFamily: bodyFont, fontSize: Math.round(13 * fScale), fontWeight: "500", fill: txt, name: "Venue", role: "venue" },
        { kind: "text", weightSlot: 0.83, text: defs.message || "Your presence will make our day unforgettable.", fontFamily: bodyFont, fontSize: Math.round(11.5 * fScale), fontWeight: "400", fill: txt, name: "Invitation Message", role: "invitation_message" },
        { kind: "text", weightSlot: 0.89, text: (defs.rsvp_text || "WITH LOVE & JOY").toUpperCase(), fontFamily: bodyFont, fontSize: Math.round(9.5 * fScale), fontWeight: "700", fill: accent, charSpacing: Math.round(120 * fScale), name: "RSVP / Footer", role: "rsvp_footer" }
      );

      // Instantiate objects and measure heights
      const items = specs.map((sp) => {
        if (sp.kind === "motif") {
          return { ...sp, h: sp.obj.getScaledHeight() };
        }
        const tb = new fabric.Textbox(sp.text, {
          left: cx,
          top: docHeight * sp.weightSlot,
          width: maxTextW,
          originX: "center",
          originY: "center",
          textAlign: "center",
          fontFamily: sp.fontFamily,
          fontSize: Math.max(9, sp.fontSize),
          fontWeight: sp.fontWeight,
          fill: sp.fill,
          charSpacing: sp.charSpacing || 0,
          lineHeight: 1.15,
          layerName: sp.name,
          layerRole: sp.role || "",
        });
        tb.initDimensions();
        return { ...sp, obj: tb, h: tb.height || sp.fontSize * 1.25 };
      });

      // 5. Anti-overlap vertical layout distribution within safe frame bounds
      const deepTopLayouts = ["pastel-scallop", "marigold-toran", "palace-domes", "baby-cloud-frame", "gujarati-bandhani"];
      const topSafeOffset = cfg.layout_style === "mughal-arch"
        ? Math.max(104, docHeight * 0.165)
        : deepTopLayouts.includes(cfg.layout_style)
          ? Math.max(88, docHeight * 0.142)
          : Math.max(64, docHeight * 0.105);
      const bottomSafeOffset = Math.max(72, docHeight * 0.115);
      const safeTop = topSafeOffset;
      const safeBottom = docHeight - bottomSafeOffset;
      const availH = Math.max(120, safeBottom - safeTop);

      const totalContentH = items.reduce((acc, it) => acc + it.h, 0);
      const minGap = Math.max(4, Math.round(7 * fScale));
      if (totalContentH + minGap * (items.length - 1) > availH) {
        const shrink = Math.max(0.65, (availH - minGap * (items.length - 1)) / Math.max(1, totalContentH));
        items.forEach((it) => {
          if (it.kind === "motif") {
            it.obj.set({ scaleX: it.obj.scaleX * shrink, scaleY: it.obj.scaleY * shrink });
            it.h = it.obj.getScaledHeight();
          } else {
            it.obj.set("fontSize", Math.max(8.5, Math.round(it.obj.fontSize * shrink * 10) / 10));
            it.obj.initDimensions();
            it.h = it.obj.height;
          }
        });
      }

      // Compute final center Y positions guaranteeing positive gap and bounds
      const finalContentH = items.reduce((acc, it) => acc + it.h, 0);
      const extraSpace = Math.max(0, availH - finalContentH);
      const gap = extraSpace / Math.max(1, items.length - 1);
      // Use proportional ideal Y clamped between prevBottom + minGap and safeBottom
      let cursorY = safeTop;
      items.forEach((it, idx) => {
        const idealCenter = safeTop + (idx === 0 ? it.h / 2 : (availH * (it.weightSlot - 0.08) / 0.80));
        const minCenter = cursorY + it.h / 2;
        const remainingAfter = items.slice(idx + 1).reduce((a, b) => a + b.h + Math.min(gap, minGap), 0);
        const maxCenter = safeBottom - remainingAfter - it.h / 2;
        const center = Math.max(minCenter, Math.min(maxCenter, Math.max(minCenter, idealCenter)));
        it.obj.set({ left: cx, top: center });
        it.obj.setCoords();
        cursorY = center + it.h / 2 + Math.min(gap, minGap);
      });

      items.forEach((it) => canvas.add(it.obj));
      canvas.requestRenderAll();
      fitZoom();
      restoringHistory = false;
      historyStack = [];
      historyIdx = -1;
      pushHistory(true);
      captureOriginalDesignSnapshot(true);
      setStatus("Ready");
      renderLayers();
      updateInspector();
    } catch (err) {
      console.error("Template load error:", err);
      restoringHistory = false;
      showTemplateError(
        `Could not load "${cfg.title || "Selected Template"}"`,
        "The editable design could not be loaded completely. Check that the Fabric.js JSON and all referenced assets are valid and available.",
        cfg
      );
      setStatus("Load error");
    } finally {
      hideLoading();
    }
  }

  // =========================================================================
  // SEARCHABLE ASSET FETCHERS + DRAG & DROP
  // =========================================================================
  function bindTileDragAndClick(tile, payload, onClick) {
    tile.draggable = true;
    tile.addEventListener("dragstart", () => { dragPayload = payload; });
    tile.addEventListener("click", onClick);
  }

  function renderAssetTile(asset) {
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "cs-asset-tile";
    tile.title = asset.name;
    const thumbHtml = asset.svg_content
      ? asset.svg_content
      : `<img loading="lazy" src="${asset.thumbnail_url || asset.file_url}" alt="${asset.name}">`;
    tile.innerHTML = `
      ${asset.is_premium ? '<span class="cs-pro-pill">PRO</span>' : ""}
      <button type="button" class="cs-asset-fav-btn ${asset.is_favorite ? "active" : ""}" title="Save to Favorites" aria-label="Save to Favorites">&#9829;</button>
      ${thumbHtml}
      <small>${asset.name}</small>
    `;
    const favBtn = tile.querySelector(".cs-asset-fav-btn");
    favBtn?.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        const csrf = document.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
        const r = await fetch("/api/assets/favorite/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
          body: JSON.stringify({ asset_id: asset.id }),
        });
        if (r.ok) {
          const d = await r.json();
          favBtn.classList.toggle("active", Boolean(d.is_favorite));
        }
      } catch (_) {}
    });
    bindTileDragAndClick(tile, { kind: "asset", asset }, () => {
      addSvgAssetToCanvas(asset);
      if (asset.id) {
        const csrf = document.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
        fetch("/api/assets/usage/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
          body: JSON.stringify({ asset_id: asset.id, action: "add_to_canvas" }),
        }).catch(() => {});
      }
    });
    return tile;
  }

  // Elements Panel (Multilingual search + Categories + Subcategories + Recent + Trending)
  const RECENT_ELEMENTS_KEY = "inviteora_recent_elements_v1";
  let elPage = 1;
  let elRequestSeq = 0;

  function loadRecentElements() {
    try {
      const raw = localStorage.getItem(RECENT_ELEMENTS_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function renderRecentElements() {
    const wrap = document.getElementById("cs-el-recent-wrap");
    const grid = document.getElementById("cs-el-recent-grid");
    if (!wrap || !grid) return;
    const recent = loadRecentElements();
    const q = (document.getElementById("cs-el-search")?.value || "").trim();
    const cat = document.getElementById("cs-el-cat")?.value || "all";
    if (!recent.length || q || cat !== "all") {
      wrap.hidden = true;
      grid.innerHTML = "";
      return;
    }
    wrap.hidden = false;
    grid.innerHTML = "";
    recent.forEach((a) => grid.appendChild(renderAssetTile(a)));
  }

  function recordRecentElement(asset) {
    if (!asset || !asset.name) return;
    try {
      const compact = {
        id: asset.id,
        name: asset.name,
        slug: asset.slug,
        asset_type: asset.asset_type,
        svg_content: asset.svg_content || "",
        file_url: asset.file_url || "",
        thumbnail_url: asset.thumbnail_url || "",
        frame_shape: asset.frame_shape || "",
        is_premium: Boolean(asset.is_premium),
      };
      const prev = loadRecentElements().filter((x) => x.id !== compact.id && x.name !== compact.name);
      const next = [compact, ...prev].slice(0, 6);
      localStorage.setItem(RECENT_ELEMENTS_KEY, JSON.stringify(next));
      renderRecentElements();
    } catch {}
  }

  document.getElementById("cs-el-recent-clear")?.addEventListener("click", () => {
    try { localStorage.removeItem(RECENT_ELEMENTS_KEY); } catch {}
    renderRecentElements();
  });

  async function fetchTrendingElements() {
    const wrap = document.getElementById("cs-el-trending-wrap");
    const grid = document.getElementById("cs-el-trending-grid");
    if (!wrap || !grid) return;
    try {
      const resp = await fetch("/api/assets/?type=library&featured=1&sort=trending&per_page=6");
      const data = await resp.json();
      grid.innerHTML = "";
      (data.results || []).forEach((a) => grid.appendChild(renderAssetTile(a)));
      updateElementsSectionVisibility();
    } catch {}
  }

  function updateElementsSectionVisibility() {
    const q = (document.getElementById("cs-el-search")?.value || "").trim();
    const cat = document.getElementById("cs-el-cat")?.value || "all";
    const subcat = document.getElementById("cs-el-subcat")?.value || "all";
    const clearBtn = document.getElementById("cs-el-clear");
    if (clearBtn) clearBtn.hidden = !q;
    const isDefaultView = !q && cat === "all" && subcat === "all";
    const trendingWrap = document.getElementById("cs-el-trending-wrap");
    const trendingGrid = document.getElementById("cs-el-trending-grid");
    if (trendingWrap) {
      trendingWrap.hidden = !isDefaultView || !trendingGrid?.children?.length;
    }
    renderRecentElements();
    const lbl = document.getElementById("cs-el-results-label");
    if (lbl) {
      lbl.textContent = q ? `SEARCH: "${q.toUpperCase()}"` : (cat !== "all" ? "FILTERED ELEMENTS" : "ALL ELEMENTS");
    }
  }

  function syncCategoryControls(categories, activeCat) {
    const catSel = document.getElementById("cs-el-cat");
    const pillsWrap = document.getElementById("cs-el-tags");
    if (Array.isArray(categories) && categories.length) {
      if (catSel) {
        const currentVal = activeCat || catSel.value || "all";
        catSel.innerHTML = '<option value="all">All Categories</option>';
        categories.forEach((c) => {
          const opt = document.createElement("option");
          opt.value = c.slug;
          opt.textContent = c.name;
          catSel.appendChild(opt);
        });
        catSel.value = currentVal;
      }
      if (pillsWrap) {
        pillsWrap.innerHTML = "";
        const allBtn = document.createElement("button");
        allBtn.type = "button";
        allBtn.dataset.cat = "all";
        allBtn.textContent = "All";
        allBtn.classList.toggle("active", (activeCat || "all") === "all");
        pillsWrap.appendChild(allBtn);
        categories.forEach((c) => {
          const b = document.createElement("button");
          b.type = "button";
          b.dataset.cat = c.slug;
          b.textContent = c.name;
          b.classList.toggle("active", activeCat === c.slug);
          pillsWrap.appendChild(b);
        });
      }
    }
  }

  function syncSubcategoryControls(subcategories, activeCat, activeSubcat) {
    const wrap = document.getElementById("cs-el-subcat-wrap");
    const subSel = document.getElementById("cs-el-subcat");
    const chips = document.getElementById("cs-el-subcat-chips");
    if (!wrap || !subSel || !chips) return;
    if (activeCat === "all" || !Array.isArray(subcategories) || !subcategories.length) {
      wrap.hidden = true;
      subSel.innerHTML = '<option value="all">All Subcategories</option>';
      subSel.value = "all";
      chips.innerHTML = "";
      return;
    }
    wrap.hidden = false;
    subSel.innerHTML = '<option value="all">All Subcategories</option>';
    chips.innerHTML = "";
    const allChip = document.createElement("button");
    allChip.type = "button";
    allChip.dataset.subcat = "all";
    allChip.textContent = "All";
    allChip.classList.toggle("active", activeSubcat === "all");
    chips.appendChild(allChip);
    subcategories.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.slug;
      opt.textContent = s.name;
      subSel.appendChild(opt);

      const b = document.createElement("button");
      b.type = "button";
      b.dataset.subcat = s.slug;
      b.textContent = s.name;
      b.classList.toggle("active", activeSubcat === s.slug);
      chips.appendChild(b);
    });
    subSel.value = subcategories.some((s) => s.slug === activeSubcat) ? activeSubcat : "all";
  }

  async function fetchElements(reset = false) {
    if (reset) elPage = 1;
    const seq = ++elRequestSeq;
    const q = (document.getElementById("cs-el-search")?.value || "").trim();
    const cat = document.getElementById("cs-el-cat")?.value || "all";
    const subcat = document.getElementById("cs-el-subcat")?.value || "all";
    const prem = document.getElementById("cs-el-premium")?.value || "all";
    const sort = document.getElementById("cs-el-sort")?.value || "relevant";
    const style = document.getElementById("cs-el-style")?.value || "all";
    const color = document.getElementById("cs-el-color")?.value || "all";
    const collection = document.getElementById("cs-el-collection")?.value || "all";
    const activeMode = document.querySelector("#cs-el-mode-tabs button.active")?.dataset.mode || "all";
    const grid = document.getElementById("cs-el-grid");
    const moreBtn = document.getElementById("cs-el-more");
    const countEl = document.getElementById("cs-el-count");
    if (!grid) return;

    updateElementsSectionVisibility();
    let modeParams = "";
    if (activeMode === "trending") modeParams = "&trending=1&sort=trending";
    else if (activeMode === "popular") modeParams = "&popular=1&sort=popular";
    else if (activeMode === "recent") modeParams = "&recent=1";
    else if (activeMode === "favorites") modeParams = "&favorites=1";
    const activeType = document.querySelector("#cs-el-type-tabs button.active")?.dataset.type || "library";
    const url = `/api/assets/?type=${encodeURIComponent(activeType)}&q=${encodeURIComponent(q)}&category=${encodeURIComponent(cat)}&subcategory=${encodeURIComponent(subcat)}&premium=${encodeURIComponent(prem)}&sort=${encodeURIComponent(sort)}&style=${encodeURIComponent(style)}&color=${encodeURIComponent(color)}&collection=${encodeURIComponent(collection)}${modeParams}&page=${elPage}&per_page=24`;
    const resp = await fetch(url);
    if (!resp.ok) {
      if (seq === elRequestSeq && reset) {
        grid.innerHTML = '<p class="cs-hint" style="grid-column:1/-1">Could not load elements. Please try again.</p>';
      }
      return;
    }
    const data = await resp.json();
    if (seq !== elRequestSeq) return;

    if (reset) {
      syncCategoryControls(data.categories, cat);
      syncSubcategoryControls(data.subcategories, cat, subcat);
      grid.innerHTML = "";
    }
    (data.results || []).forEach((a) => grid.appendChild(renderAssetTile(a)));
    if (!data.results?.length && reset) {
      grid.innerHTML = '<p class="cs-hint" style="grid-column:1/-1">No matching elements found. Try another keyword or clear filters.</p>';
    }
    if (countEl) countEl.textContent = `${data.total ?? 0} found`;
    if (moreBtn) moreBtn.hidden = !data.has_next;
    if (data.tab_counts) {
      document.querySelectorAll("#cs-el-type-tabs button").forEach((btn) => {
        const t = btn.dataset.type;
        if (t === "library") {
          btn.hidden = false;
        } else {
          btn.hidden = !(data.tab_counts[t] > 0);
        }
      });
    }
  }

  let elTimer;
  const elSearchInput = document.getElementById("cs-el-search");
  elSearchInput?.addEventListener("input", () => {
    const clearBtn = document.getElementById("cs-el-clear");
    if (clearBtn) clearBtn.hidden = !elSearchInput.value.trim();
    clearTimeout(elTimer);
    elTimer = setTimeout(async () => {
      fetchElements(true);
      const qVal = elSearchInput.value.trim();
      const dl = document.getElementById("cs-el-suggestions");
      if (dl && qVal.length >= 2) {
        try {
          const r = await fetch(`/api/assets/suggestions/?q=${encodeURIComponent(qVal)}`);
          const d = await r.json();
          dl.innerHTML = (d.suggestions || []).map((s) => `<option value="${s}">`).join("");
        } catch (_) {}
      }
    }, 240);
  });

  document.querySelectorAll("#cs-el-type-tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#cs-el-type-tabs button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      fetchElements(true);
    });
  });
  document.getElementById("cs-el-clear")?.addEventListener("click", () => {
    if (elSearchInput) elSearchInput.value = "";
    const clearBtn = document.getElementById("cs-el-clear");
    if (clearBtn) clearBtn.hidden = true;
    fetchElements(true);
    elSearchInput?.focus();
  });

  // Mode tabs (All, Trending, Popular, Recent, Saved, Collections)
  document.querySelectorAll("#cs-el-mode-tabs button").forEach((btn) => {
    btn.addEventListener("click", async () => {
      document.querySelectorAll("#cs-el-mode-tabs button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const colWrap = document.getElementById("cs-el-collection-wrap");
      const colSel = document.getElementById("cs-el-collection");
      if (btn.dataset.mode === "collections") {
        if (colWrap) colWrap.hidden = false;
        if (colSel && colSel.options.length <= 1) {
          try {
            const r = await fetch("/api/assets/collections/");
            const d = await r.json();
            (d.results || []).forEach((c) => {
              const opt = document.createElement("option");
              opt.value = c.slug;
              opt.textContent = `${c.name} (${c.asset_count})`;
              colSel.appendChild(opt);
            });
          } catch (_) {}
        }
      } else {
        if (colWrap) colWrap.hidden = true;
        if (colSel) colSel.value = "all";
      }
      fetchElements(true);
    });
  });

  ["cs-el-sort", "cs-el-style", "cs-el-color", "cs-el-collection"].forEach((id) => {
    document.getElementById(id)?.addEventListener("change", () => fetchElements(true));
  });

  // AI Element Generator
  let lastAiImageUrl = "";
  const aiBtn = document.getElementById("cs-ai-btn");
  const aiPrompt = document.getElementById("cs-ai-prompt");
  const aiStatus = document.getElementById("cs-ai-status");
  const aiPreviewWrap = document.getElementById("cs-ai-preview-wrap");
  const aiPreviewImg = document.getElementById("cs-ai-preview-img");
  const aiAddBtn = document.getElementById("cs-ai-add-btn");

  aiBtn?.addEventListener("click", async () => {
    const prompt = (aiPrompt?.value || "").trim();
    if (!prompt) {
      if (aiStatus) { aiStatus.textContent = "Please enter a prompt."; aiStatus.hidden = false; }
      return;
    }
    aiBtn.disabled = true;
    if (aiStatus) { aiStatus.textContent = "Generating transparent element..."; aiStatus.hidden = false; }
    try {
      const csrf = document.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
      const resp = await fetch("/api/ai/generate-element/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ prompt, style: document.getElementById("cs-el-style")?.value || "illustration" }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Generation failed");
      lastAiImageUrl = data.image_url;
      if (aiPreviewImg) aiPreviewImg.src = lastAiImageUrl;
      if (aiPreviewWrap) aiPreviewWrap.hidden = false;
      if (aiStatus) aiStatus.hidden = true;
    } catch (err) {
      if (aiStatus) { aiStatus.textContent = err.message; aiStatus.hidden = false; }
    } finally {
      aiBtn.disabled = false;
    }
  });

  aiAddBtn?.addEventListener("click", () => {
    if (!lastAiImageUrl || typeof fabric === "undefined") return;
    const c = typeof getActiveCanvas === "function" ? getActiveCanvas() : window.canvas;
    if (!c) return;
    fabric.Image.fromURL(lastAiImageUrl, (img) => {
      img.scaleToWidth(Math.min(240, c.getWidth() * 0.4));
      img.set({ left: c.getWidth() / 2, top: c.getHeight() / 2, originX: "center", originY: "center" });
      c.add(img);
      c.setActiveObject(img);
      c.renderAll();
    }, { crossOrigin: "anonymous" });
  });
  document.getElementById("cs-el-cat")?.addEventListener("change", (e) => {
    const val = e.target.value;
    const subSel = document.getElementById("cs-el-subcat");
    if (subSel) subSel.value = "all";
    document.querySelectorAll("#cs-el-tags button").forEach((b) => b.classList.toggle("active", b.dataset.cat === val));
    fetchElements(true);
  });
  document.getElementById("cs-el-subcat")?.addEventListener("change", () => fetchElements(true));
  document.getElementById("cs-el-premium")?.addEventListener("change", () => fetchElements(true));
  document.getElementById("cs-el-more")?.addEventListener("click", () => { elPage += 1; fetchElements(false); });
  document.getElementById("cs-el-tags")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-cat]");
    if (!btn) return;
    const catSel = document.getElementById("cs-el-cat");
    const subSel = document.getElementById("cs-el-subcat");
    const targetCat = btn.dataset.cat;
    const nextVal = targetCat === "all" ? "all" : (catSel?.value === targetCat ? "all" : targetCat);
    if (catSel) catSel.value = nextVal;
    if (subSel) subSel.value = "all";
    document.querySelectorAll("#cs-el-tags button").forEach((b) => b.classList.toggle("active", b.dataset.cat === nextVal));
    fetchElements(true);
  });
  document.getElementById("cs-el-subcat-chips")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-subcat]");
    if (!btn) return;
    const subSel = document.getElementById("cs-el-subcat");
    const nextVal = btn.dataset.subcat || "all";
    if (subSel) subSel.value = nextVal;
    document.querySelectorAll("#cs-el-subcat-chips button").forEach((b) => b.classList.toggle("active", b.dataset.subcat === nextVal));
    fetchElements(true);
  });
  document.getElementById("cs-el-popular")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-q]");
    if (!btn) return;
    const q = btn.dataset.q || "";
    if (elSearchInput) elSearchInput.value = q;
    const catSel = document.getElementById("cs-el-cat");
    const subSel = document.getElementById("cs-el-subcat");
    if (catSel) catSel.value = "all";
    if (subSel) subSel.value = "all";
    fetchElements(true);
  });

  async function fetchSimpleAssets(type, gridId, searchId) {
    const q = document.getElementById(searchId)?.value || "";
    const grid = document.getElementById(gridId);
    if (!grid) return;
    const resp = await fetch(`/api/assets/?type=${type}&q=${encodeURIComponent(q)}&per_page=40`);
    const data = await resp.json();
    grid.innerHTML = "";
    (data.results || []).forEach((a) => grid.appendChild(renderAssetTile(a)));
  }

  document.getElementById("cs-sticker-search")?.addEventListener("input", () => fetchSimpleAssets("sticker", "cs-sticker-grid", "cs-sticker-search"));
  document.getElementById("cs-graphic-search")?.addEventListener("input", () => fetchSimpleAssets("graphic", "cs-graphic-grid", "cs-graphic-search"));

  async function fetchBackgrounds() {
    const q = document.getElementById("cs-bg-search")?.value || "";
    const grid = document.getElementById("cs-bg-grid");
    if (!grid) return;
    const resp = await fetch(`/api/assets/?type=background&q=${encodeURIComponent(q)}&per_page=40`);
    const data = await resp.json();
    grid.innerHTML = "";
    if (!data.results?.length) {
      grid.innerHTML = '<p class="cs-hint" style="grid-column:1/-1">No matching backgrounds found.</p>';
      return;
    }
    (data.results || []).forEach((a) => grid.appendChild(renderAssetTile(a)));
  }
  document.getElementById("cs-bg-search")?.addEventListener("input", fetchBackgrounds);
  document.querySelectorAll("#cs-bg-tags [data-bg-q]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#cs-bg-tags [data-bg-q]").forEach((b) => b.classList.toggle("active", b === btn));
      const inp = document.getElementById("cs-bg-search");
      if (inp) inp.value = btn.dataset.bgQ || "";
      fetchBackgrounds();
    });
  });

  function applySolidBackground(hex) {
    const picker = document.getElementById("cs-bg-color-picker");
    if (picker && hex.startsWith("#")) picker.value = hex;
    removeReplaceableBackgroundArtLayers(true);
    canvas.setBackgroundImage(null, () => {
      canvas.setBackgroundColor(hex, () => {
        canvas.requestRenderAll();
        pushHistory();
        renderLayers();
        updateInspector();
      });
    });
  }
  document.getElementById("cs-bg-color-picker")?.addEventListener("input", (e) => applySolidBackground(e.target.value));
  document.querySelectorAll("#cs-bg-swatches [data-solid-bg]").forEach((btn) => {
    btn.addEventListener("click", () => applySolidBackground(btn.dataset.solidBg));
  });
  document.querySelectorAll("#cs-bg-gradients [data-grad]").forEach((btn) => {
    btn.addEventListener("click", () => {
      removeReplaceableBackgroundArtLayers(true);
      const grad = new fabric.Gradient({
        type: "linear",
        coords: { x1: 0, y1: 0, x2: docWidth, y2: docHeight },
        colorStops: [
          { offset: 0, color: btn.dataset.c1 || "#fffaf0" },
          { offset: 1, color: btn.dataset.c2 || "#ead2a8" },
        ],
      });
      canvas.setBackgroundImage(null, () => {
        canvas.setBackgroundColor(grad, () => {
          canvas.requestRenderAll();
          pushHistory();
          renderLayers();
          updateInspector();
        });
      });
    });
  });
  document.getElementById("cs-bg-upload-file")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      if (BOOT.is_authenticated) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("asset_kind", "background");
        const resp = await fetch("/api/uploads/", {
          method: "POST",
          headers: { "X-CSRFToken": csrfToken },
          body: fd,
        });
        const data = await resp.json();
        if (resp.ok && data.asset?.file_url) {
          await applyBackgroundAsset({ file_url: data.asset.file_url });
          e.target.value = "";
          return;
        }
      }
      const dataUrl = await new Promise((res, rej) => {
        const reader = new FileReader();
        reader.onload = (ev) => res(ev.target.result);
        reader.onerror = rej;
        reader.readAsDataURL(file);
      });
      await applyBackgroundAsset({ file_url: dataUrl });
    } catch {
      showToast("Could not load background image.", true);
    } finally {
      e.target.value = "";
    }
  });

  async function fetchFrames() {
    const grid = document.getElementById("cs-frames-grid");
    if (!grid) return;
    const resp = await fetch(`/api/assets/?type=frame&per_page=20`);
    const data = await resp.json();
    grid.innerHTML = "";
    (data.results || []).forEach((a) => grid.appendChild(renderAssetTile(a)));
  }

  async function fetchPhotos() {
    const q = document.getElementById("cs-photo-search")?.value || "";
    const grid = document.getElementById("cs-photo-grid");
    if (!grid) return;
    const resp = await fetch(`/api/assets/?type=element&q=${encodeURIComponent(q)}&per_page=24`);
    const data = await resp.json();
    grid.innerHTML = "";
    (data.results || []).forEach((a) => grid.appendChild(renderAssetTile(a)));
  }
  document.getElementById("cs-photo-search")?.addEventListener("input", fetchPhotos);

  // Templates Panel (Visual Gallery Cards + Preview + Use This Template + Favorite + Sort)
  const tplPreviewModal = document.getElementById("cs-tpl-preview-modal");
  let previewingTpl = null;

  async function useTemplateBySlug(tplSummary) {
    try {
      hideTemplateError();
      showLoading(`Loading ${tplSummary.title}...`);
      const qs = tplSummary.id ? `?template_id=${encodeURIComponent(tplSummary.id)}` : "";
      const resp = await fetch(`/api/templates/${encodeURIComponent(tplSummary.slug)}/${qs}`);
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      const tpl = data.template;
      if (!tpl || !tpl.slug) {
        throw new Error("Empty template payload");
      }
      BOOT.template_id = tpl.id || null;
      BOOT.template_slug = tpl.slug;
      BOOT.title = tpl.title || "Untitled Invitation";
      if (projectInput) {
        projectInput.value = tpl.title || "Untitled Invitation";
      }
      const tw = Number(tpl.canvas_width || 500);
      const th = Number(tpl.canvas_height || 700);
      if (tw !== docWidth || th !== docHeight) {
        syncDimensionUI(tw, th, `${tpl.orientation || "portrait"} (${tw}×${th})`);
      }
      await loadTemplateConfigOntoCanvas(tpl);
    } catch (err) {
      hideLoading();
      showTemplateError(
        `Could not load "${tplSummary?.title || "selected template"}"`,
        "The requested template could not be retrieved from the server.",
        tplSummary || null
      );
    }
  }

  function openTplPreviewModal(tpl) {
    previewingTpl = tpl;
    if (!tplPreviewModal) return;
    document.getElementById("cs-tpl-prev-title").textContent = tpl.title;
    const art = document.getElementById("cs-tpl-prev-art");
    const imgUrl = tpl.preview_image_url || tpl.thumbnail_url;
    art.innerHTML = imgUrl
      ? `<img src="${imgUrl}" alt="${tpl.title}">`
      : (window.InviteoraArtwork ? window.InviteoraArtwork.buildCardSVG(tpl) : "");
    const readyNote = tpl.is_editor_ready === false
      ? ` · ⚠ ${tpl.readiness_status || "Incomplete: editing unavailable"}`
      : "";
    document.getElementById("cs-tpl-prev-meta").textContent =
      `${tpl.category} · ${tpl.canvas_width || 500}×${tpl.canvas_height || 700} (${tpl.orientation || "portrait"}) · ${tpl.is_premium ? "Premium" : "Free"}${readyNote}`;
    const useBtn = document.getElementById("cs-tpl-prev-use");
    if (useBtn) {
      useBtn.textContent = tpl.is_editor_ready === false ? "Check Availability" : "Use This Template";
    }
    tplPreviewModal.hidden = false;
  }

  document.getElementById("cs-tpl-prev-close")?.addEventListener("click", () => { if (tplPreviewModal) tplPreviewModal.hidden = true; });
  document.getElementById("cs-tpl-prev-cancel")?.addEventListener("click", () => { if (tplPreviewModal) tplPreviewModal.hidden = true; });
  document.getElementById("cs-tpl-prev-use")?.addEventListener("click", () => {
    if (tplPreviewModal) tplPreviewModal.hidden = true;
    if (previewingTpl) useTemplateBySlug(previewingTpl);
  });

  async function fetchTemplates() {
    const q = document.getElementById("cs-tpl-search")?.value || "";
    const cat = document.getElementById("cs-tpl-cat")?.value || "all";
    const flt = document.getElementById("cs-tpl-filter")?.value || "all";
    const orient = document.getElementById("cs-tpl-orient")?.value || "all";
    const sort = document.getElementById("cs-tpl-sort")?.value || "featured";
    const grid = document.getElementById("cs-tpl-grid");
    if (!grid) return;
    const resp = await fetch(
      `/api/templates/?q=${encodeURIComponent(q)}&category=${encodeURIComponent(cat)}&filter=${encodeURIComponent(flt)}&orientation=${encodeURIComponent(orient)}&sort=${encodeURIComponent(sort)}`
    );
    const data = await resp.json();
    grid.innerHTML = "";
    if (!data.results?.length) {
      grid.innerHTML = '<p class="cs-hint" style="grid-column:1/-1">No matching templates found.</p>';
      return;
    }
    data.results.forEach((tpl) => {
      const card = document.createElement("div");
      card.className = "cs-tpl-card";
      const imgUrl = tpl.thumbnail_url || tpl.preview_image_url;
      const thumbVisual = imgUrl
        ? `<img loading="lazy" src="${imgUrl}" alt="${tpl.title}">`
        : (window.InviteoraArtwork ? window.InviteoraArtwork.buildCardSVG(tpl) : "");
      const isReady = tpl.is_editor_ready !== false;
      card.innerHTML = `
        <div class="cs-tpl-thumb" title="Click to preview ${tpl.title}">
          ${tpl.is_premium ? '<span class="cs-pro-pill">PRO</span>' : '<span class="cs-free-pill">FREE</span>'}
          ${!isReady ? '<span class="cs-incomplete-pill">Incomplete</span>' : ""}
          ${thumbVisual}
          <button type="button" class="cs-tpl-fav ${tpl.is_favorited ? "is-fav" : ""}" title="Favorite">&#9829;</button>
        </div>
        <div class="cs-tpl-meta">
          <strong>${tpl.title}</strong>
          <small>${tpl.category} · ${tpl.canvas_width || 500}×${tpl.canvas_height || 700}</small>
          <div class="cs-tpl-btns">
            <button type="button" class="prev-btn">Preview</button>
            <button type="button" class="use-btn ${!isReady ? "is-incomplete" : ""}">${isReady ? "Use" : "Check"}</button>
          </div>
        </div>
      `;
      card.querySelector(".cs-tpl-thumb").addEventListener("click", (e) => {
        if (e.target.closest(".cs-tpl-fav")) return;
        openTplPreviewModal(tpl);
      });
      card.querySelector(".prev-btn").addEventListener("click", () => openTplPreviewModal(tpl));
      card.querySelector(".use-btn").addEventListener("click", () => useTemplateBySlug(tpl));
      card.querySelector(".cs-tpl-fav").addEventListener("click", async (e) => {
        e.stopPropagation();
        const favBtn = e.currentTarget;
        const r = await fetch("/api/favorites/toggle/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
          body: JSON.stringify({ template_id: tpl.id }),
        });
        if (r.status === 401) {
          showToast("Sign in to save favorite templates.", true);
          return;
        }
        if (r.ok) {
          const res = await r.json();
          favBtn.classList.toggle("is-fav", res.favorited);
        }
      });
      grid.appendChild(card);
    });
  }
  let tplSearchTimer;
  document.getElementById("cs-tpl-search")?.addEventListener("input", () => {
    clearTimeout(tplSearchTimer);
    tplSearchTimer = setTimeout(fetchTemplates, 220);
  });
  document.getElementById("cs-tpl-cat")?.addEventListener("change", fetchTemplates);
  document.getElementById("cs-tpl-filter")?.addEventListener("change", fetchTemplates);
  document.getElementById("cs-tpl-orient")?.addEventListener("change", fetchTemplates);
  document.getElementById("cs-tpl-sort")?.addEventListener("change", fetchTemplates);

  // Text Panel & Font Browser
  document.querySelectorAll("[data-add-text]").forEach((btn) => {
    btn.addEventListener("click", () => addTextPreset(btn.dataset.addText));
  });
  document.querySelectorAll("[data-add-unicode]").forEach((btn) => {
    btn.addEventListener("click", () => addUnicodeText(btn.dataset.addUnicode, btn.dataset.font));
  });
  document.querySelectorAll("[data-add-wedding-layer]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.addWeddingLayer;
      if (kind === "photo") {
        addPhotoFrame("circle", "Couple Photo");
        return;
      }
      const center = getVisibleCanvasCenter();
      const map = {
        heading: { text: "Wedding Invitation", fontFamily: "Great Vibes", fontSize: 32, fontWeight: "400", fill: "#854d0e", name: "Invitation Heading", role: "invitation_heading" },
        groom: { text: "Aarav", fontFamily: "Playfair Display", fontSize: 38, fontWeight: "700", fill: "#581c1c", name: "Groom Name", role: "groom_name" },
        bride: { text: "Ananya", fontFamily: "Playfair Display", fontSize: 38, fontWeight: "700", fill: "#581c1c", name: "Bride Name", role: "bride_name" },
        date: { text: "Sunday, 18 February 2027", fontFamily: "Playfair Display", fontSize: 18, fontWeight: "700", fill: "#854d0e", name: "Wedding Date", role: "wedding_date" },
        time: { text: "7:00 PM Onwards", fontFamily: "DM Sans", fontSize: 14, fontWeight: "600", fill: "#3c2a1e", name: "Wedding Time", role: "wedding_time" },
        venue: { text: "Rambagh Royal Courtyard, Jaipur", fontFamily: "DM Sans", fontSize: 14, fontWeight: "500", fill: "#3c2a1e", name: "Venue", role: "venue" },
        family: { text: "Together with their families", fontFamily: "DM Sans", fontSize: 13, fontWeight: "600", fill: "#49382f", name: "Family Names", role: "family_names" },
        message: { text: "Your gracious presence and blessings will illuminate our sacred union.", fontFamily: "Cormorant Garamond", fontSize: 16, fontStyle: "italic", fontWeight: "500", fill: "#3c2a1e", name: "Invitation Message", role: "invitation_message" },
      };
      const cfg = map[kind];
      if (!cfg) return;
      const tb = new fabric.Textbox(cfg.text, {
        left: center.x,
        top: center.y,
        width: Math.min(340, docWidth * 0.72),
        originX: "center",
        originY: "center",
        textAlign: "center",
        fontFamily: cfg.fontFamily,
        fontSize: cfg.fontSize,
        fontWeight: cfg.fontWeight || "400",
        fontStyle: cfg.fontStyle || "normal",
        fill: cfg.fill,
        layerName: cfg.name,
        layerRole: cfg.role,
      });
      addObjectWithLayer(tb, cfg.name);
    });
  });
  document.getElementById("cs-font-cat-filter")?.addEventListener("change", (e) => {
    const val = e.target.value;
    document.querySelectorAll("#cs-font-browser .cs-font-item").forEach((b) => {
      b.hidden = val !== "all" && b.dataset.fontCat !== val;
    });
  });
  document.querySelectorAll("#cs-font-browser .cs-font-item").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const fam = btn.dataset.fontFamily;
      const obj = canvas.getActiveObject();
      if (obj && obj.isType && (obj.isType("i-text") || obj.isType("textbox") || obj.isType("text"))) {
        await ensureFontsLoaded([{ family: fam, weight: obj.fontWeight || "400", style: obj.fontStyle || "normal" }]);
        obj.set("fontFamily", fam);
        if (typeof obj.initDimensions === "function") obj.initDimensions();
        obj.setCoords();
        canvas.requestRenderAll();
        pushHistory();
        updateInspector();
      } else {
        await ensureFontsLoaded([{ family: fam, weight: "400" }]);
        addUnicodeText(btn.dataset.sample || "Inviteora", fam);
      }
    });
  });

  // Shapes Panel
  document.querySelectorAll("#cs-shapes-grid [data-shape]").forEach((btn) => {
    bindTileDragAndClick(btn, { kind: "shape", shape: btn.dataset.shape }, () => addShape(btn.dataset.shape));
  });

  // Uploads Panel
  async function fetchUploads() {
    const grid = document.getElementById("cs-uploads-grid");
    const msg = document.getElementById("cs-upload-msg");
    if (!grid) return;
    const resp = await fetch("/api/uploads/");
    const data = await resp.json();
    grid.innerHTML = "";
    if (!data.authenticated && msg) {
      msg.innerHTML = 'Sign in to save uploads across designs. <a href="/accounts/login/?next=/studio/" style="color:#8e6736;font-weight:700">Log in &rarr;</a>';
      return;
    }
    if (msg) msg.textContent = "";
    (data.results || []).forEach((u) => {
      const tile = document.createElement("div");
      tile.className = "cs-asset-tile";
      tile.innerHTML = `
        <img loading="lazy" src="${u.file_url}" alt="${u.title}">
        <small>${u.title}</small>
      `;
      bindTileDragAndClick(tile, { kind: "upload", upload: u }, () => {
        if (u.asset_kind === "background") {
          applyBackgroundAsset({ file_url: u.file_url });
        } else {
          addImageUrlToCanvas(u.file_url, u.title);
        }
      });
      grid.appendChild(tile);
    });
  }

  document.getElementById("cs-upload-file")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const msg = document.getElementById("cs-upload-msg");
    const kind = document.getElementById("cs-upload-kind")?.value || "photo";

    if (!BOOT.is_authenticated) {
      // Allow immediate local canvas use even for guests!
      const reader = new FileReader();
      reader.onload = (ev) => addImageUrlToCanvas(ev.target.result, file.name);
      reader.readAsDataURL(file);
      if (msg) msg.textContent = "Added to canvas locally. Sign in to store in My Uploads.";
      return;
    }

    if (msg) msg.textContent = "Uploading & optimizing...";
    const fd = new FormData();
    fd.append("file", file);
    fd.append("asset_kind", kind);
    const resp = await fetch("/api/uploads/", {
      method: "POST",
      headers: { "X-CSRFToken": csrfToken },
      body: fd,
    });
    const data = await resp.json();
    if (!resp.ok) {
      if (msg) msg.textContent = data.error || "Upload failed.";
      return;
    }
    if (msg) msg.textContent = "Uploaded to My Uploads ✓";
    e.target.value = "";
    fetchUploads();
    if (kind === "background") applyBackgroundAsset({ file_url: data.asset.file_url });
    else addImageUrlToCanvas(data.asset.file_url, data.asset.title);
  });

  // Canvas Drop Handler (Elements, Shapes, Uploads, Photos)
  stageEl?.addEventListener("dragover", (e) => e.preventDefault());
  stageEl?.addEventListener("drop", (e) => {
    e.preventDefault();
    if (!dragPayload) return;
    const ptr = canvas.getPointer(e);
    const pos = { x: ptr.x, y: ptr.y };
    const hitTarget = canvas.findTarget(e, false);

    if (dragPayload.kind === "asset") {
      const a = dragPayload.asset;
      if (a.file_url && hitTarget && (hitTarget.isFrame || hitTarget.isFramedPhoto)) {
        placeImageIntoFrame(hitTarget, a.file_url, a.name);
      } else {
        addSvgAssetToCanvas(a, pos);
      }
    } else if (dragPayload.kind === "shape") {
      addShape(dragPayload.shape, pos);
    } else if (dragPayload.kind === "upload") {
      const u = dragPayload.upload;
      if (hitTarget && (hitTarget.isFrame || hitTarget.isFramedPhoto)) {
        placeImageIntoFrame(hitTarget, u.file_url, u.title);
      } else {
        addImageUrlToCanvas(u.file_url, u.title, pos, false);
      }
    }
    dragPayload = null;
  });

  // =========================================================================
  // LAYERS PANEL (SYNCHRONIZED + DRAG REORDER + RENAME/HIDE/LOCK/DUP/DEL)
  // =========================================================================
  let dragLayerIdx = null;

  function renderLayers() {
    const list = document.getElementById("cs-layers-list");
    const countEl = document.getElementById("cs-layer-count");
    if (!list) return;
    const objs = canvas.getObjects();
    const visibleLayerCount = objs.filter((o) => !o.isOcrOverlay).length;
    if (countEl) countEl.textContent = String(visibleLayerCount);
    const active = canvas.getActiveObject();
    list.innerHTML = "";

    // Topmost object first
    for (let i = objs.length - 1; i >= 0; i--) {
      const obj = objs[i];
      if (obj.isOcrOverlay) continue;
      const item = document.createElement("div");
      const isSelected = active === obj || (active?.type === "activeSelection" && active.contains(obj));
      item.className = `cs-layer-item ${isSelected ? "active" : ""}`;
      item.draggable = true;
      item.dataset.idx = String(i);

      const label = obj.layerName || obj.type || "Layer";
      const revMark = obj.needsReview ? ' <span title="OCR confidence low — verify text" style="color:#d97706;">&#9888;</span>' : "";
      item.innerHTML = `
        <span class="cs-layer-handle" title="Drag to reorder">&#9776;</span>
        <span class="cs-layer-name">${label.replace(/</g, "&lt;")}${revMark}</span>
        <div class="cs-layer-actions">
          <button type="button" data-act="rename" title="Rename">&#9998;</button>
          <button type="button" data-act="vis" title="Show/Hide">${obj.visible === false ? "&#128065;&#820; " : "&#128065;"}</button>
          <button type="button" data-act="lock" title="Lock/Unlock">${obj.locked ? "&#128274;" : "&#128275;"}</button>
          <button type="button" data-act="dup" title="Duplicate">&#10697;</button>
          <button type="button" data-act="del" title="Delete">&times;</button>
        </div>
      `;

      item.addEventListener("click", (ev) => {
        if (ev.target.closest("button")) return;
        if (obj.locked) return;
        canvas.setActiveObject(obj);
        canvas.requestRenderAll();
        renderLayers();
        updateInspector();
      });

      item.querySelector('[data-act="rename"]').addEventListener("click", () => {
        const next = window.prompt("Rename layer:", obj.layerName || "Layer");
        if (next && next.trim()) {
          obj.layerName = next.trim();
          pushHistory();
          renderLayers();
        }
      });

      item.querySelector('[data-act="vis"]').addEventListener("click", () => {
        obj.set("visible", obj.visible === false);
        canvas.requestRenderAll();
        pushHistory();
        renderLayers();
      });

      item.querySelector('[data-act="lock"]').addEventListener("click", () => {
        const lock = !obj.locked;
        obj.set({ locked: lock, selectable: !lock, evented: !lock });
        if (lock && canvas.getActiveObject() === obj) canvas.discardActiveObject();
        canvas.requestRenderAll();
        pushHistory();
        renderLayers();
        updateInspector();
      });

      item.querySelector('[data-act="dup"]').addEventListener("click", () => duplicateObject(obj));
      item.querySelector('[data-act="del"]').addEventListener("click", () => {
        canvas.remove(obj);
        canvas.requestRenderAll();
        pushHistory();
        renderLayers();
        updateInspector();
      });

      item.addEventListener("dragstart", () => { dragLayerIdx = i; item.classList.add("dragging"); });
      item.addEventListener("dragend", () => { item.classList.remove("dragging"); });
      item.addEventListener("dragover", (e) => e.preventDefault());
      item.addEventListener("drop", (e) => {
        e.preventDefault();
        if (dragLayerIdx === null || dragLayerIdx === i) return;
        const movingObj = canvas.getObjects()[dragLayerIdx];
        if (!movingObj) return;
        canvas.moveTo(movingObj, i);
        canvas.requestRenderAll();
        dragLayerIdx = null;
        pushHistory();
        renderLayers();
      });

      list.appendChild(item);
    }

    // Background row
    const bgRow = document.createElement("div");
    bgRow.className = "cs-layer-item";
    bgRow.innerHTML = `<span class="cs-layer-handle">&#9635;</span><span class="cs-layer-name">Page Background</span>`;
    bgRow.addEventListener("click", () => {
      canvas.discardActiveObject();
      canvas.requestRenderAll();
      updateInspector();
    });
    list.appendChild(bgRow);
  }

  // Right Inspector Tabs
  document.querySelectorAll("[data-insp]").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.insp;
      document.querySelectorAll("[data-insp]").forEach((t) => t.classList.toggle("active", t === tab));
      document.getElementById("cs-prop-panel").hidden = target !== "properties";
      document.getElementById("cs-layers-panel").hidden = target !== "layers";
    });
  });

  // =========================================================================
  // RIGHT PROPERTY PANEL
  // =========================================================================
  function isTextObj(o) {
    return o && (o.type === "i-text" || o.type === "textbox" || o.type === "text");
  }

  function updateInspector() {
    const obj = canvas.getActiveObject();
    const emptySec = document.getElementById("prop-empty");
    const textSec = document.getElementById("prop-text");
    const imgSec = document.getElementById("prop-image");
    const shapeSec = document.getElementById("prop-shape");
    const commonSec = document.getElementById("prop-common");

    emptySec.hidden = Boolean(obj);
    textSec.hidden = true;
    imgSec.hidden = true;
    shapeSec.hidden = true;
    commonSec.hidden = !obj;

    if (!obj) {
      const bgEl = document.getElementById("prop-canvas-bg");
      if (bgEl && typeof canvas.backgroundColor === "string") bgEl.value = canvas.backgroundColor;
      return;
    }

    document.getElementById("prop-opacity").value = obj.opacity ?? 1;
    document.getElementById("prop-angle").value = Math.round(obj.angle || 0);
    const posXEl = document.getElementById("prop-pos-x");
    const posYEl = document.getElementById("prop-pos-y");
    if (posXEl) posXEl.value = Math.round(obj.left || 0);
    if (posYEl) posYEl.value = Math.round(obj.top || 0);

    if (isTextObj(obj)) {
      textSec.hidden = false;
      const roleEl = document.getElementById("prop-text-role");
      if (roleEl) roleEl.textContent = obj.layerName || "Text Layer";
      const textContentEl = document.getElementById("prop-text-content");
      if (textContentEl && document.activeElement !== textContentEl) {
        textContentEl.value = obj.text || "";
      }
      const fontSel = document.getElementById("prop-font-family");
      const fam = obj.fontFamily || "Playfair Display";
      if (fontSel) {
        if (!Array.from(fontSel.options).some((opt) => opt.value === fam)) {
          const opt = document.createElement("option");
          opt.value = fam;
          opt.textContent = fam;
          fontSel.appendChild(opt);
        }
        fontSel.value = fam;
      }
      document.getElementById("prop-font-size").value = Math.round(obj.fontSize || 24);
      document.getElementById("prop-text-color").value = typeof obj.fill === "string" && obj.fill.startsWith("#") ? obj.fill : "#2c221b";
      document.getElementById("prop-bold").classList.toggle("active", obj.fontWeight === "bold" || Number(obj.fontWeight) >= 700);
      document.getElementById("prop-italic").classList.toggle("active", obj.fontStyle === "italic");
      document.getElementById("prop-underline").classList.toggle("active", Boolean(obj.underline));
      document.querySelectorAll("[data-align]").forEach((b) => {
        b.classList.toggle("active", (obj.textAlign || "left") === b.dataset.align);
      });
      document.getElementById("prop-char-spacing").value = obj.charSpacing || 0;
      document.getElementById("prop-line-height").value = obj.lineHeight || 1.16;
      document.getElementById("prop-stroke-width").value = obj.strokeWidth || 0;
      document.getElementById("prop-stroke-color").value = typeof obj.stroke === "string" && obj.stroke.startsWith("#") ? obj.stroke : "#c89d54";
      document.getElementById("prop-shadow-toggle").checked = Boolean(obj.shadow);
      document.getElementById("prop-curve-radius").value = obj.curveRadius || 0;
    } else if (obj.type === "image" || obj.isFramedPhoto) {
      imgSec.hidden = false;
      document.getElementById("prop-img-w").value = Math.round(obj.getScaledWidth());
      document.getElementById("prop-img-h").value = Math.round(obj.getScaledHeight());
      const maskSel = document.getElementById("prop-img-mask");
      if (maskSel) maskSel.value = obj.maskShape || (obj.isFramedPhoto ? (obj.frameShape || "circle") : "none");
      document.getElementById("prop-frame-crop-box").hidden = !obj.isFramedPhoto;
      if (obj.isFramedPhoto && obj.framePhotoMeta) {
        document.getElementById("prop-frame-zoom").value = obj.framePhotoMeta.zoom || 1;
        document.getElementById("prop-frame-pan-x").value = obj.framePhotoMeta.panX || 0;
        document.getElementById("prop-frame-pan-y").value = obj.framePhotoMeta.panY || 0;
      }
      const imgCropPanel = document.getElementById("prop-img-crop-panel");
      if (imgCropPanel && obj.isFramedPhoto) imgCropPanel.hidden = true;
    } else if (obj.type !== "activeSelection") {
      shapeSec.hidden = false;
      const fillHex = typeof obj.fill === "string" && obj.fill.startsWith("#") ? obj.fill : "#c89d54";
      document.getElementById("prop-fill-color").value = fillHex;
      document.getElementById("prop-shape-stroke").value = typeof obj.stroke === "string" && obj.stroke.startsWith("#") ? obj.stroke : "#2c221b";
      document.getElementById("prop-shape-stroke-w").value = obj.strokeWidth || 0;
      document.getElementById("prop-radius-wrap").hidden = obj.type !== "rect";
      if (obj.type === "rect") document.getElementById("prop-corner-radius").value = obj.rx || 0;
    }
  }

  // Bind Property Controls
  document.getElementById("prop-canvas-bg")?.addEventListener("input", (e) => {
    removeReplaceableBackgroundArtLayers(true);
    canvas.setBackgroundImage(null, () => {
      canvas.setBackgroundColor(e.target.value, () => { canvas.renderAll(); pushHistory(); renderLayers(); });
    });
  });

  // Text property listeners
  const setTextProp = (fn, skipHistory = false) => {
    const o = canvas.getActiveObject();
    if (!isTextObj(o)) return;
    fn(o);
    if (typeof o.initDimensions === "function") o.initDimensions();
    o.setCoords();
    canvas.requestRenderAll();
    if (!skipHistory) pushHistory();
    updateInspector();
  };
  let liveTextTimer;
  document.getElementById("prop-text-content")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!isTextObj(o)) return;
    o.set("text", e.target.value);
    if (typeof o.initDimensions === "function") o.initDimensions();
    o.setCoords();
    canvas.requestRenderAll();
    clearTimeout(liveTextTimer);
    liveTextTimer = setTimeout(() => { pushHistory(); renderLayers(); }, 300);
  });
  canvas.on("text:changed", () => {
    const o = canvas.getActiveObject();
    const textContentEl = document.getElementById("prop-text-content");
    if (o && textContentEl && document.activeElement !== textContentEl) {
      textContentEl.value = o.text || "";
    }
  });
  document.getElementById("prop-font-family")?.addEventListener("change", async (e) => {
    const fam = e.target.value;
    const o = canvas.getActiveObject();
    if (!isTextObj(o)) return;
    await ensureFontsLoaded([{ family: fam, weight: o.fontWeight || "400", style: o.fontStyle || "normal" }]);
    setTextProp((obj) => obj.set("fontFamily", fam));
  });
  document.getElementById("prop-font-size")?.addEventListener("input", (e) => setTextProp((o) => o.set("fontSize", Number(e.target.value) || 18)));
  document.getElementById("prop-text-color")?.addEventListener("input", (e) => setTextProp((o) => o.set("fill", e.target.value)));
  document.getElementById("prop-bold")?.addEventListener("click", () => setTextProp((o) => o.set("fontWeight", o.fontWeight === "bold" || Number(o.fontWeight) >= 700 ? "normal" : "bold")));
  document.getElementById("prop-italic")?.addEventListener("click", () => setTextProp((o) => o.set("fontStyle", o.fontStyle === "italic" ? "normal" : "italic")));
  document.getElementById("prop-underline")?.addEventListener("click", () => setTextProp((o) => o.set("underline", !o.underline)));
  document.querySelectorAll("[data-align]").forEach((b) => b.addEventListener("click", () => setTextProp((o) => o.set("textAlign", b.dataset.align))));
  document.getElementById("prop-char-spacing")?.addEventListener("input", (e) => setTextProp((o) => o.set("charSpacing", Number(e.target.value))));
  document.getElementById("prop-line-height")?.addEventListener("input", (e) => setTextProp((o) => o.set("lineHeight", Number(e.target.value))));
  document.getElementById("prop-stroke-width")?.addEventListener("input", (e) => setTextProp((o) => o.set({ strokeWidth: Number(e.target.value), stroke: document.getElementById("prop-stroke-color").value })));
  document.getElementById("prop-stroke-color")?.addEventListener("input", (e) => setTextProp((o) => o.set("stroke", e.target.value)));
  document.getElementById("prop-shadow-toggle")?.addEventListener("change", (e) => setTextProp((o) => o.set("shadow", e.target.checked ? new fabric.Shadow({ color: "rgba(0,0,0,0.35)", blur: 8, offsetX: 2, offsetY: 3 }) : null)));
  document.getElementById("prop-curve-radius")?.addEventListener("input", (e) => setTextProp((o) => {
    const r = Number(e.target.value);
    o.curveRadius = r;
    if (r === 0) {
      o.set("path", null);
    } else {
      const absR = Math.abs(r);
      const sweep = r > 0 ? 1 : 0;
      const p = new fabric.Path(`M ${-absR} 0 A ${absR} ${absR} 0 0 ${sweep} ${absR} 0`, { visible: false });
      o.set({ path: p, pathAlign: "center" });
    }
  }));

  // Image & Frame Crop property listeners
  document.getElementById("prop-img-w")?.addEventListener("change", (e) => {
    const o = canvas.getActiveObject();
    if (!o || !o.width) return;
    const targetW = Math.max(10, Number(e.target.value) || 100);
    const oldScaleX = o.scaleX || 1;
    const newScaleX = targetW / o.width;
    const ratio = newScaleX / oldScaleX;
    o.set({ scaleX: newScaleX, scaleY: (o.scaleY || 1) * ratio });
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
    updateInspector();
  });
  document.getElementById("prop-img-h")?.addEventListener("change", (e) => {
    const o = canvas.getActiveObject();
    if (!o || !o.height) return;
    const targetH = Math.max(10, Number(e.target.value) || 100);
    const oldScaleY = o.scaleY || 1;
    const newScaleY = targetH / o.height;
    const ratio = newScaleY / oldScaleY;
    o.set({ scaleY: newScaleY, scaleX: (o.scaleX || 1) * ratio });
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
    updateInspector();
  });
  document.getElementById("prop-flip-x")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("flipX", !o.flipX);
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-flip-y")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("flipY", !o.flipY);
    canvas.requestRenderAll();
    pushHistory();
  });
  function applyImageMaskShape(obj, shape) {
    if (!obj) return;
    if (obj.isFramedPhoto) {
      const w = obj.getScaledWidth();
      const clip = buildClipShapeForFrame(shape === "none" ? "square" : (shape === "arch" ? "royal-arch" : (shape === "heart" ? "heart-frame" : shape)), w);
      obj.set({ clipPath: shape === "none" ? null : clip, frameShape: shape, maskShape: shape, dirty: true });
      return;
    }
    const w = obj.width || 200;
    const h = obj.height || 200;
    const minSide = Math.min(w, h);
    if (!shape || shape === "none") {
      obj.set({ clipPath: null, maskShape: "none", dirty: true });
      return;
    }
    let clip;
    if (shape === "circle") {
      clip = new fabric.Circle({ radius: minSide / 2, originX: "center", originY: "center", left: 0, top: 0 });
    } else if (shape === "oval") {
      clip = new fabric.Ellipse({ rx: w * 0.48, ry: h * 0.48, originX: "center", originY: "center", left: 0, top: 0 });
    } else if (shape === "rounded") {
      clip = new fabric.Rect({ width: w, height: h, rx: Math.round(minSide * 0.14), ry: Math.round(minSide * 0.14), originX: "center", originY: "center", left: 0, top: 0 });
    } else if (shape === "arch") {
      const hw = w * 0.48;
      const hh = h * 0.48;
      clip = new fabric.Path(`M ${-hw} ${hh} L ${-hw} ${-hh * 0.15} Q ${-hw} ${-hh} 0 ${-hh} Q ${hw} ${-hh} ${hw} ${-hh * 0.15} L ${hw} ${hh} Z`, { originX: "center", originY: "center", left: 0, top: 0 });
    } else if (shape === "heart") {
      const s = minSide / 145;
      clip = new fabric.Path("M 0 65 C -55 25 -80 -22 -45 -45 C -20 -60 0 -38 0 -24 C 0 -38 20 -60 45 -45 C 80 -22 55 25 0 65 Z", {
        originX: "center", originY: "center", left: 0, top: 0, scaleX: s, scaleY: s,
      });
    }
    obj.set({ clipPath: clip || null, maskShape: shape, dirty: true });
  }

  document.getElementById("prop-img-mask")?.addEventListener("change", (e) => {
    const o = canvas.getActiveObject();
    if (!o || (o.type !== "image" && !o.isFramedPhoto)) return;
    applyImageMaskShape(o, e.target.value);
    canvas.requestRenderAll();
    pushHistory();
    updateInspector();
  });

  function applyDirectImageCrop() {
    const o = canvas.getActiveObject();
    if (!o || o.isFramedPhoto || o.type !== "image") return;
    const elem = o.getElement ? o.getElement() : null;
    const natW = elem?.naturalWidth || elem?.width || o.width;
    const natH = elem?.naturalHeight || elem?.height || o.height;
    const zoom = Math.max(1, Number(document.getElementById("prop-img-crop-zoom")?.value || 1));
    const offX = Number(document.getElementById("prop-img-crop-x")?.value || 0) / 100;
    const offY = Number(document.getElementById("prop-img-crop-y")?.value || 0) / 100;
    const prevScaledW = o.getScaledWidth();
    const prevScaledH = o.getScaledHeight();
    const nextW = Math.max(20, natW / zoom);
    const nextH = Math.max(20, natH / zoom);
    const maxCx = Math.max(0, natW - nextW);
    const maxCy = Math.max(0, natH - nextH);
    const cx = Math.max(0, Math.min(maxCx, maxCx * (0.5 + offX)));
    const cy = Math.max(0, Math.min(maxCy, maxCy * (0.5 + offY)));
    o.set({
      cropX: cx,
      cropY: cy,
      width: nextW,
      height: nextH,
      scaleX: prevScaledW / nextW,
      scaleY: prevScaledH / nextH,
      cropZoom: zoom,
      cropOffsetX: offX,
      cropOffsetY: offY,
    });
    if (o.maskShape && o.maskShape !== "none") applyImageMaskShape(o, o.maskShape);
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
  }

  ["prop-img-crop-zoom", "prop-img-crop-x", "prop-img-crop-y"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", applyDirectImageCrop);
  });
  document.getElementById("prop-img-crop-reset")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o || o.type !== "image") return;
    const elem = o.getElement ? o.getElement() : null;
    const natW = elem?.naturalWidth || elem?.width || o.width;
    const natH = elem?.naturalHeight || elem?.height || o.height;
    const prevScaledW = o.getScaledWidth();
    const prevScaledH = o.getScaledHeight();
    o.set({ cropX: 0, cropY: 0, width: natW, height: natH, scaleX: prevScaledW / natW, scaleY: prevScaledH / natH, cropZoom: 1, cropOffsetX: 0, cropOffsetY: 0 });
    if (o.maskShape && o.maskShape !== "none") applyImageMaskShape(o, o.maskShape);
    document.getElementById("prop-img-crop-zoom").value = 1;
    document.getElementById("prop-img-crop-x").value = 0;
    document.getElementById("prop-img-crop-y").value = 0;
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
    showToast("Image crop reset.");
  });

  document.getElementById("prop-img-crop-toggle")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o) return;
    if (o.isFramedPhoto) {
      const box = document.getElementById("prop-frame-crop-box");
      if (box) box.hidden = false;
      return;
    }
    if (o.type !== "image") return;
    const panel = document.getElementById("prop-img-crop-panel");
    if (panel) {
      panel.hidden = !panel.hidden;
      if (!panel.hidden) {
        document.getElementById("prop-img-crop-zoom").value = o.cropZoom || 1;
        document.getElementById("prop-img-crop-x").value = Math.round((o.cropOffsetX || 0) * 100);
        document.getElementById("prop-img-crop-y").value = Math.round((o.cropOffsetY || 0) * 100);
      }
    }
  });
  const replaceImgBtn = document.getElementById("prop-replace-img");
  const replaceImgFile = document.getElementById("prop-replace-img-file");
  replaceImgBtn?.addEventListener("click", () => replaceImgFile?.click());
  document.getElementById("prop-replace-from-uploads")?.addEventListener("click", () => {
    const target = canvas.getActiveObject();
    if (!target || (target.type !== "image" && !target.isFrame && !target.isFramedPhoto)) return;
    pendingReplaceImageTarget = target;
    document.querySelector('.cs-rail-btn[data-rail="uploads"]')?.click();
    showToast("Click any photo in Uploads (or upload a file) to replace the selected image.");
  });
  replaceImgFile?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    const target = canvas.getActiveObject();
    if (!file || !target) return;
    const replaceWithUrl = (url, label) => replaceImageObjectWithUrl(target, url, label);
    try {
      if (BOOT.is_authenticated) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("asset_kind", "photo");
        const resp = await fetch("/api/uploads/", {
          method: "POST",
          headers: { "X-CSRFToken": csrfToken },
          body: fd,
        });
        const data = await resp.json();
        if (resp.ok && data.asset?.file_url) {
          await replaceWithUrl(data.asset.file_url, data.asset.title);
          e.target.value = "";
          return;
        }
      }
      const dataUrl = await new Promise((res, rej) => {
        const reader = new FileReader();
        reader.onload = (ev) => res(ev.target.result);
        reader.onerror = rej;
        reader.readAsDataURL(file);
      });
      await replaceWithUrl(dataUrl, file.name);
    } catch (err) {
      showToast("Failed to replace image.", true);
    } finally {
      e.target.value = "";
    }
  });

  function updateFramePhotoCrop() {
    const grp = canvas.getActiveObject();
    if (!grp || !grp.isFramedPhoto) return;
    const innerImg = grp.getObjects()[0];
    if (!innerImg) return;
    const meta = grp.framePhotoMeta || { baseScale: innerImg.scaleX || 1, zoom: 1, panX: 0, panY: 0 };
    meta.zoom = Number(document.getElementById("prop-frame-zoom").value);
    meta.panX = Number(document.getElementById("prop-frame-pan-x").value);
    meta.panY = Number(document.getElementById("prop-frame-pan-y").value);
    grp.framePhotoMeta = meta;
    innerImg.set({
      scaleX: meta.baseScale * meta.zoom,
      scaleY: meta.baseScale * meta.zoom,
      left: meta.panX,
      top: meta.panY,
    });
    grp.dirty = true;
    canvas.requestRenderAll();
    pushHistory();
  }
  ["prop-frame-zoom", "prop-frame-pan-x", "prop-frame-pan-y"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", updateFramePhotoCrop);
  });

  function applyImageFilters() {
    const o = canvas.getActiveObject();
    if (!o || o.type !== "image") return;
    const b = Number(document.getElementById("prop-filter-bright").value);
    const c = Number(document.getElementById("prop-filter-contrast").value);
    const filters = [];
    if (b !== 0) filters.push(new fabric.Image.filters.Brightness({ brightness: b }));
    if (c !== 0) filters.push(new fabric.Image.filters.Contrast({ contrast: c }));
    o.filters = filters;
    o.applyFilters();
    canvas.requestRenderAll();
    pushHistory();
  }
  document.getElementById("prop-filter-bright")?.addEventListener("change", applyImageFilters);
  document.getElementById("prop-filter-contrast")?.addEventListener("change", applyImageFilters);
  document.getElementById("prop-filter-bw")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o || o.type !== "image") return;
    o.filters = [new fabric.Image.filters.Grayscale()];
    o.applyFilters();
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-filter-sepia")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o || o.type !== "image") return;
    o.filters = [new fabric.Image.filters.Sepia()];
    o.applyFilters();
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-filter-reset")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o || o.type !== "image") return;
    o.filters = [];
    o.applyFilters();
    document.getElementById("prop-filter-bright").value = 0;
    document.getElementById("prop-filter-contrast").value = 0;
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-img-border-w")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set({ strokeWidth: Number(e.target.value), stroke: document.getElementById("prop-img-border-color").value });
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-img-border-color")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("stroke", e.target.value);
    canvas.requestRenderAll();
    pushHistory();
  });

  // Shape / Editable SVG Vector styling
  document.getElementById("prop-fill-color")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    const col = e.target.value;
    if (o.isVector && o.getObjects) {
      o.getObjects().forEach((sub) => {
        if (sub.fill && sub.fill !== "none") sub.set("fill", col);
        else if (sub.stroke && sub.stroke !== "none") sub.set("stroke", col);
      });
    } else {
      o.set("fill", col);
    }
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-shape-stroke")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("stroke", e.target.value);
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-shape-stroke-w")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("strokeWidth", Number(e.target.value));
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-corner-radius")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o || o.type !== "rect") return;
    const r = Number(e.target.value);
    o.set({ rx: r, ry: r });
    canvas.requestRenderAll();
    pushHistory();
  });

  // Common Controls
  document.getElementById("prop-opacity")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("opacity", Number(e.target.value));
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-angle")?.addEventListener("input", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.rotate(Number(e.target.value) || 0);
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-pos-x")?.addEventListener("change", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("left", Number(e.target.value) || 0);
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-pos-y")?.addEventListener("change", (e) => {
    const o = canvas.getActiveObject();
    if (!o) return;
    o.set("top", Number(e.target.value) || 0);
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-center-h")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o) return;
    canvas.centerObjectH(o);
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-center-v")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o) return;
    canvas.centerObjectV(o);
    o.setCoords();
    canvas.requestRenderAll();
    pushHistory();
  });
  document.getElementById("prop-bring-fwd")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (o) { canvas.bringForward(o); canvas.requestRenderAll(); pushHistory(); renderLayers(); }
  });
  document.getElementById("prop-send-back")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (o) { canvas.sendBackwards(o); canvas.requestRenderAll(); pushHistory(); renderLayers(); }
  });

  function groupSelected() {
    const active = canvas.getActiveObject();
    if (!active || active.type !== "activeSelection") return;
    const grp = active.toGroup();
    grp.layerName = "Group";
    canvas.requestRenderAll();
    pushHistory();
    renderLayers();
    updateInspector();
  }
  function ungroupSelected() {
    const active = canvas.getActiveObject();
    if (!active || active.type !== "group") return;
    active.toActiveSelection();
    canvas.requestRenderAll();
    pushHistory();
    renderLayers();
    updateInspector();
  }
  function duplicateObject(target, offsetStep = 1) {
    const o = target || canvas.getActiveObject();
    if (!o) return;
    const shift = 18 * offsetStep;
    if (o.type === "activeSelection") {
      const clonedItems = [];
      const objs = o.getObjects();
      let remaining = objs.length;
      if (!remaining) return;
      canvas.discardActiveObject();
      objs.forEach((sub) => {
        const pt = sub.getCenterPoint();
        sub.clone((c) => {
          c.set({
            left: pt.x + shift,
            top: pt.y + shift,
            originX: "center",
            originY: "center",
            layerName: `${sub.layerName || "Layer"} Copy`,
          });
          canvas.add(c);
          clonedItems.push(c);
          remaining -= 1;
          if (remaining === 0) {
            const sel = new fabric.ActiveSelection(clonedItems, { canvas });
            canvas.setActiveObject(sel);
            canvas.requestRenderAll();
            pushHistory();
            renderLayers();
            updateInspector();
          }
        }, CUSTOM_KEYS);
      });
      return;
    }
    o.clone((cloned) => {
      cloned.set({
        left: (o.left || 0) + shift,
        top: (o.top || 0) + shift,
        layerName: `${o.layerName || "Layer"} Copy`,
      });
      canvas.discardActiveObject();
      canvas.add(cloned);
      canvas.setActiveObject(cloned);
      canvas.requestRenderAll();
      pushHistory();
      renderLayers();
      updateInspector();
    }, CUSTOM_KEYS);
  }
  function deleteSelected() {
    const active = canvas.getActiveObject();
    if (!active) return;
    if (active.type === "activeSelection") {
      active.forEachObject((o) => canvas.remove(o));
      canvas.discardActiveObject();
    } else {
      canvas.remove(active);
    }
    canvas.requestRenderAll();
    pushHistory();
    renderLayers();
    updateInspector();
  }

  document.getElementById("prop-group")?.addEventListener("click", groupSelected);
  document.getElementById("prop-ungroup")?.addEventListener("click", ungroupSelected);
  document.getElementById("prop-duplicate")?.addEventListener("click", () => duplicateObject());
  document.getElementById("prop-delete")?.addEventListener("click", deleteSelected);
  document.getElementById("prop-lock")?.addEventListener("click", () => {
    const o = canvas.getActiveObject();
    if (!o) return;
    const lock = !o.locked;
    o.set({ locked: lock, selectable: !lock, evented: !lock });
    if (lock) canvas.discardActiveObject();
    canvas.requestRenderAll();
    pushHistory();
    renderLayers();
  });

  // =========================================================================
  // RIGHT-CLICK CONTEXT MENU & KEYBOARD SHORTCUTS
  // =========================================================================
  const ctxMenu = document.getElementById("cs-context-menu");
  canvas.on("mouse:down", (opt) => {
    if (ctxMenu) ctxMenu.hidden = true;
    if (opt.e && opt.e.button === 2 && ctxMenu) {
      if (opt.target && !opt.target.locked) {
        canvas.setActiveObject(opt.target);
        canvas.requestRenderAll();
      }
      ctxMenu.style.left = `${Math.min(window.innerWidth - 210, opt.e.clientX)}px`;
      ctxMenu.style.top = `${Math.min(window.innerHeight - 280, opt.e.clientY)}px`;
      ctxMenu.hidden = false;
    }
  });
  document.addEventListener("click", (e) => {
    if (ctxMenu && !ctxMenu.contains(e.target)) ctxMenu.hidden = true;
  });
  ctxMenu?.querySelectorAll("[data-ctx]").forEach((b) => {
    b.addEventListener("click", () => {
      const act = b.dataset.ctx;
      const o = canvas.getActiveObject();
      if (act === "copy" && o) o.clone((c) => { clipboardObj = c; pasteCount = 0; }, CUSTOM_KEYS);
      if (act === "paste" && clipboardObj) { pasteCount += 1; duplicateObject(clipboardObj, pasteCount); }
      if (act === "duplicate") duplicateObject();
      if (act === "forward" && o) { canvas.bringForward(o); pushHistory(); renderLayers(); }
      if (act === "backward" && o) { canvas.sendBackwards(o); pushHistory(); renderLayers(); }
      if (act === "front" && o) { canvas.bringToFront(o); pushHistory(); renderLayers(); }
      if (act === "back" && o) { canvas.sendToBack(o); pushHistory(); renderLayers(); }
      if (act === "group") {
        if (o?.type === "activeSelection") groupSelected();
        else if (o?.type === "group") ungroupSelected();
      }
      if (act === "lock" && o) {
        const lock = !o.locked;
        o.set({ locked: lock, selectable: !lock, evented: !lock });
        if (lock) canvas.discardActiveObject();
        pushHistory();
        renderLayers();
        updateInspector();
      }
      if (act === "delete") deleteSelected();
      canvas.requestRenderAll();
      ctxMenu.hidden = true;
    });
  });

  document.getElementById("cs-btn-undo")?.addEventListener("click", () => restoreHistory(historyIdx - 1));
  document.getElementById("cs-btn-redo")?.addEventListener("click", () => restoreHistory(historyIdx + 1));

  window.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    const typingInField = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
    const active = canvas.getActiveObject();
    if (e.code === "Space" && !typingInField && !active?.isEditing) {
      spacePressed = true;
      viewportEl?.classList.add("panning");
    }

    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveDesign(false, true);
      return;
    }

    if (typingInField || active?.isEditing) return;

    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) restoreHistory(historyIdx + 1);
      else restoreHistory(historyIdx - 1);
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
      e.preventDefault();
      restoreHistory(historyIdx + 1);
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "c" && active) {
      e.preventDefault();
      active.clone((c) => { clipboardObj = c; pasteCount = 0; }, CUSTOM_KEYS);
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "v" && clipboardObj) {
      e.preventDefault();
      pasteCount += 1;
      duplicateObject(clipboardObj, pasteCount);
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d" && active) {
      e.preventDefault();
      duplicateObject();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "g") {
      e.preventDefault();
      if (e.shiftKey && active?.type === "group") ungroupSelected();
      else if (active?.type === "activeSelection") groupSelected();
      else if (active?.type === "group") ungroupSelected();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "]" && active) {
      e.preventDefault();
      canvas.bringForward(active);
      canvas.requestRenderAll();
      pushHistory();
      renderLayers();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "[" && active) {
      e.preventDefault();
      canvas.sendBackwards(active);
      canvas.requestRenderAll();
      pushHistory();
      renderLayers();
    } else if ((e.key === "Delete" || e.key === "Backspace") && active) {
      e.preventDefault();
      deleteSelected();
    } else if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key) && active && !active.locked) {
      e.preventDefault();
      const step = e.shiftKey ? 10 : 1;
      if (e.key === "ArrowUp") active.top -= step;
      if (e.key === "ArrowDown") active.top += step;
      if (e.key === "ArrowLeft") active.left -= step;
      if (e.key === "ArrowRight") active.left += step;
      active.setCoords();
      canvas.requestRenderAll();
      pushHistory();
      updateInspector();
    }
  });
  window.addEventListener("keyup", (e) => {
    if (e.code === "Space") {
      spacePressed = false;
      if (!isPanningMode) viewportEl?.classList.remove("panning");
    }
  });

  // =========================================================================
  // MULTI-PAGE MANAGEMENT
  // =========================================================================
  function syncCurrentPageIntoMemory() {
    if (!pages[activePageIdx]) return;
    pages[activePageIdx].canvas_json = exportCleanCanvasJson();
    const bgVal = canvas.backgroundColor && typeof canvas.backgroundColor.toObject === "function"
      ? canvas.backgroundColor.toObject()
      : (typeof canvas.backgroundColor === "string" ? canvas.backgroundColor : "#fbf6ee");
    pages[activePageIdx].background_color = typeof bgVal === "string" ? bgVal : "#fbf6ee";
  }

  function deduplicateJsonObjects(objs) {
    if (!Array.isArray(objs)) return [];
    const seenIds = new Set();
    const seenOcrKeys = new Set();
    const seenTextSigs = new Set();
    const out = [];
    for (const o of objs) {
      if (!o || typeof o !== "object") continue;
      if (o.id) {
        if (seenIds.has(o.id)) continue;
        seenIds.add(o.id);
      }
      const t = String(o.type || "").toLowerCase();
      const isText = t === "text" || t === "i-text" || t === "textbox";
      const isPatch = Boolean(o.isTextCoverPatch);
      if (o.ocrRegionId && (isText || isPatch)) {
        const key = `${o.ocrRegionId}|${isPatch ? "patch" : "text"}`;
        if (seenOcrKeys.has(key)) continue;
        seenOcrKeys.add(key);
      }
      if (isText) {
        const normTxt = String(o.text || "").trim().replace(/\s+/g, " ").toLowerCase();
        const sig = `${normTxt}|${Math.round(Number(o.left || 0) / 6)}|${Math.round(Number(o.top || 0) / 6)}`;
        if (normTxt && seenTextSigs.has(sig)) continue;
        if (normTxt) seenTextSigs.add(sig);
      }
      out.push(o);
    }
    return out;
  }

  function normalizeCanvasJsonForFabric(raw) {
    if (!raw || typeof raw !== "object" || !Array.isArray(raw.objects)) {
      throw new Error("Design JSON must contain a Fabric.js objects array.");
    }
    const clone = JSON.parse(JSON.stringify(raw));
    if (clone.backgroundImage && typeof clone.backgroundImage === "object" && clone.backgroundImage.src) {
      clone.backgroundImage.src = normalizeAssetUrl(clone.backgroundImage.src);
    }
    const fixObj = (o) => {
      if (!o || typeof o !== "object") return;
      const t = String(o.type || "").toLowerCase();
      if (t === "text" || t === "i-text" || t === "textbox") {
        if (!o.styles || typeof o.styles !== "object") o.styles = {};
      }
      if ((t === "image" || o.src) && typeof o.src === "string") {
        o.src = normalizeAssetUrl(o.src);
      }
      if (Array.isArray(o.objects)) o.objects.forEach(fixObj);
    };
    if (Array.isArray(clone.objects)) {
      clone.objects = deduplicateJsonObjects(clone.objects);
      clone.objects.forEach(fixObj);
    }
    return clone;
  }

  async function loadCanvasJsonSafely(jsonData, fallbackBg = "#ffffff", isInitial = true) {
    restoringHistory = true;
    showLoading("Loading design...");
    try {
      const normalized = normalizeCanvasJsonForFabric(jsonData);
      const fontsUsed = collectFontsFromJson(normalized);
      if (fontsUsed.length) await ensureFontsLoaded(fontsUsed);

      canvas.discardActiveObject();
      canvas.clear();
      const bg = normalized?.background || normalized?.backgroundColor || fallbackBg || "#ffffff";
      normalized.background = bg;
      if (typeof bg === "string") {
        await new Promise((res) => canvas.setBackgroundColor(bg, res));
      }

      if (normalized.objects.length || normalized.backgroundImage || (bg && typeof bg === "object")) {
        let callbackError = null;
        await new Promise((res) => {
          canvas.loadFromJSON(normalized, () => {
            try {
              const bgs = [];
              const patches = [];
              const fgTexts = [];
              canvas.getObjects().forEach((o) => {
                if (o.isBackgroundArt && o.isFlattenedOriginal && o.locked !== false) {
                  o.set({ locked: true, selectable: false, evented: false });
                }
                if (o.locked) o.set({ selectable: false, evented: false });
                if (isTextObj(o)) {
                  if (!o.styles || typeof o.styles !== "object") o.styles = {};
                  if (!o.locked) {
                    o.set({ selectable: true, evented: true, editable: true });
                    o.setCoords?.();
                  }
                  fgTexts.push(o);
                } else if (o.isTextCoverPatch) {
                  patches.push(o);
                } else if (o.isBackgroundArt || o.isProceduralFrame) {
                  bgs.push(o);
                }
                if (o.type === "image") {
                  const el = typeof o.getElement === "function" ? o.getElement() : o._element;
                  if (!el || !o.width || !o.height || (el.naturalWidth === 0 && !String(o.src || "").startsWith("data:"))) {
                    throw new Error(`Image asset failed to load: ${o.src || o.layerName || "unknown"}`);
                  }
                }
              });
              // Guarantee background -> patches -> foreground text stacking order so text is never buried
              let zIdx = 0;
              bgs.forEach((o) => { canvas.moveTo(o, zIdx++); });
              patches.forEach((o) => { canvas.moveTo(o, zIdx++); });
              fgTexts.forEach((o) => { canvas.bringToFront(o); o.setCoords?.(); });
              refreshAllTextDimensions();
            } catch (err) {
              callbackError = err;
            }
            res();
          });
        });
        if (callbackError) throw callbackError;
        if (canvas.getObjects().length !== normalized.objects.length) {
          throw new Error(
            `Fabric.js loaded ${canvas.getObjects().length} of ${normalized.objects.length} design objects.`
          );
        }
      }
      canvas.requestRenderAll();
      fitZoom();
      restoringHistory = false;
      historyStack = [];
      historyIdx = -1;
      pushHistory(isInitial);
      renderLayers();
      updateInspector();
      renderPageTabs();
      return true;
    } catch (err) {
      console.error("Failed to load design JSON:", err);
      restoringHistory = false;
      showToast("Some design elements could not be loaded.", true);
      setStatus("Load error");
      return false;
    } finally {
      hideLoading();
    }
  }

  function renderPageTabs() {
    const wrap = document.getElementById("cs-page-tabs");
    if (!wrap) return;
    wrap.innerHTML = "";
    pages.forEach((p, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `cs-page-tab ${idx === activePageIdx ? "active" : ""}`;
      btn.textContent = p.name || `Page ${idx + 1}`;
      btn.addEventListener("click", () => switchToPage(idx));
      wrap.appendChild(btn);
    });
    const delBtn = document.getElementById("cs-btn-del-page");
    if (delBtn) delBtn.disabled = pages.length <= 1;
  }

  async function switchToPage(idx) {
    if (idx === activePageIdx || !pages[idx]) return;
    syncCurrentPageIntoMemory();
    activePageIdx = idx;
    const page = pages[idx];
    await loadCanvasJsonSafely(page.canvas_json, page.background_color || "#fbf6ee", true);
  }

  document.getElementById("cs-btn-add-page")?.addEventListener("click", () => {
    syncCurrentPageIntoMemory();
    pages.push({ page_number: pages.length + 1, name: `Page ${pages.length + 1}`, background_color: "#fbf6ee", canvas_json: { version: "5.3.0", objects: [], background: "#fbf6ee" } });
    switchToPage(pages.length - 1);
  });
  document.getElementById("cs-btn-dup-page")?.addEventListener("click", () => {
    syncCurrentPageIntoMemory();
    const cur = pages[activePageIdx];
    pages.push({ page_number: pages.length + 1, name: `${cur.name} Copy`, background_color: cur.background_color, canvas_json: JSON.parse(JSON.stringify(cur.canvas_json)) });
    switchToPage(pages.length - 1);
  });
  document.getElementById("cs-btn-del-page")?.addEventListener("click", async () => {
    if (pages.length <= 1) return;
    pages.splice(activePageIdx, 1);
    activePageIdx = Math.max(0, activePageIdx - 1);
    const target = pages[activePageIdx];
    await loadCanvasJsonSafely(target.canvas_json, target.background_color || "#fbf6ee", false);
  });

  // =========================================================================
  // SAVE, AUTOSAVE & MY DESIGNS
  // =========================================================================
  function getLocalDraftKey() {
    if (BOOT.design_id) return `inviteora_canvas_draft_design_${BOOT.design_id}`;
    if (BOOT.template_id) return `inviteora_canvas_draft_tplid_${BOOT.template_id}`;
    if (BOOT.template_slug) return `inviteora_canvas_draft_tpl_${BOOT.template_slug}`;
    return "inviteora_canvas_draft_blank";
  }

  function markUnsaved() {
    setStatus("Unsaved");
    clearTimeout(dirtyTimer);
    dirtyTimer = setTimeout(() => {
      syncCurrentPageIntoMemory();
      try {
        localStorage.setItem(getLocalDraftKey(), JSON.stringify({
          template_id: BOOT.template_id || null,
          template_slug: BOOT.template_slug || "",
          title: projectInput?.value || "Untitled",
          width: docWidth,
          height: docHeight,
          size_preset: sizePreset,
          pages,
        }));
      } catch (e) {}
      if (BOOT.is_authenticated && designId) {
        saveDesign(false, false, true);
      }
    }, 3500);
  }

  async function saveDesign(saveAsNew = false, createVersion = true, silent = false) {
    syncCurrentPageIntoMemory();
    if (!BOOT.is_authenticated) {
      try {
        localStorage.setItem(getLocalDraftKey(), JSON.stringify({
          template_id: BOOT.template_id || null,
          template_slug: BOOT.template_slug || "",
          title: projectInput?.value || "Untitled",
          width: docWidth,
          height: docHeight,
          size_preset: sizePreset,
          pages,
        }));
      } catch (e) {}
      if (!silent) {
        window.location.href = `/accounts/login/?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
      }
      return;
    }

    setStatus("Saving...");
    canvas.discardActiveObject();
    const thumbUrl = await withExportZoom(() =>
      canvas.toDataURL({ format: "jpeg", quality: 0.65, multiplier: Math.min(0.5, 250 / docWidth) })
    );

    const resp = await fetch("/api/designs/save/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
      body: JSON.stringify({
        design_id: designId,
        save_as_new: saveAsNew,
        title: projectInput?.value || "Untitled Design",
        width: docWidth,
        height: docHeight,
        size_preset: sizePreset,
        legacy_template_slug: BOOT.template_slug || "",
        thumbnail_data_url: thumbUrl,
        create_version: createVersion,
        pages,
      }),
    });
    const data = await resp.json();
    if (resp.ok && data.saved) {
      designId = data.design_id;
      BOOT.design_id = data.design_id;
      shareUrl = data.share_url;
      setStatus(`Saved ${data.updated_at}`);
      try { localStorage.removeItem(getLocalDraftKey()); } catch (e) {}
      if (data.editor_url && window.location.pathname !== data.editor_url) {
        window.history.replaceState({}, "", data.editor_url);
      }
      if (!silent) showToast("Design saved to My Designs.");
    } else {
      setStatus("Save error");
      if (!silent) showToast(data.error || "Could not save design.", true);
    }
  }

  document.getElementById("cs-btn-save")?.addEventListener("click", () => saveDesign(false, true));
  document.getElementById("cs-btn-save-new")?.addEventListener("click", () => saveDesign(true, true));

  // Admin: Save as Public Template / Editable Template Builder Publish
  const saveTplModal = document.getElementById("cs-save-template-modal");
  function openSaveTemplateModal(approveDefault = null) {
    const titleInp = document.getElementById("cs-tplpub-title");
    const catSel = document.getElementById("cs-tplpub-cat");
    const subInp = document.getElementById("cs-tplpub-sub");
    const appChk = document.getElementById("cs-tplpub-approve");
    if (titleInp && !titleInp.value) {
      titleInp.value = projectInput?.value || "New Invitation Template";
    }
    if (catSel && BOOT.template_config?.category_slug) {
      catSel.value = BOOT.template_config.category_slug;
    }
    if (subInp && !subInp.value && BOOT.template_config?.subtitle) {
      subInp.value = BOOT.template_config.subtitle;
    }
    if (appChk && approveDefault !== null) {
      appChk.checked = Boolean(approveDefault);
    }
    if (saveTplModal) saveTplModal.hidden = false;
  }
  document.getElementById("cs-btn-save-template")?.addEventListener("click", () => openSaveTemplateModal(null));
  document.getElementById("cs-tplpub-close")?.addEventListener("click", () => {
    if (saveTplModal) saveTplModal.hidden = true;
  });
  document.getElementById("cs-tplpub-submit")?.addEventListener("click", async () => {
    const titleVal = (document.getElementById("cs-tplpub-title")?.value || "").trim();
    if (!titleVal) {
      showToast("Please enter a template name.", true);
      return;
    }
    clearOcrOverlayRects();
    syncCurrentPageIntoMemory();
    canvas.discardActiveObject();
    const thumbUrl = await withExportZoom(() =>
      canvas.toDataURL({ format: "png", multiplier: Math.min(1, 600 / docWidth) })
    );
    const resp = await fetch("/api/templates/publish/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
      body: JSON.stringify({
        template_id: BOOT.edit_template_id || null,
        template_mode: "editable",
        preserve_preview: Boolean(BOOT.edit_template_id),
        title: titleVal,
        category_slug: document.getElementById("cs-tplpub-cat")?.value || "wedding",
        subtitle: document.getElementById("cs-tplpub-sub")?.value || "",
        is_premium: Boolean(document.getElementById("cs-tplpub-premium")?.checked),
        approve_immediately: Boolean(document.getElementById("cs-tplpub-approve")?.checked),
        width: docWidth,
        height: docHeight,
        pages,
        thumbnail_data_url: thumbUrl,
      }),
    });
    const data = await resp.json();
    if (resp.ok && data.saved) {
      if (data.template_id && BOOT.admin_builder_mode) {
        BOOT.edit_template_id = data.template_id;
        BOOT.template_id = data.template_id;
        BOOT.template_slug = data.slug;
      }
      if (saveTplModal) saveTplModal.hidden = true;
      showToast(
        data.is_active
          ? `Published "${titleVal}" as Editable Template!`
          : `Saved "${titleVal}" as Editable Template Draft.`
      );
      loadedPanels.delete("templates");
    } else {
      showToast(data.error || "Could not save template.", true);
    }
  });

  async function fetchMyDesigns() {
    const box = document.getElementById("cs-mydesigns-list");
    if (!box) return;
    const resp = await fetch("/api/designs/");
    const data = await resp.json();
    box.innerHTML = "";
    if (!data.authenticated) {
      box.innerHTML = '<p class="cs-hint">Sign in to access your saved designs.</p>';
      return;
    }
    if (!data.results?.length) {
      box.innerHTML = '<p class="cs-hint">No saved designs yet. Click Save to keep your work.</p>';
      return;
    }
    data.results.forEach((d) => {
      const row = document.createElement("a");
      row.className = "cs-mydesign-row";
      row.href = d.editor_url;
      row.innerHTML = `
        ${d.thumbnail_data_url ? `<img src="${d.thumbnail_data_url}" alt="">` : ""}
        <div class="meta"><strong>${d.title}</strong><small>${d.width}&times;${d.height} &middot; ${d.page_count}p</small></div>
      `;
      box.appendChild(row);
    });
  }
  document.getElementById("cs-refresh-designs")?.addEventListener("click", fetchMyDesigns);

  // Share Button
  document.getElementById("cs-btn-share")?.addEventListener("click", async () => {
    if (!shareUrl) {
      await saveDesign(false, true);
    }
    if (shareUrl) {
      const full = new URL(shareUrl, window.location.origin).href;
      try {
        await navigator.clipboard.writeText(full);
        setStatus("Share link copied ✓");
      } catch (e) {
        window.prompt("Copy your share link:", full);
      }
    }
  });

  // =========================================================================
  // HIGH-RESOLUTION EXPORTS (PNG, JPG, MULTI-PAGE PDF)
  // =========================================================================
  const dlMenuBtn = document.getElementById("cs-btn-download-menu");
  const dlMenu = document.getElementById("cs-download-menu");
  dlMenuBtn?.addEventListener("click", () => { if (dlMenu) dlMenu.hidden = !dlMenu.hidden; });
  document.addEventListener("click", (e) => {
    if (dlMenu && !dlMenu.contains(e.target) && e.target !== dlMenuBtn) dlMenu.hidden = true;
  });

  function triggerDl(url, filename) {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function exportBaseName(ext) {
    const s = (projectInput?.value || "inviteora-design").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    return `${s || "inviteora-design"}.${ext}`;
  }

  document.querySelectorAll("#cs-download-menu [data-export]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (dlMenu) dlMenu.hidden = true;
      const fmt = btn.dataset.export;
      setStatus(`Exporting ${fmt.toUpperCase()}...`);
      await document.fonts.ready;
      canvas.discardActiveObject();
      canvas.renderAll();

      if (fmt === "png") {
        const url = await withExportZoom(() => canvas.toDataURL({ format: "png", multiplier: 3 }));
        triggerDl(url, exportBaseName("png"));
        setStatus("PNG Downloaded ✓");
      } else if (fmt === "jpg") {
        const url = await withExportZoom(() => canvas.toDataURL({ format: "jpeg", quality: 0.96, multiplier: 3 }));
        triggerDl(url, exportBaseName("jpg"));
        setStatus("JPG Downloaded ✓");
      } else if (fmt === "pdf") {
        syncCurrentPageIntoMemory();
        const pagesData = await withExportZoom(async () => {
          const out = [];
          const savedIdx = activePageIdx;
          for (let i = 0; i < pages.length; i++) {
            if (i !== activePageIdx) {
              await new Promise((res) => {
                canvas.loadFromJSON(pages[i].canvas_json || {}, () => { canvas.renderAll(); res(); });
              });
            }
            out.push(canvas.toDataURL({ format: "png", multiplier: 2.5 }));
          }
          if (savedIdx !== activePageIdx) {
            await new Promise((res) => {
              canvas.loadFromJSON(pages[savedIdx].canvas_json || {}, () => { canvas.renderAll(); res(); });
            });
          }
          return out;
        });
        const resp = await fetch("/export-pdf/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
          body: JSON.stringify({ pages_data: pagesData, filename: exportBaseName("pdf") }),
        });
        if (resp.ok) {
          const blob = await resp.blob();
          const bUrl = URL.createObjectURL(blob);
          triggerDl(bUrl, exportBaseName("pdf"));
          setTimeout(() => URL.revokeObjectURL(bUrl), 2500);
          setStatus("PDF Downloaded ✓");
        } else {
          setStatus("PDF export error");
        }
      }
    });
  });

  // =========================================================================
  // CONVERT FLATTENED DESIGN (OCR + MANUAL REGIONS + ERASE PATCH + PHOTO EXTRACT)
  // =========================================================================
  let ocrRegions = [];
  let manualDrawMode = null; // null | "text" | "photo" | "erase"
  let drawStartPt = null;
  let drawPreviewRect = null;

  function findFlattenedSourceLayer() {
    const objs = canvas.getObjects();
    return (
      objs.find((o) => o.isFlattenedOriginal) ||
      objs.find((o) => o.isBackgroundArt && o.type === "image") ||
      objs.find((o) => o.type === "image" && !o.isTextCoverPatch) ||
      null
    );
  }

  function getFlattenedImageRect(srcObj) {
    if (!srcObj) return null;
    const c = srcObj.getCenterPoint ? srcObj.getCenterPoint() : { x: docWidth / 2, y: docHeight / 2 };
    const sw = srcObj.getScaledWidth ? srcObj.getScaledWidth() : (srcObj.width || docWidth) * (srcObj.scaleX || 1);
    const sh = srcObj.getScaledHeight ? srcObj.getScaledHeight() : (srcObj.height || docHeight) * (srcObj.scaleY || 1);
    if (!sw || !sh) return null;
    return {
      x: Math.round((c.x - sw / 2) * 10) / 10,
      y: Math.round((c.y - sh / 2) * 10) / 10,
      width: Math.round(sw * 10) / 10,
      height: Math.round(sh * 10) / 10,
    };
  }

  function isCleanBackgroundActive(srcObj) {
    if (!srcObj) return false;
    if (srcObj.cleanBackgroundApplied) return true;
    const s = String(srcObj.src || (srcObj.getSrc ? srcObj.getSrc() : "") || "");
    const cleanUrl = BOOT.template_config?.defaults?.clean_background_url || "";
    return Boolean(s && (s.includes("clean_background") || (cleanUrl && s.endsWith(cleanUrl))));
  }

  function getFlattenedImagePayload() {
    const srcObj = findFlattenedSourceLayer();
    const imageRect = getFlattenedImageRect(srcObj);
    if (BOOT.template_config?.original_flattened_url || BOOT.template_config?.preview_image_url) {
      return {
        image_url: BOOT.template_config.original_flattened_url || BOOT.template_config.preview_image_url,
        template_id: BOOT.template_id || null,
        canvas_width: docWidth,
        canvas_height: docHeight,
        image_rect: imageRect,
      };
    }
    if (srcObj) {
      const s = srcObj.src || (srcObj.getSrc ? srcObj.getSrc() : "");
      if (s && s.startsWith("data:")) {
        return { image_data_url: s, canvas_width: docWidth, canvas_height: docHeight, image_rect: imageRect };
      }
      if (s) {
        return { image_url: s, template_id: BOOT.template_id || null, canvas_width: docWidth, canvas_height: docHeight, image_rect: imageRect };
      }
    }
    return null;
  }

  function findExistingLayerForRegion(reg) {
    const objs = canvas.getObjects();
    const rx = Number(reg.x || 0);
    const ry = Number(reg.y || 0);
    const rw = Math.max(8, Number(reg.width || 20));
    const rh = Math.max(8, Number(reg.height || 12));
    const rCx = rx + rw / 2;
    const rCy = ry + rh / 2;
    const regTxt = String(reg.text || "").trim().replace(/\s+/g, " ").toLowerCase();

    let hasText = false;
    let hasPatch = false;
    for (const o of objs) {
      if (!o || o.isOcrOverlay) continue;
      if (reg.id && o.ocrRegionId === reg.id) {
        if (o.isTextCoverPatch) hasPatch = true;
        if (isTextObj(o)) hasText = true;
        continue;
      }
      if (reg.id && o.id === `patch_${reg.id}`) hasPatch = true;
      if (reg.id && o.id === `text_${reg.id}`) hasText = true;

      const c = o.getCenterPoint ? o.getCenterPoint() : { x: Number(o.left || 0), y: Number(o.top || 0) };
      const closeCenter = Math.abs(c.x - rCx) <= Math.max(16, rw * 0.35) && Math.abs(c.y - rCy) <= Math.max(14, rh * 0.65);
      if (o.isTextCoverPatch && closeCenter) {
        hasPatch = true;
      }
      if (isTextObj(o)) {
        const oTxt = String(o.text || "").trim().replace(/\s+/g, " ").toLowerCase();
        if (closeCenter && (oTxt === regTxt || BOOT.template_config?.auto_converted_from_flattened)) {
          hasText = true;
        }
      }
    }
    return { hasText, hasPatch };
  }

  function clearOcrOverlayRects() {
    const overlays = canvas.getObjects().filter((o) => o.isOcrOverlay);
    if (overlays.length) {
      overlays.forEach((o) => canvas.remove(o));
      canvas.requestRenderAll();
    }
  }

  function syncOcrOverlayBoxes() {
    clearOcrOverlayRects();
    ocrRegions.forEach((reg) => {
      if (reg.converted) return;
      const rect = new fabric.Rect({
        left: reg.x + reg.width / 2,
        top: reg.y + reg.height / 2,
        width: Math.max(12, reg.width),
        height: Math.max(12, reg.height),
        originX: "center",
        originY: "center",
        fill: reg.checked ? "rgba(124, 58, 237, 0.14)" : "rgba(217, 119, 6, 0.08)",
        stroke: reg.checked ? "#7c3aed" : "#d97706",
        strokeWidth: 1.5,
        strokeDashArray: [4, 3],
        selectable: true,
        evented: true,
        isOcrOverlay: true,
        ocrRegionId: reg.id,
        excludeFromExport: true,
        layerName: `OCR: ${reg.role || "Region"}`,
      });
      rect.on("modified", () => {
        const w = rect.getScaledWidth();
        const h = rect.getScaledHeight();
        const c = rect.getCenterPoint();
        reg.x = Math.round((c.x - w / 2) * 10) / 10;
        reg.y = Math.round((c.y - h / 2) * 10) / 10;
        reg.width = Math.round(w * 10) / 10;
        reg.height = Math.round(h * 10) / 10;
        reg.font_size = Math.max(10, Math.round(h * 0.85));
      });
      canvas.add(rect);
    });
    canvas.requestRenderAll();
  }

  function renderOcrRegionList() {
    const listEl = document.getElementById("cs-ocr-region-list");
    const countEl = document.getElementById("cs-ocr-count");
    if (!listEl) return;
    const pendingCount = ocrRegions.filter((r) => !r.converted).length;
    if (countEl) countEl.textContent = `${ocrRegions.length} region(s) · ${pendingCount} pending`;
    if (!ocrRegions.length) {
      listEl.innerHTML = '<p class="cs-hint">Click <b>Detect Text (OCR)</b> or use <b>+ Mark Text Box</b> to select regions on your design.</p>';
      return;
    }
    listEl.innerHTML = "";
    ocrRegions.forEach((reg) => {
      const card = document.createElement("div");
      card.className = `cs-ocr-item ${reg.converted ? "converted" : ""}`;
      card.innerHTML = `
        <div class="cs-ocr-item-head">
          <label style="display:flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" class="ocr-chk" ${reg.checked && !reg.converted ? "checked" : ""} ${reg.converted ? "disabled" : ""}>
            <span class="cs-ocr-role">${reg.role || "Text"}</span>
            ${reg.needs_review && !reg.converted ? '<span style="color:#b45309;font-size:10px;font-weight:700;">Review</span>' : ""}
          </label>
          <span style="color:#6c6259;font-size:10px;">${Math.round(reg.width)}&times;${Math.round(reg.height)}</span>
        </div>
        <input type="text" class="cs-ocr-text-inp" value="${String(reg.text || "").replace(/"/g, "&quot;")}" ${reg.converted ? "disabled" : ""}>
        <div class="cs-ocr-item-btns">
          <button type="button" class="cs-btn cs-btn-outline cs-xs ocr-focus">Focus</button>
          ${reg.converted
            ? '<span style="color:#15803d;font-size:11px;font-weight:700;">Converted &#10003;</span>'
            : '<button type="button" class="cs-btn cs-btn-dark cs-xs ocr-convert">Convert to Text</button>'}
          <button type="button" class="cs-btn cs-btn-outline cs-xs ocr-remove">&times;</button>
        </div>
      `;
      card.querySelector(".ocr-chk")?.addEventListener("change", (e) => {
        reg.checked = Boolean(e.target.checked);
        syncOcrOverlayBoxes();
      });
      card.querySelector(".cs-ocr-text-inp")?.addEventListener("input", (e) => {
        reg.text = e.target.value;
      });
      card.querySelector(".ocr-focus")?.addEventListener("click", () => {
        const ov = canvas.getObjects().find((o) => o.isOcrOverlay && o.ocrRegionId === reg.id);
        if (ov) {
          canvas.setActiveObject(ov);
          canvas.requestRenderAll();
        }
      });
      card.querySelector(".ocr-convert")?.addEventListener("click", () => convertRegionsToEditable([reg]));
      card.querySelector(".ocr-remove")?.addEventListener("click", () => {
        ocrRegions = ocrRegions.filter((r) => r.id !== reg.id);
        syncOcrOverlayBoxes();
        renderOcrRegionList();
      });
      listEl.appendChild(card);
    });
  }

  window.__inviteoraLoadOcrRegions = function (regions) {
    ocrRegions = (regions || []).map((r, idx) => {
      const regObj = {
        id: r.id || `ocr_${idx + 1}`,
        text: r.text || "",
        x: Number(r.x || 0),
        y: Number(r.y || 0),
        width: Math.max(16, Number(r.width || 80)),
        height: Math.max(12, Number(r.height || 24)),
        font_size: Number(r.font_size || 18),
        font_family: r.font_family || "",
        font_weight: r.font_weight || "",
        text_align: r.text_align || "center",
        line_height: Number(r.line_height || 1.18),
        char_spacing: Number(r.char_spacing || 0),
        bg_color: r.bg_color || "#fbf6ee",
        text_color: r.text_color || "#3c2a1e",
        role: r.role || "Text Region",
        needs_review: Boolean(r.needs_review),
        skip_auto_convert: Boolean(r.skip_auto_convert),
        confidence: r.confidence,
      };
      const existing = findExistingLayerForRegion(regObj);
      const alreadyConverted = Boolean(existing.hasText);
      return {
        ...regObj,
        checked: !alreadyConverted && !regObj.skip_auto_convert,
        converted: alreadyConverted,
      };
    });
    renderOcrRegionList();
  };

  async function runOcrDetection() {
    const srcPayload = getFlattenedImagePayload();
    if (!srcPayload) {
      showToast("Upload or open a JPG/PNG design first.", true);
      return;
    }
    showLoading("Scanning image regions with OCR...");
    try {
      const resp = await fetch("/api/studio/ocr-detect/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify(srcPayload),
      });
      const data = await resp.json();
      if (!resp.ok) {
        showToast(data.error || "OCR detection failed.", true);
        return;
      }
      if (!data.ocr_available) {
        showToast(data.error || "OCR unavailable — use + Mark Text Box to select text regions manually.", true, 5000);
      }
      window.__inviteoraLoadOcrRegions(data.regions || []);
      syncOcrOverlayBoxes();
      showToast(`Detected ${(data.regions || []).length} text region(s). Review, edit, or mark missed scripts manually.`);
    } catch (err) {
      showToast("OCR request failed.", true);
    } finally {
      hideLoading();
    }
  }

  async function convertRegionsToEditable(targetRegions) {
    const list = (targetRegions || []).filter((r) => {
      if (!r || r.converted) return false;
      const existing = findExistingLayerForRegion(r);
      if (existing.hasText) {
        r.converted = true;
        r.checked = false;
        return false;
      }
      return true;
    });
    if (!list.length) {
      syncOcrOverlayBoxes();
      renderOcrRegionList();
      showToast("All selected regions already have editable layers.");
      return;
    }
    const coverMode = document.getElementById("cs-ocr-cover-mode")?.value || "inpaint";
    const srcPayload = getFlattenedImagePayload();
    const srcObj = findFlattenedSourceLayer();
    const baseIdx = srcObj ? canvas.getObjects().indexOf(srcObj) : -1;
    const bgAlreadyCleaned = isCleanBackgroundActive(srcObj);

    const regionsNeedingPatch = list.filter((r) => {
      if (coverMode === "none") return false;
      const existing = findExistingLayerForRegion(r);
      if (existing.hasPatch) return false;
      // Avoid double-patching regions that were already cleanly inpainted into clean_background.png
      const alreadyInCleanBg = bgAlreadyCleaned && !String(r.id || "").startsWith("manual_") && !r.skip_auto_convert;
      return !alreadyInCleanBg;
    });

    showLoading(`Converting ${list.length} region(s) to editable layers...`);
    try {
      let patchesById = {};
      if (regionsNeedingPatch.length && srcPayload) {
        const resp = await fetch("/api/studio/erase-regions/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
          body: JSON.stringify({
            ...srcPayload,
            regions: regionsNeedingPatch.map((r) => ({
              id: r.id,
              x: r.x,
              y: r.y,
              width: r.width,
              height: r.height,
              mode: coverMode,
              patch_kind: "text",
              color: r.bg_color,
            })),
          }),
        });
        if (resp.ok) {
          const pData = await resp.json();
          (pData.patches || []).forEach((p) => { if (p.id) patchesById[p.id] = p; });
        }
      }

      for (const reg of list) {
        const existing = findExistingLayerForRegion(reg);
        const needPatch = regionsNeedingPatch.some((p) => p.id === reg.id);
        const patchId = needPatch ? `patch_${reg.id}` : "";
        if (needPatch && !existing.hasPatch) {
          const patch = patchesById[reg.id];
          if (patch && patch.data_url) {
            try {
              const pImg = await loadImageAsync(patch.data_url, false);
              pImg.set({
                id: patchId,
                ocrRegionId: reg.id,
                left: patch.x + patch.width / 2,
                top: patch.y + patch.height / 2,
                originX: "center",
                originY: "center",
                scaleX: patch.width / (pImg.width || patch.width),
                scaleY: patch.height / (pImg.height || patch.height),
                isTextCoverPatch: true,
                selectable: false,
                evented: false,
                locked: true,
                layerName: `Cover Patch: ${reg.role || "Text"}`,
              });
              canvas.add(pImg);
              if (baseIdx >= 0) canvas.moveTo(pImg, baseIdx + 1);
            } catch (_err) {}
          } else if (coverMode === "solid") {
            const coverRect = new fabric.Rect({
              id: patchId,
              ocrRegionId: reg.id,
              left: reg.x + reg.width / 2,
              top: reg.y + reg.height / 2,
              width: reg.width + 10,
              height: reg.height + 8,
              originX: "center",
              originY: "center",
              fill: reg.bg_color || "#fbf6ee",
              isTextCoverPatch: true,
              selectable: false,
              evented: false,
              locked: true,
              layerName: `Cover Patch: ${reg.role || "Text"}`,
            });
            canvas.add(coverRect);
            if (baseIdx >= 0) canvas.moveTo(coverRect, baseIdx + 1);
          }
        }

        if (!existing.hasText) {
          const roleLower = String(reg.role || "").toLowerCase();
          const align = reg.text_align || "center";
          const boxW = Math.max(64, reg.width * 1.18);
          let cxBox = reg.x + reg.width / 2;
          if (align === "left") cxBox = reg.x + boxW / 2;
          else if (align === "right") cxBox = reg.x + reg.width - boxW / 2;
          const tbOpts = {
            id: `text_${reg.id}`,
            ocrRegionId: reg.id,
            left: cxBox,
            top: reg.y + reg.height / 2,
            width: boxW,
            originX: "center",
            originY: "center",
            textAlign: align,
            fontFamily: reg.font_family || (roleLower.includes("heading") ? "Playfair Display" : "DM Sans"),
            fontSize: Math.max(10, Math.round(reg.font_size || reg.height * 0.9)),
            fontWeight: reg.font_weight || ((roleLower.includes("date") || roleLower.includes("couple") || roleLower.includes("honoree") || roleLower.includes("heading")) ? "700" : "500"),
            lineHeight: reg.line_height || 1.18,
            charSpacing: reg.char_spacing || 0,
            fill: reg.text_color || "#3c2a1e",
            layerName: reg.role || "Converted Text",
            layerRole: roleLower.replace(/[\s/]+/g, "_"),
          };
          if (patchId) tbOpts.coverPatchId = patchId;
          const tb = new fabric.Textbox(reg.text || "Editable Text", tbOpts);
          tb.initDimensions();
          canvas.add(tb);
        }
        reg.converted = true;
        reg.checked = false;
      }

      syncOcrOverlayBoxes();
      renderOcrRegionList();
      canvas.requestRenderAll();
      pushHistory();
      renderLayers();
      updateInspector();
      showToast(`Converted ${list.length} region(s) into editable text layer(s).`);
    } catch (err) {
      showToast("Failed converting regions.", true);
    } finally {
      hideLoading();
    }
  }

  function setManualDrawMode(mode) {
    manualDrawMode = manualDrawMode === mode ? null : mode;
    const hint = document.getElementById("cs-draw-mode-hint");
    const labels = {
      text: "Drag on the canvas to mark a Text Region (great for calligraphy or missed names).",
      photo: "Drag on the canvas around a Photo or Flower to extract it as a movable layer.",
      erase: "Drag on the canvas over any baked-in text/object to place a non-destructive Clean Cover Patch.",
    };
    if (hint) {
      hint.hidden = !manualDrawMode;
      hint.textContent = manualDrawMode ? labels[manualDrawMode] : "";
    }
    canvas.selection = !manualDrawMode;
    canvas.defaultCursor = manualDrawMode ? "crosshair" : "default";
    document.getElementById("cs-draw-text-region")?.classList.toggle("active", manualDrawMode === "text");
    document.getElementById("cs-draw-photo-region")?.classList.toggle("active", manualDrawMode === "photo");
    document.getElementById("cs-draw-erase-region")?.classList.toggle("active", manualDrawMode === "erase");
  }

  canvas.on("mouse:down", (opt) => {
    if (!manualDrawMode || !opt.e) return;
    const pt = canvas.getPointer(opt.e);
    drawStartPt = { x: pt.x, y: pt.y };
    drawPreviewRect = new fabric.Rect({
      left: pt.x,
      top: pt.y,
      width: 1,
      height: 1,
      originX: "left",
      originY: "top",
      fill: "rgba(124, 58, 237, 0.16)",
      stroke: "#7c3aed",
      strokeWidth: 1.5,
      strokeDashArray: [4, 3],
      selectable: false,
      evented: false,
      isOcrOverlay: true,
      excludeFromExport: true,
    });
    canvas.add(drawPreviewRect);
  });

  canvas.on("mouse:move", (opt) => {
    if (!manualDrawMode || !drawStartPt || !drawPreviewRect || !opt.e) return;
    const pt = canvas.getPointer(opt.e);
    const left = Math.min(drawStartPt.x, pt.x);
    const top = Math.min(drawStartPt.y, pt.y);
    const width = Math.abs(pt.x - drawStartPt.x);
    const height = Math.abs(pt.y - drawStartPt.y);
    drawPreviewRect.set({ left, top, width, height });
    canvas.requestRenderAll();
  });

  canvas.on("mouse:up", async () => {
    if (!manualDrawMode || !drawStartPt || !drawPreviewRect) return;
    const box = {
      x: Math.round(drawPreviewRect.left * 10) / 10,
      y: Math.round(drawPreviewRect.top * 10) / 10,
      width: Math.round(drawPreviewRect.width * 10) / 10,
      height: Math.round(drawPreviewRect.height * 10) / 10,
    };
    canvas.remove(drawPreviewRect);
    drawPreviewRect = null;
    drawStartPt = null;
    const mode = manualDrawMode;
    setManualDrawMode(null);

    if (box.width < 10 || box.height < 8) return;

    if (mode === "text") {
      const entered = window.prompt("Enter replacement text for this region:", "Editable Text");
      if (entered === null) return;
      const newReg = {
        id: `manual_${Date.now()}`,
        text: entered || "Editable Text",
        x: box.x,
        y: box.y,
        width: box.width,
        height: box.height,
        font_size: Math.max(12, Math.round(box.height * 0.78)),
        bg_color: "#fbf6ee",
        text_color: "#49382f",
        role: "Manual Text",
        checked: true,
        converted: false,
      };
      ocrRegions.push(newReg);
      syncOcrOverlayBoxes();
      renderOcrRegionList();
      await convertRegionsToEditable([newReg]);
    } else if (mode === "erase") {
      const srcPayload = getFlattenedImagePayload();
      if (!srcPayload) return;
      const resp = await fetch("/api/studio/erase-regions/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ ...srcPayload, regions: [{ id: "erase_1", ...box, mode: "inpaint", patch_kind: "area" }] }),
      });
      if (resp.ok) {
        const data = await resp.json();
        const p = data.patches?.[0];
        if (p?.data_url) {
          const pImg = await loadImageAsync(p.data_url, false);
          const srcObj = findFlattenedSourceLayer();
          const baseIdx = srcObj ? canvas.getObjects().indexOf(srcObj) : -1;
          pImg.set({
            left: p.x + p.width / 2,
            top: p.y + p.height / 2,
            originX: "center",
            originY: "center",
            scaleX: p.width / (pImg.width || p.width),
            scaleY: p.height / (pImg.height || p.height),
            isTextCoverPatch: true,
            layerName: "Clean Cover Patch",
          });
          canvas.add(pImg);
          if (baseIdx >= 0) canvas.moveTo(pImg, baseIdx + 1);
          canvas.setActiveObject(pImg);
          canvas.requestRenderAll();
          pushHistory();
          renderLayers();
          showToast("Placed non-destructive cover patch.");
        }
      }
    } else if (mode === "photo") {
      const srcPayload = getFlattenedImagePayload();
      if (!srcPayload) return;
      const resp = await fetch("/api/studio/extract-region/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ ...srcPayload, ...box, shape: "rect", include_cover_patch: true }),
      });
      if (resp.ok) {
        const data = await resp.json();
        const srcObj = findFlattenedSourceLayer();
        const baseIdx = srcObj ? canvas.getObjects().indexOf(srcObj) : -1;
        if (data.cover_patch?.data_url) {
          const cp = data.cover_patch;
          const pImg = await loadImageAsync(cp.data_url, false);
          pImg.set({
            left: cp.x + cp.width / 2,
            top: cp.y + cp.height / 2,
            originX: "center",
            originY: "center",
            scaleX: cp.width / (pImg.width || cp.width),
            scaleY: cp.height / (pImg.height || cp.height),
            isTextCoverPatch: true,
            layerName: "Extracted Source Cover",
          });
          canvas.add(pImg);
          if (baseIdx >= 0) canvas.moveTo(pImg, baseIdx + 1);
        }
        if (data.extracted_data_url) {
          const exImg = await loadImageAsync(data.extracted_data_url, false);
          exImg.set({
            left: data.x + data.width / 2,
            top: data.y + data.height / 2,
            originX: "center",
            originY: "center",
            scaleX: data.width / (exImg.width || data.width),
            scaleY: data.height / (exImg.height || data.height),
            layerName: "Extracted Photo / Element",
          });
          addObjectWithLayer(exImg, "Extracted Photo / Element");
          showToast("Extracted region as an independent movable layer!");
        }
      }
    }
  });

  document.getElementById("cs-ocr-detect-btn")?.addEventListener("click", runOcrDetection);
  document.getElementById("cs-banner-convert-btn")?.addEventListener("click", () => {
    document.querySelector('.cs-rail-btn[data-rail="convert"]')?.click();
    if (!ocrRegions.length) runOcrDetection();
    else syncOcrOverlayBoxes();
  });
  document.getElementById("cs-banner-dismiss-btn")?.addEventListener("click", () => {
    const b = document.getElementById("cs-flattened-banner");
    if (b) b.hidden = true;
  });
  document.getElementById("cs-toggle-original-btn")?.addEventListener("click", () => {
    const src = findFlattenedSourceLayer();
    if (!src) { showToast("No original flattened image layer found.", true); return; }
    src.set("visible", src.visible === false);
    canvas.requestRenderAll();
    renderLayers();
    showToast(src.visible === false ? "Original flattened image hidden." : "Original flattened image visible.");
  });
  document.getElementById("cs-draw-text-region")?.addEventListener("click", () => setManualDrawMode("text"));
  document.getElementById("cs-draw-photo-region")?.addEventListener("click", () => setManualDrawMode("photo"));
  document.getElementById("cs-draw-erase-region")?.addEventListener("click", () => setManualDrawMode("erase"));
  document.getElementById("cs-clear-region-boxes")?.addEventListener("click", () => {
    setManualDrawMode(null);
    clearOcrOverlayRects();
  });
  document.getElementById("cs-ocr-select-all")?.addEventListener("click", () => {
    const allChecked = ocrRegions.every((r) => r.checked || r.converted);
    ocrRegions.forEach((r) => { if (!r.converted) r.checked = !allChecked; });
    syncOcrOverlayBoxes();
    renderOcrRegionList();
  });
  document.getElementById("cs-ocr-convert-selected")?.addEventListener("click", () => {
    convertRegionsToEditable(ocrRegions.filter((r) => r.checked && !r.converted));
  });
  document.getElementById("cs-convert-upload-file")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async (ev) => {
      try {
        const img = await loadImageAsync(ev.target.result, false);
        const targetW = Math.max(120, Math.min(1400, img.width || docWidth));
        const targetH = Math.max(120, Math.min(1400, img.height || docHeight));
        syncDimensionUI(targetW, targetH, "Uploaded Design");
        fitZoom();
        img.set({
          left: targetW / 2,
          top: targetH / 2,
          originX: "center",
          originY: "center",
          scaleX: targetW / (img.width || targetW),
          scaleY: targetH / (img.height || targetH),
          isBackgroundArt: true,
          isFlattenedOriginal: true,
          layerName: "Original Design (Flattened)",
        });
        canvas.add(img);
        canvas.sendToBack(img);
        canvas.requestRenderAll();
        pushHistory();
        renderLayers();
        await runOcrDetection();
      } catch (_err) {
        showToast("Could not load uploaded image.", true);
      }
    };
    reader.readAsDataURL(file);
    e.target.value = "";
  });

  // Admin Template Builder Workflow Bar
  document.querySelectorAll("#cs-admin-builder-bar [data-bstep]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#cs-admin-builder-bar [data-bstep]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const step = btn.dataset.bstep;
      if (step === "upload") document.querySelector('.cs-rail-btn[data-rail="convert"]')?.click();
      else if (step === "size") openResizeModal();
      else if (step === "bg") document.querySelector('.cs-rail-btn[data-rail="backgrounds"]')?.click();
      else if (step === "text") document.querySelector('.cs-rail-btn[data-rail="text"]')?.click();
      else if (step === "photo") document.querySelector('.cs-rail-btn[data-rail="frames"]')?.click();
      else if (step === "decor") document.querySelector('.cs-rail-btn[data-rail="elements"]')?.click();
      else if (step === "layers") document.querySelector('[data-insp="layers"]')?.click();
      else if (step === "draft") openSaveTemplateModal(false);
      else if (step === "publish") openSaveTemplateModal(true);
    });
  });

  // =========================================================================
  // INITIAL BOOTSTRAP (SAVED DESIGN / LOCAL DRAFT / TEMPLATE / BLANK)
  // =========================================================================
  async function bootStudio() {
    syncDimensionUI(docWidth, docHeight, sizePreset);
    fitZoom();
    if (BOOT.pages && BOOT.pages.length) {
      pages = BOOT.pages;
      activePageIdx = 0;
      if (!await loadCanvasJsonSafely(pages[0].canvas_json, pages[0].background_color || "#fbf6ee", true)) {
        showTemplateError(
          "Saved design could not be loaded",
          "The saved Fabric.js design data is invalid or one or more referenced assets could not be loaded.",
          null
        );
        return;
      }
      captureOriginalDesignSnapshot(true);
      setStatus("Saved");
      return;
    }

    const templateMissingJson = Boolean(
      BOOT.template_config && !hasValidDesignJson(BOOT.template_config) && !hasValidProceduralDefaults(BOOT.template_config)
    );

    // Check unsaved browser draft only when NOT blank and only for the exact matching template/design
    if (!BOOT.force_blank && !templateMissingJson) {
      try {
        const draftKey = getLocalDraftKey();
        const draftRaw = localStorage.getItem(draftKey);
        if (draftRaw) {
          const draft = JSON.parse(draftRaw);
          const sameTemplateId = !BOOT.template_id || Number(draft?.template_id) === Number(BOOT.template_id);
          const sameTemplateSlug = !BOOT.template_slug || draft?.template_slug === BOOT.template_slug;
          const dw = Number(draft?.width || 0);
          const dh = Number(draft?.height || 0);
          const draftHasObjects = Array.isArray(draft?.pages) && draft.pages.some(
            (p) => Array.isArray(p?.canvas_json?.objects) && p.canvas_json.objects.length > 0
          );
          const draftObjs = Array.isArray(draft?.pages) ? (draft.pages[0]?.canvas_json?.objects || []) : [];
          const staleFlattenedDraft = Boolean(
            BOOT.template_config &&
            !BOOT.template_config.is_flattened &&
            (BOOT.template_config.canvas_json?.objects?.length || 0) > 1 &&
            draftObjs.length <= 1 &&
            draftObjs.some((o) => o && o.isFlattenedOriginal)
          );
          if (!staleFlattenedDraft && sameTemplateId && sameTemplateSlug && draft?.pages?.length && !(dw === 120 && dh === 120) && (draftHasObjects || !BOOT.template_config)) {
            pages = draft.pages;
            activePageIdx = 0;
            if (draft.title && projectInput) projectInput.value = draft.title;
            if (dw >= 120 && dh >= 120) syncDimensionUI(dw, dh, draft.size_preset);
            if (!await loadCanvasJsonSafely(pages[0].canvas_json, pages[0].background_color || "#fbf6ee", true)) {
              showTemplateError(
                "Local draft could not be loaded",
                "The saved draft contains invalid Fabric.js data or unavailable assets.",
                BOOT.template_config
              );
              return;
            }
            captureOriginalDesignSnapshot(true);
            setStatus("Restored local draft");
            return;
          } else if ((dw === 120 && dh === 120) || (BOOT.template_config && !draftHasObjects)) {
            localStorage.removeItem(draftKey);
          }
        }
      } catch (e) {}
    }

    const initBg = BOOT.initial_bg || "#ffffff";
    pages = [{ page_number: 1, name: "Page 1", background_color: initBg, canvas_json: { version: "5.3.0", objects: [], background: initBg } }];
    renderPageTabs();
    if (BOOT.template_config) {
      await loadTemplateConfigOntoCanvas(BOOT.template_config);
    } else {
      canvas.clear();
      await new Promise((res) => canvas.setBackgroundColor(initBg, res));
      canvas.requestRenderAll();
      fitZoom();
      historyStack = [];
      historyIdx = -1;
      pushHistory(true);
      setStatus("Ready");
      renderLayers();
      updateInspector();
    }
  }

  bootStudio();
})();
