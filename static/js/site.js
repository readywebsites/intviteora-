/**
 * Inviteora Global UI — Quick Preview Modal, Live Gallery Filter & Mobile Menu
 */
document.addEventListener("DOMContentLoaded", () => {
  // Quick Preview Modal
  const modal = document.getElementById("quick-preview-modal");
  if (modal) {
    const artTarget = modal.querySelector("[data-modal-art]");
    const titleEl = modal.querySelector("[data-modal-title]");
    const subEl = modal.querySelector("[data-modal-subtitle]");
    const descEl = modal.querySelector("[data-modal-desc]");
    const catEl = modal.querySelector("[data-modal-cat]");
    const palEl = modal.querySelector("[data-modal-palette]");
    const ctaEl = modal.querySelector("[data-modal-cta]");
    const previewTitleEl = modal.querySelector("[data-modal-sample-hosts]");
    const previewBlessEl = modal.querySelector("[data-modal-sample-blessing]");
    const previewDateEl = modal.querySelector("[data-modal-sample-date]");

    const openModal = (btn) => {
      try {
        const payload = JSON.parse(btn.dataset.previewPayload);
        const overlayWrap = modal.querySelector(".modal-sample-overlay");
        const imgUrl = payload.preview_image_url || payload.thumbnail_url;
        if (imgUrl) {
          artTarget.innerHTML = `<img src="${imgUrl}" alt="${payload.title}" style="width:100%;height:100%;object-fit:contain;border-radius:8px;">`;
          if (overlayWrap) overlayWrap.hidden = true;
        } else {
          artTarget.innerHTML = window.InviteoraArtwork.buildCardSVG(payload);
          if (overlayWrap) overlayWrap.hidden = false;
        }
        titleEl.textContent = payload.title;
        subEl.textContent = payload.subtitle;
        const readinessNote = payload.is_editor_ready === false
          ? ` [Editing unavailable: ${payload.readiness_status || "missing design data or assets"}]`
          : "";
        descEl.textContent = (payload.description || "") + readinessNote;
        catEl.textContent = payload.category;
        palEl.textContent = payload.palette_name || "Signature Palette";
        ctaEl.href = payload.editor_url;
        ctaEl.textContent = payload.is_editor_ready === false
          ? "Editing Unavailable — Check Status"
          : "Customize This Design →";

        const defs = payload.defaults || {};
        previewBlessEl.textContent = (defs.top_blessing || "YOU ARE INVITED").toUpperCase();
        previewBlessEl.style.color = payload.accent_color;
        previewTitleEl.textContent = defs.host_names || payload.title;
        previewTitleEl.style.color = payload.text_color;
        previewTitleEl.style.fontFamily = `"${payload.heading_font || "Playfair Display"}", serif`;
        previewDateEl.textContent = defs.event_date || "SAVE THE DATE";
        previewDateEl.style.color = payload.accent_color;

        modal.hidden = false;
        document.body.style.overflow = "hidden";
      } catch (e) {
        console.warn("Quick preview error", e);
      }
    };

    const closeModal = () => {
      modal.hidden = true;
      document.body.style.overflow = "";
    };

    document.querySelectorAll("[data-preview-payload]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        openModal(btn);
      });
    });

    modal.querySelectorAll("[data-close-modal]").forEach((el) => {
      el.addEventListener("click", closeModal);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !modal.hidden) closeModal();
    });
  }

  // Favorite Heart Toggle
  function getCookie(name) {
    const match = document.cookie.match(new RegExp("(^| )" + name + "=([^;]+)"));
    return match ? decodeURIComponent(match[2]) : "";
  }

  document.querySelectorAll("[data-fav-toggle]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const tplId = Number(btn.dataset.favToggle);
      const resp = await fetch("/api/favorites/toggle/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCookie("csrftoken"),
        },
        body: JSON.stringify({ template_id: tplId }),
      });
      if (resp.status === 401) {
        window.location.href = `/accounts/login/?next=${encodeURIComponent(window.location.pathname)}`;
        return;
      }
      if (resp.ok) {
        const data = await resp.json();
        btn.classList.toggle("is-fav", data.favorited);
      }
    });
  });

  // Create Blank Design Size Picker Modal
  const createModal = document.getElementById("create-design-modal");
  const openCreateBtn = document.getElementById("open-create-design-modal");
  if (createModal && openCreateBtn) {
    openCreateBtn.addEventListener("click", () => {
      createModal.hidden = false;
      document.body.style.overflow = "hidden";
    });
    createModal.querySelectorAll("[data-close-create]").forEach((el) => {
      el.addEventListener("click", () => {
        createModal.hidden = true;
        document.body.style.overflow = "";
      });
    });
  }

  // Delete Canva Design from Dashboard
  document.querySelectorAll("[data-delete-design]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (!window.confirm("Delete this design permanently?")) return;
      const id = btn.dataset.deleteDesign;
      const resp = await fetch(`/api/designs/${id}/delete/`, {
        method: "POST",
        headers: { "X-CSRFToken": getCookie("csrftoken") },
      });
      if (resp.ok) {
        btn.closest("[data-design-card]")?.remove();
      }
    });
  });

  // Duplicate Canva Design from Dashboard
  document.querySelectorAll("[data-duplicate-design]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.duplicateDesign;
      btn.disabled = true;
      const resp = await fetch(`/api/designs/${id}/duplicate/`, {
        method: "POST",
        headers: { "X-CSRFToken": getCookie("csrftoken") },
      });
      if (resp.ok) {
        window.location.reload();
      } else {
        btn.disabled = false;
      }
    });
  });

  // Trending Section Filter Tabs (All, Wedding, Engagement, Haldi, Mehndi, Baby, Birthday)
  const trendingTabs = document.querySelectorAll("[data-trending-filter]");
  const trendingItems = document.querySelectorAll(".trending-item-wrap");
  if (trendingTabs.length && trendingItems.length) {
    trendingTabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        const grp = tab.dataset.trendingFilter;
        trendingTabs.forEach((t) => t.classList.toggle("active", t === tab));
        trendingItems.forEach((item) => {
          item.hidden = grp !== "all" && item.dataset.trendingGroup !== grp;
        });
      });
    });
  }

  // Video Invitation Coming Soon Notice
  const videoBtn = document.getElementById("btn-video-coming-soon");
  const videoNote = document.getElementById("video-soon-note");
  if (videoBtn && videoNote) {
    videoBtn.addEventListener("click", () => {
      videoNote.hidden = !videoNote.hidden;
    });
  }

  // Scroll Reveal via IntersectionObserver (respects reduced motion)
  const revealNodes = document.querySelectorAll("[data-reveal], .section, .editorial-showcase, .final-cta");
  if (revealNodes.length && "IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    revealNodes.forEach((el) => el.classList.add("reveal-ready"));
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.08 });
    revealNodes.forEach((el) => observer.observe(el));
  }

  // Public card SVG rendering & offsets if present
  const publicArt = document.getElementById("public-card-art");
  if (publicArt && publicArt.dataset.cardConfig) {
    try {
      const cfg = JSON.parse(publicArt.dataset.cardConfig);
      publicArt.innerHTML = window.InviteoraArtwork.buildCardSVG(cfg);
      const offsetsEl = document.getElementById("public-card-offsets");
      if (offsetsEl) {
        const offsets = JSON.parse(offsetsEl.textContent) || {};
        document.querySelectorAll(".public-card-render [data-drag-key]").forEach((node) => {
          const o = offsets[node.dataset.dragKey];
          if (o) {
            node.style.transform = `translate(calc(-50% + ${o.x || 0}px), calc(-50% + ${o.y || 0}px))`;
          }
        });
      }
    } catch (e) {}
  }
});
