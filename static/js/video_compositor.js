/**
 * InviteoraVideoCompositor
 * Deterministic HTML5 Canvas 2D Video Renderer + Particle/Animation Engine + Web Audio Scheduler.
 * Shared by both Video Studio Editor (live preview & MP4 frame capture) and Public Share Player.
 */
(function (global) {
  "use strict";

  function easeOutCubic(t) {
    const x = Math.max(0, Math.min(1, t));
    return 1 - Math.pow(1 - x, 3);
  }

  function easeOutBounce(t) {
    let x = Math.max(0, Math.min(1, t));
    const n1 = 7.5625;
    const d1 = 2.75;
    if (x < 1 / d1) return n1 * x * x;
    if (x < 2 / d1) return n1 * (x -= 1.5 / d1) * x + 0.75;
    if (x < 2.5 / d1) return n1 * (x -= 2.25 / d1) * x + 0.9375;
    return n1 * (x -= 2.625 / d1) * x + 0.984375;
  }

  function normalizeMediaUrl(u) {
    if (!u || typeof u !== "string") return "";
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
    if (trimmed.startsWith("media/") || trimmed.startsWith("static/")) return `/${trimmed}`;
    return `/media/${trimmed.replace(/^\/+/, "")}`;
  }

  function traceMaskPath(ctx, shape, ew, eh) {
    const hw = ew / 2;
    const hh = eh / 2;
    ctx.beginPath();
    if (shape === "circle") {
      ctx.arc(0, 0, Math.min(hw, hh), 0, Math.PI * 2);
    } else if (shape === "oval") {
      ctx.ellipse(0, 0, hw, hh, 0, 0, Math.PI * 2);
    } else if (shape === "rounded") {
      const r = Math.min(hw, hh, Math.min(ew, eh) * 0.14);
      ctx.moveTo(-hw + r, -hh);
      ctx.lineTo(hw - r, -hh);
      ctx.quadraticCurveTo(hw, -hh, hw, -hh + r);
      ctx.lineTo(hw, hh - r);
      ctx.quadraticCurveTo(hw, hh, hw - r, hh);
      ctx.lineTo(-hw + r, hh);
      ctx.quadraticCurveTo(-hw, hh, -hw, hh - r);
      ctx.lineTo(-hw, -hh + r);
      ctx.quadraticCurveTo(-hw, -hh, -hw + r, -hh);
    } else if (shape === "arch") {
      const archY = -hh + eh * 0.36;
      ctx.moveTo(-hw, hh);
      ctx.lineTo(-hw, archY);
      ctx.quadraticCurveTo(-hw, -hh, 0, -hh);
      ctx.quadraticCurveTo(hw, -hh, hw, archY);
      ctx.lineTo(hw, hh);
    } else if (shape === "heart") {
      for (let deg = 0; deg <= 360; deg += 5) {
        const ang = (deg * Math.PI) / 180;
        const hx = 16 * Math.pow(Math.sin(ang), 3);
        const hy = -(13 * Math.cos(ang) - 5 * Math.cos(2 * ang) - 2 * Math.cos(3 * ang) - Math.cos(4 * ang));
        const px = (hx / 16) * hw;
        const py = ((hy + 2) / 15) * hh;
        if (deg === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
    } else {
      ctx.rect(-hw, -hh, ew, eh);
    }
    ctx.closePath();
  }

  function computeFitRect(srcW, srcH, dstW, dstH, fitMode = "cover", zoom = 1.0) {
    const sw = Math.max(1, srcW || dstW);
    const sh = Math.max(1, srcH || dstH);
    if (fitMode === "fill") {
      return { dw: dstW * zoom, dh: dstH * zoom };
    }
    const scale = fitMode === "contain"
      ? Math.min(dstW / sw, dstH / sh) * zoom
      : Math.max(dstW / sw, dstH / sh) * zoom;
    return { dw: sw * scale, dh: sh * scale };
  }

  function computeClipTime(vid, relSec, trimStart = 0, trimEnd = 0, loop = true) {
    const vDur = vid && Number.isFinite(vid.duration) && vid.duration > 0 ? vid.duration : 10;
    const tS = Math.max(0, Math.min(vDur - 0.1, Number(trimStart) || 0));
    const tE = Number(trimEnd) > tS ? Math.min(vDur, Number(trimEnd)) : vDur;
    const span = Math.max(0.1, tE - tS);
    if (loop) return Math.min(vDur - 0.03, tS + (Math.max(0, relSec) % span));
    return Math.min(tE - 0.03, tS + Math.max(0, relSec));
  }

  function svgToDataUrl(svg) {
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  }

  function hexToRgba(hex, alpha) {
    const clean = String(hex || "#d4af37").replace("#", "").trim();
    const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean.padEnd(6, "0").slice(0, 6);
    const n = parseInt(full, 16) || 0;
    const r = (n >> 16) & 255;
    const g = (n >> 8) & 255;
    const b = n & 255;
    return `rgba(${r},${g},${b},${Math.max(0, Math.min(1, alpha))})`;
  }

  class InviteoraVideoCompositor {
    constructor(canvasEl, state) {
      this.canvas = canvasEl;
      this.ctx = canvasEl.getContext("2d");
      this.state = state || { width: 1080, height: 1920, scenes: [], audio_tracks: [] };
      this.imageCache = new Map();
      this.videoCache = new Map();
      this.audioBuffers = new Map();
      this.audioCtx = null;
      this.activeAudioNodes = [];
      this.tempCanvasA = document.createElement("canvas");
      this.tempCanvasB = document.createElement("canvas");
      this.particleSeeds = Array.from({ length: 64 }, (_, i) => ({
        x: ((i * 73 + 19) % 100) / 100,
        y: ((i * 41 + 7) % 100) / 100,
        size: 0.65 + ((i * 17) % 10) * 0.08,
        phase: (i * 0.71) % (Math.PI * 2),
        speedMul: 0.75 + ((i * 29) % 10) * 0.05,
      }));
    }

    setState(nextState) {
      this.state = nextState;
    }

    getTotalDuration() {
      const scenes = this.state?.scenes || [];
      return Math.max(0.5, scenes.reduce((sum, s) => sum + Math.max(0.5, Number(s.duration) || 4), 0));
    }

    getSceneAtTime(globalTime) {
      const scenes = this.state?.scenes || [];
      let cursor = 0;
      for (let i = 0; i < scenes.length; i++) {
        const dur = Math.max(0.5, Number(scenes[i].duration) || 4);
        if (globalTime < cursor + dur || i === scenes.length - 1) {
          return {
            index: i,
            scene: scenes[i],
            startTime: cursor,
            endTime: cursor + dur,
            localTime: Math.max(0, Math.min(dur, globalTime - cursor)),
          };
        }
        cursor += dur;
      }
      return null;
    }

    loadImage(rawSrc) {
      const src = rawSrc && rawSrc.startsWith("data:") ? rawSrc : normalizeMediaUrl(rawSrc);
      if (!src) return Promise.resolve(null);
      if (this.imageCache.has(src)) return Promise.resolve(this.imageCache.get(src));
      return new Promise((resolve) => {
        const img = new Image();
        if (!src.startsWith("data:") && !src.startsWith("blob:")) img.crossOrigin = "anonymous";
        img.onload = () => {
          this.imageCache.set(src, img);
          if (rawSrc && rawSrc !== src) this.imageCache.set(rawSrc, img);
          resolve(img);
        };
        img.onerror = () => resolve(null);
        img.src = src;
      });
    }

    loadVideo(rawSrc) {
      const src = normalizeMediaUrl(rawSrc);
      if (!src) return Promise.resolve(null);
      const cached = this.videoCache.get(src);
      if (cached && cached.readyState >= 2) return Promise.resolve(cached);
      return new Promise((resolve) => {
        const vid = cached || document.createElement("video");
        vid.muted = true;
        vid.loop = true;
        vid.playsInline = true;
        vid.preload = "auto";
        if (!src.startsWith("data:") && !src.startsWith("blob:")) vid.crossOrigin = "anonymous";
        let settled = false;
        const finish = (ok) => {
          if (settled) return;
          settled = true;
          if (ok || vid.readyState >= 2) {
            this.videoCache.set(src, vid);
            if (rawSrc && rawSrc !== src) this.videoCache.set(rawSrc, vid);
            resolve(vid);
          } else {
            resolve(null);
          }
        };
        vid.addEventListener("loadeddata", () => finish(true), { once: true });
        vid.addEventListener("canplay", () => finish(true), { once: true });
        vid.addEventListener("error", () => finish(false), { once: true });
        if (!cached) {
          vid.src = src;
          vid.load();
        }
        setTimeout(() => finish(vid.readyState >= 2), 4500);
      });
    }

    async preloadAssets() {
      const tasks = [];
      (this.state?.scenes || []).forEach((sc) => {
        if (sc.background_type === "image" && sc.background_url) tasks.push(this.loadImage(sc.background_url));
        if (sc.background_type === "video" && sc.background_url) tasks.push(this.loadVideo(sc.background_url));
        (sc.elements || []).forEach((el) => {
          if (el.svg_content && !el._svgUrl) el._svgUrl = svgToDataUrl(el.svg_content);
          const url = el.src || el.url || el._svgUrl;
          if (el.type === "video" && url) tasks.push(this.loadVideo(url));
          else if (url && (el.type === "image" || el.type === "sticker" || el.type === "animated_element" || el.type === "frame")) {
            tasks.push(this.loadImage(url));
          }
        });
      });
      await Promise.all(tasks);
      if (document.fonts?.ready) await document.fonts.ready;
    }

    syncPlaybackVideos(globalTime, isPlaying) {
      const info = this.getSceneAtTime(globalTime);
      const activeUrls = new Set();
      if (info && isPlaying) {
        const sc = info.scene;
        if (sc.background_type === "video" && sc.background_url) {
          const u = normalizeMediaUrl(sc.background_url);
          activeUrls.add(u);
          const vid = this.videoCache.get(u);
          if (vid && vid.readyState >= 2) {
            vid.loop = sc.background_loop !== false;
            vid.muted = sc.background_muted !== false;
            vid.volume = Math.max(0, Math.min(1, Number(sc.background_volume ?? 1)));
            const expected = computeClipTime(vid, info.localTime, 0, 0, sc.background_loop !== false);
            if (Math.abs(vid.currentTime - expected) > 0.35) {
              try { vid.currentTime = expected; } catch {}
            }
            if (vid.paused) vid.play().catch(() => {});
          }
        }
        (sc.elements || []).forEach((el) => {
          if (el.type === "video" && (el.src || el.url)) {
            const u = normalizeMediaUrl(el.src || el.url);
            activeUrls.add(u);
            const vid = this.videoCache.get(u);
            const st = Number(el.startTime) || 0;
            const en = el.endTime !== undefined && el.endTime !== null ? Number(el.endTime) : (sc.duration || 4);
            if (vid && vid.readyState >= 2 && info.localTime >= st && info.localTime <= en) {
              const shouldLoop = el.loop !== false;
              vid.loop = shouldLoop;
              vid.muted = Boolean(el.muted);
              vid.volume = Math.max(0, Math.min(1, Number(el.volume ?? 0.9)));
              const rel = Math.max(0, info.localTime - st);
              const expected = computeClipTime(vid, rel, el.trimStart, el.trimEnd, shouldLoop);
              if (Math.abs(vid.currentTime - expected) > 0.35) {
                try { vid.currentTime = expected; } catch {}
              }
              if (vid.paused && (shouldLoop || expected < (el.trimEnd || vid.duration) - 0.05)) {
                vid.play().catch(() => {});
              }
            } else if (vid && !vid.paused) {
              vid.pause();
            }
          }
        });
      }
      this.videoCache.forEach((vid, url) => {
        if (!activeUrls.has(url) && !vid.paused) {
          try { vid.pause(); } catch {}
        }
      });
    }

    async seekVideoElementsAtTime(globalTime) {
      const info = this.getSceneAtTime(globalTime);
      if (!info) return;
      const seeks = [];
      const seekVid = (vid, relSec, trimS = 0, trimE = 0, loop = true) => {
        if (!vid || !vid.duration || !Number.isFinite(vid.duration)) return;
        if (!vid.paused) {
          try { vid.pause(); } catch {}
        }
        const target = computeClipTime(vid, relSec, trimS, trimE, loop);
        if (Math.abs(vid.currentTime - target) < 0.025) return;
        seeks.push(new Promise((res) => {
          const to = setTimeout(res, 350);
          vid.addEventListener("seeked", () => { clearTimeout(to); res(); }, { once: true });
          try { vid.currentTime = target; } catch { clearTimeout(to); res(); }
        }));
      };
      if (info.scene.background_type === "video" && info.scene.background_url) {
        const bgUrl = normalizeMediaUrl(info.scene.background_url);
        seekVid(this.videoCache.get(bgUrl), info.localTime, 0, 0, info.scene.background_loop !== false);
      }
      (info.scene.elements || []).forEach((el) => {
        if (el.type === "video" && (el.src || el.url)) {
          const vUrl = normalizeMediaUrl(el.src || el.url);
          seekVid(
            this.videoCache.get(vUrl),
            Math.max(0, info.localTime - (Number(el.startTime) || 0)),
            el.trimStart,
            el.trimEnd,
            el.loop !== false
          );
        }
      });
      if (seeks.length) await Promise.all(seeks);
    }

    _wrapTextLines(ctx, text, maxWidth) {
      const paragraphs = String(text || "").split(/\r?\n/);
      const lines = [];
      const pushBrokenWord = (word) => {
        let part = "";
        for (const ch of Array.from(word)) {
          const next = part + ch;
          if (ctx.measureText(next).width > maxWidth && part) {
            lines.push(part);
            part = ch;
          } else {
            part = next;
          }
        }
        return part;
      };
      paragraphs.forEach((p) => {
        const words = p.split(/\s+/);
        let cur = "";
        words.forEach((w) => {
          const test = cur ? `${cur} ${w}` : w;
          if (ctx.measureText(test).width > maxWidth) {
            if (cur) lines.push(cur);
            if (ctx.measureText(w).width > maxWidth) {
              cur = pushBrokenWord(w);
            } else {
              cur = w;
            }
          } else {
            cur = test;
          }
        });
        lines.push(cur);
      });
      return lines;
    }

    _drawParticles(ctx, w, h, scene, localTime) {
      const type = scene.effect_type || "none";
      if (!type || type === "none") return;
      const spd = Math.max(0.2, Math.min(3.0, Number(scene.effect_speed) || 1.0));
      const intensity = Math.max(0.2, Math.min(2.5, Number(scene.effect_intensity) || 1.0));
      const count = Math.min(this.particleSeeds.length, Math.max(8, Math.round(28 * intensity)));
      const acc = this.state?.accent_color || "#e5be73";

      ctx.save();
      if (type === "animated_frames") {
        const pad = Math.round(Math.min(w, h) * 0.038);
        const pulse = 0.6 + 0.4 * Math.sin(localTime * 2.4 * spd);
        ctx.strokeStyle = hexToRgba(acc, 0.85 * pulse);
        ctx.lineWidth = Math.max(2, Math.round(w * 0.0045));
        ctx.strokeRect(pad, pad, w - pad * 2, h - pad * 2);
        const p2 = Math.round(pad * 1.45);
        ctx.strokeStyle = hexToRgba(acc, 0.45 * pulse);
        ctx.lineWidth = Math.max(1.5, Math.round(w * 0.0022));
        ctx.strokeRect(p2, p2, w - p2 * 2, h - p2 * 2);
        ctx.restore();
        return;
      }

      for (let i = 0; i < count; i++) {
        const p = this.particleSeeds[i];
        const minSide = Math.min(w, h);
        if (type === "floating_flowers" || type === "falling_petals") {
          const y = ((p.y * h + localTime * 95 * spd * p.speedMul) % (h + 60)) - 30;
          const x = (p.x * w + Math.sin(localTime * 1.6 * spd + p.phase) * 34 + w) % w;
          const r = minSide * 0.015 * p.size;
          ctx.save();
          ctx.translate(x, y);
          ctx.rotate(localTime * spd * 0.9 + p.phase);
          ctx.fillStyle = type === "floating_flowers"
            ? (i % 2 === 0 ? "rgba(249,115,22,0.82)" : "rgba(250,204,21,0.85)")
            : (i % 3 === 0 ? "rgba(251,191,36,0.78)" : "rgba(244,114,182,0.82)");
          ctx.beginPath();
          ctx.ellipse(0, 0, r, r * 0.55, 0, 0, Math.PI * 2);
          ctx.fill();
          if (type === "floating_flowers") {
            ctx.beginPath();
            ctx.ellipse(0, 0, r * 0.55, r, 0, 0, Math.PI * 2);
            ctx.fill();
          }
          ctx.restore();
        } else if (type === "golden_particles") {
          const y = h - ((p.y * h + localTime * 68 * spd * p.speedMul) % (h + 40));
          const x = (p.x * w + Math.cos(localTime * 1.2 * spd + p.phase) * 24 + w) % w;
          const alpha = 0.35 + 0.55 * (0.5 + 0.5 * Math.sin(localTime * 3.0 * spd + p.phase));
          const r = minSide * 0.006 * p.size;
          ctx.fillStyle = hexToRgba(acc, alpha);
          ctx.beginPath();
          ctx.arc(x, y, r, 0, Math.PI * 2);
          ctx.fill();
        } else if (type === "confetti") {
          const y = ((p.y * h + localTime * 145 * spd * p.speedMul) % (h + 50)) - 25;
          const x = (p.x * w + Math.sin(localTime * 2.5 * spd + p.phase) * 30 + w) % w;
          const colors = ["#ef4444", "#f59e0b", "#10b981", "#3b82f6", "#ec4899"];
          ctx.save();
          ctx.translate(x, y);
          ctx.rotate(localTime * 3.2 * spd + p.phase);
          ctx.fillStyle = colors[i % colors.length];
          const sz = minSide * 0.013 * p.size;
          ctx.fillRect(-sz / 2, -sz * 0.3, sz, sz * 0.6);
          ctx.restore();
        } else if (type === "fireworks") {
          const cycle = (localTime * spd + i * 0.37) % 2.2;
          const cx = (0.18 + (i % 5) * 0.16) * w;
          const cy = (0.20 + ((i * 3) % 4) * 0.14) * h;
          const rad = cycle * minSide * 0.12;
          const alpha = Math.max(0, 1 - cycle / 2.2);
          ctx.fillStyle = hexToRgba(acc, alpha);
          for (let k = 0; k < 8; k++) {
            const ang = (k * Math.PI) / 4;
            ctx.beginPath();
            ctx.arc(cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad, Math.max(2, minSide * 0.0045), 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }
      ctx.restore();
    }

    _renderScene(ctx, scene, w, h, localTime, refW, refH) {
      const dur = Math.max(0.5, Number(scene.duration) || 4.0);
      const progress = Math.max(0, Math.min(1, localTime / dur));
      const c1 = scene.background_color || "#4a0e17";
      const c2 = scene.background_secondary_color || "#1f050a";
      const bgType = scene.background_type || "gradient";
      const bgFit = scene.background_fit || "cover";
      const bgTransparent = Boolean(scene.background_transparent);
      const motion = scene.background_motion || "none";

      ctx.save();
      if (bgTransparent) {
        ctx.clearRect(0, 0, w, h);
      } else if (bgType === "color") {
        ctx.fillStyle = c1;
        ctx.fillRect(0, 0, w, h);
      } else {
        // Always paint base gradient beneath media so PNG transparency or Contain letterboxing never shows black
        const shift = motion === "shimmer" ? Math.sin(progress * Math.PI * 2) * h * 0.12 : 0;
        const grad = ctx.createLinearGradient(0, shift, 0, h + shift);
        grad.addColorStop(0, c1);
        grad.addColorStop(1, c2);
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, w, h);
      }

      if (bgType === "video" && scene.background_url) {
        const vidUrl = normalizeMediaUrl(scene.background_url);
        const vid = this.videoCache.get(vidUrl);
        if (vid && vid.readyState >= 2) {
          const { dw, dh } = computeFitRect(vid.videoWidth || w, vid.videoHeight || h, w, h, bgFit, 1.0);
          ctx.drawImage(vid, (w - dw) / 2, (h - dh) / 2, dw, dh);
        } else if (vidUrl && !this.videoCache.has(vidUrl)) {
          this.loadVideo(vidUrl);
        }
      } else if (bgType === "image" && scene.background_url) {
        const imgUrl = normalizeMediaUrl(scene.background_url);
        const img = this.imageCache.get(imgUrl);
        if (img) {
          let zoom = 1.0;
          let ox = 0;
          if (motion === "ken_burns_in") zoom = 1 + 0.1 * progress;
          else if (motion === "ken_burns_out") zoom = 1.1 - 0.1 * progress;
          else if (motion === "pan_left") ox = -w * 0.04 * progress;
          else if (motion === "pan_right") ox = w * 0.04 * progress;
          const { dw, dh } = computeFitRect(img.width || w, img.height || h, w, h, bgFit, zoom);
          ctx.drawImage(img, (w - dw) / 2 + ox, (h - dh) / 2, dw, dh);
        } else if (imgUrl) {
          this.loadImage(imgUrl);
        }
      }
      ctx.restore();

      const sx = w / Math.max(1, refW);
      const sy = h / Math.max(1, refH);
      const su = Math.min(sx, sy);

      const elements = scene.elements || [];
      for (let i = 0; i < elements.length; i++) {
        const el = elements[i];
        if (el.visible === false) continue;
        const startT = Number(el.startTime) || 0;
        const endT = el.endTime !== undefined && el.endTime !== null ? Number(el.endTime) : dur;
        if (localTime < startT || localTime > endT) continue;

        const anim = el.animation || {};
        const aType = anim.type || "none";
        const aDur = Math.max(0.15, (Number(anim.duration) || 0.8) / Math.max(0.2, Number(anim.speed) || 1.0));
        const relT = localTime - startT;
        const remT = endT - localTime;

        let alpha = el.opacity !== undefined ? Number(el.opacity) : 1;
        let scaleMul = 1;
        let dx = 0;
        let dy = 0;
        let revealFrac = 1;
        let extraAngle = 0;

        if (aType === "fade_in") alpha *= easeOutCubic(relT / aDur);
        else if (aType === "fade_out") alpha *= easeOutCubic(remT / aDur);
        else if (aType === "fade_in_out") alpha *= Math.min(easeOutCubic(relT / aDur), easeOutCubic(remT / aDur));
        else if (aType === "zoom_in") {
          const p = easeOutCubic(relT / aDur);
          scaleMul = 0.65 + 0.35 * p;
          alpha *= p;
        } else if (aType === "zoom_out") {
          const p = easeOutCubic(relT / aDur);
          scaleMul = 1.35 - 0.35 * p;
          alpha *= p;
        } else if (aType === "slide_left") {
          const p = easeOutCubic(relT / aDur);
          dx = (1 - p) * w * 0.25;
          alpha *= p;
        } else if (aType === "slide_right") {
          const p = easeOutCubic(relT / aDur);
          dx = -(1 - p) * w * 0.25;
          alpha *= p;
        } else if (aType === "slide_up") {
          const p = easeOutCubic(relT / aDur);
          dy = (1 - p) * h * 0.14;
          alpha *= p;
        } else if (aType === "slide_down") {
          const p = easeOutCubic(relT / aDur);
          dy = -(1 - p) * h * 0.14;
          alpha *= p;
        } else if (aType === "bounce") {
          const p = easeOutBounce(relT / aDur);
          scaleMul = 0.72 + 0.28 * p;
          dy = -(1 - p) * h * 0.06;
          alpha *= Math.min(1, (relT / aDur) * 2.5);
        } else if (aType === "rotate") {
          const spd = Math.max(0.2, Number(anim.speed) || 1.0);
          extraAngle += (localTime * 0.9 * spd);
          alpha *= Math.min(1, easeOutCubic(relT / aDur) * 1.4);
        } else if (aType === "text_reveal") {
          revealFrac = easeOutCubic(relT / aDur);
          alpha *= Math.min(1, revealFrac * 1.4);
        }

        // Built-in animated element motion
        if (el.type === "animated_element") {
          const mot = el.motionStyle || "pulse";
          if (mot === "pulse") scaleMul *= 0.92 + 0.08 * Math.sin(localTime * 3.5);
          else if (mot === "float") dy += Math.sin(localTime * 2.5) * 10 * su;
          else if (mot === "spin") extraAngle += localTime * 0.8;
          else if (mot === "glow" || mot === "twinkle") alpha *= 0.72 + 0.28 * Math.sin(localTime * 4);
        }

        alpha = Math.max(0, Math.min(1, alpha));
        if (alpha <= 0.01) continue;

        const cx = (Number(el.x) || refW / 2) * sx + dx;
        const cy = (Number(el.y) || refH / 2) * sy + dy;
        const ew = Math.max(10, (Number(el.width) || 300) * su * scaleMul);
        const eh = Math.max(10, (Number(el.height) || 100) * su * scaleMul);
        const rotRad = ((Number(el.rotation) || 0) * Math.PI) / 180 + extraAngle;

        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.translate(cx, cy);
        if (rotRad) ctx.rotate(rotRad);

        if (el.type === "text") {
          let txt = String(el.text || "");
          if (aType === "text_reveal" && revealFrac < 1) {
            txt = txt.slice(0, Math.max(1, Math.floor(txt.length * revealFrac)));
          }
          const fs = Math.max(10, (Number(el.fontSize) || 48) * su * scaleMul);
          const fw = el.fontWeight || "600";
          const fstyle = el.fontStyle === "italic" ? "italic" : "normal";
          const fam = el.fontFamily || "Playfair Display";
          ctx.font = `${fstyle} ${fw} ${fs}px "${fam}", "Noto Sans Gujarati", "Noto Sans Devanagari", "Hind Vadodara", "Playfair Display", Georgia, sans-serif`;
          if ("letterSpacing" in ctx) {
            ctx.letterSpacing = `${Math.round((Number(el.letterSpacing) || 0) * su * 10) / 10}px`;
          }
          ctx.fillStyle = el.color || "#ffffff";
          ctx.textBaseline = "middle";
          const align = el.textAlign || "center";
          ctx.textAlign = align;
          const lines = this._wrapTextLines(ctx, txt, ew);
          const lh = fs * (Number(el.lineHeight) || 1.2);
          const totalH = lines.length * lh;
          const xPos = align === "left" ? -ew / 2 : (align === "right" ? ew / 2 : 0);
          lines.forEach((ln, li) => {
            const yPos = -totalH / 2 + lh * (li + 0.5);
            ctx.fillText(ln, xPos, yPos);
          });
          if ("letterSpacing" in ctx) ctx.letterSpacing = "0px";
        } else if (el.type === "video") {
          const vUrl = normalizeMediaUrl(el.src || el.url);
          const vid = vUrl ? this.videoCache.get(vUrl) : null;
          const maskShape = el.maskShape || "none";
          if (maskShape !== "none") {
            ctx.save();
            traceMaskPath(ctx, maskShape, ew, eh);
            ctx.clip();
          }
          if (vid && vid.readyState >= 2) {
            ctx.drawImage(vid, -ew / 2, -eh / 2, ew, eh);
          } else {
            ctx.fillStyle = "rgba(42,32,26,0.65)";
            ctx.fillRect(-ew / 2, -eh / 2, ew, eh);
            if (vUrl && !this.videoCache.has(vUrl)) this.loadVideo(vUrl);
          }
          if (maskShape !== "none") {
            ctx.restore();
            ctx.strokeStyle = el.stroke || "#d4af37";
            ctx.lineWidth = Math.max(2, 4 * su);
            traceMaskPath(ctx, maskShape, ew, eh);
            ctx.stroke();
          }
        } else if (el.type === "image" || el.type === "sticker" || el.type === "animated_element") {
          if (el.svg_content && !el._svgUrl) el._svgUrl = svgToDataUrl(el.svg_content);
          const rawUrl = el.src || el.url || el._svgUrl;
          const url = rawUrl && rawUrl.startsWith("data:") ? rawUrl : normalizeMediaUrl(rawUrl);
          const img = url ? (this.imageCache.get(url) || this.imageCache.get(rawUrl)) : null;
          if (img) {
            const maskShape = el.maskShape || "none";
            if (maskShape !== "none") {
              ctx.save();
              traceMaskPath(ctx, maskShape, ew, eh);
              ctx.clip();
            }
            const cropZoom = Math.max(1, Number(el.cropZoom) || 1);
            if (cropZoom > 1.01) {
              const cxF = Math.max(0, Math.min(1, el.cropX !== undefined ? Number(el.cropX) : 0.5));
              const cyF = Math.max(0, Math.min(1, el.cropY !== undefined ? Number(el.cropY) : 0.5));
              const sw = img.width / cropZoom;
              const sh = img.height / cropZoom;
              const sx0 = (img.width - sw) * cxF;
              const sy0 = (img.height - sh) * cyF;
              ctx.drawImage(img, sx0, sy0, sw, sh, -ew / 2, -eh / 2, ew, eh);
            } else {
              ctx.drawImage(img, -ew / 2, -eh / 2, ew, eh);
            }
            if (maskShape !== "none") {
              ctx.restore();
              ctx.strokeStyle = el.stroke || "#d4af37";
              ctx.lineWidth = Math.max(2, 4 * su);
              traceMaskPath(ctx, maskShape, ew, eh);
              ctx.stroke();
            }
          } else if (url) {
            this.loadImage(url);
          }
        } else if (el.type === "shape" || el.type === "frame") {
          ctx.fillStyle = el.fill && el.fill !== "transparent" ? el.fill : "rgba(0,0,0,0)";
          ctx.strokeStyle = el.stroke || el.color || "#d4af37";
          ctx.lineWidth = Math.max(2, 4 * su);
          if (el.shape === "circle") {
            ctx.beginPath();
            ctx.ellipse(0, 0, ew / 2, eh / 2, 0, 0, Math.PI * 2);
            if (el.fill && el.fill !== "transparent") ctx.fill();
            ctx.stroke();
          } else {
            if (el.fill && el.fill !== "transparent") ctx.fillRect(-ew / 2, -eh / 2, ew, eh);
            ctx.strokeRect(-ew / 2, -eh / 2, ew, eh);
          }
        }
        ctx.restore();
      }

      this._drawParticles(ctx, w, h, scene, localTime);
    }

    renderAtTime(globalTime, targetCtx = null, targetW = null, targetH = null) {
      const ctx = targetCtx || this.ctx;
      const w = targetW || this.canvas.width;
      const h = targetH || this.canvas.height;
      const refW = this.state?.width || 1080;
      const refH = this.state?.height || 1920;
      const info = this.getSceneAtTime(globalTime);
      if (!info) {
        ctx.fillStyle = "#1b1714";
        ctx.fillRect(0, 0, w, h);
        return;
      }

      const scenes = this.state.scenes;
      const trans = info.scene.transition_type || "fade";
      const transDur = Math.min(1.5, Math.max(0, Number(info.scene.transition_duration) || 0.6));

      if (info.index > 0 && trans !== "none" && transDur > 0.05 && info.localTime < transDur) {
        if (this.tempCanvasA.width !== w || this.tempCanvasA.height !== h) {
          this.tempCanvasA.width = w;
          this.tempCanvasA.height = h;
          this.tempCanvasB.width = w;
          this.tempCanvasB.height = h;
        }
        const prevSc = scenes[info.index - 1];
        const prevDur = Math.max(0.5, Number(prevSc.duration) || 4);
        const ctxA = this.tempCanvasA.getContext("2d");
        const ctxB = this.tempCanvasB.getContext("2d");
        this._renderScene(ctxA, prevSc, w, h, prevDur, refW, refH);
        this._renderScene(ctxB, info.scene, w, h, info.localTime, refW, refH);
        const p = easeOutCubic(info.localTime / transDur);

        ctx.clearRect(0, 0, w, h);
        if (trans === "slide_left") {
          ctx.drawImage(this.tempCanvasA, -w * p, 0);
          ctx.drawImage(this.tempCanvasB, w * (1 - p), 0);
        } else if (trans === "slide_right") {
          ctx.drawImage(this.tempCanvasA, w * p, 0);
          ctx.drawImage(this.tempCanvasB, -w * (1 - p), 0);
        } else if (trans === "wipe") {
          ctx.drawImage(this.tempCanvasA, 0, 0);
          ctx.save();
          ctx.beginPath();
          ctx.rect(0, 0, w * p, h);
          ctx.clip();
          ctx.drawImage(this.tempCanvasB, 0, 0);
          ctx.restore();
        } else if (trans === "zoom") {
          ctx.drawImage(this.tempCanvasA, 0, 0);
          ctx.save();
          ctx.globalAlpha = p;
          const sc = 0.88 + 0.12 * p;
          ctx.translate(w / 2, h / 2);
          ctx.scale(sc, sc);
          ctx.drawImage(this.tempCanvasB, -w / 2, -h / 2);
          ctx.restore();
        } else {
          ctx.drawImage(this.tempCanvasA, 0, 0);
          ctx.save();
          ctx.globalAlpha = p;
          ctx.drawImage(this.tempCanvasB, 0, 0);
          ctx.restore();
        }
      } else {
        this._renderScene(ctx, info.scene, w, h, info.localTime, refW, refH);
      }
    }

    async loadAudioBuffer(url) {
      if (!url) return null;
      if (!this.audioCtx) {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return null;
        this.audioCtx = new AC();
      }
      if (this.audioBuffers.has(url)) return this.audioBuffers.get(url);
      try {
        const resp = await fetch(url);
        const arr = await resp.arrayBuffer();
        const buf = await this.audioCtx.decodeAudioData(arr);
        this.audioBuffers.set(url, buf);
        return buf;
      } catch {
        return null;
      }
    }

    async startAudio(fromTimeSec = 0) {
      this.stopAudio();
      const tracks = this.state?.audio_tracks || [];
      if (!tracks.length) return;
      if (!this.audioCtx) {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        this.audioCtx = new AC();
      }
      if (this.audioCtx.state === "suspended") {
        await this.audioCtx.resume().catch(() => {});
      }
      const totalDur = this.getTotalDuration();
      const now = this.audioCtx.currentTime;

      for (const tr of tracks) {
        if (tr.muted || !tr.url) continue;
        const vol = Math.max(0, Math.min(1.5, Number(tr.volume ?? 0.8)));
        if (vol <= 0.01) continue;
        const buf = await this.loadAudioBuffer(tr.url);
        if (!buf) continue;

        const startOnTl = Math.max(0, Number(tr.startTime) || 0);
        const trimS = Math.max(0, Number(tr.trimStart) || 0);
        const trimE = Math.min(buf.duration, Math.max(trimS + 0.2, Number(tr.trimEnd) || buf.duration));
        const clipLen = Math.min(trimE - trimS, Math.max(0.1, totalDur - startOnTl));
        const clipEndOnTl = startOnTl + clipLen;
        if (fromTimeSec >= clipEndOnTl) continue;

        const delay = Math.max(0, startOnTl - fromTimeSec);
        const offsetInBuf = trimS + Math.max(0, fromTimeSec - startOnTl);
        const playDur = Math.max(0.05, clipEndOnTl - Math.max(fromTimeSec, startOnTl));

        const src = this.audioCtx.createBufferSource();
        src.buffer = buf;
        const gain = this.audioCtx.createGain();
        const t0 = now + delay;
        const fadeIn = Math.min(Number(tr.fadeIn) || 0, clipLen * 0.45);
        const fadeOut = Math.min(Number(tr.fadeOut) || 0, clipLen * 0.45);

        gain.gain.setValueAtTime(fadeIn > 0.05 && fromTimeSec <= startOnTl ? 0.001 : vol, t0);
        if (fadeIn > 0.05 && fromTimeSec <= startOnTl) {
          gain.gain.linearRampToValueAtTime(vol, t0 + fadeIn);
        }
        if (fadeOut > 0.05 && playDur > fadeOut) {
          gain.gain.setValueAtTime(vol, t0 + playDur - fadeOut);
          gain.gain.linearRampToValueAtTime(0.001, t0 + playDur);
        }

        src.connect(gain);
        gain.connect(this.audioCtx.destination);
        src.start(t0, offsetInBuf, playDur);
        this.activeAudioNodes.push(src);
      }
    }

    stopAudio() {
      this.activeAudioNodes.forEach((n) => {
        try { n.stop(); n.disconnect(); } catch {}
      });
      this.activeAudioNodes = [];
    }
  }

  global.InviteoraVideoCompositor = InviteoraVideoCompositor;
})(window);
