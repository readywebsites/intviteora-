/**
 * Inviteora Canva-Style Video Invitation Editor
 */
(function () {
  "use strict";

  const bootEl = document.getElementById("video-boot-data");
  const canvasEl = document.getElementById("vs-canvas");
  if (!bootEl || !canvasEl || typeof window.InviteoraVideoCompositor === "undefined") return;

  const BOOT = JSON.parse(bootEl.textContent);
  const csrfToken = document.querySelector('[name="csrfmiddlewaretoken"]')?.value || "";

  let projectId = BOOT.project_id || null;
  let shareUrl = BOOT.share_url || "";
  let state = {
    title: BOOT.title || "Untitled Video Invitation",
    aspect_ratio: BOOT.aspect_ratio || "9:16",
    width: BOOT.width || 1080,
    height: BOOT.height || 1920,
    template_slug: BOOT.template_slug || "",
    scenes: Array.isArray(BOOT.scenes) && BOOT.scenes.length ? BOOT.scenes : [],
    audio_tracks: Array.isArray(BOOT.audio_tracks) ? BOOT.audio_tracks : [],
  };

  let activeSceneIdx = 0;
  let selectedElId = null;
  let selectedAudioId = null;
  let currentTime = 0;
  let isPlaying = false;
  let playRaf = null;
  let lastFrameTs = 0;
  let currentZoom = 0.36;
  let historyStack = [];
  let historyIdx = -1;
  let restoring = false;
  let dirtyTimer = null;
  let toastTimer = null;

  const viewportEl = document.getElementById("vs-viewport");
  const stageWrap = document.getElementById("vs-stage-wrap");
  const selBox = document.getElementById("vs-selection-box");
  const saveStatusEl = document.getElementById("vs-save-status");
  const titleInput = document.getElementById("vs-project-title");
  const aspectSel = document.getElementById("vs-aspect-select");
  const playBtn = document.getElementById("vs-btn-play");
  const playheadEl = document.getElementById("vs-playhead");
  const curTimeEl = document.getElementById("vs-cur-time");
  const totTimeEl = document.getElementById("vs-tot-time");
  const toastEl = document.getElementById("vs-toast");

  const compositor = new window.InviteoraVideoCompositor(canvasEl, state);
  if (stageWrap) stageWrap.__videoStudio = { getState: () => state, compositor };

  function showToast(msg, isError = false) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.classList.toggle("error", Boolean(isError));
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.hidden = true; }, 3200);
  }

  function setStatus(txt) {
    if (saveStatusEl) saveStatusEl.textContent = txt;
  }

  function fmtTime(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const r = (s % 60).toFixed(1).padStart(4, "0");
    return `${String(m).padStart(2, "0")}:${r}`;
  }

  function getActiveScene() {
    return state.scenes[activeSceneIdx] || state.scenes[0];
  }

  function getSceneStartTime(idx) {
    let sum = 0;
    for (let i = 0; i < idx && i < state.scenes.length; i++) {
      sum += Math.max(0.5, Number(state.scenes[i].duration) || 4);
    }
    return sum;
  }

  function getSelectedElement() {
    const sc = getActiveScene();
    if (!sc || !selectedElId) return null;
    return (sc.elements || []).find((e) => e.id === selectedElId) || null;
  }

  function getSelectedAudio() {
    if (!selectedAudioId) return null;
    return (state.audio_tracks || []).find((a) => a.id === selectedAudioId) || null;
  }

  // =========================================================================
  // HISTORY & AUTOSAVE
  // =========================================================================
  function updateHistoryButtons() {
    const u = document.getElementById("vs-btn-undo");
    const r = document.getElementById("vs-btn-redo");
    if (u) u.disabled = historyIdx <= 0;
    if (r) r.disabled = historyIdx >= historyStack.length - 1;
  }

  function pushHistory(isInitial = false) {
    if (restoring) return;
    const snap = JSON.stringify({ state, activeSceneIdx });
    if (historyStack[historyIdx] === snap) return;
    historyStack = historyStack.slice(0, historyIdx + 1);
    historyStack.push(snap);
    if (historyStack.length > 35) historyStack.shift();
    historyIdx = historyStack.length - 1;
    updateHistoryButtons();
    if (!isInitial) markUnsaved();
  }

  function restoreHistory(idx) {
    if (idx < 0 || idx >= historyStack.length) return;
    restoring = true;
    historyIdx = idx;
    const parsed = JSON.parse(historyStack[idx]);
    state = parsed.state;
    activeSceneIdx = Math.max(0, Math.min(state.scenes.length - 1, parsed.activeSceneIdx || 0));
    if (titleInput) titleInput.value = state.title;
    if (aspectSel) aspectSel.value = state.aspect_ratio;
    syncCanvasResolution();
    compositor.setState(state);
    compositor.preloadAssets().then(() => {
      renderFrame();
      refreshAllUI();
      restoring = false;
      updateHistoryButtons();
      markUnsaved();
    });
  }

  function getDraftKey() {
    if (projectId) return `inviteora_video_draft_${projectId}`;
    if (state.template_slug) return `inviteora_video_draft_tpl_${state.template_slug}`;
    return "inviteora_video_draft_blank";
  }

  function markUnsaved() {
    setStatus("Unsaved");
    clearTimeout(dirtyTimer);
    dirtyTimer = setTimeout(() => {
      try {
        localStorage.setItem(getDraftKey(), JSON.stringify(state));
      } catch {}
      if (BOOT.is_authenticated && projectId) {
        saveProject(false, true);
      }
    }, 3200);
  }

  document.getElementById("vs-btn-undo")?.addEventListener("click", () => restoreHistory(historyIdx - 1));
  document.getElementById("vs-btn-redo")?.addEventListener("click", () => restoreHistory(historyIdx + 1));

  // =========================================================================
  // CANVAS RESOLUTION, ZOOM & SELECTION OVERLAY
  // =========================================================================
  function syncCanvasResolution() {
    canvasEl.width = state.width || 1080;
    canvasEl.height = state.height || 1920;
    applyZoom(currentZoom);
  }

  function clampElementToCanvas(el, w = state.width, h = state.height) {
    if (!el) return;
    const pad = el.type === "text" ? Math.round(Math.min(w, h) * 0.03) : 0;
    const maxW = Math.max(40, w - pad * 2);
    if (el.type === "text" && el.width > maxW) {
      el.width = maxW;
    }
    const hw = Math.min(w / 2 - pad, (Number(el.width) || 120) / 2);
    const hh = Math.min(h / 2 - pad, (Number(el.height) || 60) / 2);
    const minX = pad + hw;
    const maxX = Math.max(minX, w - pad - hw);
    const minY = pad + hh;
    const maxY = Math.max(minY, h - pad - hh);
    el.x = Math.round(Math.max(minX, Math.min(maxX, Number(el.x) || w / 2)));
    el.y = Math.round(Math.max(minY, Math.min(maxY, Number(el.y) || h / 2)));
  }

  function applyZoom(z) {
    currentZoom = Math.max(0.10, Math.min(2.0, Math.round(z * 1000) / 1000));
    const dw = Math.max(80, Math.round((state.width || 1080) * currentZoom));
    const dh = Math.max(80, Math.round((state.height || 1920) * currentZoom));
    if (stageWrap) {
      stageWrap.style.width = `${dw}px`;
      stageWrap.style.height = `${dh}px`;
    }
    const lbl = document.getElementById("vs-zoom-label");
    if (lbl) lbl.textContent = `${Math.round(currentZoom * 100)}%`;
    updateSelectionOverlay();
  }

  function fitZoom() {
    if (!viewportEl) return;
    const vw = Math.max(180, viewportEl.clientWidth - 40);
    const vh = Math.max(180, viewportEl.clientHeight - 40);
    const raw = Math.min(1.0, vw / (state.width || 1080), vh / (state.height || 1920));
    applyZoom(Math.floor(raw * 1000) / 1000);
  }

  document.getElementById("vs-btn-zoom-in")?.addEventListener("click", () => applyZoom(currentZoom + 0.06));
  document.getElementById("vs-btn-zoom-out")?.addEventListener("click", () => applyZoom(currentZoom - 0.06));
  document.getElementById("vs-btn-zoom-fit")?.addEventListener("click", fitZoom);
  window.addEventListener("resize", fitZoom);
  document.addEventListener("fullscreenchange", () => setTimeout(fitZoom, 60));

  document.getElementById("vs-btn-fullscreen")?.addEventListener("click", () => {
    const center = document.querySelector(".vs-center");
    if (!center) return;
    if (!document.fullscreenElement) center.requestFullscreen?.().catch(() => {});
    else document.exitFullscreen?.().catch(() => {});
  });

  // Aspect Ratio Smart Resize for Video Scenes (maintains positions, readability & bounds)
  aspectSel?.addEventListener("change", () => {
    const nextAspect = aspectSel.value;
    const dims = { "9:16": [1080, 1920], "16:9": [1920, 1080], "1:1": [1080, 1080] };
    const [nw, nh] = dims[nextAspect] || [1080, 1920];
    const ow = state.width || 1080;
    const oh = state.height || 1920;
    if (ow === nw && oh === nh) return;
    const sx = nw / ow;
    const sy = nh / oh;
    const su = Math.min(sx, sy);

    state.scenes.forEach((sc) => {
      (sc.elements || []).forEach((el) => {
        el.x = Math.round((Number(el.x) || ow / 2) * sx);
        el.y = Math.round((Number(el.y) || oh / 2) * sy);
        if (el.type === "frame") {
          el.width = Math.round((Number(el.width) || ow * 0.88) * sx);
          el.height = Math.round((Number(el.height) || oh * 0.88) * sy);
        } else if (el.type === "text") {
          const prevW = Number(el.width) || ow * 0.78;
          const widen = nw > ow ? Math.min(nw * 0.86, prevW * sx * 0.82) : Math.min(nw * 0.88, Math.max(prevW * su, nw * 0.72));
          el.width = Math.max(160, Math.round(widen));
          el.height = Math.max(40, Math.round((Number(el.height) || 100) * su));
          if (el.fontSize) el.fontSize = Math.max(18, Math.min(180, Math.round(Number(el.fontSize) * Math.max(su, 0.68))));
          clampElementToCanvas(el, nw, nh);
        } else {
          el.width = Math.max(24, Math.round((Number(el.width) || 300) * su));
          el.height = Math.max(24, Math.round((Number(el.height) || 100) * su));
          clampElementToCanvas(el, nw, nh);
        }
      });
    });
    state.aspect_ratio = nextAspect;
    state.width = nw;
    state.height = nh;
    syncCanvasResolution();
    fitZoom();
    compositor.setState(state);
    renderFrame();
    pushHistory();
    refreshAllUI();
  });

  titleInput?.addEventListener("input", () => {
    state.title = titleInput.value || "Untitled Video Invitation";
    markUnsaved();
  });

  function renderFrame() {
    const info = compositor.getSceneAtTime(currentTime);
    if (info && info.index !== activeSceneIdx && isPlaying) {
      activeSceneIdx = info.index;
      renderSceneStrip();
      renderSceneInspector();
    }
    compositor.renderAtTime(currentTime);
    updateTimeReadout();
    updateSelectionOverlay();
  }

  function updateTimeReadout() {
    const total = compositor.getTotalDuration();
    if (curTimeEl) curTimeEl.textContent = fmtTime(currentTime);
    if (totTimeEl) totTimeEl.textContent = fmtTime(total);
    if (playheadEl) {
      playheadEl.max = String(total);
      playheadEl.value = String(Math.min(total, currentTime));
    }
    const marker = document.getElementById("vs-playhead-marker");
    const laneSample = document.getElementById("vs-lane-video");
    const tracksWrap = document.getElementById("vs-tl-tracks");
    if (marker && laneSample && tracksWrap) {
      const ratio = total > 0 ? Math.max(0, Math.min(1, currentTime / total)) : 0;
      const offsetLeft = laneSample.offsetLeft || 66;
      const laneWidth = laneSample.clientWidth || 100;
      marker.style.left = `${Math.round(offsetLeft + ratio * laneWidth)}px`;
    }
    const sc = getActiveScene();
    const lbl = document.getElementById("vs-active-scene-label");
    if (lbl && sc) lbl.textContent = `${sc.name} (${Number(sc.duration).toFixed(1)}s)`;
  }

  function updateSelectionOverlay() {
    if (!selBox) return;
    const el = getSelectedElement();
    if (!el || isPlaying) {
      selBox.hidden = true;
      return;
    }
    const cx = (Number(el.x) || 0) * currentZoom;
    const cy = (Number(el.y) || 0) * currentZoom;
    const w = Math.max(20, (Number(el.width) || 120) * currentZoom);
    const h = Math.max(20, (Number(el.height) || 60) * currentZoom);
    selBox.hidden = false;
    selBox.style.left = `${cx - w / 2}px`;
    selBox.style.top = `${cy - h / 2}px`;
    selBox.style.width = `${w}px`;
    selBox.style.height = `${h}px`;
    selBox.style.transform = `rotate(${Number(el.rotation) || 0}deg)`;
  }

  // =========================================================================
  // PLAYBACK ENGINE (PLAY / PAUSE / PREVIEW / SCRUB)
  // =========================================================================
  function stopPlayback() {
    isPlaying = false;
    cancelAnimationFrame(playRaf);
    compositor.syncPlaybackVideos(currentTime, false);
    compositor.stopAudio();
    if (playBtn) playBtn.innerHTML = "&#9654; Play";
    updateSelectionOverlay();
  }

  async function startPlayback(fromStart = false) {
    if (fromStart) currentTime = 0;
    const total = compositor.getTotalDuration();
    if (currentTime >= total - 0.05) currentTime = 0;
    isPlaying = true;
    selectedElId = null;
    updateSelectionOverlay();
    if (playBtn) playBtn.innerHTML = "&#10074;&#10074; Pause";
    lastFrameTs = 0;
    await compositor.preloadAssets();
    await compositor.seekVideoElementsAtTime(currentTime);
    compositor.syncPlaybackVideos(currentTime, true);
    compositor.startAudio(currentTime);

    const loop = (ts) => {
      if (!isPlaying) return;
      if (!lastFrameTs) lastFrameTs = ts;
      const dt = Math.min(0.1, (ts - lastFrameTs) / 1000);
      lastFrameTs = ts;
      currentTime += dt;
      if (currentTime >= total) {
        currentTime = total;
        renderFrame();
        stopPlayback();
        return;
      }
      compositor.syncPlaybackVideos(currentTime, true);
      renderFrame();
      playRaf = requestAnimationFrame(loop);
    };
    playRaf = requestAnimationFrame(loop);
  }

  playBtn?.addEventListener("click", () => {
    if (isPlaying) stopPlayback();
    else startPlayback(false);
  });
  document.getElementById("vs-btn-restart")?.addEventListener("click", () => {
    stopPlayback();
    currentTime = 0;
    activeSceneIdx = 0;
    renderFrame();
    refreshAllUI();
  });
  document.getElementById("vs-btn-preview-all")?.addEventListener("click", () => {
    stopPlayback();
    startPlayback(true);
  });

  playheadEl?.addEventListener("input", async () => {
    stopPlayback();
    currentTime = Number(playheadEl.value) || 0;
    const info = compositor.getSceneAtTime(currentTime);
    if (info && info.index !== activeSceneIdx) {
      activeSceneIdx = info.index;
      selectedElId = null;
      refreshAllUI();
    } else {
      updateTimeReadout();
    }
    await compositor.seekVideoElementsAtTime(currentTime);
    renderFrame();
  });

  // =========================================================================
  // DIRECT CANVAS MANIPULATION (SELECT, DRAG, RESIZE, ROTATE)
  // =========================================================================
  let dragAction = null;

  function canvasPointFromMouse(e) {
    const rect = canvasEl.getBoundingClientRect();
    return {
      x: ((e.clientX - rect.left) / rect.width) * state.width,
      y: ((e.clientY - rect.top) / rect.height) * state.height,
    };
  }

  function hitTestElement(pt) {
    const sc = getActiveScene();
    if (!sc) return null;
    const scStart = getSceneStartTime(activeSceneIdx);
    const localT = currentTime - scStart;
    const els = sc.elements || [];
    for (let i = els.length - 1; i >= 0; i--) {
      const el = els[i];
      if (el.visible === false || el.locked) continue;
      const st = Number(el.startTime) || 0;
      const en = el.endTime !== undefined && el.endTime !== null ? Number(el.endTime) : sc.duration;
      if (localT < st || localT > en) continue;
      const hw = (Number(el.width) || 120) / 2;
      const hh = (Number(el.height) || 60) / 2;
      if (pt.x >= el.x - hw && pt.x <= el.x + hw && pt.y >= el.y - hh && pt.y <= el.y + hh) {
        return el;
      }
    }
    return null;
  }

  canvasEl.addEventListener("mousedown", (e) => {
    if (isPlaying) stopPlayback();
    const pt = canvasPointFromMouse(e);
    const hit = hitTestElement(pt);
    selectedElId = hit ? hit.id : null;
    selectedAudioId = null;
    if (hit) {
      dragAction = {
        mode: "move",
        el: hit,
        startPt: pt,
        origX: hit.x,
        origY: hit.y,
      };
    }
    refreshInspector();
    renderLayers();
    updateSelectionOverlay();
  });

  selBox?.querySelectorAll("[data-handle]").forEach((h) => {
    h.addEventListener("mousedown", (e) => {
      e.stopPropagation();
      const el = getSelectedElement();
      if (!el) return;
      const pt = canvasPointFromMouse(e);
      dragAction = {
        mode: h.dataset.handle === "rot" ? "rotate" : "resize",
        handle: h.dataset.handle,
        el,
        startPt: pt,
        origW: Number(el.width) || 120,
        origH: Number(el.height) || 60,
        origFont: Number(el.fontSize) || 48,
      };
    });
  });

  window.addEventListener("mousemove", (e) => {
    if (!dragAction) return;
    const pt = canvasPointFromMouse(e);
    const el = dragAction.el;
    if (dragAction.mode === "move") {
      el.x = Math.round(dragAction.origX + (pt.x - dragAction.startPt.x));
      el.y = Math.round(dragAction.origY + (pt.y - dragAction.startPt.y));
      clampElementToCanvas(el);
    } else if (dragAction.mode === "resize") {
      const dx = (pt.x - dragAction.startPt.x) * (dragAction.handle.includes("w") ? -2 : 2);
      const dy = (pt.y - dragAction.startPt.y) * (dragAction.handle.includes("n") ? -2 : 2);
      const isMedia = ["image", "video", "animated_element", "sticker"].includes(el.type);
      const lockBox = document.getElementById("vs-el-aspect-lock");
      const keepAspect = !e.shiftKey && isMedia && (lockBox ? lockBox.checked : el.aspectLock !== false);
      let nw = Math.max(30, Math.round(dragAction.origW + dx));
      let nh = Math.max(24, Math.round(dragAction.origH + dy));
      if (keepAspect && dragAction.origW > 0 && dragAction.origH > 0) {
        const ratio = dragAction.origW / dragAction.origH;
        if (Math.abs(dx) >= Math.abs(dy)) {
          nh = Math.max(24, Math.round(nw / ratio));
        } else {
          nw = Math.max(30, Math.round(nh * ratio));
        }
      }
      if (el.type === "text" && dragAction.origW > 0) {
        const ratio = nw / dragAction.origW;
        el.fontSize = Math.max(12, Math.round(dragAction.origFont * ratio));
      }
      el.width = nw;
      el.height = nh;
      clampElementToCanvas(el);
    } else if (dragAction.mode === "rotate") {
      const ang = (Math.atan2(pt.y - el.y, pt.x - el.x) * 180) / Math.PI + 90;
      el.rotation = Math.round(ang);
    }
    renderFrame();
    refreshInspector();
  });

  // Double-click any text on the canvas for direct inline multi-script editing (Gujarati, Hindi, English)
  const inlineEditor = document.getElementById("vs-inline-text-editor");
  let inlineEditEl = null;

  function closeInlineEditor(commit = true) {
    if (!inlineEditor || inlineEditor.hidden) return;
    if (commit && inlineEditEl) {
      inlineEditEl.text = inlineEditor.value;
      inlineEditEl.layerName = (inlineEditor.value || "Text").slice(0, 22);
      renderFrame();
      refreshAllUI();
      pushHistory();
    }
    inlineEditor.hidden = true;
    inlineEditEl = null;
    updateSelectionOverlay();
  }

  canvasEl.addEventListener("dblclick", (e) => {
    if (isPlaying) stopPlayback();
    const pt = canvasPointFromMouse(e);
    const hit = hitTestElement(pt);
    if (!hit || hit.type !== "text" || !inlineEditor) return;
    selectedElId = hit.id;
    inlineEditEl = hit;
    dragAction = null;
    const w = Math.max(80, (Number(hit.width) || 300) * currentZoom);
    const h = Math.max(44, (Number(hit.height) || 100) * currentZoom);
    const cx = (Number(hit.x) || 0) * currentZoom;
    const cy = (Number(hit.y) || 0) * currentZoom;
    inlineEditor.style.left = `${cx - w / 2}px`;
    inlineEditor.style.top = `${cy - h / 2}px`;
    inlineEditor.style.width = `${w}px`;
    inlineEditor.style.height = `${h}px`;
    inlineEditor.style.fontFamily = `"${hit.fontFamily || "Playfair Display"}", "Noto Sans Gujarati", "Noto Sans Devanagari", sans-serif`;
    inlineEditor.style.fontSize = `${Math.max(12, Math.round((Number(hit.fontSize) || 40) * currentZoom))}px`;
    inlineEditor.style.fontWeight = hit.fontWeight || "600";
    inlineEditor.style.color = hit.color || "#ffffff";
    inlineEditor.style.textAlign = hit.textAlign || "center";
    inlineEditor.value = hit.text || "";
    inlineEditor.hidden = false;
    inlineEditor.focus();
    inlineEditor.select();
  });

  inlineEditor?.addEventListener("input", () => {
    if (!inlineEditEl) return;
    inlineEditEl.text = inlineEditor.value;
    inlineEditEl.layerName = (inlineEditor.value || "Text").slice(0, 22);
    renderFrame();
    const txtInp = document.getElementById("vs-el-text");
    if (txtInp) txtInp.value = inlineEditor.value;
  });
  inlineEditor?.addEventListener("blur", () => closeInlineEditor(true));
  inlineEditor?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeInlineEditor(false);
    if (e.key === "Enter" && (e.ctrlKey || !e.shiftKey)) {
      e.preventDefault();
      closeInlineEditor(true);
    }
  });

  window.addEventListener("mouseup", () => {
    if (dragAction) {
      dragAction = null;
      pushHistory();
      renderTimelineTracks();
    }
  });

  document.addEventListener("keydown", (e) => {
    if ((e.key === "Delete" || e.key === "Backspace") && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
      const sc = getActiveScene();
      if (selectedElId && sc) {
        sc.elements = (sc.elements || []).filter((x) => x.id !== selectedElId);
        selectedElId = null;
        renderFrame();
        pushHistory();
        refreshAllUI();
      } else if (selectedAudioId) {
        state.audio_tracks = (state.audio_tracks || []).filter((a) => a.id !== selectedAudioId);
        selectedAudioId = null;
        refreshAllUI();
        pushHistory();
      }
    }
  });

  // =========================================================================
  // LEFT SIDEBAR PANELS & ASSET ADDITION
  // =========================================================================
  const drawer = document.getElementById("vs-drawer");
  const drawerTitle = document.getElementById("vs-drawer-title");
  const loadedPanels = new Set();

  document.querySelectorAll(".vs-rail-btn[data-rail]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.rail;
      document.querySelectorAll(".vs-rail-btn").forEach((b) => b.classList.toggle("active", b === btn));
      drawer?.classList.remove("collapsed");
      if (drawerTitle) drawerTitle.textContent = btn.textContent.trim();
      document.querySelectorAll(".vs-panel").forEach((p) => { p.hidden = p.dataset.panel !== target; });
      onPanelOpen(target);
    });
  });
  document.getElementById("vs-drawer-toggle")?.addEventListener("click", () => {
    drawer?.classList.toggle("collapsed");
    setTimeout(fitZoom, 60);
  });

  function addElementToScene(elObj) {
    const sc = getActiveScene();
    if (!sc) return;
    if (!Array.isArray(sc.elements)) sc.elements = [];
    const el = {
      id: `el_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      x: state.width / 2,
      y: state.height / 2,
      width: 300,
      height: 160,
      rotation: 0,
      opacity: 1,
      startTime: 0,
      endTime: sc.duration || 4,
      animation: { type: "fade_in", duration: 0.8, speed: 1.0 },
      ...elObj,
    };
    sc.elements.push(el);
    selectedElId = el.id;
    selectedAudioId = null;
    compositor.setState(state);
    renderFrame();
    pushHistory();
    refreshAllUI();
    compositor.preloadAssets().then(() => {
      renderFrame();
    });
  }

  function onPanelOpen(name) {
    if (name === "templates" && !loadedPanels.has("templates")) { loadedPanels.add("templates"); loadTemplates(); }
    if (name === "elements" && !loadedPanels.has("elements")) { loadedPanels.add("elements"); loadAssets("element", "vs-el-grid", "vs-el-search"); }
    if (name === "animated" && !loadedPanels.has("animated")) { loadedPanels.add("animated"); loadAssets("animated_element", "vs-animated-grid"); }
    if (name === "photos" && !loadedPanels.has("photos")) { loadedPanels.add("photos"); loadAssets("image", "vs-photo-grid", "vs-photo-search"); }
    if (name === "videos" && !loadedPanels.has("videos")) { loadedPanels.add("videos"); loadAssets("video", "vs-video-grid"); }
    if (name === "stickers" && !loadedPanels.has("stickers")) { loadedPanels.add("stickers"); loadAssets("sticker", "vs-sticker-grid", "vs-sticker-search"); }
    if (name === "music" && !loadedPanels.has("music")) { loadedPanels.add("music"); loadAudioLibrary(); }
  }

  async function loadTemplates() {
    const q = document.getElementById("vs-tpl-search")?.value || "";
    const cat = document.getElementById("vs-tpl-cat")?.value || "all";
    const grid = document.getElementById("vs-tpl-grid");
    if (!grid) return;
    const resp = await fetch(`/api/video/templates/?q=${encodeURIComponent(q)}&category=${encodeURIComponent(cat)}`);
    const data = await resp.json();
    grid.innerHTML = "";
    (data.results || []).forEach((t) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "vs-tile";
      card.innerHTML = `
        ${t.thumbnail_url ? `<img src="${t.thumbnail_url}" alt="${t.title}">` : ""}
        <small>${t.title}</small>
      `;
      card.addEventListener("click", () => applyTemplateBySlug(t.slug));
      grid.appendChild(card);
    });
  }

  async function applyTemplateBySlug(slug) {
    stopPlayback();
    const resp = await fetch(`/api/video/templates/${encodeURIComponent(slug)}/`);
    if (!resp.ok) return;
    const data = await resp.json();
    const t = data.template;
    if (!t) return;
    state.title = t.title;
    state.template_slug = t.slug;
    state.aspect_ratio = t.aspect_ratio;
    state.width = t.width;
    state.height = t.height;
    state.scenes = t.scenes || [];
    state.audio_tracks = t.default_music ? [{
      id: `aud_${t.default_music.id}_${Date.now()}`,
      audioId: t.default_music.id,
      title: t.default_music.title,
      url: t.default_music.url,
      duration: t.default_music.duration,
      startTime: 0,
      trimStart: 0,
      trimEnd: Math.min(t.default_music.duration, t.duration),
      volume: 0.8,
      fadeIn: 0.6,
      fadeOut: 1.0,
      muted: false,
    }] : [];
    activeSceneIdx = 0;
    selectedElId = null;
    currentTime = 0;
    if (titleInput) titleInput.value = state.title;
    if (aspectSel) aspectSel.value = state.aspect_ratio;
    syncCanvasResolution();
    fitZoom();
    compositor.setState(state);
    await compositor.preloadAssets();
    currentTime = Math.min(1.5, Math.max(0.2, (Number(state.scenes[0]?.duration) || 4) * 0.42));
    fitZoom();
    await compositor.seekVideoElementsAtTime(currentTime);
    renderFrame();
    pushHistory();
    refreshAllUI();
    showToast(`Loaded "${t.title}"`);
  }

  document.getElementById("vs-tpl-search")?.addEventListener("input", loadTemplates);
  document.getElementById("vs-tpl-cat")?.addEventListener("change", loadTemplates);

  async function loadAssets(type, gridId, searchId) {
    const grid = document.getElementById(gridId);
    if (!grid) return;
    const q = searchId ? (document.getElementById(searchId)?.value || "") : "";
    const resp = await fetch(`/api/video/assets/?type=${encodeURIComponent(type)}&q=${encodeURIComponent(q)}`);
    const data = await resp.json();
    grid.innerHTML = "";
    (data.results || []).forEach((a) => {
      const tile = document.createElement("button");
      tile.type = "button";
      tile.className = "vs-tile";
      const thumb = a.svg_content
        ? a.svg_content
        : (a.thumbnail_url ? `<img src="${a.thumbnail_url}" alt="${a.name}">` : `<video src="${a.file_url}" muted playsinline></video>`);
      tile.innerHTML = `${thumb}<small>${a.name}</small>`;
      tile.addEventListener("click", async () => {
        if (a.asset_type === "video") {
          const mode = document.getElementById("vs-video-add-mode")?.value || "layer";
          const sc = getActiveScene();
          if (!sc) return;
          if (mode === "background") {
            sc.background_transparent = false;
            sc.background_type = "video";
            sc.background_url = a.file_url;
            sc.background_fit = sc.background_fit || "cover";
            compositor.setState(state);
            await compositor.preloadAssets();
            await compositor.seekVideoElementsAtTime(currentTime);
            renderFrame();
            pushHistory();
            refreshAllUI();
            showToast(`Applied video background: ${a.name}`);
          } else {
            const dur = Math.max(0.5, Number(a.duration) || Number(sc.duration) || 5);
            const rw = Math.round(state.width * 0.62);
            const rh = Math.max(120, Math.round(rw * (9 / 16)));
            addElementToScene({
              type: "video",
              layerName: a.name || "Video Clip",
              src: a.file_url,
              width: rw,
              height: rh,
              trimStart: 0,
              trimEnd: dur,
              duration: dur,
              muted: false,
              volume: 0.9,
              loop: true,
              maskShape: "none",
              cropZoom: 1,
              cropX: 0.5,
              cropY: 0.5,
            });
            await compositor.preloadAssets();
            await compositor.seekVideoElementsAtTime(currentTime);
            renderFrame();
            showToast(`Added video layer: ${a.name}`);
          }
          return;
        }
        if (a.asset_type === "frame") {
          addElementToScene({
            type: "animated_element",
            layerName: a.name,
            svg_content: a.svg_content,
            src: a.file_url,
            width: state.width * 0.85,
            height: state.height * 0.85,
            motionStyle: a.metadata?.animation || "glow",
          });
          return;
        }
        const baseBox = Math.round(Math.min(state.width, state.height) * 0.30);
        const ratio = (a.width > 0 && a.height > 0) ? (a.width / a.height) : 1;
        const ew = ratio >= 1 ? baseBox : Math.max(40, Math.round(baseBox * ratio));
        const eh = ratio >= 1 ? Math.max(40, Math.round(baseBox / ratio)) : baseBox;
        addElementToScene({
          type: a.asset_type === "animated_element" ? "animated_element" : (a.asset_type === "sticker" ? "sticker" : "image"),
          layerName: a.name,
          svg_content: a.svg_content || "",
          src: a.file_url || "",
          width: ew,
          height: eh,
          motionStyle: a.metadata?.animation || "pulse",
          animation: { type: "zoom_in", duration: 0.8, speed: 1.0 },
        });
      });
      grid.appendChild(tile);
    });
  }

  document.getElementById("vs-el-search")?.addEventListener("input", () => loadAssets("element", "vs-el-grid", "vs-el-search"));
  document.getElementById("vs-photo-search")?.addEventListener("input", () => loadAssets("image", "vs-photo-grid", "vs-photo-search"));
  document.getElementById("vs-sticker-search")?.addEventListener("input", () => loadAssets("sticker", "vs-sticker-grid", "vs-sticker-search"));

  document.querySelectorAll("[data-add-shape]").forEach((b) => {
    b.addEventListener("click", () => {
      const sh = b.dataset.addShape;
      addElementToScene({
        type: sh === "frame" ? "frame" : "shape",
        shape: sh === "circle" ? "circle" : "rect",
        layerName: sh === "frame" ? "Gold Frame" : (sh === "circle" ? "Circle" : "Rectangle"),
        width: sh === "frame" ? state.width * 0.86 : 260,
        height: sh === "frame" ? state.height * 0.86 : 220,
        fill: sh === "frame" ? "transparent" : "#e5be73",
        stroke: "#e5be73",
      });
    });
  });

  document.querySelectorAll("[data-scene-effect]").forEach((b) => {
    b.addEventListener("click", () => {
      const sc = getActiveScene();
      if (!sc) return;
      sc.effect_type = b.dataset.sceneEffect;
      renderFrame();
      pushHistory();
      renderSceneInspector();
    });
  });

  // Text & Unicode presets
  document.querySelectorAll("[data-add-vtext]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.addVtext;
      const map = {
        heading: { text: "Aarav & Ananya", fontFamily: "Playfair Display", fontSize: 78, fontWeight: "700", anim: "zoom_in" },
        subheading: { text: "Together with their families", fontFamily: "Cormorant Garamond", fontSize: 44, fontWeight: "600", anim: "slide_up" },
        body: { text: "Sunday, 18 Feb 2027 • The Grand Palace", fontFamily: "DM Sans", fontSize: 32, fontWeight: "600", anim: "fade_in" },
        script: { text: "Warmly Invite You", fontFamily: "Great Vibes", fontSize: 64, fontWeight: "400", anim: "text_reveal" },
      };
      const cfg = map[k] || map.body;
      addElementToScene({
        type: "text",
        layerName: cfg.text.slice(0, 20),
        text: cfg.text,
        fontFamily: cfg.fontFamily,
        fontSize: cfg.fontSize,
        fontWeight: cfg.fontWeight,
        color: "#fff8eb",
        textAlign: "center",
        lineHeight: 1.2,
        width: Math.round(state.width * 0.82),
        height: Math.round(cfg.fontSize * 2.1),
        animation: { type: cfg.anim, duration: 0.9, speed: 1.0 },
      });
    });
  });

  document.querySelectorAll("[data-add-utext]").forEach((btn) => {
    btn.addEventListener("click", () => {
      addElementToScene({
        type: "text",
        layerName: btn.dataset.addUtext.slice(0, 18),
        text: btn.dataset.addUtext,
        fontFamily: btn.dataset.ufont || "Noto Sans Gujarati",
        fontSize: 48,
        fontWeight: "600",
        color: "#f3d28f",
        textAlign: "center",
        lineHeight: 1.25,
        width: Math.round(state.width * 0.82),
        height: 110,
        animation: { type: "fade_in", duration: 0.9, speed: 1.0 },
      });
    });
  });

  // Backgrounds & Motion
  document.querySelectorAll("#vs-bg-presets [data-bg1]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sc = getActiveScene();
      if (!sc) return;
      sc.background_transparent = false;
      sc.background_type = "gradient";
      sc.background_color = btn.dataset.bg1;
      sc.background_secondary_color = btn.dataset.bg2;
      renderFrame();
      pushHistory();
      refreshAllUI();
    });
  });
  document.getElementById("vs-bg-type-sel")?.addEventListener("change", (e) => {
    const sc = getActiveScene();
    if (!sc) return;
    const val = e.target.value;
    if (val === "transparent") {
      sc.background_transparent = true;
      sc.background_type = sc.background_url ? (sc.background_type === "video" ? "video" : "image") : "color";
    } else {
      sc.background_transparent = false;
      sc.background_type = val;
      if (!sc.background_color) sc.background_color = "#fbf6ee";
      if (!sc.background_secondary_color) sc.background_secondary_color = "#e7d6ba";
    }
    compositor.setState(state);
    renderFrame();
    pushHistory();
    refreshAllUI();
  });
  document.getElementById("vs-bg-fit-sel")?.addEventListener("change", (e) => {
    const sc = getActiveScene();
    if (!sc) return;
    sc.background_fit = e.target.value || "cover";
    compositor.setState(state);
    renderFrame();
    pushHistory();
  });
  document.getElementById("vs-bg-motion-sel")?.addEventListener("change", (e) => {
    const sc = getActiveScene();
    if (!sc) return;
    sc.background_motion = e.target.value;
    renderFrame();
    pushHistory();
    refreshAllUI();
  });
  ["vs-bg-col1", "vs-bg-col2"].forEach((id, idx) => {
    document.getElementById(id)?.addEventListener("input", (e) => {
      const sc = getActiveScene();
      if (!sc) return;
      sc.background_transparent = false;
      if (sc.background_type !== "color" && sc.background_type !== "image" && sc.background_type !== "video") {
        sc.background_type = "gradient";
      } else if (sc.background_type !== "color" && idx === 1) {
        sc.background_type = "gradient";
      }
      if (idx === 0) sc.background_color = e.target.value;
      else sc.background_secondary_color = e.target.value;
      renderFrame();
      pushHistory();
    });
  });

  async function uploadMediaAsset(file) {
    if (!BOOT.is_authenticated) {
      return {
        url: URL.createObjectURL(file),
        asset_type: file.type.startsWith("video/") ? "video" : "image",
        name: file.name,
        width: 0,
        height: 0,
        duration: 5,
        local: true,
      };
    }
    const fd = new FormData();
    fd.append("file", file);
    const resp = await fetch("/api/video/upload/", { method: "POST", headers: { "X-CSRFToken": csrfToken }, body: fd });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "Upload failed.");
    return {
      url: data.asset.file_url,
      asset_type: data.asset.asset_type,
      name: data.asset.name,
      width: data.asset.width,
      height: data.asset.height,
      duration: data.asset.duration || 5,
      local: false,
    };
  }

  document.getElementById("vs-bg-upload")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const sc = getActiveScene();
    if (!sc) return;
    try {
      const uploaded = await uploadMediaAsset(file);
      sc.background_transparent = false;
      sc.background_type = uploaded.asset_type === "video" ? "video" : "image";
      sc.background_url = uploaded.url;
      sc.background_fit = sc.background_fit || "cover";
      compositor.setState(state);
      await compositor.preloadAssets();
      await compositor.seekVideoElementsAtTime(currentTime);
      renderFrame();
      pushHistory();
      refreshAllUI();
      showToast(`Replaced background: ${uploaded.name}`);
    } catch (err) {
      showToast(err.message || "Background upload failed.", true);
    }
    e.target.value = "";
  });

  // Transitions
  document.querySelectorAll("#vs-transition-list [data-trans]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sc = getActiveScene();
      if (!sc) return;
      sc.transition_type = btn.dataset.trans;
      document.querySelectorAll("#vs-transition-list button").forEach((b) => b.classList.toggle("active", b === btn));
      renderFrame();
      pushHistory();
    });
  });
  document.getElementById("vs-trans-dur")?.addEventListener("input", (e) => {
    const sc = getActiveScene();
    if (!sc) return;
    sc.transition_duration = Number(e.target.value) || 0.6;
    const lbl = document.getElementById("vs-trans-dur-val");
    if (lbl) lbl.textContent = `${sc.transition_duration.toFixed(1)}s`;
    pushHistory();
  });

  // Media Uploads (Photos / Videos)
  document.getElementById("vs-upload-media")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const msg = document.getElementById("vs-upload-msg");
    if (msg) msg.textContent = BOOT.is_authenticated ? "Uploading..." : "Adding locally...";
    try {
      const a = await uploadMediaAsset(file);
      if (msg) msg.textContent = a.local ? "Added locally. Sign in to save uploads to your library." : "Uploaded \u2713";
      if (a.asset_type === "video") {
        const sc = getActiveScene();
        const mode = document.getElementById("vs-video-add-mode")?.value || "layer";
        if (sc && mode === "background") {
          sc.background_transparent = false;
          sc.background_type = "video";
          sc.background_url = a.url;
          sc.background_fit = sc.background_fit || "cover";
        } else {
          const dur = Math.max(0.5, Number(a.duration) || Number(sc?.duration) || 5);
          const rw = Math.round(state.width * 0.62);
          const rh = Math.max(120, Math.round(rw * (9 / 16)));
          addElementToScene({
            type: "video",
            layerName: a.name || "Video Clip",
            src: a.url,
            width: rw,
            height: rh,
            trimStart: 0,
            trimEnd: dur,
            duration: dur,
            muted: false,
            volume: 0.9,
            loop: true,
            maskShape: "none",
            cropZoom: 1,
            cropX: 0.5,
            cropY: 0.5,
          });
        }
        compositor.setState(state);
        await compositor.preloadAssets();
        await compositor.seekVideoElementsAtTime(currentTime);
        renderFrame();
        pushHistory();
        refreshAllUI();
      } else {
        const baseBox = 340;
        const ratio = (a.width > 0 && a.height > 0) ? (a.width / a.height) : 1;
        const ew = ratio >= 1 ? baseBox : Math.max(60, Math.round(baseBox * ratio));
        const eh = ratio >= 1 ? Math.max(60, Math.round(baseBox / ratio)) : baseBox;
        addElementToScene({ type: "image", layerName: a.name, src: a.url, width: ew, height: eh });
        await compositor.preloadAssets();
        renderFrame();
      }
    } catch (err) {
      if (msg) msg.textContent = err.message || "Upload failed.";
    }
    e.target.value = "";
  });

  // Music Library & Audio Upload
  function addAudioTrack(aud) {
    const totalDur = compositor.getTotalDuration();
    const tr = {
      id: `aud_${aud.id}_${Date.now()}`,
      audioId: aud.id,
      title: aud.title,
      url: aud.url,
      duration: aud.duration || 15,
      startTime: 0,
      trimStart: 0,
      trimEnd: Math.min(aud.duration || 15, totalDur),
      volume: 0.8,
      fadeIn: 0.6,
      fadeOut: 1.0,
      muted: false,
    };
    state.audio_tracks.push(tr);
    selectedAudioId = tr.id;
    selectedElId = null;
    compositor.setState(state);
    pushHistory();
    refreshAllUI();
    showToast(`Added music track: ${aud.title}`);
  }

  async function loadAudioLibrary() {
    const box = document.getElementById("vs-audio-library");
    if (!box) return;
    const resp = await fetch("/api/video/audio/");
    const data = await resp.json();
    box.innerHTML = "";
    (data.results || []).forEach((a) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "vs-chip-btn";
      btn.innerHTML = `<strong>&#9835; ${a.title}</strong> <small style="float:right">${a.duration.toFixed(1)}s</small>`;
      btn.addEventListener("click", () => addAudioTrack(a));
      box.appendChild(btn);
    });
  }

  document.getElementById("vs-upload-audio")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const msg = document.getElementById("vs-audio-msg");
    if (!BOOT.is_authenticated) {
      const localUrl = URL.createObjectURL(file);
      addAudioTrack({ id: "local", title: file.name, url: localUrl, duration: 15 });
      if (msg) msg.textContent = "Added locally. Sign in to upload audio to server for MP4 export.";
      e.target.value = "";
      return;
    }
    if (msg) msg.textContent = "Uploading audio...";
    const fd = new FormData();
    fd.append("file", file);
    const resp = await fetch("/api/video/audio/", { method: "POST", headers: { "X-CSRFToken": csrfToken }, body: fd });
    const data = await resp.json();
    if (!resp.ok) {
      if (msg) msg.textContent = data.error || "Audio upload failed.";
      return;
    }
    if (msg) msg.textContent = "Music uploaded ✓";
    addAudioTrack(data.audio);
    loadAudioLibrary();
    e.target.value = "";
  });

  // =========================================================================
  // MULTI-SCENE & MULTI-TRACK TIMELINE (WITH DRAG & TRIM)
  // =========================================================================
  let dragSceneIdx = null;

  function renderSceneStrip() {
    const strip = document.getElementById("vs-scene-strip");
    if (!strip) return;
    strip.innerHTML = "";
    state.scenes.forEach((sc, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `vs-scene-chip ${idx === activeSceneIdx ? "active" : ""}`;
      btn.draggable = true;
      btn.innerHTML = `<span>${idx + 1}. ${sc.name}</span><small>${Number(sc.duration).toFixed(1)}s</small>`;
      btn.addEventListener("click", async () => {
        stopPlayback();
        activeSceneIdx = idx;
        selectedElId = null;
        const sdur = Math.max(0.5, Number(sc.duration) || 4);
        currentTime = getSceneStartTime(idx) + Math.min(1.5, sdur * 0.42);
        await compositor.seekVideoElementsAtTime(currentTime);
        renderFrame();
        refreshAllUI();
      });
      btn.addEventListener("dragstart", () => { dragSceneIdx = idx; });
      btn.addEventListener("dragover", (e) => e.preventDefault());
      btn.addEventListener("drop", (e) => {
        e.preventDefault();
        if (dragSceneIdx === null || dragSceneIdx === idx) return;
        const [moved] = state.scenes.splice(dragSceneIdx, 1);
        state.scenes.splice(idx, 0, moved);
        activeSceneIdx = idx;
        dragSceneIdx = null;
        compositor.setState(state);
        renderFrame();
        pushHistory();
        refreshAllUI();
      });
      strip.appendChild(btn);
    });
    const delBtn = document.getElementById("vs-btn-del-scene");
    if (delBtn) delBtn.disabled = state.scenes.length <= 1;
  }

  document.getElementById("vs-btn-add-scene")?.addEventListener("click", () => {
    const prev = getActiveScene();
    const nextIdx = state.scenes.length + 1;
    state.scenes.push({
      id: `sc_${Date.now()}`,
      order: nextIdx,
      name: `Scene ${nextIdx}`,
      duration: 4.0,
      background_type: "gradient",
      background_color: prev?.background_color || "#4a0e17",
      background_secondary_color: prev?.background_secondary_color || "#1c050a",
      background_motion: "ken_burns_in",
      transition_type: "fade",
      transition_duration: 0.6,
      effect_type: prev?.effect_type || "golden_particles",
      effect_speed: 1.0,
      effect_intensity: 1.0,
      elements: [{
        id: `el_${Date.now()}`,
        type: "text",
        layerName: "Scene Heading",
        text: "New Scene Text",
        x: state.width / 2,
        y: state.height / 2,
        width: state.width * 0.8,
        height: 120,
        fontFamily: "Playfair Display",
        fontSize: 64,
        fontWeight: "700",
        color: "#fff8eb",
        textAlign: "center",
        startTime: 0,
        endTime: 4.0,
        animation: { type: "fade_in", duration: 0.8, speed: 1.0 },
      }],
    });
    activeSceneIdx = state.scenes.length - 1;
    currentTime = getSceneStartTime(activeSceneIdx) + 0.3;
    compositor.setState(state);
    renderFrame();
    pushHistory();
    refreshAllUI();
  });

  document.getElementById("vs-btn-dup-scene")?.addEventListener("click", () => {
    const copy = JSON.parse(JSON.stringify(getActiveScene()));
    copy.id = `sc_${Date.now()}`;
    copy.name = `${copy.name} Copy`;
    state.scenes.splice(activeSceneIdx + 1, 0, copy);
    activeSceneIdx += 1;
    currentTime = getSceneStartTime(activeSceneIdx) + 0.3;
    compositor.setState(state);
    renderFrame();
    pushHistory();
    refreshAllUI();
  });

  document.getElementById("vs-btn-del-scene")?.addEventListener("click", () => {
    if (state.scenes.length <= 1) return;
    state.scenes.splice(activeSceneIdx, 1);
    activeSceneIdx = Math.max(0, activeSceneIdx - 1);
    currentTime = getSceneStartTime(activeSceneIdx);
    compositor.setState(state);
    renderFrame();
    pushHistory();
    refreshAllUI();
  });

  function bindTimelineBarDrag(bar, laneTotalDur, clipMaxDur, clipOffset, getRange, setRange, onSelect, allowMove = true, isLockedFn = null) {
    bar.addEventListener("mousedown", (e) => {
      if (e.target.closest("[data-bar-del]")) return;
      e.stopPropagation();
      onSelect();
      if (isLockedFn && isLockedFn()) {
        refreshAllUI();
        return;
      }
      const lane = bar.parentElement;
      const laneW = Math.max(100, lane.clientWidth);
      const trimSide = e.target.dataset.trim || null;
      const startX = e.clientX;
      const orig = getRange();
      let moved = false;

      const onMove = (ev) => {
        const dt = ((ev.clientX - startX) / laneW) * laneTotalDur;
        if (Math.abs(ev.clientX - startX) > 2) moved = true;
        let nextStart = orig.start;
        let nextEnd = orig.end;
        if (trimSide === "left") {
          nextStart = Math.max(0, Math.min(orig.end - 0.3, orig.start + dt));
        } else if (trimSide === "right") {
          nextEnd = Math.min(clipMaxDur, Math.max(orig.start + 0.3, orig.end + dt));
        } else if (allowMove) {
          const span = orig.end - orig.start;
          nextStart = Math.max(0, Math.min(clipMaxDur - span, orig.start + dt));
          nextEnd = nextStart + span;
        }
        setRange(nextStart, nextEnd);
        bar.style.left = `${((clipOffset + nextStart) / Math.max(0.5, compositor.getTotalDuration())) * 100}%`;
        bar.style.width = `${Math.max(2, ((nextEnd - nextStart) / Math.max(0.5, compositor.getTotalDuration())) * 100)}%`;
        renderFrame();
        refreshInspector();
      };
      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        if (moved) pushHistory();
        refreshAllUI();
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
  }

  function renderTimelineTracks() {
    const total = compositor.getTotalDuration();
    const laneVideo = document.getElementById("vs-lane-video");
    const laneText = document.getElementById("vs-lane-text");
    const laneImage = document.getElementById("vs-lane-image");
    const laneAnimated = document.getElementById("vs-lane-animated");
    const laneAudio = document.getElementById("vs-lane-audio");
    const laneBg = document.getElementById("vs-lane-background");
    if (!laneVideo || !laneText || !laneImage || !laneAudio) return;

    laneVideo.innerHTML = "";
    laneText.innerHTML = "";
    laneImage.innerHTML = "";
    if (laneAnimated) laneAnimated.innerHTML = "";
    laneAudio.innerHTML = "";
    if (laneBg) laneBg.innerHTML = "";

    let cursor = 0;
    state.scenes.forEach((sc, idx) => {
      const sdur = Math.max(0.5, Number(sc.duration) || 4);
      const sceneStart = cursor;

      // Video / Scene duration track (click selects scene; right handle resizes scene duration)
      const vbar = document.createElement("div");
      vbar.className = `vs-track-bar vs-bar-video ${idx === activeSceneIdx ? "active" : ""}`;
      vbar.style.left = `${(sceneStart / total) * 100}%`;
      vbar.style.width = `${(sdur / total) * 100}%`;
      vbar.innerHTML = `${sc.name} (${sdur.toFixed(1)}s)<span class="vs-bar-trim right" data-trim="right" title="Drag to resize scene duration"></span>`;
      bindTimelineBarDrag(
        vbar,
        total,
        30,
        sceneStart,
        () => ({ start: 0, end: sdur }),
        (_, ne) => {
          const nextDur = Math.max(1.0, Math.min(30, Math.round(ne * 10) / 10));
          sc.duration = nextDur;
          (sc.elements || []).forEach((el) => {
            if (el.endTime === undefined || el.endTime > nextDur) el.endTime = nextDur;
          });
        },
        () => {
          activeSceneIdx = idx;
          selectedElId = null;
          selectedAudioId = null;
          currentTime = getSceneStartTime(idx) + Math.min(1.5, sdur * 0.42);
        },
        false
      );
      laneVideo.appendChild(vbar);

      // Background track
      if (laneBg) {
        const bgBar = document.createElement("div");
        bgBar.className = `vs-track-bar vs-bar-bg ${idx === activeSceneIdx ? "active" : ""}`;
        bgBar.style.left = `${(sceneStart / total) * 100}%`;
        bgBar.style.width = `${(sdur / total) * 100}%`;
        bgBar.textContent = `${sc.background_type || "gradient"} · ${sc.background_motion || "none"}`;
        bgBar.addEventListener("click", () => {
          activeSceneIdx = idx;
          currentTime = getSceneStartTime(idx) + Math.min(1.5, sdur * 0.42);
          document.querySelector('.vs-rail-btn[data-rail="backgrounds"]')?.click();
          renderFrame();
          refreshAllUI();
        });
        laneBg.appendChild(bgBar);
      }

      // Scene element tracks (Video clips / Text / Images / Animated)
      (sc.elements || []).forEach((el) => {
        const st = Math.max(0, Number(el.startTime) || 0);
        const en = Math.min(sdur, el.endTime !== undefined && el.endTime !== null ? Number(el.endTime) : sdur);
        const isTxt = el.type === "text";
        const isAnim = el.type === "animated_element";
        const isVidEl = el.type === "video";
        const targetLane = isVidEl ? laneVideo : (isTxt ? laneText : (isAnim && laneAnimated ? laneAnimated : laneImage));
        const barCls = isVidEl ? "vs-bar-video-el" : (isTxt ? "vs-bar-text" : (isAnim && laneAnimated ? "vs-bar-animated" : "vs-bar-image"));

        const bar = document.createElement("div");
        bar.className = `vs-track-bar ${barCls} ${el.id === selectedElId ? "active" : ""} ${el.locked ? "vs-bar-locked" : ""} ${el.visible === false ? "vs-bar-hidden" : ""}`;
        bar.dataset.elId = el.id;
        bar.style.left = `${((sceneStart + st) / total) * 100}%`;
        bar.style.width = `${Math.max(2, ((en - st) / total) * 100)}%`;
        const lockPrefix = el.locked ? "&#128274; " : "";
        bar.innerHTML = `<span class="vs-bar-trim left" data-trim="left"></span>${lockPrefix}${(el.layerName || el.type).replace(/</g, "&lt;")}<button type="button" class="vs-bar-del" data-bar-del title="Remove">&times;</button><span class="vs-bar-trim right" data-trim="right"></span>`;
        bar.querySelector("[data-bar-del]")?.addEventListener("click", (ev) => {
          ev.stopPropagation();
          sc.elements = (sc.elements || []).filter((x) => x.id !== el.id);
          if (selectedElId === el.id) selectedElId = null;
          renderFrame();
          pushHistory();
          refreshAllUI();
        });
        bindTimelineBarDrag(
          bar,
          total,
          sdur,
          sceneStart,
          () => ({ start: Number(el.startTime) || 0, end: el.endTime !== undefined ? Number(el.endTime) : sdur }),
          (ns, ne) => { el.startTime = Math.round(ns * 10) / 10; el.endTime = Math.round(ne * 10) / 10; },
          () => {
            activeSceneIdx = idx;
            selectedElId = el.id;
            selectedAudioId = null;
            const elAbsS = sceneStart + (Number(el.startTime) || 0);
            const elAbsE = sceneStart + (el.endTime !== undefined && el.endTime !== null ? Number(el.endTime) : sdur);
            if (currentTime < elAbsS || currentTime > elAbsE) {
              currentTime = elAbsS + Math.min(0.6, Math.max(0.05, (elAbsE - elAbsS) / 2));
              compositor.seekVideoElementsAtTime(currentTime);
            }
            renderFrame();
            refreshInspector();
            renderLayers();
            updateSelectionOverlay();
          },
          true,
          () => Boolean(el.locked)
        );
        targetLane.appendChild(bar);
      });
      cursor += sdur;
    });

    (state.audio_tracks || []).forEach((tr) => {
      const start = Math.max(0, Number(tr.startTime) || 0);
      const len = Math.max(0.4, (Number(tr.trimEnd) || tr.duration || total) - (Number(tr.trimStart) || 0));
      const bar = document.createElement("div");
      bar.className = `vs-track-bar vs-bar-audio ${tr.id === selectedAudioId ? "active" : ""}`;
      bar.style.left = `${(start / total) * 100}%`;
      bar.style.width = `${Math.min(100, (len / total) * 100)}%`;
      bar.innerHTML = `<span class="vs-bar-trim left" data-trim="left"></span>&#9835; ${(tr.title || "Audio").replace(/</g, "&lt;")}${tr.muted ? " (Muted)" : ""}<button type="button" class="vs-bar-del" data-bar-del title="Remove track">&times;</button><span class="vs-bar-trim right" data-trim="right"></span>`;
      bar.querySelector("[data-bar-del]")?.addEventListener("click", (ev) => {
        ev.stopPropagation();
        state.audio_tracks = (state.audio_tracks || []).filter((a) => a.id !== tr.id);
        if (selectedAudioId === tr.id) selectedAudioId = null;
        renderFrame();
        pushHistory();
        refreshAllUI();
      });
      bindTimelineBarDrag(
        bar,
        total,
        total,
        0,
        () => ({ start: Number(tr.startTime) || 0, end: (Number(tr.startTime) || 0) + len }),
        (ns, ne) => {
          tr.startTime = Math.round(ns * 10) / 10;
          tr.trimEnd = Math.round(((Number(tr.trimStart) || 0) + (ne - ns)) * 10) / 10;
        },
        () => { selectedAudioId = tr.id; selectedElId = null; refreshInspector(); }
      );
      laneAudio.appendChild(bar);
    });
  }

  // =========================================================================
  // RIGHT INSPECTOR & LAYERS
  // =========================================================================
  document.querySelectorAll("[data-insp]").forEach((t) => {
    t.addEventListener("click", () => {
      document.querySelectorAll("[data-insp]").forEach((x) => x.classList.toggle("active", x === t));
      document.getElementById("vs-prop-panel").hidden = t.dataset.insp !== "properties";
      document.getElementById("vs-layers-panel").hidden = t.dataset.insp !== "layers";
    });
  });

  function renderSceneInspector() {
    const sc = getActiveScene();
    if (!sc) return;
    document.getElementById("vs-scene-name").value = sc.name || "Scene";
    document.getElementById("vs-scene-dur").value = sc.duration || 4;
    document.getElementById("vs-scene-effect").value = sc.effect_type || "none";
    document.getElementById("vs-effect-speed").value = sc.effect_speed || 1;
    document.getElementById("vs-effect-int").value = sc.effect_intensity || 1;
    const bgMot = document.getElementById("vs-bg-motion-sel");
    if (bgMot) bgMot.value = sc.background_motion || "none";
    const bgTypeSel = document.getElementById("vs-bg-type-sel");
    if (bgTypeSel) bgTypeSel.value = sc.background_transparent ? "transparent" : (sc.background_type || "gradient");
    const bgFitSel = document.getElementById("vs-bg-fit-sel");
    if (bgFitSel) bgFitSel.value = sc.background_fit || "cover";
    const bgCol1 = document.getElementById("vs-bg-col1");
    if (bgCol1 && sc.background_color && sc.background_color.startsWith("#")) bgCol1.value = sc.background_color;
    const bgCol2 = document.getElementById("vs-bg-col2");
    if (bgCol2 && sc.background_secondary_color && sc.background_secondary_color.startsWith("#")) bgCol2.value = sc.background_secondary_color;
    const td = document.getElementById("vs-trans-dur");
    if (td) td.value = sc.transition_duration ?? 0.6;
    const tdl = document.getElementById("vs-trans-dur-val");
    if (tdl) tdl.textContent = `${Number(sc.transition_duration ?? 0.6).toFixed(1)}s`;
  }

  function refreshInspector() {
    renderSceneInspector();
    const el = getSelectedElement();
    const aud = getSelectedAudio();
    const elBox = document.getElementById("vs-el-props");
    const audBox = document.getElementById("vs-audio-props");
    elBox.hidden = !el;
    audBox.hidden = !aud;

    if (aud) {
      document.getElementById("vs-aud-name").textContent = aud.title;
      document.getElementById("vs-aud-start").value = aud.startTime ?? 0;
      document.getElementById("vs-aud-vol").value = aud.volume ?? 0.8;
      document.getElementById("vs-aud-trim-s").value = aud.trimStart ?? 0;
      document.getElementById("vs-aud-trim-e").value = aud.trimEnd ?? aud.duration ?? 12;
      document.getElementById("vs-aud-fade-in").value = aud.fadeIn ?? 0.6;
      document.getElementById("vs-aud-fade-out").value = aud.fadeOut ?? 1.0;
    }

    if (el) {
      document.getElementById("vs-el-x").value = Math.round(el.x || 0);
      document.getElementById("vs-el-y").value = Math.round(el.y || 0);
      document.getElementById("vs-el-w").value = Math.round(el.width || 200);
      document.getElementById("vs-el-h").value = Math.round(el.height || 100);
      document.getElementById("vs-el-rot").value = Math.round(el.rotation || 0);
      document.getElementById("vs-el-op").value = el.opacity ?? 1;
      document.getElementById("vs-el-anim").value = el.animation?.type || "none";
      document.getElementById("vs-el-anim-dur").value = el.animation?.duration ?? 0.8;
      document.getElementById("vs-el-anim-spd").value = el.animation?.speed ?? 1.0;
      document.getElementById("vs-el-start").value = el.startTime ?? 0;
      document.getElementById("vs-el-end").value = el.endTime ?? (getActiveScene()?.duration || 4);

      const txtBox = document.getElementById("vs-el-text-box");
      const mediaBox = document.getElementById("vs-el-media-box");
      const vidBox = document.getElementById("vs-el-video-box");
      const colBox = document.getElementById("vs-el-color-box");
      const isMedia = ["image", "video", "animated_element", "sticker"].includes(el.type);
      txtBox.hidden = el.type !== "text";
      if (mediaBox) mediaBox.hidden = !isMedia;
      if (vidBox) vidBox.hidden = el.type !== "video";
      colBox.hidden = el.type !== "shape" && el.type !== "frame";

      if (el.type === "text") {
        document.getElementById("vs-el-text").value = el.text || "";
        document.getElementById("vs-el-font").value = el.fontFamily || "Playfair Display";
        document.getElementById("vs-el-fsize").value = Math.round(el.fontSize || 48);
        document.getElementById("vs-el-color").value = el.color || "#ffffff";
        document.getElementById("vs-el-align").value = el.textAlign || "center";
        document.getElementById("vs-el-bold").classList.toggle("active", el.fontWeight === "700" || el.fontWeight === "bold");
        document.getElementById("vs-el-italic")?.classList.toggle("active", el.fontStyle === "italic");
        const lhEl = document.getElementById("vs-el-lh");
        if (lhEl) lhEl.value = el.lineHeight ?? 1.25;
        const lsEl = document.getElementById("vs-el-ls");
        if (lsEl) lsEl.value = el.letterSpacing ?? 0;
      } else {
        document.getElementById("vs-el-fill").value = el.fill && el.fill.startsWith("#") ? el.fill : "#e5be73";
        document.getElementById("vs-el-stroke").value = el.stroke && el.stroke.startsWith("#") ? el.stroke : "#e5be73";
      }

      if (isMedia) {
        const ms = document.getElementById("vs-el-mask-shape");
        if (ms) ms.value = el.maskShape || "none";
        const cz = document.getElementById("vs-el-crop-zoom");
        if (cz) cz.value = el.cropZoom ?? 1;
        const cx = document.getElementById("vs-el-crop-x");
        if (cx) cx.value = el.cropX ?? 0.5;
        const cy = document.getElementById("vs-el-crop-y");
        if (cy) cy.value = el.cropY ?? 0.5;
        const al = document.getElementById("vs-el-aspect-lock");
        if (al) al.checked = el.aspectLock !== false;
      }

      if (el.type === "video") {
        const ts = document.getElementById("vs-vid-trim-s");
        if (ts) ts.value = el.trimStart ?? 0;
        const te = document.getElementById("vs-vid-trim-e");
        if (te) te.value = el.trimEnd ?? el.duration ?? (getActiveScene()?.duration || 5);
        const vv = document.getElementById("vs-vid-vol");
        if (vv) vv.value = el.volume ?? 0.9;
        const vm = document.getElementById("vs-vid-mute");
        if (vm) vm.textContent = el.muted ? "Unmute" : "Mute";
        const vl = document.getElementById("vs-vid-loop");
        if (vl) vl.textContent = `Loop: ${el.loop === false ? "Off" : "On"}`;
      }
    }
  }

  function duplicateElement(el) {
    if (!el) return;
    const copy = JSON.parse(JSON.stringify(el));
    delete copy.id;
    copy.x = (copy.x || 100) + 30;
    copy.y = (copy.y || 100) + 30;
    copy.layerName = `${copy.layerName || "Layer"} Copy`;
    addElementToScene(copy);
  }

  function renderLayers() {
    const list = document.getElementById("vs-layers-list");
    const cnt = document.getElementById("vs-layer-count");
    const sc = getActiveScene();
    if (!list || !sc) return;
    const els = sc.elements || [];
    if (cnt) cnt.textContent = String(els.length);
    list.innerHTML = "";
    const scStart = getSceneStartTime(activeSceneIdx);
    const sdur = Math.max(0.5, Number(sc.duration) || 4);
    for (let i = els.length - 1; i >= 0; i--) {
      const el = els[i];
      const row = document.createElement("div");
      row.className = `vs-layer-row ${el.id === selectedElId ? "active" : ""}`;
      row.dataset.layerElId = el.id;
      row.innerHTML = `
        <span class="name">${(el.layerName || el.type || "Layer").replace(/</g, "&lt;")}</span>
        <button type="button" class="vs-mini-btn" data-lact="up" title="Forward">&uarr;</button>
        <button type="button" class="vs-mini-btn" data-lact="dn" title="Backward">&darr;</button>
        <button type="button" class="vs-mini-btn" data-lact="dup" title="Duplicate">Dup</button>
        <button type="button" class="vs-mini-btn" data-lact="lock" title="Lock/Unlock">${el.locked ? "Unlock" : "Lock"}</button>
        <button type="button" class="vs-mini-btn" data-lact="vis" title="Hide/Show">${el.visible === false ? "Off" : "On"}</button>
        <button type="button" class="vs-mini-btn danger" data-lact="del" title="Delete">&times;</button>
      `;
      row.addEventListener("click", (ev) => {
        if (ev.target.closest("button")) return;
        selectedElId = el.id;
        const st = Math.max(0, Number(el.startTime) || 0);
        const en = Math.min(sdur, el.endTime !== undefined && el.endTime !== null ? Number(el.endTime) : sdur);
        const absS = scStart + st;
        const absE = scStart + en;
        if (currentTime < absS || currentTime > absE) {
          currentTime = absS + Math.min(0.6, Math.max(0.05, (absE - absS) / 2));
          compositor.seekVideoElementsAtTime(currentTime);
        }
        renderFrame();
        refreshAllUI();
      });
      row.querySelector('[data-lact="up"]').addEventListener("click", () => {
        if (i < els.length - 1) { [els[i], els[i + 1]] = [els[i + 1], els[i]]; renderFrame(); pushHistory(); renderLayers(); }
      });
      row.querySelector('[data-lact="dn"]').addEventListener("click", () => {
        if (i > 0) { [els[i], els[i - 1]] = [els[i - 1], els[i]]; renderFrame(); pushHistory(); renderLayers(); }
      });
      row.querySelector('[data-lact="dup"]').addEventListener("click", () => duplicateElement(el));
      row.querySelector('[data-lact="lock"]').addEventListener("click", () => {
        el.locked = !el.locked;
        renderFrame();
        pushHistory();
        refreshAllUI();
      });
      row.querySelector('[data-lact="vis"]').addEventListener("click", () => {
        el.visible = el.visible === false;
        renderFrame();
        pushHistory();
        refreshAllUI();
      });
      row.querySelector('[data-lact="del"]').addEventListener("click", () => {
        els.splice(i, 1);
        if (selectedElId === el.id) selectedElId = null;
        renderFrame();
        pushHistory();
        refreshAllUI();
      });
      list.appendChild(row);
    }
  }

  function refreshAllUI() {
    renderSceneStrip();
    renderTimelineTracks();
    refreshInspector();
    renderLayers();
    updateTimeReadout();
    updateSelectionOverlay();
  }

  // Bind Scene Inspector
  document.getElementById("vs-scene-name")?.addEventListener("input", (e) => {
    const sc = getActiveScene(); if (sc) { sc.name = e.target.value; renderSceneStrip(); renderTimelineTracks(); markUnsaved(); }
  });
  document.getElementById("vs-scene-dur")?.addEventListener("change", (e) => {
    const sc = getActiveScene();
    if (!sc) return;
    sc.duration = Math.max(1, Math.min(30, Number(e.target.value) || 4));
    (sc.elements || []).forEach((el) => { if (el.endTime > sc.duration) el.endTime = sc.duration; });
    compositor.setState(state);
    renderFrame();
    pushHistory();
    refreshAllUI();
  });
  document.getElementById("vs-scene-effect")?.addEventListener("change", (e) => {
    const sc = getActiveScene(); if (sc) { sc.effect_type = e.target.value; renderFrame(); pushHistory(); }
  });
  document.getElementById("vs-effect-speed")?.addEventListener("input", (e) => {
    const sc = getActiveScene(); if (sc) { sc.effect_speed = Number(e.target.value); renderFrame(); pushHistory(); }
  });
  document.getElementById("vs-effect-int")?.addEventListener("input", (e) => {
    const sc = getActiveScene(); if (sc) { sc.effect_intensity = Number(e.target.value); renderFrame(); pushHistory(); }
  });

  // Bind Element Inspector
  const bindElInput = (id, evt, fn) => {
    document.getElementById(id)?.addEventListener(evt, (e) => {
      const el = getSelectedElement();
      if (!el) return;
      fn(el, e.target.value);
      renderFrame();
      renderTimelineTracks();
      renderLayers();
      pushHistory();
    });
  };
  bindElInput("vs-el-x", "input", (el, v) => { el.x = Number(v) || 0; clampElementToCanvas(el); });
  bindElInput("vs-el-y", "input", (el, v) => { el.y = Number(v) || 0; clampElementToCanvas(el); });
  bindElInput("vs-el-w", "input", (el, v) => { el.width = Math.max(10, Number(v) || 100); clampElementToCanvas(el); });
  bindElInput("vs-el-h", "input", (el, v) => { el.height = Math.max(10, Number(v) || 50); clampElementToCanvas(el); });
  bindElInput("vs-el-rot", "input", (el, v) => { el.rotation = Number(v) || 0; });
  bindElInput("vs-el-op", "input", (el, v) => { el.opacity = Number(v); });
  bindElInput("vs-el-anim", "change", (el, v) => { el.animation = { ...(el.animation || {}), type: v }; });
  bindElInput("vs-el-anim-dur", "change", (el, v) => { el.animation = { ...(el.animation || {}), duration: Math.max(0.2, Number(v) || 0.8) }; });
  bindElInput("vs-el-anim-spd", "change", (el, v) => { el.animation = { ...(el.animation || {}), speed: Math.max(0.2, Number(v) || 1.0) }; });
  bindElInput("vs-el-start", "change", (el, v) => { el.startTime = Math.max(0, Number(v) || 0); });
  bindElInput("vs-el-end", "change", (el, v) => { el.endTime = Math.max(0.2, Number(v) || 4); });
  bindElInput("vs-el-text", "input", (el, v) => { el.text = v; el.layerName = v.slice(0, 22) || "Text"; });
  bindElInput("vs-el-font", "change", (el, v) => { el.fontFamily = v; });
  bindElInput("vs-el-fsize", "input", (el, v) => { el.fontSize = Math.max(10, Number(v) || 36); });
  bindElInput("vs-el-color", "input", (el, v) => { el.color = v; });
  bindElInput("vs-el-align", "change", (el, v) => { el.textAlign = v; });
  bindElInput("vs-el-lh", "input", (el, v) => { el.lineHeight = Math.max(0.8, Math.min(3, Number(v) || 1.25)); });
  bindElInput("vs-el-ls", "input", (el, v) => { el.letterSpacing = Number(v) || 0; });
  bindElInput("vs-el-fill", "input", (el, v) => { el.fill = v; });
  bindElInput("vs-el-stroke", "input", (el, v) => { el.stroke = v; });
  bindElInput("vs-el-mask-shape", "change", (el, v) => { el.maskShape = v || "none"; });
  bindElInput("vs-el-crop-zoom", "input", (el, v) => { el.cropZoom = Math.max(1, Math.min(2.5, Number(v) || 1)); });
  bindElInput("vs-el-crop-x", "input", (el, v) => { el.cropX = Math.max(0, Math.min(1, Number(v))); });
  bindElInput("vs-el-crop-y", "input", (el, v) => { el.cropY = Math.max(0, Math.min(1, Number(v))); });
  bindElInput("vs-vid-trim-s", "change", (el, v) => { el.trimStart = Math.max(0, Number(v) || 0); compositor.seekVideoElementsAtTime(currentTime); });
  bindElInput("vs-vid-trim-e", "change", (el, v) => { el.trimEnd = Math.max((el.trimStart || 0) + 0.2, Number(v) || 5); compositor.seekVideoElementsAtTime(currentTime); });
  bindElInput("vs-vid-vol", "input", (el, v) => { el.volume = Math.max(0, Math.min(1, Number(v))); });
  document.getElementById("vs-el-aspect-lock")?.addEventListener("change", (e) => {
    const el = getSelectedElement();
    if (!el) return;
    el.aspectLock = Boolean(e.target.checked);
    pushHistory();
  });
  document.getElementById("vs-el-crop-reset")?.addEventListener("click", () => {
    const el = getSelectedElement();
    if (!el) return;
    el.cropZoom = 1;
    el.cropX = 0.5;
    el.cropY = 0.5;
    renderFrame();
    refreshInspector();
    pushHistory();
  });
  document.getElementById("vs-el-replace-media")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    const el = getSelectedElement();
    if (!file || !el) return;
    try {
      const a = await uploadMediaAsset(file);
      el.src = a.url;
      el.svg_content = "";
      if (a.asset_type === "video") {
        el.type = "video";
        el.trimStart = 0;
        el.trimEnd = Math.max(0.5, Number(a.duration) || 5);
        el.duration = el.trimEnd;
      } else if (el.type === "video") {
        el.type = "image";
      }
      el.layerName = a.name || el.layerName;
      compositor.setState(state);
      await compositor.preloadAssets();
      await compositor.seekVideoElementsAtTime(currentTime);
      renderFrame();
      refreshAllUI();
      pushHistory();
      showToast(`Replaced media: ${el.layerName}`);
    } catch (err) {
      showToast(err.message || "Media replace failed.", true);
    }
    e.target.value = "";
  });
  document.getElementById("vs-vid-mute")?.addEventListener("click", () => {
    const el = getSelectedElement();
    if (!el) return;
    el.muted = !el.muted;
    refreshInspector();
    pushHistory();
  });
  document.getElementById("vs-vid-loop")?.addEventListener("click", () => {
    const el = getSelectedElement();
    if (!el) return;
    el.loop = el.loop === false;
    compositor.seekVideoElementsAtTime(currentTime);
    renderFrame();
    refreshInspector();
    pushHistory();
  });
  document.getElementById("vs-el-bold")?.addEventListener("click", () => {
    const el = getSelectedElement();
    if (!el) return;
    el.fontWeight = (el.fontWeight === "700" || el.fontWeight === "bold") ? "400" : "700";
    renderFrame();
    refreshInspector();
    pushHistory();
  });
  document.getElementById("vs-el-italic")?.addEventListener("click", () => {
    const el = getSelectedElement();
    if (!el) return;
    el.fontStyle = el.fontStyle === "italic" ? "normal" : "italic";
    renderFrame();
    refreshInspector();
    pushHistory();
  });
  document.getElementById("vs-el-dup")?.addEventListener("click", () => {
    duplicateElement(getSelectedElement());
  });
  document.getElementById("vs-el-del")?.addEventListener("click", () => {
    const sc = getActiveScene();
    if (!sc || !selectedElId) return;
    sc.elements = (sc.elements || []).filter((x) => x.id !== selectedElId);
    selectedElId = null;
    renderFrame();
    pushHistory();
    refreshAllUI();
  });

  // Bind Audio Track Inspector
  const bindAud = (id, evt, fn) => {
    document.getElementById(id)?.addEventListener(evt, (e) => {
      const aud = getSelectedAudio();
      if (!aud) return;
      fn(aud, e.target.value);
      renderTimelineTracks();
      pushHistory();
    });
  };
  bindAud("vs-aud-start", "change", (a, v) => { a.startTime = Math.max(0, Number(v) || 0); });
  bindAud("vs-aud-vol", "input", (a, v) => { a.volume = Number(v); });
  bindAud("vs-aud-trim-s", "change", (a, v) => { a.trimStart = Math.max(0, Number(v) || 0); });
  bindAud("vs-aud-trim-e", "change", (a, v) => { a.trimEnd = Math.max((a.trimStart || 0) + 0.3, Number(v) || 12); });
  bindAud("vs-aud-fade-in", "change", (a, v) => { a.fadeIn = Math.max(0, Number(v) || 0); });
  bindAud("vs-aud-fade-out", "change", (a, v) => { a.fadeOut = Math.max(0, Number(v) || 0); });
  document.getElementById("vs-aud-mute")?.addEventListener("click", () => {
    const a = getSelectedAudio();
    if (!a) return;
    a.muted = !a.muted;
    renderTimelineTracks();
    pushHistory();
  });
  document.getElementById("vs-aud-del")?.addEventListener("click", () => {
    state.audio_tracks = (state.audio_tracks || []).filter((a) => a.id !== selectedAudioId);
    selectedAudioId = null;
    refreshAllUI();
    pushHistory();
  });

  // =========================================================================
  // SAVE & SHARE
  // =========================================================================
  async function saveProject(saveAsNew = false, silent = false) {
    if (!BOOT.is_authenticated) {
      try { localStorage.setItem(getDraftKey(), JSON.stringify(state)); } catch {}
      if (!silent) {
        window.location.href = `/accounts/login/?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
      }
      return;
    }
    setStatus("Saving...");
    compositor.renderAtTime(0.6);
    const thumbUrl = canvasEl.toDataURL("image/jpeg", 0.68);
    const resp = await fetch("/api/video/projects/save/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
      body: JSON.stringify({
        project_id: projectId,
        save_as_new: saveAsNew,
        title: state.title,
        aspect_ratio: state.aspect_ratio,
        template_slug: state.template_slug,
        thumbnail_data_url: thumbUrl,
        scenes: state.scenes,
        audio_tracks: state.audio_tracks,
      }),
    });
    const data = await resp.json();
    if (resp.ok && data.saved) {
      projectId = data.project_id;
      shareUrl = data.share_url;
      setStatus(`Saved ${data.updated_at}`);
      try { localStorage.removeItem(getDraftKey()); } catch {}
      if (data.editor_url && window.location.pathname !== data.editor_url) {
        window.history.replaceState({}, "", data.editor_url);
      }
      if (!silent) showToast("Video project saved.");
    } else {
      setStatus("Save error");
      if (!silent) showToast(data.error || "Could not save project.", true);
    }
  }

  document.getElementById("vs-btn-save")?.addEventListener("click", () => saveProject(false, false));
  document.getElementById("vs-btn-save-new")?.addEventListener("click", () => saveProject(true, false));
  document.getElementById("vs-btn-share")?.addEventListener("click", async () => {
    if (!shareUrl) await saveProject(false, false);
    if (shareUrl) {
      const full = new URL(shareUrl, window.location.origin).href;
      try { await navigator.clipboard.writeText(full); showToast("Video share link copied ✓"); }
      catch { window.prompt("Copy your video invitation share link:", full); }
    }
  });

  // =========================================================================
  // REAL MP4 EXPORT PIPELINE (DETERMINISTIC FRAMES -> SERVER FFMPEG MP4)
  // =========================================================================
  const exportModal = document.getElementById("vs-export-modal");
  document.getElementById("vs-btn-export-open")?.addEventListener("click", () => {
    stopPlayback();
    document.getElementById("vs-exp-aspect").value = state.aspect_ratio;
    document.getElementById("vs-exp-progress-wrap").hidden = true;
    document.getElementById("vs-exp-done-wrap").hidden = true;
    exportModal.hidden = false;
  });
  document.getElementById("vs-exp-close")?.addEventListener("click", () => { exportModal.hidden = true; });

  document.getElementById("vs-exp-start")?.addEventListener("click", async () => {
    const res = document.getElementById("vs-exp-res").value || "1080p";
    const aspect = document.getElementById("vs-exp-aspect").value || state.aspect_ratio;
    const dimsMap = {
      "1080p": { "9:16": [1080, 1920], "16:9": [1920, 1080], "1:1": [1080, 1080] },
      "720p": { "9:16": [720, 1280], "16:9": [1280, 720], "1:1": [720, 720] },
    };
    const [expW, expH] = dimsMap[res]?.[aspect] || [1080, 1920];
    const totalDur = compositor.getTotalDuration();
    const fps = 18;
    const totalFrames = Math.max(1, Math.round(totalDur * fps));

    const pWrap = document.getElementById("vs-exp-progress-wrap");
    const pFill = document.getElementById("vs-exp-progress-fill");
    const pStatus = document.getElementById("vs-exp-status");
    const dWrap = document.getElementById("vs-exp-done-wrap");
    const startBtn = document.getElementById("vs-exp-start");

    pWrap.hidden = false;
    dWrap.hidden = true;
    startBtn.disabled = true;
    pFill.style.width = "4%";
    pStatus.textContent = `Initializing ${res} (${expW}×${expH}) MP4 export...`;

    try {
      await compositor.preloadAssets();
      const initResp = await fetch("/api/video/export/init/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ project_id: projectId, resolution: res, aspect_ratio: aspect, duration: totalDur }),
      });
      const initData = await initResp.json();
      if (!initResp.ok || !initData.export_id) throw new Error(initData.error || "Export init failed");

      const expId = initData.export_id;
      const offscreen = document.createElement("canvas");
      offscreen.width = expW;
      offscreen.height = expH;
      const offCtx = offscreen.getContext("2d");

      const batchSize = 20;
      let batchForm = new FormData();
      let batchCount = 0;

      for (let i = 1; i <= totalFrames; i++) {
        const t = (i - 1) / fps;
        await compositor.seekVideoElementsAtTime(t);
        compositor.renderAtTime(t, offCtx, expW, expH);
        const blob = await new Promise((resolve) => offscreen.toBlob(resolve, "image/jpeg", 0.88));
        const fname = `frame_${String(i).padStart(5, "0")}.jpg`;
        batchForm.append(fname, blob, fname);
        batchCount += 1;

        if (batchCount >= batchSize || i === totalFrames) {
          const fResp = await fetch(`/api/video/export/${expId}/frames/`, {
            method: "POST",
            headers: { "X-CSRFToken": csrfToken },
            body: batchForm,
          });
          if (!fResp.ok) throw new Error("Failed uploading rendered frames.");
          batchForm = new FormData();
          batchCount = 0;
          const pct = Math.round((i / totalFrames) * 80);
          pFill.style.width = `${pct}%`;
          pStatus.textContent = `Rendering & uploading frames (${i}/${totalFrames})...`;
        }
      }

      pFill.style.width = "88%";
      pStatus.textContent = "Encoding H.264 MP4 & mixing audio tracks with FFmpeg...";
      const finResp = await fetch(`/api/video/export/${expId}/finalize/`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ fps, duration: totalDur, audio_tracks: state.audio_tracks || [] }),
      });
      const finData = await finResp.json();
      if (!finResp.ok || !finData.download_url) throw new Error(finData.error || "MP4 encoding failed");

      pFill.style.width = "100%";
      pStatus.textContent = `Ready! (${(finData.file_size / (1024 * 1024)).toFixed(2)} MB MP4)`;
      dWrap.hidden = false;
      const vidEl = document.getElementById("vs-exp-result-video");
      if (vidEl) vidEl.src = finData.video_url;
      const dlLink = document.getElementById("vs-exp-download-link");
      if (dlLink) dlLink.href = finData.download_url;
    } catch (err) {
      pStatus.textContent = err.message || "Export failed.";
      showToast(err.message || "Export failed.", true);
    } finally {
      startBtn.disabled = false;
    }
  });

  // =========================================================================
  // BOOTSTRAP
  // =========================================================================
  async function bootVideoStudio() {
    syncCanvasResolution();
    fitZoom();
    compositor.setState(state);
    await compositor.preloadAssets();
    const firstDur = Math.max(0.5, Number(state.scenes[0]?.duration) || 4);
    currentTime = Math.min(1.5, firstDur * 0.42);
    await compositor.seekVideoElementsAtTime(currentTime);
    renderFrame();
    pushHistory(true);
    refreshAllUI();
    loadTemplates();
    loadAudioLibrary();
  }

  bootVideoStudio();
})();
