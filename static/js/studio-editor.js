/**
 * Inviteora Studio Editor — Interactive Live Card Designer
 */
(function () {
  "use strict";

  const PALETTES = [
    { name: "Royal Red & Gold", bg: "#5c0a14", bg2: "#3d050c", accent: "#e5be73", text: "#fdf2df" },
    { name: "Pink & Rose Gold", bg: "#fdf0f3", bg2: "#f6dce3", accent: "#c97a89", text: "#592b37" },
    { name: "Ivory & Champagne", bg: "#fbf6ee", bg2: "#efe4d2", accent: "#b88a44", text: "#3c2a1e" },
    { name: "Lavender & Purple", bg: "#f3edf9", bg2: "#e5d9f4", accent: "#8e6bb8", text: "#3d2754" },
    { name: "Peach & Pastel", bg: "#fdeee7", bg2: "#f9dcd0", accent: "#c9856b", text: "#583730" },
    { name: "Blue & White", bg: "#eef5fc", bg2: "#d8e8f8", accent: "#4979b0", text: "#1e3a5c" },
    { name: "Orange & Yellow", bg: "#fff2be", bg2: "#ffe17d", accent: "#d96b14", text: "#5c3300" },
    { name: "Emerald & Gold", bg: "#0d3b2e", bg2: "#07261d", accent: "#e3bd74", text: "#f7ebd2" },
    { name: "Dark Purple & Gold", bg: "#261036", bg2: "#160722", accent: "#e9c472", text: "#fcefd9" },
  ];

  document.addEventListener("DOMContentLoaded", () => {
    const form = document.querySelector("[data-editor-form]");
    const card = document.getElementById("studio-card");
    const artLayer = document.getElementById("studio-art-layer");
    const stageWrap = document.getElementById("studio-stage-wrap");
    if (!form || !card || !artLayer) return;

    const configEl = document.getElementById("studio-initial-config");
    const initial = configEl ? JSON.parse(configEl.textContent) : {};

    const customStateInput = form.querySelector('[name="custom_state_json"]');
    let customState = {
      heading_size: 38,
      body_size: 13,
      photo_shape: "circle",
      photo_size: 105,
      hide_motif: false,
      keep_motif_with_photo: false,
      offsets: {},
      ...(initial.custom_state || {}),
    };

    const photoEl = document.getElementById("studio-photo");
    const photoInput = document.getElementById("id_photo");
    let currentPhotoSrc = initial.photo_url || "";
    let currentZoom = 1;
    let currentCardScale = 1;

    // Restore guest draft if returning from login/signup
    const draftKey = `inviteora_draft_${initial.template_slug || "custom"}`;
    if (!initial.is_saved_invitation) {
      try {
        const savedDraft = sessionStorage.getItem(draftKey);
        if (savedDraft) {
          const parsed = JSON.parse(savedDraft);
          Object.entries(parsed.fields || {}).forEach(([k, v]) => {
            const inp = form.querySelector(`[name="${k}"]`);
            if (inp && inp.type !== "file" && v !== undefined) inp.value = v;
          });
          if (parsed.customState) {
            customState = { ...customState, ...parsed.customState };
          }
          sessionStorage.removeItem(draftKey);
        }
      } catch (e) { /* ignore storage issues */ }
    }

    // Tabs
    const tabBtns = document.querySelectorAll("[data-studio-tab]");
    const tabPanels = document.querySelectorAll("[data-studio-panel]");
    function activateTab(name) {
      tabBtns.forEach((b) => b.classList.toggle("active", b.dataset.studioTab === name));
      tabPanels.forEach((p) => {
        p.hidden = p.dataset.studioPanel !== name;
      });
    }
    tabBtns.forEach((btn) => btn.addEventListener("click", () => activateTab(btn.dataset.studioTab)));

    // Quick Blessing Chips
    document.querySelectorAll("[data-blessing-chip]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const input = form.querySelector('[name="top_blessing"]');
        if (input) {
          input.value = chip.dataset.blessingChip;
          syncAndRender();
        }
      });
    });

    // Color Palette Swatches
    const paletteGrid = document.getElementById("palette-presets");
    if (paletteGrid) {
      PALETTES.forEach((p) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "palette-pill";
        btn.title = p.name;
        btn.innerHTML = `
          <span class="swatch-pair">
            <i style="background:${p.bg}"></i>
            <i style="background:${p.accent}"></i>
          </span>
          <span>${p.name}</span>
        `;
        btn.addEventListener("click", () => {
          form.querySelector('[name="background_color"]').value = p.bg;
          form.querySelector('[name="secondary_color"]').value = p.bg2;
          form.querySelector('[name="accent_color"]').value = p.accent;
          form.querySelector('[name="text_color"]').value = p.text;
          syncAndRender();
        });
        paletteGrid.appendChild(btn);
      });
    }

    // Gather current state
    function getState() {
      const val = (n, fallback = "") => {
        const el = form.querySelector(`[name="${n}"]`);
        return el ? el.value : fallback;
      };
      return {
        title: val("title", "My Invitation"),
        top_blessing: val("top_blessing"),
        invite_line: val("invite_line"),
        host_names: val("host_names"),
        event_date: val("event_date"),
        event_time: val("event_time"),
        venue: val("venue"),
        message: val("message"),
        rsvp_text: val("rsvp_text"),
        background_color: val("background_color", "#fbf6ee"),
        secondary_color: val("secondary_color", "#efe4d2"),
        accent_color: val("accent_color", "#c89d54"),
        text_color: val("text_color", "#3c2a1e"),
        font_family: val("font_family", "DM Sans"),
        heading_font: val("heading_font", "Playfair Display"),
        script_font: val("script_font", "Great Vibes"),
        layout_style: val("layout_style", "mughal-arch"),
        motif_key: val("motif_key", "ganesh_mandala"),
        texture_style: val("texture_style", "silk"),
        photo_src: currentPhotoSrc,
        heading_size: Number(customState.heading_size || 38),
        body_size: Number(customState.body_size || 13),
        photo_shape: customState.photo_shape || "circle",
        photo_size: Number(customState.photo_size || 105),
        hide_motif: Boolean(customState.hide_motif),
        keep_motif_with_photo: Boolean(customState.keep_motif_with_photo),
        offsets: customState.offsets || {},
      };
    }

    function syncCustomControlsToUI() {
      const hs = document.getElementById("ctrl-heading-size");
      const bs = document.getElementById("ctrl-body-size");
      const ps = document.getElementById("ctrl-photo-size");
      const psh = document.getElementById("ctrl-photo-shape");
      const hm = document.getElementById("ctrl-hide-motif");
      if (hs) hs.value = customState.heading_size;
      if (bs) bs.value = customState.body_size;
      if (ps) ps.value = customState.photo_size;
      if (psh) psh.value = customState.photo_shape;
      if (hm) hm.checked = Boolean(customState.hide_motif);
    }

    function syncAndRender() {
      const s = getState();
      if (customStateInput) {
        customStateInput.value = JSON.stringify(customState);
      }

      // Render SVG Art Layer
      artLayer.innerHTML = window.InviteoraArtwork.buildCardSVG({
        background_color: s.background_color,
        secondary_color: s.secondary_color,
        accent_color: s.accent_color,
        text_color: s.text_color,
        layout_style: s.layout_style,
        motif_key: s.motif_key,
        texture_style: s.texture_style,
        hide_motif: s.hide_motif || (Boolean(s.photo_src) && !s.keep_motif_with_photo),
      });

      // Update text nodes
      const textMap = {
        top_blessing: (s.top_blessing || "").toUpperCase(),
        invite_line: s.invite_line,
        host_names: s.host_names || "Your Special Day",
        event_date: s.event_date,
        event_time: s.event_time,
        venue: s.venue,
        message: s.message,
        rsvp_text: (s.rsvp_text || "").toUpperCase(),
      };
      Object.entries(textMap).forEach(([k, v]) => {
        const el = card.querySelector(`[data-layer="${k}"]`);
        if (el) el.textContent = v;
      });

      // Apply typography & colors
      const headScale = s.heading_size / 38;
      const bodyScale = s.body_size / 13;

      card.style.color = s.text_color;
      card.style.fontFamily = `"${s.font_family}", sans-serif`;

      const setStyle = (key, styles) => {
        const el = card.querySelector(`[data-layer="${key}"]`);
        if (!el) return;
        Object.assign(el.style, styles);
      };

      setStyle("top_blessing", {
        color: s.accent_color,
        fontFamily: `"${s.font_family}", sans-serif`,
        fontSize: `${(10.5 * bodyScale).toFixed(1)}px`,
      });
      setStyle("invite_line", {
        color: s.text_color,
        fontFamily: `"${s.script_font}", Georgia, serif`,
        fontSize: `${(14.5 * bodyScale).toFixed(1)}px`,
      });
      setStyle("host_names", {
        color: s.text_color,
        fontFamily: `"${s.heading_font}", serif`,
        fontSize: `${(36 * headScale).toFixed(1)}px`,
      });
      setStyle("divider", {
        color: s.accent_color,
      });
      setStyle("event_date", {
        color: s.accent_color,
        fontFamily: `"${s.heading_font}", serif`,
        fontSize: `${(16 * bodyScale).toFixed(1)}px`,
      });
      setStyle("event_time", {
        color: s.text_color,
        fontFamily: `"${s.font_family}", sans-serif`,
        fontSize: `${(12.5 * bodyScale).toFixed(1)}px`,
      });
      setStyle("venue", {
        color: s.text_color,
        fontFamily: `"${s.font_family}", sans-serif`,
        fontSize: `${(13 * bodyScale).toFixed(1)}px`,
      });
      setStyle("message", {
        color: s.text_color,
        fontFamily: `"${s.font_family}", Georgia, serif`,
        fontSize: `${(12.5 * bodyScale).toFixed(1)}px`,
      });
      setStyle("rsvp_text", {
        color: s.accent_color,
        fontFamily: `"${s.font_family}", sans-serif`,
        fontSize: `${(9.5 * bodyScale).toFixed(1)}px`,
      });

      // Photo frame
      if (photoEl) {
        if (s.photo_src) {
          photoEl.src = s.photo_src;
          photoEl.hidden = false;
          photoEl.style.width = `${s.photo_size}px`;
          photoEl.style.height = `${s.photo_size}px`;
          photoEl.style.borderColor = s.accent_color;
          photoEl.dataset.shape = s.photo_shape;
        } else {
          photoEl.hidden = true;
        }
      }

      // Apply drag offsets
      card.querySelectorAll("[data-drag-key]").forEach((node) => {
        const key = node.dataset.dragKey;
        const o = (customState.offsets && customState.offsets[key]) || { x: 0, y: 0 };
        node.style.transform = `translate(calc(-50% + ${o.x}px), calc(-50% + ${o.y}px))`;
      });
    }

    // Bind standard form controls
    form.querySelectorAll("input, textarea, select").forEach((el) => {
      if (el.type === "file") return;
      el.addEventListener("input", syncAndRender);
      el.addEventListener("change", syncAndRender);
    });

    // Bind custom controls
    const bindCustom = (id, key, isCheck = false) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener(isCheck ? "change" : "input", () => {
        customState[key] = isCheck ? el.checked : (el.type === "range" ? Number(el.value) : el.value);
        syncAndRender();
      });
    };
    bindCustom("ctrl-heading-size", "heading_size");
    bindCustom("ctrl-body-size", "body_size");
    bindCustom("ctrl-photo-size", "photo_size");
    bindCustom("ctrl-photo-shape", "photo_shape");
    bindCustom("ctrl-hide-motif", "hide_motif", true);

    // Photo upload & clear
    if (photoInput) {
      photoInput.addEventListener("change", () => {
        const file = photoInput.files && photoInput.files[0];
        if (file) {
          const reader = new FileReader();
          reader.onload = (ev) => {
            currentPhotoSrc = ev.target.result;
            syncAndRender();
          };
          reader.readAsDataURL(file);
        }
      });
    }
    const clearPhotoBtn = document.getElementById("btn-clear-photo");
    if (clearPhotoBtn) {
      clearPhotoBtn.addEventListener("click", () => {
        currentPhotoSrc = "";
        if (photoInput) photoInput.value = "";
        const clearInput = form.querySelector('[name="clear_photo"]');
        if (clearInput) clearInput.value = "1";
        syncAndRender();
      });
    }

    // Interactive Drag-to-Reposition on the 500x700 card
    let dragTarget = null;
    let dragStart = null;
    card.querySelectorAll("[data-drag-key]").forEach((node) => {
      node.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        const key = node.dataset.dragKey;
        const cur = (customState.offsets && customState.offsets[key]) || { x: 0, y: 0 };
        dragTarget = { node, key, origX: cur.x, origY: cur.y };
        dragStart = { x: e.clientX, y: e.clientY };
        node.classList.add("is-dragging");
        node.setPointerCapture(e.pointerId);
      });

      node.addEventListener("pointermove", (e) => {
        if (!dragTarget || dragTarget.node !== node) return;
        const scale = currentCardScale || 1;
        const dx = Math.round((e.clientX - dragStart.x) / scale);
        const dy = Math.round((e.clientY - dragStart.y) / scale);
        if (!customState.offsets) customState.offsets = {};
        customState.offsets[dragTarget.key] = {
          x: Math.max(-180, Math.min(180, dragTarget.origX + dx)),
          y: Math.max(-280, Math.min(280, dragTarget.origY + dy)),
        };
        syncAndRender();
      });

      node.addEventListener("pointerup", (e) => {
        if (!dragTarget || dragTarget.node !== node) return;
        node.classList.remove("is-dragging");
        try { node.releasePointerCapture(e.pointerId); } catch (_) {}
        // If essentially a click, focus the corresponding field in Details
        if (Math.abs(e.clientX - dragStart.x) < 4 && Math.abs(e.clientY - dragStart.y) < 4) {
          const inp = form.querySelector(`[name="${dragTarget.key}"]`);
          if (inp) {
            activateTab("details");
            inp.focus();
          }
        }
        dragTarget = null;
      });
    });

    const resetLayoutBtn = document.getElementById("btn-reset-layout");
    if (resetLayoutBtn) {
      resetLayoutBtn.addEventListener("click", () => {
        customState.offsets = {};
        syncAndRender();
      });
    }

    // Responsive stage scaling
    function fitCard() {
      if (!stageWrap) return;
      const availW = Math.max(260, stageWrap.clientWidth - 40);
      const baseScale = Math.min(1, availW / 500);
      currentCardScale = baseScale * currentZoom;
      card.style.transform = `scale(${currentCardScale})`;
      stageWrap.style.height = `${Math.round(700 * currentCardScale + 24)}px`;
    }
    window.addEventListener("resize", fitCard);
    document.querySelectorAll("[data-zoom]").forEach((zBtn) => {
      zBtn.addEventListener("click", () => {
        currentZoom = Number(zBtn.dataset.zoom || 1);
        document.querySelectorAll("[data-zoom]").forEach((b) => b.classList.toggle("active", b === zBtn));
        fitCard();
      });
    });

    // Save draft if user is unauthenticated and submits form
    form.addEventListener("submit", () => {
      if (!initial.is_authenticated) {
        try {
          const fields = {};
          form.querySelectorAll("input, textarea, select").forEach((el) => {
            if (el.name && el.type !== "file" && el.name !== "csrfmiddlewaretoken") {
              fields[el.name] = el.value;
            }
          });
          sessionStorage.setItem(draftKey, JSON.stringify({ fields, customState }));
        } catch (e) {}
      }
    });

    // Downloads: PNG, JPG, PDF
    function safeFilename(ext) {
      const base = (getState().title || "inviteora-card")
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "");
      return `${base || "inviteora-card"}.${ext}`;
    }

    function triggerDownload(dataUrl, filename) {
      const a = document.createElement("a");
      a.href = dataUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    }

    async function handleExport(type) {
      const btn = document.getElementById(`btn-download-${type}`);
      const origText = btn ? btn.textContent : "";
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Preparing...";
      }
      try {
        const s = getState();
        if (type === "png") {
          const url = await window.InviteoraArtwork.exportHighResDataURL(s, "image/png");
          triggerDownload(url, safeFilename("png"));
        } else if (type === "jpg") {
          const url = await window.InviteoraArtwork.exportHighResDataURL(s, "image/jpeg");
          triggerDownload(url, safeFilename("jpg"));
        } else if (type === "pdf") {
          const pngUrl = await window.InviteoraArtwork.exportHighResDataURL(s, "image/png");
          const csrf = form.querySelector('[name="csrfmiddlewaretoken"]')?.value || "";
          const resp = await fetch("/export-pdf/", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRFToken": csrf,
            },
            body: JSON.stringify({
              image_data: pngUrl,
              filename: safeFilename("pdf"),
            }),
          });
          if (!resp.ok) throw new Error("PDF export failed");
          const blob = await resp.blob();
          const blobUrl = URL.createObjectURL(blob);
          triggerDownload(blobUrl, safeFilename("pdf"));
          setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
        }
      } catch (err) {
        console.error(err);
        if (type === "pdf") window.print();
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = origText;
        }
      }
    }

    ["png", "jpg", "pdf"].forEach((t) => {
      const btn = document.getElementById(`btn-download-${t}`);
      if (btn) btn.addEventListener("click", () => handleExport(t));
    });

    const printBtn = document.getElementById("download-preview");
    if (printBtn) printBtn.addEventListener("click", () => window.print());

    const copyShareBtn = document.getElementById("btn-copy-share");
    if (copyShareBtn) {
      copyShareBtn.addEventListener("click", async () => {
        const shareUrl = copyShareBtn.dataset.shareUrl;
        if (!shareUrl) return;
        const fullUrl = new URL(shareUrl, window.location.origin).href;
        try {
          await navigator.clipboard.writeText(fullUrl);
          copyShareBtn.textContent = "Link Copied ✓";
          setTimeout(() => { copyShareBtn.textContent = "Copy Share Link"; }, 2200);
        } catch (e) {
          window.prompt("Copy your invitation link:", fullUrl);
        }
      });
    }

    syncCustomControlsToUI();
    fitCard();
    syncAndRender();
  });
})();
