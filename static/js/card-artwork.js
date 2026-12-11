/**
 * InviteoraArtwork — Self-contained Vector SVG & High-Res Canvas Renderer
 * Renders bespoke Indian & modern invitation frames, textures, and motifs
 * identically across the Marketplace Gallery, Live Interactive Studio, and HD Exports.
 */
(function (global) {
  "use strict";

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function hexToRgb(hex) {
    const clean = (hex || "#c89d54").replace("#", "");
    const full = clean.length === 3
      ? clean.split("").map((c) => c + c).join("")
      : clean.padEnd(6, "0").slice(0, 6);
    const num = parseInt(full, 16);
    return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
  }

  function adjustHex(hex, amt) {
    const { r, g, b } = hexToRgb(hex);
    const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
    const toH = (v) => clamp(v).toString(16).padStart(2, "0");
    return `#${toH(r + amt)}${toH(g + amt)}${toH(b + amt)}`;
  }

  function rgba(hex, a) {
    const { r, g, b } = hexToRgb(hex);
    return `rgba(${r},${g},${b},${a})`;
  }

  function isDark(hex) {
    const { r, g, b } = hexToRgb(hex);
    return (0.299 * r + 0.587 * g + 0.114 * b) < 138;
  }

  function buildTextureLayer(texture, themeColor, accentColor, uid, W = 500, H = 700) {
    const dark = isDark(themeColor);
    const softTone = dark ? "rgba(255,255,255,0.05)" : rgba(accentColor, 0.08);
    const washA = rgba(accentColor, dark ? 0.14 : 0.16);
    const washB = rgba(adjustHex(themeColor, dark ? 38 : -24), 0.32);
    const sx = W / 500;
    const sy = H / 700;

    if (texture === "damask") {
      return `
        <defs>
          <pattern id="pat-${uid}" width="44" height="44" patternUnits="userSpaceOnUse">
            <path d="M22 4 C27 12, 32 17, 40 22 C32 27, 27 32, 22 40 C17 32, 12 27, 4 22 C12 17, 17 12, 22 4 Z"
                  fill="none" stroke="${softTone}" stroke-width="0.9"/>
            <circle cx="22" cy="22" r="2.2" fill="${softTone}"/>
          </pattern>
        </defs>
        <rect width="${W}" height="${H}" fill="url(#pat-${uid})"/>
        <radialGradient id="vig-${uid}" cx="50%" cy="46%" r="60%">
          <stop offset="0%" stop-color="${rgba(accentColor, dark ? 0.12 : 0.08)}"/>
          <stop offset="100%" stop-color="rgba(0,0,0,${dark ? 0.35 : 0.06})"/>
        </radialGradient>
        <rect width="${W}" height="${H}" fill="url(#vig-${uid})"/>
      `;
    }

    if (texture === "watercolor") {
      return `
        <ellipse cx="${(95 * sx).toFixed(1)}" cy="${(110 * sy).toFixed(1)}" rx="${(165 * sx).toFixed(1)}" ry="${(125 * sy).toFixed(1)}" fill="${washA}"/>
        <ellipse cx="${(420 * sx).toFixed(1)}" cy="${(145 * sy).toFixed(1)}" rx="${(140 * sx).toFixed(1)}" ry="${(110 * sy).toFixed(1)}" fill="${washB}"/>
        <ellipse cx="${(110 * sx).toFixed(1)}" cy="${(595 * sy).toFixed(1)}" rx="${(170 * sx).toFixed(1)}" ry="${(130 * sy).toFixed(1)}" fill="${washB}"/>
        <ellipse cx="${(405 * sx).toFixed(1)}" cy="${(600 * sy).toFixed(1)}" rx="${(150 * sx).toFixed(1)}" ry="${(120 * sy).toFixed(1)}" fill="${washA}"/>
        <ellipse cx="${(W / 2).toFixed(1)}" cy="${(H * 0.486).toFixed(1)}" rx="${(200 * sx).toFixed(1)}" ry="${(220 * sy).toFixed(1)}" fill="${dark ? 'rgba(255,255,255,0.03)' : 'rgba(255,255,255,0.42)'}"/>
      `;
    }

    if (texture === "starry") {
      const stars = [
        [62, 74, 2.2], [118, 54, 1.4], [186, 88, 1.8], [322, 66, 1.6], [398, 52, 2.4], [444, 98, 1.5],
        [75, 220, 1.5], [435, 250, 1.9], [58, 430, 1.8], [442, 460, 1.4], [88, 620, 2.0], [412, 635, 2.1],
        [165, 145, 1.2], [345, 140, 1.3], [250, 48, 2.5]
      ];
      return `
        <radialGradient id="sky-${uid}" cx="50%" cy="32%" r="65%">
          <stop offset="0%" stop-color="${rgba(accentColor, 0.18)}"/>
          <stop offset="100%" stop-color="rgba(0,0,0,0.28)"/>
        </radialGradient>
        <rect width="${W}" height="${H}" fill="url(#sky-${uid})"/>
        ${stars.map(([x, y, r]) => `
          <circle cx="${(x * sx).toFixed(1)}" cy="${(y * sy).toFixed(1)}" r="${r}" fill="${rgba(accentColor, 0.72)}"/>
          <circle cx="${(x * sx).toFixed(1)}" cy="${(y * sy).toFixed(1)}" r="${r * 2.8}" fill="${rgba(accentColor, 0.15)}"/>
        `).join("")}
      `;
    }

    if (texture === "linen") {
      return `
        <defs>
          <pattern id="lin-${uid}" width="12" height="12" patternUnits="userSpaceOnUse">
            <line x1="0" y1="6" x2="12" y2="6" stroke="${rgba(accentColor, 0.05)}" stroke-width="0.7"/>
            <line x1="6" y1="0" x2="6" y2="12" stroke="${rgba(accentColor, 0.05)}" stroke-width="0.7"/>
          </pattern>
        </defs>
        <rect width="${W}" height="${H}" fill="url(#lin-${uid})"/>
      `;
    }

    // Default: silk shimmer
    return `
      <radialGradient id="silk-${uid}" cx="50%" cy="40%" r="65%">
        <stop offset="0%" stop-color="${rgba('#ffffff', dark ? 0.10 : 0.45)}"/>
        <stop offset="100%" stop-color="rgba(0,0,0,${dark ? 0.25 : 0.04})"/>
      </radialGradient>
      <rect width="${W}" height="${H}" fill="url(#silk-${uid})"/>
    `;
  }

  function marigoldFlower(x, y, r, primary, highlight) {
    let petals = "";
    for (let i = 0; i < 8; i++) {
      const ang = (i * 45) * Math.PI / 180;
      const px = x + Math.cos(ang) * (r * 0.45);
      const py = y + Math.sin(ang) * (r * 0.45);
      petals += `<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="${(r * 0.56).toFixed(1)}" fill="${primary}"/>`;
    }
    return `
      <g>
        ${petals}
        <circle cx="${x}" cy="${y}" r="${(r * 0.55).toFixed(1)}" fill="${highlight}"/>
        <circle cx="${x}" cy="${y}" r="${(r * 0.22).toFixed(1)}" fill="#b45309"/>
      </g>
    `;
  }

  function roseCluster(cx, cy, accent, flipX, flipY) {
    const sx = flipX ? -1 : 1;
    const sy = flipY ? -1 : 1;
    const petal1 = adjustHex(accent, 35);
    const petal2 = accent;
    const leaf = "#4b7b56";
    const leaf2 = "#729f7a";
    return `
      <g transform="translate(${cx},${cy}) scale(${sx},${sy})">
        <ellipse cx="42" cy="12" rx="22" ry="9" transform="rotate(-18 42 12)" fill="${leaf}" opacity="0.82"/>
        <ellipse cx="14" cy="44" rx="22" ry="9" transform="rotate(68 14 44)" fill="${leaf}" opacity="0.82"/>
        <ellipse cx="52" cy="30" rx="18" ry="8" transform="rotate(14 52 30)" fill="${leaf2}" opacity="0.85"/>
        <ellipse cx="32" cy="54" rx="18" ry="8" transform="rotate(52 32 54)" fill="${leaf2}" opacity="0.85"/>
        <circle cx="18" cy="18" r="20" fill="${petal1}" opacity="0.92"/>
        <circle cx="18" cy="18" r="13" fill="${petal2}" opacity="0.85"/>
        <path d="M12 18 Q18 11 24 18 Q18 25 12 18" fill="${adjustHex(accent, -25)}" opacity="0.7"/>
        <circle cx="46" cy="16" r="11" fill="${petal1}" opacity="0.9"/>
        <circle cx="46" cy="16" r="6" fill="${petal2}"/>
        <circle cx="16" cy="46" r="11" fill="${petal1}" opacity="0.9"/>
        <circle cx="16" cy="46" r="6" fill="${petal2}"/>
      </g>
    `;
  }

  function buildLayoutFrame(layout, accent, themeColor, goldGradId, W = 500, H = 700) {
    const g = `url(#${goldGradId})`;
    const dark = isDark(themeColor);
    const softFill = dark ? "rgba(255,255,255,0.03)" : "rgba(255,255,255,0.28)";
    const cx = W / 2;
    const archSpan = Math.max(120, Math.min(W * 0.404, W / 2 - Math.max(44, W * 0.06)));
    const archTop = Math.max(36, Math.round(H * 0.06));
    const archH = Math.min(H * 0.24, Math.max(105, Math.round(archSpan * 0.76)));

    switch (layout) {
      case "mughal-arch": {
        const axL = cx - archSpan;
        const axR = cx + archSpan;
        const ayBot = H - 52;
        const aySpring = archTop + archH;
        return `
          <rect x="18" y="18" width="${W - 36}" height="${H - 36}" rx="6" fill="none" stroke="${g}" stroke-width="2.4"/>
          <rect x="26" y="26" width="${W - 52}" height="${H - 52}" rx="4" fill="none" stroke="${g}" stroke-width="0.9" stroke-dasharray="4 3"/>
          <!-- Mughal Cusped Arch -->
          <path d="M${axL} ${ayBot} L${axL} ${aySpring} Q${axL} ${aySpring - 55} ${axL + archSpan * 0.23} ${aySpring - 67} Q${axL + archSpan * 0.32} ${aySpring - 99} ${axL + archSpan * 0.53} ${aySpring - 107} Q${cx - archSpan * 0.27} ${archTop + 14} ${cx} ${archTop} Q${cx + archSpan * 0.27} ${archTop + 14} ${axR - archSpan * 0.53} ${aySpring - 107} Q${axR - archSpan * 0.32} ${aySpring - 99} ${axR - archSpan * 0.23} ${aySpring - 67} Q${axR} ${aySpring - 55} ${axR} ${aySpring} L${axR} ${ayBot} Z"
                fill="${softFill}" stroke="${g}" stroke-width="2.5"/>
          <path d="M${axL + 10} ${ayBot - 10} L${axL + 10} ${aySpring + 5} Q${axL + 10} ${aySpring - 47} ${axL + archSpan * 0.26} ${aySpring - 58} Q${axL + archSpan * 0.35} ${aySpring - 88} ${axL + archSpan * 0.55} ${aySpring - 96} Q${cx - archSpan * 0.25} ${archTop + 26} ${cx} ${archTop + 13} Q${cx + archSpan * 0.25} ${archTop + 26} ${axR - archSpan * 0.55} ${aySpring - 96} Q${axR - archSpan * 0.35} ${aySpring - 88} ${axR - archSpan * 0.26} ${aySpring - 58} Q${axR - 10} ${aySpring - 47} ${axR - 10} ${aySpring + 5} L${axR - 10} ${ayBot - 10} Z"
                fill="none" stroke="${g}" stroke-width="1"/>
          <!-- Finial & Hanging Jhumkas -->
          <polygon points="${cx},24 ${cx + 6},38 ${cx},44 ${cx - 6},38" fill="${g}"/>
          <line x1="${axL + 30}" y1="${aySpring - 50}" x2="${axL + 30}" y2="${aySpring - 7}" stroke="${g}" stroke-width="1.2"/>
          <circle cx="${axL + 30}" cy="${aySpring - 2}" r="4" fill="${g}"/>
          <line x1="${axR - 30}" y1="${aySpring - 50}" x2="${axR - 30}" y2="${aySpring - 7}" stroke="${g}" stroke-width="1.2"/>
          <circle cx="${axR - 30}" cy="${aySpring - 2}" r="4" fill="${g}"/>
          <!-- Corner Filigree -->
          <circle cx="38" cy="38" r="6" fill="none" stroke="${g}" stroke-width="1.2"/>
          <circle cx="${W - 38}" cy="38" r="6" fill="none" stroke="${g}" stroke-width="1.2"/>
          <circle cx="38" cy="${H - 38}" r="6" fill="none" stroke="${g}" stroke-width="1.2"/>
          <circle cx="${W - 38}" cy="${H - 38}" r="6" fill="none" stroke="${g}" stroke-width="1.2"/>
        `;
      }

      case "palace-domes": {
        const yTop = Math.min(112, H * 0.16);
        const yBot = H - 38;
        const nBot = Math.max(4, Math.floor((W - 80) / 70));
        const step = (W - 80) / nBot;
        let botArches = "";
        for (let i = 0; i < nBot; i++) {
          const x0 = 40 + i * step + 6;
          const x1 = 40 + (i + 1) * step - 6;
          const xm = (x0 + x1) / 2;
          botArches += `M${x0.toFixed(1)} ${yBot} L${x0.toFixed(1)} ${yBot - 28} Q${xm.toFixed(1)} ${yBot - 52} ${x1.toFixed(1)} ${yBot - 28} L${x1.toFixed(1)} ${yBot} `;
        }
        return `
          <rect x="20" y="20" width="${W - 40}" height="${H - 40}" rx="8" fill="none" stroke="${g}" stroke-width="2"/>
          <rect x="30" y="30" width="${W - 60}" height="${H - 60}" rx="5" fill="none" stroke="${g}" stroke-width="0.9"/>
          <!-- Top Palace Skyline & Chhatris -->
          <path d="M30 ${yTop} L${cx - 175} ${yTop} L${cx - 175} ${yTop - 24} Q${cx - 160} ${yTop - 46} ${cx - 145} ${yTop - 24} L${cx - 145} ${yTop} L${cx - 75} ${yTop} L${cx - 75} ${yTop - 28} Q${cx - 38} ${yTop - 72} ${cx} ${yTop - 72} Q${cx + 38} ${yTop - 72} ${cx + 75} ${yTop - 28} L${cx + 75} ${yTop} L${cx + 145} ${yTop} L${cx + 145} ${yTop - 24} Q${cx + 160} ${yTop - 46} ${cx + 175} ${yTop - 24} L${cx + 175} ${yTop} L${W - 30} ${yTop}"
                fill="${rgba(accent, 0.14)}" stroke="${g}" stroke-width="1.6"/>
          <line x1="${cx}" y1="${yTop - 88}" x2="${cx}" y2="${yTop - 72}" stroke="${g}" stroke-width="2"/>
          <circle cx="${cx}" cy="${yTop - 88}" r="3" fill="${g}"/>
          <!-- Bottom Palace Reflection Arches -->
          <path d="${botArches}" fill="none" stroke="${g}" stroke-width="1.3" opacity="0.8"/>
        `;
      }

      case "marigold-toran": {
        const count = Math.max(9, Math.round((W - 80) / 35) | 1);
        const garlandPts = [];
        for (let i = 0; i < count; i++) {
          const t = i / (count - 1);
          const x = 40 + t * (W - 80);
          const sag = Math.sin(t * Math.PI) * 26;
          garlandPts.push([Math.round(x), Math.round(32 + sag)]);
        }
        const bells = [44, Math.round(40 + (W - 80) * 0.25), Math.round(cx), Math.round(40 + (W - 80) * 0.75), W - 44].map((x, idx) => [
          x,
          idx % 2 === 1 ? 82 : 60,
        ]);
        return `
          <rect x="20" y="20" width="${W - 40}" height="${H - 40}" rx="10" fill="none" stroke="${g}" stroke-width="2.2"/>
          <rect x="30" y="30" width="${W - 60}" height="${H - 60}" rx="6" fill="none" stroke="${g}" stroke-width="0.9"/>
          <!-- Mango Leaves behind garlands -->
          ${garlandPts.map(([x, y]) => `<ellipse cx="${x}" cy="${y + 12}" rx="6" ry="14" fill="#2e6f40" opacity="0.88"/>`).join("")}
          <!-- Hanging Marigold Strands -->
          ${bells.map(([x, y]) => `
            <line x1="${x}" y1="30" x2="${x}" y2="${y}" stroke="#e07a16" stroke-width="2"/>
            ${marigoldFlower(x, y - 10, 9, "#f59e0b", "#fde047")}
            <path d="M${x - 8} ${y + 12} Q${x} ${y - 2} ${x + 8} ${y + 12} Z" fill="#d97706"/>
            <circle cx="${x}" cy="${y + 14}" r="3" fill="#b45309"/>
          `).join("")}
          <!-- Draped Marigolds -->
          ${garlandPts.map(([x, y], i) => marigoldFlower(x, y, i % 2 === 0 ? 12 : 10, i % 2 === 0 ? "#f97316" : "#f59e0b", "#fde047")).join("")}
          <!-- Bottom Marigold Corner Accents -->
          ${marigoldFlower(44, H - 44, 13, "#f97316", "#fde047")}
          ${marigoldFlower(72, H - 40, 10, "#f59e0b", "#fef08a")}
          ${marigoldFlower(W - 44, H - 44, 13, "#f97316", "#fde047")}
          ${marigoldFlower(W - 72, H - 40, 10, "#f59e0b", "#fef08a")}
        `;
      }

      case "floral-wreath":
        return `
          <rect x="22" y="22" width="${W - 44}" height="${H - 44}" rx="6" fill="none" stroke="${g}" stroke-width="1.8"/>
          <rect x="34" y="34" width="${W - 68}" height="${H - 68}" rx="4" fill="none" stroke="${g}" stroke-width="0.9"/>
          <polygon points="56,34 ${W - 56},34 ${W - 34},56 ${W - 34},${H - 56} ${W - 56},${H - 34} 56,${H - 34} 34,${H - 56} 34,56"
                   fill="none" stroke="${g}" stroke-width="1.2" opacity="0.65"/>
          ${roseCluster(26, 26, accent, false, false)}
          ${roseCluster(W - 26, 26, accent, true, false)}
          ${roseCluster(26, H - 26, accent, false, true)}
          ${roseCluster(W - 26, H - 26, accent, true, true)}
        `;

      case "pastel-scallop": {
        const yS = Math.min(175, H * 0.25);
        return `
          <rect x="20" y="20" width="${W - 40}" height="${H - 40}" rx="18" fill="none" stroke="${g}" stroke-width="1.8"/>
          <path d="M44 ${H - 54} L44 ${yS} C44 ${yS * 0.48}, ${W * 0.26} 44, ${cx} 44 C${W * 0.74} 44, ${W - 44} ${yS * 0.48}, ${W - 44} ${yS} L${W - 44} ${H - 54} Z"
                fill="${softFill}" stroke="${g}" stroke-width="1.5"/>
          <path d="M54 ${H - 64} L54 ${yS + 5} C54 ${yS * 0.55}, ${W * 0.27} 55, ${cx} 55 C${W * 0.73} 55, ${W - 54} ${yS * 0.55}, ${W - 54} ${yS + 5} L${W - 54} ${H - 64} Z"
                fill="none" stroke="${g}" stroke-width="0.9" stroke-dasharray="3 4"/>
          ${roseCluster(34, 34, accent, false, false)}
          ${roseCluster(W - 34, 34, accent, true, false)}
        `;
      }

      case "gujarati-bandhani": {
        let dots = "";
        for (let x = 28; x <= W - 28; x += 22) {
          dots += `<circle cx="${x}" cy="24" r="3.2" fill="none" stroke="${g}" stroke-width="1.2"/>`;
          dots += `<circle cx="${x}" cy="24" r="1.1" fill="${g}"/>`;
          dots += `<circle cx="${x}" cy="${H - 24}" r="3.2" fill="none" stroke="${g}" stroke-width="1.2"/>`;
          dots += `<circle cx="${x}" cy="${H - 24}" r="1.1" fill="${g}"/>`;
        }
        for (let y = 46; y <= H - 46; y += 22) {
          dots += `<circle cx="24" cy="${y}" r="3.2" fill="none" stroke="${g}" stroke-width="1.2"/>`;
          dots += `<circle cx="${W - 24}" cy="${y}" r="3.2" fill="none" stroke="${g}" stroke-width="1.2"/>`;
        }
        const q1 = 38 + (W - 76) * 0.25;
        const q3 = 38 + (W - 76) * 0.75;
        return `
          <rect x="14" y="14" width="${W - 28}" height="${H - 28}" rx="6" fill="none" stroke="${g}" stroke-width="2"/>
          ${dots}
          <rect x="38" y="38" width="${W - 76}" height="${H - 76}" rx="4" fill="none" stroke="${g}" stroke-width="1.4"/>
          <!-- Auspicious Toran Swags -->
          <path d="M38 42 Q${q1} 82 ${cx} 42 Q${q3} 82 ${W - 38} 42" fill="none" stroke="${g}" stroke-width="2"/>
          <circle cx="${q1}" cy="64" r="5" fill="#2e6f40"/>
          <circle cx="${cx}" cy="44" r="6" fill="${g}"/>
          <circle cx="${q3}" cy="64" r="5" fill="#2e6f40"/>
        `;
      }

      case "mehndi-mandala":
        return `
          <rect x="20" y="20" width="${W - 40}" height="${H - 40}" rx="12" fill="none" stroke="${g}" stroke-width="2.2"/>
          <rect x="32" y="32" width="${W - 64}" height="${H - 64}" rx="8" fill="none" stroke="${g}" stroke-width="1"/>
          <!-- Quarter Henna Mandalas in 4 corners -->
          ${[[20, 20], [W - 20, 20], [20, H - 20], [W - 20, H - 20]].map(([mx, my]) => `
            <circle cx="${mx}" cy="${my}" r="66" fill="none" stroke="${g}" stroke-width="1.2" stroke-dasharray="5 3" opacity="0.85"/>
            <circle cx="${mx}" cy="${my}" r="48" fill="none" stroke="${g}" stroke-width="1.6" opacity="0.85"/>
            <circle cx="${mx}" cy="${my}" r="28" fill="${rgba(accent, 0.16)}" stroke="${g}" stroke-width="1.2"/>
          `).join("")}
        `;

      case "sangeet-stage":
        return `
          <rect x="18" y="18" width="${W - 36}" height="${H - 36}" rx="8" fill="none" stroke="${g}" stroke-width="2"/>
          <!-- Stage Spotlight Beams -->
          <polygon points="${W * 0.22},20 ${cx + 30},${H - 20} ${cx - 70},${H - 20}" fill="${rgba(accent, 0.06)}"/>
          <polygon points="${W * 0.78},20 ${cx + 70},${H - 20} ${cx - 30},${H - 20}" fill="${rgba(accent, 0.06)}"/>
          <!-- Velvet Stage Drapes -->
          <path d="M18 18 L18 175 Q75 128 125 65 Q165 30 220 18 Z" fill="${rgba(accent, 0.18)}" stroke="${g}" stroke-width="1.4"/>
          <path d="M${W - 18} 18 L${W - 18} 175 Q${W - 75} 128 ${W - 125} 65 Q${W - 165} 30 ${W - 220} 18 Z" fill="${rgba(accent, 0.18)}" stroke="${g}" stroke-width="1.4"/>
          <!-- Chandelier -->
          <line x1="${cx}" y1="18" x2="${cx}" y2="48" stroke="${g}" stroke-width="2"/>
          <path d="M${cx - 40} 58 Q${cx} 40 ${cx + 40} 58 Q${cx + 20} 72 ${cx} 74 Q${cx - 20} 72 ${cx - 40} 58 Z" fill="none" stroke="${g}" stroke-width="1.4"/>
          <circle cx="${cx - 35}" cy="60" r="2.5" fill="${g}"/>
          <circle cx="${cx}" cy="65" r="3" fill="${g}"/>
          <circle cx="${cx + 35}" cy="60" r="2.5" fill="${g}"/>
        `;

      case "art-deco-gold":
        return `
          <rect x="22" y="22" width="${W - 44}" height="${H - 44}" fill="none" stroke="${g}" stroke-width="2.2"/>
          <rect x="34" y="34" width="${W - 68}" height="${H - 68}" fill="none" stroke="${g}" stroke-width="1"/>
          <!-- Stepped Art-Deco Corners -->
          <path d="M22 86 L56 86 L56 56 L86 56 L86 22 M${W - 22} 86 L${W - 56} 86 L${W - 56} 56 L${W - 86} 56 L${W - 86} 22
                   M22 ${H - 86} L56 ${H - 86} L56 ${H - 56} L86 ${H - 56} L86 ${H - 22} M${W - 22} ${H - 86} L${W - 56} ${H - 86} L${W - 56} ${H - 56} L${W - 86} ${H - 56} L${W - 86} ${H - 22}"
                fill="none" stroke="${g}" stroke-width="1.8"/>
          <!-- Top Sunburst Lines -->
          <line x1="${cx}" y1="22" x2="${cx - 45}" y2="56" stroke="${g}" stroke-width="0.8" opacity="0.6"/>
          <line x1="${cx}" y1="22" x2="${cx}" y2="60" stroke="${g}" stroke-width="1" opacity="0.7"/>
          <line x1="${cx}" y1="22" x2="${cx + 45}" y2="56" stroke="${g}" stroke-width="0.8" opacity="0.6"/>
        `;

      case "baby-cloud-frame": {
        const flags = [];
        const nFlags = 7;
        for (let i = 0; i < nFlags; i++) {
          const t = (i + 1) / (nFlags + 1);
          const fx = 36 + t * (W - 72);
          const sag = Math.sin(t * Math.PI) * 18;
          flags.push([Math.round(fx), Math.round(42 + sag), i]);
        }
        return `
          <rect x="20" y="20" width="${W - 40}" height="${H - 40}" rx="22" fill="none" stroke="${g}" stroke-width="2"/>
          <rect x="32" y="32" width="${W - 64}" height="${H - 64}" rx="16" fill="none" stroke="${g}" stroke-width="1" stroke-dasharray="5 4"/>
          <!-- Festive Bunting Flags -->
          <path d="M36 42 Q${cx} 78 ${W - 36} 42" fill="none" stroke="${g}" stroke-width="1.2"/>
          ${flags.map(([x, y, idx]) => `
            <polygon points="${x - 12},${y} ${x + 12},${y} ${x},${y + 19}"
                     fill="${idx % 2 === 0 ? rgba(accent, 0.45) : rgba('#ffffff', 0.65)}" stroke="${g}" stroke-width="0.8"/>
          `).join("")}
          <!-- Soft Bottom Clouds -->
          <g fill="${rgba('#ffffff', 0.55)}" stroke="${rgba(accent, 0.35)}" stroke-width="1">
            <circle cx="70" cy="${H - 44}" r="24"/>
            <circle cx="102" cy="${H - 52}" r="28"/>
            <circle cx="136" cy="${H - 42}" r="22"/>
            <circle cx="${W - 136}" cy="${H - 42}" r="22"/>
            <circle cx="${W - 102}" cy="${H - 52}" r="28"/>
            <circle cx="${W - 70}" cy="${H - 44}" r="24"/>
          </g>
        `;
      }

      case "watercolor-wash":
        return `
          <rect x="24" y="24" width="${W - 48}" height="${H - 48}" rx="4" fill="none" stroke="${g}" stroke-width="1.2"/>
          ${roseCluster(30, 30, accent, false, false)}
          ${roseCluster(W - 30, H - 30, accent, true, true)}
        `;

      case "minimal-editorial":
      default:
        return `
          <rect x="28" y="28" width="${W - 56}" height="${H - 56}" rx="2" fill="none" stroke="${g}" stroke-width="1.3"/>
          <rect x="38" y="38" width="${W - 76}" height="${H - 76}" rx="2" fill="none" stroke="${g}" stroke-width="0.6" opacity="0.7"/>
          <line x1="${cx - 40}" y1="62" x2="${cx + 40}" y2="62" stroke="${g}" stroke-width="1.2"/>
          <line x1="${cx - 40}" y1="${H - 62}" x2="${cx + 40}" y2="${H - 62}" stroke="${g}" stroke-width="1.2"/>
        `;
    }
  }

  function buildMotif(motif, accent, textColor, cx = 250, cy = 176) {
    if (!motif || motif === "none") return "";
    const g = accent || "#c89d54";
    const light = adjustHex(g, 45);
    const deep = adjustHex(g, -35);

    const inner = (() => {
      switch (motif) {
        case "bride_groom_royal":
          return `
            <circle cx="0" cy="0" r="46" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.2"/>
            <!-- Groom -->
            <path d="M-24 38 L-20 4 Q-14 -4 -6 4 L-2 38 Z" fill="#f7ebd2" stroke="${g}" stroke-width="1.1"/>
            <circle cx="-13" cy="-8" r="7.5" fill="#e6b89c"/>
            <path d="M-22 -11 Q-13 -22 -4 -11 L-5 -7 L-21 -7 Z" fill="#b91c1c"/>
            <line x1="-13" y1="-18" x2="-13" y2="-26" stroke="${g}" stroke-width="1.8"/>
            <!-- Bride -->
            <path d="M2 38 L7 6 Q14 -2 21 6 L28 38 Z" fill="#b91c1c" stroke="${g}" stroke-width="1.1"/>
            <circle cx="14" cy="-6" r="7" fill="#e6b89c"/>
            <path d="M5 -9 Q14 -19 25 -6 L30 22" fill="none" stroke="${g}" stroke-width="1.8"/>
            <circle cx="14" cy="-11" r="2" fill="${light}"/>
            <!-- Varmala garlands -->
            <path d="M-19 10 Q-13 20 -7 10" fill="none" stroke="#f59e0b" stroke-width="2.4"/>
            <path d="M8 10 Q14 20 20 10" fill="none" stroke="#f59e0b" stroke-width="2.4"/>
          `;

        case "couple_haldi":
          return `
            <circle cx="0" cy="0" r="46" fill="rgba(245,158,11,0.18)" stroke="${g}" stroke-width="1.3"/>
            <path d="M-26 36 L-20 6 Q-13 -2 -6 6 L-2 36 Z" fill="#facc15" stroke="#b45309" stroke-width="1"/>
            <circle cx="-13" cy="-6" r="7" fill="#e0ab8b"/>
            <path d="M2 36 L6 6 Q14 -2 21 6 L27 36 Z" fill="#fb923c" stroke="#b45309" stroke-width="1"/>
            <circle cx="14" cy="-5" r="7" fill="#e0ab8b"/>
            ${marigoldFlower(-30, 26, 7, "#f97316", "#fde047")}
            ${marigoldFlower(30, 26, 7, "#f97316", "#fde047")}
            ${marigoldFlower(0, -36, 6, "#f59e0b", "#fef08a")}
          `;

        case "mehndi_bride":
          return `
            <circle cx="0" cy="0" r="45" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.3"/>
            <path d="M-22 38 L-12 6 Q0 -4 12 6 L22 38 Z" fill="${g}"/>
            <circle cx="0" cy="-10" r="9" fill="#e6b89c"/>
            <path d="M-10 -12 Q0 -25 10 -12" fill="#2d1f18"/>
            <circle cx="0" cy="-17" r="2.5" fill="#fbbf24"/>
            <circle cx="-11" cy="-7" r="3" fill="none" stroke="#fbbf24" stroke-width="1.4"/>
            <circle cx="11" cy="-7" r="3" fill="none" stroke="#fbbf24" stroke-width="1.4"/>
            <path d="M-18 22 Q0 14 18 22" fill="none" stroke="#fde68a" stroke-width="1.5"/>
          `;

        case "dancing_couple":
          return `
            <circle cx="0" cy="0" r="45" fill="${rgba(g, 0.16)}" stroke="${g}" stroke-width="1.3"/>
            <path d="M-26 32 L-14 4 L-4 20 L-10 38 Z" fill="#f7ebd2"/>
            <circle cx="-14" cy="-9" r="6.5" fill="#e0ab8b"/>
            <path d="M2 12 Q14 0 28 32 L4 36 Z" fill="#e11d48" stroke="${g}" stroke-width="1"/>
            <circle cx="12" cy="-7" r="6.5" fill="#e0ab8b"/>
            <path d="M-4 4 Q4 -8 10 2" fill="none" stroke="${g}" stroke-width="2"/>
            <circle cx="-28" cy="-24" r="2.2" fill="${light}"/>
            <circle cx="28" cy="-22" r="2.2" fill="${light}"/>
          `;

        case "reception_couple":
          return `
            <circle cx="0" cy="0" r="45" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.2"/>
            <path d="M-20 38 L-16 2 L-4 2 L-2 38 Z" fill="#1e293b"/>
            <circle cx="-10" cy="-10" r="7" fill="#e0ab8b"/>
            <path d="M2 38 L6 4 Q14 -2 20 4 L28 38 Z" fill="${g}"/>
            <circle cx="13" cy="-8" r="6.5" fill="#e0ab8b"/>
            <path d="M-4 14 L5 14" stroke="${light}" stroke-width="1.6"/>
          `;

        case "kalash_diya":
          return `
            <circle cx="0" cy="0" r="44" fill="${rgba(g, 0.13)}" stroke="${g}" stroke-width="1.2"/>
            <ellipse cx="-14" cy="-10" rx="6" ry="13" transform="rotate(-32 -14 -10)" fill="#2e7d32"/>
            <ellipse cx="14" cy="-10" rx="6" ry="13" transform="rotate(32 14 -10)" fill="#2e7d32"/>
            <ellipse cx="0" cy="-14" rx="6" ry="14" fill="#388e3c"/>
            <circle cx="0" cy="-11" r="9" fill="#8d5524"/>
            <path d="M-12 -2 L12 -2 L18 14 Q18 32 0 34 Q-18 32 -18 14 Z" fill="${g}" stroke="${deep}" stroke-width="1.2"/>
            <circle cx="0" cy="15" r="4" fill="#dc2626"/>
            <path d="M-34 28 Q-25 36 -16 28 Z" fill="${deep}"/>
            <ellipse cx="-25" cy="22" rx="2.5" ry="5" fill="#fbbf24"/>
            <path d="M16 28 Q25 36 34 28 Z" fill="${deep}"/>
            <ellipse cx="25" cy="22" rx="2.5" ry="5" fill="#fbbf24"/>
          `;

        case "ganesh_mandala":
          return `
            <circle cx="0" cy="0" r="42" fill="${rgba(g, 0.10)}" stroke="${g}" stroke-width="1.3"/>
            <circle cx="0" cy="0" r="32" fill="none" stroke="${g}" stroke-width="1" stroke-dasharray="3 3"/>
            ${[0, 45, 90, 135, 180, 225, 270, 315].map((a) => `
              <ellipse cx="0" cy="-22" rx="6" ry="14" transform="rotate(${a})" fill="${rgba(g, 0.25)}" stroke="${g}" stroke-width="1"/>
            `).join("")}
            <circle cx="0" cy="0" r="12" fill="${g}"/>
            <circle cx="0" cy="0" r="5" fill="${light}"/>
          `;

        case "palace_royal":
          return `
            <circle cx="0" cy="-2" r="45" fill="${rgba(g, 0.12)}" stroke="${g}" stroke-width="1.2"/>
            <path d="M-32 28 L-32 4 L-20 4 L-20 -6 Q-12 -22 0 -28 Q12 -22 20 -6 L20 4 L32 4 L32 28 Z"
                  fill="${rgba(g, 0.28)}" stroke="${g}" stroke-width="1.4"/>
            <path d="M-8 28 L-8 10 Q0 2 8 10 L8 28 Z" fill="${g}"/>
            <circle cx="0" cy="-31" r="2.4" fill="${light}"/>
            <circle cx="-26" cy="-16" r="1.8" fill="${light}"/>
            <circle cx="26" cy="-16" r="1.8" fill="${light}"/>
          `;

        case "rings_floral":
          return `
            <circle cx="0" cy="0" r="42" fill="${rgba(g, 0.12)}" stroke="${g}" stroke-width="1.2"/>
            <circle cx="-11" cy="4" r="17" fill="none" stroke="${g}" stroke-width="3.2"/>
            <circle cx="11" cy="4" r="17" fill="none" stroke="${light}" stroke-width="3.2"/>
            <polygon points="-11,-22 -4,-13 -11,-10 -18,-13" fill="#e0f2fe" stroke="${g}" stroke-width="1"/>
          `;

        case "marigold_urli":
          return `
            <circle cx="0" cy="0" r="44" fill="rgba(245,158,11,0.16)" stroke="${g}" stroke-width="1.2"/>
            <path d="M-28 8 Q0 42 28 8 Z" fill="${g}" stroke="${deep}" stroke-width="1.3"/>
            <ellipse cx="0" cy="8" rx="28" ry="7" fill="${light}" stroke="${deep}" stroke-width="1"/>
            ${marigoldFlower(-12, 2, 7, "#f97316", "#fde047")}
            ${marigoldFlower(12, 2, 7, "#f59e0b", "#fef08a")}
            ${marigoldFlower(0, -4, 8, "#ea580c", "#fde047")}
          `;

        case "dholak_mehndi":
          return `
            <circle cx="0" cy="0" r="43" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.2"/>
            <ellipse cx="0" cy="6" rx="24" ry="13" fill="${g}" stroke="${deep}" stroke-width="1.3"/>
            <ellipse cx="-24" cy="6" rx="5" ry="13" fill="#fef3c7" stroke="${deep}" stroke-width="1.2"/>
            <ellipse cx="24" cy="6" rx="5" ry="13" fill="#fef3c7" stroke="${deep}" stroke-width="1.2"/>
            <path d="M-18 -4 L-6 18 L6 -6 L18 18" fill="none" stroke="#fef3c7" stroke-width="1.4"/>
            <circle cx="0" cy="-22" r="6" fill="none" stroke="${g}" stroke-width="1.5"/>
          `;

        case "music_stage":
          return `
            <circle cx="0" cy="0" r="43" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.2"/>
            <path d="M-10 22 L-10 -16 L14 -22 L14 14" fill="none" stroke="${g}" stroke-width="2.6"/>
            <ellipse cx="-16" cy="22" rx="8" ry="6" fill="${g}"/>
            <ellipse cx="8" cy="14" rx="8" ry="6" fill="${g}"/>
            <circle cx="-26" cy="-16" r="2.2" fill="${light}"/>
            <circle cx="26" cy="-12" r="2.2" fill="${light}"/>
          `;

        case "dj_turntable":
          return `
            <circle cx="0" cy="0" r="43" fill="${rgba(g, 0.16)}" stroke="${g}" stroke-width="1.2"/>
            <circle cx="-6" cy="2" r="22" fill="#1e1b4b" stroke="${g}" stroke-width="2"/>
            <circle cx="-6" cy="2" r="12" fill="none" stroke="${light}" stroke-width="0.9"/>
            <circle cx="-6" cy="2" r="4.5" fill="${g}"/>
            <line x1="20" y1="-16" x2="10" y2="12" stroke="${light}" stroke-width="2.4" stroke-linecap="round"/>
            <circle cx="20" cy="-16" r="4" fill="${g}"/>
          `;

        case "baby_cradle":
          return `
            <circle cx="0" cy="-2" r="45" fill="${rgba(g, 0.13)}" stroke="${g}" stroke-width="1.2"/>
            <line x1="-26" y1="-26" x2="26" y2="-26" stroke="${g}" stroke-width="2.5"/>
            <line x1="-24" y1="-26" x2="-30" y2="28" stroke="${g}" stroke-width="2"/>
            <line x1="24" y1="-26" x2="30" y2="28" stroke="${g}" stroke-width="2"/>
            <line x1="-14" y1="-26" x2="-16" y2="6" stroke="${g}" stroke-width="1.2"/>
            <line x1="14" y1="-26" x2="16" y2="6" stroke="${g}" stroke-width="1.2"/>
            <path d="M-20 6 Q0 32 20 6 Z" fill="${light}" stroke="${g}" stroke-width="1.5"/>
            <circle cx="0" cy="-12" r="4" fill="#fbbf24"/>
          `;

        case "cute_animals":
          return `
            <circle cx="0" cy="0" r="44" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.2"/>
            <ellipse cx="0" cy="14" rx="18" ry="14" fill="#cbd5e1" stroke="#64748b" stroke-width="1.2"/>
            <circle cx="-12" cy="-2" r="12" fill="#cbd5e1" stroke="#64748b" stroke-width="1.2"/>
            <ellipse cx="-2" cy="-1" rx="8" ry="10" fill="#f1f5f9" stroke="#64748b" stroke-width="1"/>
            <path d="M-22 2 Q-30 12 -22 18" fill="none" stroke="#64748b" stroke-width="3" stroke-linecap="round"/>
            <circle cx="-16" cy="-4" r="1.8" fill="#1e293b"/>
            <line x1="18" y1="6" x2="22" y2="-16" stroke="${g}" stroke-width="1"/>
            <circle cx="22" cy="-24" r="9" fill="#f9a8d4" stroke="${g}" stroke-width="1"/>
          `;

        case "baby_footprints":
          return `
            <circle cx="0" cy="0" r="42" fill="${rgba(g, 0.13)}" stroke="${g}" stroke-width="1.2"/>
            <ellipse cx="-11" cy="6" rx="7" ry="13" transform="rotate(-12 -11 6)" fill="${g}"/>
            <circle cx="-16" cy="-12" r="2.2" fill="${g}"/>
            <circle cx="-11" cy="-13" r="2" fill="${g}"/>
            <circle cx="-6" cy="-11" r="1.8" fill="${g}"/>
            <ellipse cx="11" cy="2" rx="7" ry="13" transform="rotate(12 11 2)" fill="${g}"/>
            <circle cx="6" cy="-15" r="1.8" fill="${g}"/>
            <circle cx="11" cy="-17" r="2" fill="${g}"/>
            <circle cx="16" cy="-16" r="2.2" fill="${g}"/>
          `;

        case "birthday_cake":
          return `
            <circle cx="0" cy="-2" r="43" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.2"/>
            <rect x="-24" y="8" width="48" height="18" rx="4" fill="${g}"/>
            <rect x="-16" y="-8" width="32" height="16" rx="4" fill="${light}"/>
            <line x1="-7" y1="-8" x2="-7" y2="-20" stroke="${deep}" stroke-width="2.5"/>
            <line x1="7" y1="-8" x2="7" y2="-20" stroke="${deep}" stroke-width="2.5"/>
            <ellipse cx="-7" cy="-24" rx="2.5" ry="4.5" fill="#fbbf24"/>
            <ellipse cx="7" cy="-24" rx="2.5" ry="4.5" fill="#fbbf24"/>
          `;

        case "wedding_car":
          return `
            <circle cx="0" cy="-2" r="44" fill="${rgba(g, 0.14)}" stroke="${g}" stroke-width="1.2"/>
            <path d="M-28 14 L-22 -4 L-10 -14 L12 -14 L22 -2 L28 14 Z" fill="${g}" stroke="${deep}" stroke-width="1.3"/>
            <rect x="-10" y="-10" width="20" height="8" rx="2" fill="#fef3c7"/>
            <circle cx="-16" cy="16" r="7" fill="#1f2937" stroke="${light}" stroke-width="2"/>
            <circle cx="16" cy="16" r="7" fill="#1f2937" stroke="${light}" stroke-width="2"/>
            ${marigoldFlower(-8, 6, 5, "#f97316", "#fde047")}
            ${marigoldFlower(8, 6, 5, "#f97316", "#fde047")}
          `;

        case "housewarming_door":
          return `
            <circle cx="0" cy="0" r="43" fill="${rgba(g, 0.13)}" stroke="${g}" stroke-width="1.2"/>
            <path d="M-18 28 L-18 -8 Q0 -28 18 -8 L18 28 Z" fill="${rgba(g, 0.25)}" stroke="${g}" stroke-width="2"/>
            <line x1="0" y1="-16" x2="0" y2="28" stroke="${g}" stroke-width="1.2"/>
            <path d="M-16 -6 Q0 4 16 -6" fill="none" stroke="#16a34a" stroke-width="2.5"/>
            <circle cx="-26" cy="24" r="4" fill="#fbbf24"/>
            <circle cx="26" cy="24" r="4" fill="#fbbf24"/>
          `;

        case "champagne_floral":
          return `
            <circle cx="0" cy="0" r="42" fill="${rgba(g, 0.13)}" stroke="${g}" stroke-width="1.2"/>
            <path d="M-18 -14 L-6 -14 L-10 6 L-14 6 Z" fill="${light}" stroke="${g}" stroke-width="1.3"/>
            <line x1="-12" y1="6" x2="-12" y2="24" stroke="${g}" stroke-width="1.6"/>
            <line x1="-18" y1="24" x2="-6" y2="24" stroke="${g}" stroke-width="1.6"/>
            <path d="M6 -14 L18 -14 L14 6 L10 6 Z" fill="${light}" stroke="${g}" stroke-width="1.3"/>
            <line x1="12" y1="6" x2="12" y2="24" stroke="${g}" stroke-width="1.6"/>
            <line x1="6" y1="24" x2="18" y2="24" stroke="${g}" stroke-width="1.6"/>
            <circle cx="0" cy="-22" r="2.2" fill="${g}"/>
          `;

        case "lotus_blossom":
          return `
            <circle cx="0" cy="0" r="42" fill="${rgba(g, 0.12)}" stroke="${g}" stroke-width="1.2"/>
            <ellipse cx="0" cy="0" rx="8" ry="24" fill="${light}" stroke="${g}" stroke-width="1.2"/>
            <ellipse cx="-10" cy="4" rx="7" ry="20" transform="rotate(-26 -10 4)" fill="${rgba(g, 0.65)}" stroke="${g}" stroke-width="1.1"/>
            <ellipse cx="10" cy="4" rx="7" ry="20" transform="rotate(26 10 4)" fill="${rgba(g, 0.65)}" stroke="${g}" stroke-width="1.1"/>
            <ellipse cx="-18" cy="10" rx="6" ry="15" transform="rotate(-48 -18 10)" fill="${rgba(g, 0.45)}" stroke="${g}" stroke-width="1"/>
            <ellipse cx="18" cy="10" rx="6" ry="15" transform="rotate(48 18 10)" fill="${rgba(g, 0.45)}" stroke="${g}" stroke-width="1"/>
          `;

        case "calendar_crest":
        case "floral_bouquet":
        default:
          return `
            <circle cx="0" cy="0" r="42" fill="${rgba(g, 0.13)}" stroke="${g}" stroke-width="1.2"/>
            <circle cx="0" cy="0" r="32" fill="none" stroke="${g}" stroke-width="1" stroke-dasharray="4 3"/>
            <path d="M0 -14 C6 -22, 18 -14, 10 -2 L0 12 L-10 -2 C-18 -14, -6 -22, 0 -14 Z" fill="${g}"/>
            ${marigoldFlower(-24, 18, 6, light, "#fff")}
            ${marigoldFlower(24, 18, 6, light, "#fff")}
          `;
      }
    })();

    return `<g transform="translate(${cx}, ${cy})">${inner}</g>`;
  }

  let uidCounter = 0;

  /**
   * Build the full SVG backdrop + ornamental frame + motif string.
   */
  function buildCardSVG(cfg) {
    uidCounter += 1;
    const uid = `inv${uidCounter}`;
    const bg1 = cfg.background_color || cfg.theme_color || "#faf6ee";
    const bg2 = cfg.secondary_color || adjustHex(bg1, isDark(bg1) ? -18 : -14);
    const accent = cfg.accent_color || "#c89d54";
    const textCol = cfg.text_color || "#3d2f1c";
    const goldLight = adjustHex(accent, 42);
    const goldDeep = adjustHex(accent, -30);

    const textureSvg = buildTextureLayer(cfg.texture_style || "silk", bg1, accent, uid, 500, 700);
    const frameSvg = buildLayoutFrame(cfg.layout_style || "mughal-arch", accent, bg1, `gold-${uid}`, 500, 700);
    const motifSvg = cfg.hide_motif ? "" : buildMotif(cfg.motif_key || "ganesh_mandala", accent, textCol, 250, 176);

    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 700" width="100%" height="100%" preserveAspectRatio="xMidYMid slice">
      <defs>
        <linearGradient id="bg-${uid}" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="${bg1}"/>
          <stop offset="100%" stop-color="${bg2}"/>
        </linearGradient>
        <linearGradient id="gold-${uid}" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="${goldLight}"/>
          <stop offset="50%" stop-color="${accent}"/>
          <stop offset="100%" stop-color="${goldDeep}"/>
        </linearGradient>
      </defs>
      <rect width="500" height="700" fill="url(#bg-${uid})"/>
      ${textureSvg}
      ${frameSvg}
      ${motifSvg}
    </svg>`;
  }

  /**
   * Build explicit-pixel SVG backdrop & decorative frame for Fabric.js studio canvas at any dimensions.
   */
  function buildStudioFrameSVG(cfg, targetW, targetH) {
    uidCounter += 1;
    const uid = `stf${uidCounter}`;
    const W = Math.max(120, Math.round(targetW || 500));
    const H = Math.max(120, Math.round(targetH || 700));
    const bg1 = cfg.background_color || cfg.theme_color || "#faf6ee";
    const bg2 = cfg.secondary_color || adjustHex(bg1, isDark(bg1) ? -18 : -14);
    const accent = cfg.accent_color || "#c89d54";
    const goldLight = adjustHex(accent, 42);
    const goldDeep = adjustHex(accent, -30);

    const textureSvg = buildTextureLayer(cfg.texture_style || "silk", bg1, accent, uid, W, H);
    const frameSvg = buildLayoutFrame(cfg.layout_style || "mughal-arch", accent, bg1, `gold-${uid}`, W, H);

    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">
      <defs>
        <linearGradient id="gold-${uid}" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="${goldLight}"/>
          <stop offset="50%" stop-color="${accent}"/>
          <stop offset="100%" stop-color="${goldDeep}"/>
        </linearGradient>
      </defs>
      ${textureSvg}
      ${frameSvg}
    </svg>`;
  }

  /**
   * Build standalone explicit-pixel SVG for the center illustration motif (editable layer).
   */
  function buildMotifSVG(cfg) {
    if (!cfg || !cfg.motif_key || cfg.motif_key === "none") return "";
    const accent = cfg.accent_color || "#c89d54";
    const textCol = cfg.text_color || "#3d2f1c";
    const body = buildMotif(cfg.motif_key, accent, textCol, 60, 60);
    if (!body) return "";
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" width="120" height="120">${body}</svg>`;
  }

  /**
   * Build structural border/arch frame SVG (without corner florals/garlands baked in),
   * so decorative elements can live on independent movable/resizable Canva layers.
   */
  function buildStudioBorderOnlySVG(cfg, targetW, targetH) {
    const layout = cfg.layout_style || "mughal-arch";
    if (!["floral-wreath", "pastel-scallop", "watercolor-wash", "marigold-toran"].includes(layout)) {
      return buildStudioFrameSVG(cfg, targetW, targetH);
    }
    uidCounter += 1;
    const uid = `stb${uidCounter}`;
    const W = Math.max(120, Math.round(targetW || 500));
    const H = Math.max(120, Math.round(targetH || 700));
    const bg1 = cfg.background_color || cfg.theme_color || "#faf6ee";
    const accent = cfg.accent_color || "#c89d54";
    const goldLight = adjustHex(accent, 42);
    const goldDeep = adjustHex(accent, -30);
    const g = `url(#gold-${uid})`;
    const dark = isDark(bg1);
    const softFill = dark ? "rgba(255,255,255,0.03)" : "rgba(255,255,255,0.28)";
    const cx = W / 2;

    const textureSvg = buildTextureLayer(cfg.texture_style || "silk", bg1, accent, uid, W, H);
    let borderInner = "";
    if (layout === "floral-wreath") {
      borderInner = `
        <rect x="22" y="22" width="${W - 44}" height="${H - 44}" rx="6" fill="none" stroke="${g}" stroke-width="1.8"/>
        <rect x="34" y="34" width="${W - 68}" height="${H - 68}" rx="4" fill="none" stroke="${g}" stroke-width="0.9"/>
        <polygon points="56,34 ${W - 56},34 ${W - 34},56 ${W - 34},${H - 56} ${W - 56},${H - 34} 56,${H - 34} 34,${H - 56} 34,56"
                 fill="none" stroke="${g}" stroke-width="1.2" opacity="0.65"/>
      `;
    } else if (layout === "pastel-scallop") {
      const yS = Math.min(175, H * 0.25);
      borderInner = `
        <rect x="20" y="20" width="${W - 40}" height="${H - 40}" rx="18" fill="none" stroke="${g}" stroke-width="1.8"/>
        <path d="M44 ${H - 54} L44 ${yS} C44 ${yS * 0.48}, ${W * 0.26} 44, ${cx} 44 C${W * 0.74} 44, ${W - 44} ${yS * 0.48}, ${W - 44} ${yS} L${W - 44} ${H - 54} Z"
              fill="${softFill}" stroke="${g}" stroke-width="1.5"/>
        <path d="M54 ${H - 64} L54 ${yS + 5} C54 ${yS * 0.55}, ${W * 0.27} 55, ${cx} 55 C${W * 0.73} 55, ${W - 54} ${yS * 0.55}, ${W - 54} ${yS + 5} L${W - 54} ${H - 64} Z"
              fill="none" stroke="${g}" stroke-width="0.9" stroke-dasharray="3 4"/>
      `;
    } else if (layout === "marigold-toran") {
      borderInner = `
        <rect x="20" y="20" width="${W - 40}" height="${H - 40}" rx="10" fill="none" stroke="${g}" stroke-width="2.2"/>
        <rect x="30" y="30" width="${W - 60}" height="${H - 60}" rx="6" fill="none" stroke="${g}" stroke-width="0.9"/>
      `;
    } else {
      borderInner = `<rect x="24" y="24" width="${W - 48}" height="${H - 48}" rx="4" fill="none" stroke="${g}" stroke-width="1.2"/>`;
    }

    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">
      <defs>
        <linearGradient id="gold-${uid}" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="${goldLight}"/>
          <stop offset="50%" stop-color="${accent}"/>
          <stop offset="100%" stop-color="${goldDeep}"/>
        </linearGradient>
      </defs>
      ${textureSvg}
      ${borderInner}
    </svg>`;
  }

  /**
   * Build independent, movable decorative element SVGs (corner roses, marigold garlands, corner filigree)
   * so users can move, resize, rotate, or delete decorations individually in Canva Studio.
   */
  function buildStudioDecorLayers(cfg, targetW, targetH) {
    const W = Math.max(120, Math.round(targetW || 500));
    const H = Math.max(120, Math.round(targetH || 700));
    const layout = cfg.layout_style || "mughal-arch";
    const accent = cfg.accent_color || "#c89d54";
    const layers = [];

    const makeRoseSvg = (flipX, flipY) => {
      const inner = roseCluster(flipX ? 74 : 6, flipY ? 74 : 6, accent, flipX, flipY);
      return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80" width="80" height="80">${inner}</svg>`;
    };

    if (layout === "floral-wreath") {
      layers.push(
        { name: "Top-Left Floral", left: 56, top: 56, svg: makeRoseSvg(false, false) },
        { name: "Top-Right Floral", left: W - 56, top: 56, svg: makeRoseSvg(true, false) },
        { name: "Bottom-Left Floral", left: 56, top: H - 56, svg: makeRoseSvg(false, true) },
        { name: "Bottom-Right Floral", left: W - 56, top: H - 56, svg: makeRoseSvg(true, true) }
      );
    } else if (layout === "pastel-scallop") {
      layers.push(
        { name: "Top-Left Floral", left: 60, top: 60, svg: makeRoseSvg(false, false) },
        { name: "Top-Right Floral", left: W - 60, top: 60, svg: makeRoseSvg(true, false) }
      );
    } else if (layout === "watercolor-wash") {
      layers.push(
        { name: "Top-Left Floral", left: 58, top: 58, svg: makeRoseSvg(false, false) },
        { name: "Bottom-Right Floral", left: W - 58, top: H - 58, svg: makeRoseSvg(true, true) }
      );
    } else if (layout === "marigold-toran") {
      const count = Math.max(9, Math.round((W - 80) / 35) | 1);
      const garlandPts = [];
      for (let i = 0; i < count; i++) {
        const t = i / (count - 1);
        const gx = 20 + t * (W - 80);
        const sag = Math.sin(t * Math.PI) * 26;
        garlandPts.push([Math.round(gx), Math.round(16 + sag)]);
      }
      const gSvg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W - 40} 92" width="${W - 40}" height="92">
        ${garlandPts.map(([gx, gy]) => `<ellipse cx="${gx}" cy="${gy + 12}" rx="6" ry="14" fill="#2e6f40" opacity="0.88"/>`).join("")}
        ${garlandPts.map(([gx, gy], i) => marigoldFlower(gx, gy, i % 2 === 0 ? 12 : 10, i % 2 === 0 ? "#f97316" : "#f59e0b", "#fde047")).join("")}
      </svg>`;
      const flowerCorner = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 60" width="60" height="60">${marigoldFlower(30, 30, 14, "#f97316", "#fde047")}</svg>`;
      layers.push(
        { name: "Marigold Garland", left: W / 2, top: 66, svg: gSvg },
        { name: "Bottom-Left Marigold", left: 48, top: H - 48, svg: flowerCorner },
        { name: "Bottom-Right Marigold", left: W - 48, top: H - 48, svg: flowerCorner }
      );
    } else {
      // Subtle movable corner floral accents for royal/classic wedding templates
      const cornerSvg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 54 54" width="54" height="54">
        <path d="M6 48 L6 12 Q6 6 12 6 L48 6" fill="none" stroke="${accent}" stroke-width="2" opacity="0.85"/>
        <circle cx="14" cy="14" r="4" fill="${accent}" opacity="0.8"/>
      </svg>`;
      const cornerSvgR = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 54 54" width="54" height="54">
        <g transform="translate(54,0) scale(-1,1)">
          <path d="M6 48 L6 12 Q6 6 12 6 L48 6" fill="none" stroke="${accent}" stroke-width="2" opacity="0.85"/>
          <circle cx="14" cy="14" r="4" fill="${accent}" opacity="0.8"/>
        </g>
      </svg>`;
      layers.push(
        { name: "Top-Left Ornament", left: 48, top: 48, svg: cornerSvg },
        { name: "Top-Right Ornament", left: W - 48, top: 48, svg: cornerSvgR }
      );
    }
    return layers;
  }

  /**
   * Render thumbnail cards in Marketplace Gallery & Home page.
   */
  function renderGalleryCards(root) {
    const scope = root || document;
    scope.querySelectorAll("[data-card-art]").forEach((el) => {
      if (el.dataset.rendered === "1") return;
      try {
        const cfg = JSON.parse(el.dataset.cardArt);
        el.innerHTML = buildCardSVG(cfg);
        el.dataset.rendered = "1";
      } catch (e) {
        console.warn("InviteoraArtwork render error:", e);
      }
    });
  }

  /**
   * Render a crisp 1500x2100 PNG/JPEG Data URL onto an offscreen HTML5 Canvas
   * combining the SVG artwork, optional user photo, and all customized text layers.
   */
  async function exportHighResDataURL(state, mimeType) {
    await document.fonts.ready;
    const W = 1500;
    const H = 2100;
    const scale = 3; // 500x700 -> 1500x2100

    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");

    // 1. Draw SVG background + frame + motif
    const svgString = buildCardSVG({
      background_color: state.background_color,
      secondary_color: state.secondary_color,
      accent_color: state.accent_color,
      text_color: state.text_color,
      layout_style: state.layout_style,
      motif_key: state.motif_key,
      texture_style: state.texture_style,
      hide_motif: Boolean(state.photo_src && !state.keep_motif_with_photo) || state.hide_motif,
    });

    const svgBlob = new Blob([svgString], { type: "image/svg+xml;charset=utf-8" });
    const svgUrl = URL.createObjectURL(svgBlob);
    await new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        ctx.drawImage(img, 0, 0, W, H);
        URL.revokeObjectURL(svgUrl);
        resolve();
      };
      img.onerror = (err) => {
        URL.revokeObjectURL(svgUrl);
        reject(err);
      };
      img.src = svgUrl;
    });

    // 2. Draw user photo if present
    if (state.photo_src) {
      await new Promise((resolve) => {
        const pImg = new Image();
        pImg.crossOrigin = "anonymous";
        pImg.onload = () => {
          const size = (state.photo_size || 105) * scale;
          const pos = (state.offsets && state.offsets.photo) || { x: 0, y: 0 };
          const cx = (250 + pos.x) * scale;
          const cy = (182 + pos.y) * scale;
          const shape = state.photo_shape || "circle";

          ctx.save();
          ctx.beginPath();
          if (shape === "circle") {
            ctx.arc(cx, cy, size / 2, 0, Math.PI * 2);
          } else if (shape === "arch") {
            const x0 = cx - size / 2;
            const y0 = cy - size / 2;
            ctx.moveTo(x0, y0 + size);
            ctx.lineTo(x0, y0 + size * 0.45);
            ctx.arc(cx, y0 + size * 0.45, size / 2, Math.PI, 0, false);
            ctx.lineTo(x0 + size, y0 + size);
            ctx.closePath();
          } else if (shape === "rounded") {
            const r = 18 * scale;
            const x0 = cx - size / 2;
            const y0 = cy - size / 2;
            ctx.roundRect(x0, y0, size, size, r);
          } else {
            ctx.rect(cx - size / 2, cy - size / 2, size, size);
          }
          ctx.clip();

          // Cover-fit crop
          const aspect = pImg.width / pImg.height;
          let dw = size;
          let dh = size;
          if (aspect > 1) { dw = size * aspect; } else { dh = size / aspect; }
          ctx.drawImage(pImg, cx - dw / 2, cy - dh / 2, dw, dh);
          ctx.restore();

          // Gold frame around photo
          ctx.save();
          ctx.strokeStyle = state.accent_color || "#c89d54";
          ctx.lineWidth = 4 * scale * 0.5;
          ctx.beginPath();
          if (shape === "circle") {
            ctx.arc(cx, cy, size / 2, 0, Math.PI * 2);
          } else if (shape === "arch") {
            const x0 = cx - size / 2;
            const y0 = cy - size / 2;
            ctx.moveTo(x0, y0 + size);
            ctx.lineTo(x0, y0 + size * 0.45);
            ctx.arc(cx, y0 + size * 0.45, size / 2, Math.PI, 0, false);
            ctx.lineTo(x0 + size, y0 + size);
            ctx.closePath();
          } else if (shape === "rounded") {
            ctx.roundRect(cx - size / 2, cy - size / 2, size, size, 18 * scale);
          } else {
            ctx.rect(cx - size / 2, cy - size / 2, size, size);
          }
          ctx.stroke();
          ctx.restore();
          resolve();
        };
        pImg.onerror = () => resolve();
        pImg.src = state.photo_src;
      });
    }

    // Helper for wrapped centered text
    function drawWrapped(text, x, y, maxWidth, lineHeight, fontSpec, color, align) {
      if (!text) return y;
      ctx.save();
      ctx.font = fontSpec;
      ctx.fillStyle = color;
      ctx.textAlign = align || "center";
      ctx.textBaseline = "middle";
      const paragraphs = String(text).split(/\r?\n/);
      let curY = y;
      paragraphs.forEach((para) => {
        const words = para.split(" ");
        let line = "";
        for (let i = 0; i < words.length; i++) {
          const test = line ? `${line} ${words[i]}` : words[i];
          if (ctx.measureText(test).width > maxWidth && line) {
            ctx.fillText(line, x, curY);
            line = words[i];
            curY += lineHeight;
          } else {
            line = test;
          }
        }
        if (line) {
          ctx.fillText(line, x, curY);
          curY += lineHeight;
        }
      });
      ctx.restore();
      return curY;
    }

    const txtCol = state.text_color || "#3d2f1c";
    const accCol = state.accent_color || "#c89d54";
    const bodyFont = state.font_family || "DM Sans";
    const headFont = state.heading_font || "Playfair Display";
    const scriptFont = state.script_font || "Great Vibes";
    const headScale = (state.heading_size || 38) / 38;
    const bodyScale = (state.body_size || 13) / 13;
    const offsets = state.offsets || {};
    const pt = (key, defX, defY) => {
      const o = offsets[key] || { x: 0, y: 0 };
      return { x: (defX + (o.x || 0)) * scale, y: (defY + (o.y || 0)) * scale };
    };

    // 3. Draw every text layer
    const pBless = pt("top_blessing", 250, 108);
    drawWrapped(
      (state.top_blessing || "").toUpperCase(),
      pBless.x, pBless.y, 350 * scale, 16 * scale,
      `700 ${Math.round(10.5 * bodyScale * scale)}px "${bodyFont}", sans-serif`,
      accCol
    );

    const pInvite = pt("invite_line", 250, 262);
    drawWrapped(
      state.invite_line || "",
      pInvite.x, pInvite.y, 360 * scale, 18 * scale,
      `italic 500 ${Math.round(14.5 * bodyScale * scale)}px "${scriptFont}", Georgia, serif`,
      txtCol
    );

    const pHost = pt("host_names", 250, 324);
    drawWrapped(
      state.host_names || "",
      pHost.x, pHost.y, 370 * scale, Math.round(42 * headScale * scale),
      `600 ${Math.round(36 * headScale * scale)}px "${headFont}", serif`,
      txtCol
    );

    // Ornamental divider
    const pDiv = pt("divider", 250, 378);
    drawWrapped("✦  ❧  ✦", pDiv.x, pDiv.y, 300 * scale, 18 * scale, `${14 * scale}px Georgia, serif`, accCol);

    const pDate = pt("event_date", 250, 416);
    drawWrapped(
      state.event_date || "",
      pDate.x, pDate.y, 360 * scale, 22 * scale,
      `700 ${Math.round(16 * bodyScale * scale)}px "${headFont}", serif`,
      accCol
    );

    const pTime = pt("event_time", 250, 446);
    drawWrapped(
      state.event_time || "",
      pTime.x, pTime.y, 350 * scale, 18 * scale,
      `600 ${Math.round(12.5 * bodyScale * scale)}px "${bodyFont}", sans-serif`,
      txtCol
    );

    const pVenue = pt("venue", 250, 484);
    drawWrapped(
      state.venue || "",
      pVenue.x, pVenue.y, 355 * scale, 19 * scale,
      `500 ${Math.round(13 * bodyScale * scale)}px "${bodyFont}", sans-serif`,
      txtCol
    );

    const pMsg = pt("message", 250, 536);
    drawWrapped(
      state.message || "",
      pMsg.x, pMsg.y, 345 * scale, 18 * scale,
      `italic 400 ${Math.round(12.5 * bodyScale * scale)}px "${bodyFont}", Georgia, serif`,
      txtCol
    );

    const pRsvp = pt("rsvp_text", 250, 594);
    drawWrapped(
      (state.rsvp_text || "").toUpperCase(),
      pRsvp.x, pRsvp.y, 350 * scale, 15 * scale,
      `700 ${Math.round(9.5 * bodyScale * scale)}px "${bodyFont}", sans-serif`,
      accCol
    );

    return canvas.toDataURL(mimeType || "image/png", 0.96);
  }

  global.InviteoraArtwork = {
    buildCardSVG,
    buildStudioFrameSVG,
    buildStudioBorderOnlySVG,
    buildStudioDecorLayers,
    buildMotifSVG,
    renderGalleryCards,
    exportHighResDataURL,
    isDark,
  };

  document.addEventListener("DOMContentLoaded", () => renderGalleryCards(document));
})(window);
