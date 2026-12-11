import io
import math
import os
import random
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from PIL import Image, ImageDraw, ImageFont


def get_ffmpeg_exe():
    """Return path to ffmpeg executable via PATH or imageio-ffmpeg."""
    env_path = os.environ.get("FFMPEG_BINARY", "").strip()
    if env_path and os.path.exists(env_path):
        return env_path
    which = shutil.which("ffmpeg")
    if which:
        return which
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    raise RuntimeError("FFmpeg binary not found. Install imageio-ffmpeg or add ffmpeg to PATH.")


def _hex_to_rgb(hex_color, fallback=(74, 14, 23)):
    if not isinstance(hex_color, str):
        return fallback
    clean = hex_color.strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return fallback
    try:
        return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
    except ValueError:
        return fallback


def _lerp_color(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def _find_font(font_family="", font_weight="normal", size=36, text=""):
    size = max(10, int(round(size)))
    fam_l = (font_family or "").lower()
    is_bold = str(font_weight).lower() in {"bold", "700", "800", "600"}
    has_indic = any(("\u0900" <= ch <= "\u097f") or ("\u0a80" <= ch <= "\u0aff") for ch in (text or ""))
    candidates = []
    if has_indic or "gujarati" in fam_l or "devanagari" in fam_l or "hind" in fam_l or "yatra" in fam_l or "rozha" in fam_l or "kalam" in fam_l:
        if any("\u0a80" <= ch <= "\u0aff" for ch in (text or "")) or "gujarati" in fam_l:
            candidates.extend(["C:\\Windows\\Fonts\\shruti.ttf", "C:\\Windows\\Fonts\\shrutib.ttf"])
        candidates.extend([
            "C:\\Windows\\Fonts\\Nirmala.ttc",
            "C:\\Windows\\Fonts\\NirmalaB.ttf" if is_bold else "C:\\Windows\\Fonts\\Nirmala.ttf",
            "C:\\Windows\\Fonts\\mangal.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansGujarati-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        ])
    if fam_l and ("italic" in fam_l):
        candidates.extend(["C:\\Windows\\Fonts\\georgiai.ttf", "C:\\Windows\\Fonts\\timesi.ttf"])
    if "script" in fam_l or "vibes" in fam_l or "brush" in fam_l or "caveat" in fam_l:
        candidates.extend(["C:\\Windows\\Fonts\\segoesc.ttf", "C:\\Windows\\Fonts\\georgiai.ttf"])
    if "playfair" in fam_l or "cinzel" in fam_l or "cormorant" in fam_l or "georgia" in fam_l or "serif" in fam_l:
        if is_bold:
            candidates.extend(["C:\\Windows\\Fonts\\georgiab.ttf", "C:\\Windows\\Fonts\\timesbd.ttf"])
        candidates.extend(["C:\\Windows\\Fonts\\georgia.ttf", "C:\\Windows\\Fonts\\times.ttf"])
    if is_bold:
        candidates.extend(["C:\\Windows\\Fonts\\arialbd.ttf", "C:\\Windows\\Fonts\\calibrib.ttf"])
    candidates.extend([
        "C:\\Windows\\Fonts\\arial.ttf",
        "C:\\Windows\\Fonts\\calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ])
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _resolve_media_path(url_or_path):
    if not url_or_path or not isinstance(url_or_path, str):
        return None
    u = url_or_path.strip()
    if not u or u.startswith("data:") or u.startswith("http://") or u.startswith("https://"):
        return None
    media_url = str(settings.MEDIA_URL or "/media/").lstrip("/")
    norm = u.lstrip("/")
    if media_url and norm.startswith(media_url):
        rel = norm[len(media_url):]
    else:
        rel = norm
    candidate = os.path.join(str(settings.MEDIA_ROOT), rel.replace("/", os.sep))
    if os.path.isfile(candidate):
        return candidate
    static_url = str(settings.STATIC_URL or "/static/").lstrip("/")
    if static_url and norm.startswith(static_url):
        rel_s = norm[len(static_url):]
        for sdir in getattr(settings, "STATICFILES_DIRS", []):
            cand_s = os.path.join(str(sdir), rel_s.replace("/", os.sep))
            if os.path.isfile(cand_s):
                return cand_s
    return None


def _draw_gradient_bg(w, h, c1, c2, motion="none", progress=0.0):
    img = Image.new("RGB", (w, h), c1)
    draw = ImageDraw.Draw(img)
    shift = 0.0
    if motion == "shimmer":
        shift = math.sin(progress * math.pi * 2) * 0.12
    steps = min(120, max(32, h // 12))
    for i in range(steps):
        t = (i / max(1, steps - 1)) + shift
        col = _lerp_color(c1, c2, max(0.0, min(1.0, t)))
        y0 = int(i * h / steps)
        y1 = int((i + 1) * h / steps) + 1
        draw.rectangle([0, y0, w, y1], fill=col)
    return img


def _ease_out_cubic(t):
    t = max(0.0, min(1.0, t))
    return 1.0 - pow(1.0 - t, 3)


def _ease_out_bounce(t):
    x = max(0.0, min(1.0, t))
    n1 = 7.5625
    d1 = 2.75
    if x < 1.0 / d1:
        return n1 * x * x
    if x < 2.0 / d1:
        x -= 1.5 / d1
        return n1 * x * x + 0.75
    if x < 2.5 / d1:
        x -= 2.25 / d1
        return n1 * x * x + 0.9375
    x -= 2.625 / d1
    return n1 * x * x + 0.984375


def _build_mask_alpha(mask_shape, w, h):
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    if mask_shape == "circle":
        s = min(w, h)
        left, top = (w - s) // 2, (h - s) // 2
        md.ellipse([left, top, left + s, top + s], fill=255)
    elif mask_shape == "oval":
        md.ellipse([0, 0, w, h], fill=255)
    elif mask_shape == "rounded":
        md.rounded_rectangle([0, 0, w, h], radius=max(8, int(min(w, h) * 0.14)), fill=255)
    elif mask_shape == "arch":
        md.rectangle([0, int(h * 0.35), w, h], fill=255)
        md.ellipse([0, 0, w, int(h * 0.70)], fill=255)
    elif mask_shape == "heart":
        pts = []
        for deg in range(0, 360, 5):
            ang = math.radians(deg)
            hx = 16 * (math.sin(ang) ** 3)
            hy = -(13 * math.cos(ang) - 5 * math.cos(2 * ang) - 2 * math.cos(3 * ang) - math.cos(4 * ang))
            px = (hx + 16) / 32.0 * w
            py = (hy + 15) / 30.0 * h
            pts.append((px, py))
        md.polygon(pts, fill=255)
    else:
        md.rectangle([0, 0, w, h], fill=255)
    return mask


def _draw_particles(overlay_draw, w, h, effect_type, time_sec, speed=1.0, intensity=1.0, accent_rgb=(212, 175, 55)):
    if not effect_type or effect_type == "none":
        return
    count = max(10, int(24 * max(0.3, min(2.0, intensity))))
    spd = max(0.2, min(3.0, speed))
    rng = random.Random(42)

    if effect_type == "animated_frames":
        pad = int(min(w, h) * 0.04)
        pulse = 0.65 + 0.35 * math.sin(time_sec * 2.5 * spd)
        col = (*accent_rgb, int(200 * pulse))
        overlay_draw.rectangle([pad, pad, w - pad, h - pad], outline=col, width=max(3, int(w * 0.005)))
        pad2 = int(pad * 1.45)
        overlay_draw.rectangle([pad2, pad2, w - pad2, h - pad2], outline=(*accent_rgb, int(130 * pulse)), width=2)
        return

    for i in range(count):
        seed_x = rng.random()
        seed_y = rng.random()
        size = rng.uniform(0.6, 1.4)
        phase = rng.uniform(0, 6.28)
        if effect_type in {"floating_flowers", "falling_petals"}:
            y = ((seed_y * h + time_sec * 95 * spd * (0.7 + seed_x * 0.6)) % (h + 60)) - 30
            x = (seed_x * w + math.sin(time_sec * 1.6 * spd + phase) * 34) % w
            r = max(6, int(min(w, h) * 0.015 * size))
            petal_col = (249, 115, 22, 195) if effect_type == "floating_flowers" else (244, 114, 182, 190)
            if i % 3 == 0:
                petal_col = (250, 204, 21, 200)
            overlay_draw.ellipse([x - r, y - r * 0.6, x + r, y + r * 0.6], fill=petal_col)
            if effect_type == "floating_flowers":
                overlay_draw.ellipse([x - r * 0.6, y - r, x + r * 0.6, y + r], fill=petal_col)
        elif effect_type == "golden_particles":
            y = (h - ((seed_y * h + time_sec * 65 * spd) % (h + 40)))
            x = (seed_x * w + math.cos(time_sec * 1.2 * spd + phase) * 24) % w
            alpha = int(120 + 120 * (0.5 + 0.5 * math.sin(time_sec * 3.0 * spd + phase)))
            r = max(2, int(min(w, h) * 0.006 * size))
            overlay_draw.ellipse([x - r, y - r, x + r, y + r], fill=(*accent_rgb, alpha))
        elif effect_type == "confetti":
            y = ((seed_y * h + time_sec * 140 * spd) % (h + 50)) - 25
            x = (seed_x * w + math.sin(time_sec * 2.5 * spd + phase) * 28) % w
            palette = [(239, 68, 68, 210), (245, 158, 11, 210), (16, 185, 129, 210), (59, 130, 246, 210), (236, 72, 153, 210)]
            col = palette[i % len(palette)]
            r = max(4, int(min(w, h) * 0.009 * size))
            overlay_draw.rectangle([x - r, y - r * 0.5, x + r, y + r * 0.5], fill=col)
        elif effect_type == "fireworks":
            burst_cycle = (time_sec * spd + i * 0.37) % 2.2
            cx = (0.18 + (i % 5) * 0.16) * w
            cy = (0.2 + ((i * 3) % 4) * 0.14) * h
            radius = burst_cycle * min(w, h) * 0.12
            alpha = max(0, int(230 * (1.0 - burst_cycle / 2.2)))
            for k in range(8):
                ang = k * (math.pi / 4)
                px = cx + math.cos(ang) * radius
                py = cy + math.sin(ang) * radius
                r = max(2, int(min(w, h) * 0.005))
                overlay_draw.ellipse([px - r, py - r, px + r, py + r], fill=(*accent_rgb, alpha))


def extract_video_thumbnail_bytes(video_path, duration=0.0, max_side=640):
    """Extract a crisp PNG thumbnail from a video file using FFmpeg + Pillow."""
    if not video_path or not os.path.isfile(video_path):
        return None
    ffmpeg = get_ffmpeg_exe()
    seek_candidates = []
    if duration and duration > 1.2:
        seek_candidates.append(round(min(duration * 0.18, 2.5), 2))
    seek_candidates.append(0.0)
    for seek_sec in seek_candidates:
        try:
            cmd = [ffmpeg, "-y"]
            if seek_sec > 0:
                cmd.extend(["-ss", str(seek_sec)])
            cmd.extend(["-i", video_path, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "pipe:1"])
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
            if proc.returncode == 0 and proc.stdout and len(proc.stdout) > 64:
                with Image.open(io.BytesIO(proc.stdout)) as im:
                    im = im.convert("RGB")
                    im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                    out = io.BytesIO()
                    im.save(out, format="PNG", optimize=True)
                    return out.getvalue()
        except Exception:
            continue
    return None


def _extract_video_frames_for_bg(video_path, w, h, fps, max_dur, out_dir, bg_fit="cover"):
    """Pre-extract scaled JPEG frames for a scene's video background so Pillow can composite layers over it."""
    if not video_path or not os.path.isfile(video_path):
        return []
    os.makedirs(out_dir, exist_ok=True)
    try:
        ffmpeg = get_ffmpeg_exe()
        if bg_fit == "fill":
            vf = f"scale={w}:{h},setsar=1"
        elif bg_fit == "contain":
            vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
        else:
            vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
        pattern = os.path.join(out_dir, "bg_%05d.jpg")
        cmd = [
            ffmpeg, "-y", "-stream_loop", "-1", "-i", video_path,
            "-t", f"{max(0.5, float(max_dur)):.3f}",
            "-r", str(fps), "-vf", vf, "-q:v", "4", pattern,
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
        if proc.returncode == 0:
            files = sorted(
                os.path.join(out_dir, fn)
                for fn in os.listdir(out_dir)
                if fn.startswith("bg_") and fn.endswith(".jpg")
            )
            return files
    except Exception:
        pass
    return []


def _render_scene_frame(scene, w, h, local_time, ref_w=1080, ref_h=1920, bg_video_frames=None, fps=15):
    dur = max(0.5, float(scene.get("duration") or 4.0))
    progress = max(0.0, min(1.0, local_time / dur))
    c1 = _hex_to_rgb(scene.get("background_color"), (74, 14, 23))
    c2 = _hex_to_rgb(scene.get("background_secondary_color"), (31, 5, 10))
    bg_type = scene.get("background_type") or "gradient"
    bg_fit = scene.get("background_fit") or "cover"
    bg_transparent = bool(scene.get("background_transparent"))
    motion = scene.get("background_motion") or "none"

    if bg_transparent:
        base = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    elif bg_type == "color":
        base = Image.new("RGBA", (w, h), (*c1, 255))
    else:
        base = _draw_gradient_bg(w, h, c1, c2, motion, progress).convert("RGBA")

    if bg_type == "video" and bg_video_frames:
        try:
            idx = int(local_time * max(1, fps)) % len(bg_video_frames)
            with Image.open(bg_video_frames[idx]) as vf_img:
                base = vf_img.convert("RGBA")
        except Exception:
            pass
    elif bg_type == "image" and _resolve_media_path(scene.get("background_url")):
        try:
            src_img = Image.open(_resolve_media_path(scene.get("background_url"))).convert("RGBA")
            zoom = 1.0
            if motion == "ken_burns_in":
                zoom = 1.0 + 0.10 * progress
            elif motion == "ken_burns_out":
                zoom = 1.10 - 0.10 * progress
            if bg_fit == "fill":
                nw, nh = max(4, int(w * zoom)), max(4, int(h * zoom))
            elif bg_fit == "contain":
                scale = min(w / max(1, src_img.width), h / max(1, src_img.height)) * zoom
                nw, nh = max(4, int(src_img.width * scale)), max(4, int(src_img.height * scale))
            else:
                scale = max(w / max(1, src_img.width), h / max(1, src_img.height)) * zoom
                nw, nh = max(4, int(src_img.width * scale)), max(4, int(src_img.height * scale))
            resized = src_img.resize((nw, nh), Image.Resampling.LANCZOS)
            paste_x = (w - nw) // 2
            paste_y = (h - nh) // 2
            layer_bg = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            layer_bg.paste(resized, (paste_x, paste_y), resized)
            base = Image.alpha_composite(base, layer_bg)
        except Exception:
            pass

    canvas_rgba = base
    sx = w / max(1, ref_w)
    sy = h / max(1, ref_h)
    su = min(sx, sy)

    elements = scene.get("elements") or scene.get("elements_json") or []
    for el in elements:
        if el.get("visible") is False:
            continue
        start_t = float(el.get("startTime", 0.0) or 0.0)
        end_t = float(el.get("endTime", dur) if el.get("endTime") is not None else dur)
        if local_time < start_t or local_time > end_t:
            continue

        anim = el.get("animation") or {}
        anim_type = anim.get("type") or "none"
        anim_dur = max(0.15, float(anim.get("duration") or 0.8) / max(0.2, float(anim.get("speed") or 1.0)))
        rel_t = local_time - start_t
        rem_t = end_t - local_time

        alpha = float(el.get("opacity", 1.0) if el.get("opacity") is not None else 1.0)
        scale_mul = 1.0
        dx, dy = 0.0, 0.0
        reveal_frac = 1.0

        if anim_type == "fade_in":
            alpha *= _ease_out_cubic(rel_t / anim_dur)
        elif anim_type == "fade_out":
            alpha *= _ease_out_cubic(rem_t / anim_dur)
        elif anim_type == "fade_in_out":
            alpha *= min(_ease_out_cubic(rel_t / anim_dur), _ease_out_cubic(rem_t / anim_dur))
        elif anim_type == "zoom_in":
            p = _ease_out_cubic(rel_t / anim_dur)
            scale_mul = 0.65 + 0.35 * p
            alpha *= p
        elif anim_type == "zoom_out":
            p = _ease_out_cubic(rel_t / anim_dur)
            scale_mul = 1.35 - 0.35 * p
            alpha *= p
        elif anim_type == "slide_left":
            p = _ease_out_cubic(rel_t / anim_dur)
            dx = (1.0 - p) * (w * 0.25)
            alpha *= p
        elif anim_type == "slide_right":
            p = _ease_out_cubic(rel_t / anim_dur)
            dx = -(1.0 - p) * (w * 0.25)
            alpha *= p
        elif anim_type == "slide_up":
            p = _ease_out_cubic(rel_t / anim_dur)
            dy = (1.0 - p) * (h * 0.14)
            alpha *= p
        elif anim_type == "slide_down":
            p = _ease_out_cubic(rel_t / anim_dur)
            dy = -(1.0 - p) * (h * 0.14)
            alpha *= p
        elif anim_type == "bounce":
            p = _ease_out_bounce(rel_t / anim_dur)
            scale_mul = 0.72 + 0.28 * p
            dy = -(1.0 - p) * (h * 0.06)
            alpha *= min(1.0, (rel_t / anim_dur) * 2.5)
        elif anim_type == "rotate":
            p = _ease_out_cubic(rel_t / anim_dur)
            alpha *= p
        elif anim_type == "text_reveal":
            reveal_frac = _ease_out_cubic(rel_t / anim_dur)
            alpha *= min(1.0, reveal_frac * 1.4)

        alpha = max(0.0, min(1.0, alpha))
        if alpha <= 0.01:
            continue

        cx = float(el.get("x", ref_w / 2)) * sx + dx
        cy = float(el.get("y", ref_h / 2)) * sy + dy
        ew = max(12, float(el.get("width", 300)) * su * scale_mul)
        eh = max(12, float(el.get("height", 100)) * su * scale_mul)
        el_type = el.get("type") or "text"

        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ldraw = ImageDraw.Draw(layer)

        if el_type == "text":
            text_val = str(el.get("text") or "")
            if anim_type == "text_reveal" and reveal_frac < 1.0:
                vis_chars = max(1, int(len(text_val) * reveal_frac))
                text_val = text_val[:vis_chars]
            font_size = max(12, int(round(float(el.get("fontSize") or 48) * su * scale_mul)))
            font_fam = el.get("fontFamily", "")
            if (el.get("fontStyle") or "").lower() == "italic":
                font_fam = f"{font_fam} italic"
            font = _find_font(font_fam, el.get("fontWeight", "normal"), font_size, text=text_val)
            rgb = _hex_to_rgb(el.get("color"), (255, 248, 235))
            rgba = (*rgb, int(255 * alpha))
            lines = text_val.splitlines() or [text_val]
            line_h = font_size * float(el.get("lineHeight") or 1.2)
            total_h = line_h * len(lines)
            y_cur = cy - total_h / 2
            for ln in lines:
                bbox = ldraw.textbbox((0, 0), ln, font=font)
                tw = bbox[2] - bbox[0]
                align = el.get("textAlign") or "center"
                if align == "left":
                    tx = cx - ew / 2
                elif align == "right":
                    tx = cx + ew / 2 - tw
                else:
                    tx = cx - tw / 2
                ldraw.text((tx, y_cur), ln, font=font, fill=rgba)
                y_cur += line_h
        elif el_type in {"image", "animated_element", "sticker"}:
            img_path = _resolve_media_path(el.get("src") or el.get("url") or "")
            if img_path:
                try:
                    sub = Image.open(img_path).convert("RGBA")
                    crop_zoom = max(1.0, float(el.get("cropZoom") or 1.0))
                    crop_x = max(0.0, min(1.0, float(el.get("cropX") if el.get("cropX") is not None else 0.5)))
                    crop_y = max(0.0, min(1.0, float(el.get("cropY") if el.get("cropY") is not None else 0.5)))
                    if crop_zoom > 1.01:
                        cw = max(2, int(sub.width / crop_zoom))
                        ch = max(2, int(sub.height / crop_zoom))
                        cx0 = max(0, min(sub.width - cw, int((sub.width - cw) * crop_x)))
                        cy0 = max(0, min(sub.height - ch, int((sub.height - ch) * crop_y)))
                        sub = sub.crop((cx0, cy0, cx0 + cw, cy0 + ch))
                    tw_px, th_px = max(4, int(ew)), max(4, int(eh))
                    sub = sub.resize((tw_px, th_px), Image.Resampling.LANCZOS)
                    mask_shape = el.get("maskShape") or "none"
                    if mask_shape and mask_shape != "none":
                        m = _build_mask_alpha(mask_shape, tw_px, th_px)
                        r, g, b, a = sub.split()
                        from PIL import ImageChops
                        a = ImageChops.multiply(a, m)
                        sub = Image.merge("RGBA", (r, g, b, a))
                    if alpha < 1.0:
                        r, g, b, a = sub.split()
                        a = a.point(lambda px: int(px * alpha))
                        sub = Image.merge("RGBA", (r, g, b, a))
                    layer.paste(sub, (int(cx - ew / 2), int(cy - eh / 2)), sub)
                except Exception:
                    pass
            else:
                rgb = _hex_to_rgb(el.get("color") or el.get("fill"), (212, 175, 55))
                ldraw.ellipse(
                    [cx - ew / 2, cy - eh / 2, cx + ew / 2, cy + eh / 2],
                    fill=(*rgb, int(200 * alpha)),
                )
        elif el_type in {"shape", "frame"}:
            rgb = _hex_to_rgb(el.get("fill") or el.get("color"), (212, 175, 55))
            stroke_rgb = _hex_to_rgb(el.get("stroke") or el.get("color"), (212, 175, 55))
            shape_kind = el.get("shape") or "rect"
            box = [cx - ew / 2, cy - eh / 2, cx + ew / 2, cy + eh / 2]
            if shape_kind == "circle":
                ldraw.ellipse(box, fill=(*rgb, int(190 * alpha)), outline=(*stroke_rgb, int(255 * alpha)), width=3)
            elif el_type == "frame":
                ldraw.rectangle(box, outline=(*stroke_rgb, int(235 * alpha)), width=max(3, int(4 * su)))
            else:
                ldraw.rectangle(box, fill=(*rgb, int(185 * alpha)), outline=(*stroke_rgb, int(230 * alpha)), width=2)

        canvas_rgba = Image.alpha_composite(canvas_rgba, layer)

    # Particle / animated frame overlay
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    _draw_particles(
        odraw,
        w,
        h,
        scene.get("effect_type") or "none",
        local_time,
        speed=float(scene.get("effect_speed") or 1.0),
        intensity=float(scene.get("effect_intensity") or 1.0),
        accent_rgb=_hex_to_rgb(scene.get("accent_color"), (212, 175, 55)),
    )
    canvas_rgba = Image.alpha_composite(canvas_rgba, overlay)
    return canvas_rgba.convert("RGB")


def _build_audio_filter_args(audio_tracks, total_duration):
    """Build FFmpeg input and filter_complex arguments for multi-track trimmed/faded audio."""
    inputs = []
    filters = []
    mix_labels = []

    for idx, tr in enumerate(audio_tracks or []):
        if tr.get("muted"):
            continue
        vol = max(0.0, min(2.0, float(tr.get("volume", 1.0) or 0.0)))
        if vol <= 0.01:
            continue
        path = _resolve_media_path(tr.get("url") or tr.get("audio_url") or "")
        if not path:
            continue

        in_idx = (len(inputs) // 2) + 1  # input 0 is video stream
        inputs.extend(["-i", path])

        trim_start = max(0.0, float(tr.get("trimStart", 0.0) or 0.0))
        trim_end = float(tr.get("trimEnd", 0.0) or 0.0)
        start_time = max(0.0, float(tr.get("startTime", 0.0) or 0.0))
        fade_in = max(0.0, float(tr.get("fadeIn", 0.0) or 0.0))
        fade_out = max(0.0, float(tr.get("fadeOut", 0.0) or 0.0))

        clip_dur = max(0.2, (trim_end - trim_start) if trim_end > trim_start else (total_duration - start_time))
        clip_dur = min(clip_dur, max(0.2, total_duration - start_time))

        chain = [f"[{in_idx}:a]atrim=start={trim_start:.3f}:end={trim_start + clip_dur:.3f},asetpts=PTS-STARTPTS"]
        chain.append(f"volume={vol:.3f}")
        if fade_in > 0.05:
            fi = min(fade_in, clip_dur * 0.45)
            chain.append(f"afade=t=in:st=0:d={fi:.3f}")
        if fade_out > 0.05:
            fo = min(fade_out, clip_dur * 0.45)
            st_out = max(0.0, clip_dur - fo)
            chain.append(f"afade=t=out:st={st_out:.3f}:d={fo:.3f}")
        delay_ms = int(round(start_time * 1000))
        if delay_ms > 0:
            chain.append(f"adelay={delay_ms}|{delay_ms}")
        out_lbl = f"[a{idx}]"
        filters.append(",".join(chain) + out_lbl)
        mix_labels.append(out_lbl)

    if not inputs:
        return [], [], None

    if len(mix_labels) == 1:
        filters.append(f"{mix_labels[0]}apad=whole_dur={total_duration:.3f}[aout]")
    else:
        filters.append(
            "".join(mix_labels)
            + f"amix=inputs={len(mix_labels)}:duration=longest:dropout_transition=0,apad=whole_dur={total_duration:.3f}[aout]"
        )
    return inputs, ["-filter_complex", ";".join(filters)], "[aout]"


def encode_frames_to_mp4(frames_dir, fps, out_mp4_path, total_duration, audio_tracks=None):
    """Encode frame_%05d.jpg sequence + mixed audio tracks into a playable H.264/AAC MP4."""
    ffmpeg = get_ffmpeg_exe()
    pattern = os.path.join(frames_dir, "frame_%05d.jpg")
    audio_inputs, filter_args, audio_map = _build_audio_filter_args(audio_tracks or [], total_duration)

    cmd = [
        ffmpeg,
        "-y",
        "-framerate",
        str(fps),
        "-i",
        pattern,
        *audio_inputs,
        *filter_args,
        "-map",
        "0:v:0",
    ]
    if audio_map:
        cmd.extend(["-map", audio_map, "-c:a", "aac", "-b:a", "192k", "-shortest"])
    else:
        cmd.extend(["-an"])

    cmd.extend([
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-t",
        f"{total_duration:.3f}",
        out_mp4_path,
    ])

    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=180)
    if proc.returncode != 0 or not os.path.exists(out_mp4_path) or os.path.getsize(out_mp4_path) < 512:
        raise RuntimeError(f"FFmpeg encode failed: {proc.stderr[-600:]}")
    return out_mp4_path


def render_scenes_to_mp4(scenes, width, height, out_mp4_path, out_thumb_path=None, audio_tracks=None, fps=15, ref_w=1080, ref_h=1920):
    """Render scenes purely server-side with Pillow + FFmpeg into a real playable MP4 and PNG thumbnail."""
    if not scenes:
        scenes = [{
            "name": "Scene 1",
            "duration": 4.0,
            "background_type": "gradient",
            "background_color": "#4a0e17",
            "background_secondary_color": "#1f050a",
            "effect_type": "golden_particles",
            "elements": [],
        }]

    total_duration = sum(max(0.5, float(s.get("duration") or 4.0)) for s in scenes)
    total_frames = max(1, int(round(total_duration * fps)))

    # Precompute scene time spans
    spans = []
    cursor = 0.0
    for sc in scenes:
        d = max(0.5, float(sc.get("duration") or 4.0))
        spans.append((cursor, cursor + d, sc))
        cursor += d

    with tempfile.TemporaryDirectory() as tmpdir:
        scene_bg_frames = {}
        for idx, (_st, _en, sc) in enumerate(spans):
            if (sc.get("background_type") or "") == "video":
                vpath = _resolve_media_path(sc.get("background_url"))
                if vpath:
                    frames_list = _extract_video_frames_for_bg(
                        vpath,
                        width,
                        height,
                        fps,
                        max(0.5, float(sc.get("duration") or 4.0)),
                        os.path.join(tmpdir, f"sc_bg_{idx}"),
                        bg_fit=sc.get("background_fit") or "cover",
                    )
                    if frames_list:
                        scene_bg_frames[idx] = frames_list

        thumb_frame_idx = max(1, min(total_frames, int(total_frames * 0.16)))
        for f_idx in range(1, total_frames + 1):
            t = (f_idx - 1) / fps
            cur_span = spans[-1]
            cur_i = len(spans) - 1
            for idx, sp in enumerate(spans):
                if t < sp[1]:
                    cur_span = sp
                    cur_i = idx
                    break

            start_t, end_t, sc = cur_span
            local_t = max(0.0, t - start_t)
            frame_img = _render_scene_frame(
                sc,
                width,
                height,
                local_t,
                ref_w=ref_w,
                ref_h=ref_h,
                bg_video_frames=scene_bg_frames.get(cur_i),
                fps=fps,
            )

            # Apply scene transition blend at start of scenes > 0
            trans = sc.get("transition_type") or "fade"
            trans_dur = min(1.2, max(0.0, float(sc.get("transition_duration") or 0.5)))
            if cur_i > 0 and trans != "none" and trans_dur > 0.05 and local_t < trans_dur:
                prev_start, prev_end, prev_sc = spans[cur_i - 1]
                prev_img = _render_scene_frame(
                    prev_sc,
                    width,
                    height,
                    max(0.0, prev_end - prev_start),
                    ref_w=ref_w,
                    ref_h=ref_h,
                    bg_video_frames=scene_bg_frames.get(cur_i - 1),
                    fps=fps,
                )
                alpha = _ease_out_cubic(local_t / trans_dur)
                if trans == "slide_left":
                    offset = int(width * (1.0 - alpha))
                    comp = prev_img.copy()
                    comp.paste(frame_img, (offset, 0))
                    frame_img = comp
                elif trans == "slide_right":
                    offset = -int(width * (1.0 - alpha))
                    comp = prev_img.copy()
                    comp.paste(frame_img, (offset, 0))
                    frame_img = comp
                else:
                    frame_img = Image.blend(prev_img, frame_img, alpha)

            frame_path = os.path.join(tmpdir, f"frame_{f_idx:05d}.jpg")
            frame_img.save(frame_path, format="JPEG", quality=88)
            if out_thumb_path and f_idx == thumb_frame_idx:
                frame_img.save(out_thumb_path, format="PNG")

        encode_frames_to_mp4(tmpdir, fps, out_mp4_path, total_duration, audio_tracks=audio_tracks)
    return out_mp4_path


def generate_synthesized_music_wav(mood="wedding", duration=15.0):
    """Synthesize a clean, pleasant instrumental WAV track for seeded background music."""
    sample_rate = 22050
    total_samples = int(sample_rate * duration)
    scales = {
        "wedding": [261.63, 293.66, 329.63, 392.00, 440.00, 523.25],  # C major pentatonic warm
        "haldi": [293.66, 329.63, 369.99, 440.00, 493.88, 587.33],    # D major bright
        "mehndi": [246.94, 293.66, 329.63, 369.99, 440.00, 493.88],   # B minor folk
        "sangeet": [261.63, 311.13, 349.23, 392.00, 466.16, 523.25],  # C minor energetic
        "celebration": [329.63, 392.00, 440.00, 493.88, 587.33, 659.25],
        "instrumental": [220.00, 261.63, 329.63, 392.00, 440.00],
        "ambient": [196.00, 246.94, 293.66, 392.00, 440.00],
    }
    notes = scales.get(mood, scales["wedding"])
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        note_len = 0.65 if mood != "sangeet" else 0.42
        for i in range(total_samples):
            t = i / sample_rate
            step = int(t / note_len)
            freq = notes[(step * 2 + (step // 4)) % len(notes)]
            pad_freq = notes[0] * 0.5
            local_t = t - step * note_len
            env = math.exp(-local_t * 3.2) * min(1.0, local_t / 0.03)
            global_fade = min(1.0, t / 0.8) * min(1.0, max(0.0, (duration - t) / 1.0))
            val = (
                0.35 * math.sin(2 * math.pi * freq * t) * env
                + 0.14 * math.sin(2 * math.pi * (freq * 1.5) * t) * env
                + 0.18 * math.sin(2 * math.pi * pad_freq * t)
            ) * global_fade
            sample = max(-32767, min(32767, int(val * 24000)))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def generate_sample_video_clip_mp4(kind="golden_bokeh", width=540, height=960, duration=5.0, fps=15):
    """Generate a real MP4 motion clip for seeded VideoAsset stock video items."""
    scenes = [{
        "name": kind,
        "duration": duration,
        "background_type": "gradient",
        "background_color": "#3d0a12" if kind == "royal_velvet" else ("#7c2d12" if kind == "marigold_glow" else "#141028"),
        "background_secondary_color": "#1a0308" if kind == "royal_velvet" else ("#451a03" if kind == "marigold_glow" else "#090614"),
        "background_motion": "shimmer",
        "effect_type": "floating_flowers" if kind == "marigold_glow" else ("confetti" if kind == "party_confetti" else "golden_particles"),
        "effect_speed": 1.1,
        "effect_intensity": 1.4,
        "accent_color": "#f59e0b" if kind == "marigold_glow" else "#f3d28f",
        "elements": [],
    }]
    with tempfile.TemporaryDirectory() as tmpdir:
        out_mp4 = os.path.join(tmpdir, f"{kind}.mp4")
        out_thumb = os.path.join(tmpdir, f"{kind}.png")
        render_scenes_to_mp4(scenes, width, height, out_mp4, out_thumb_path=out_thumb, fps=fps, ref_w=width, ref_h=height)
        with open(out_mp4, "rb") as f1, open(out_thumb, "rb") as f2:
            return f1.read(), f2.read()


def probe_video_metadata(mp4_path):
    """Inspect an MP4 file using FFmpeg to verify video/audio streams and duration."""
    ffmpeg = get_ffmpeg_exe()
    proc = subprocess.run([ffmpeg, "-i", mp4_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
    info = proc.stderr or ""
    return {
        "has_video": "Video:" in info,
        "has_audio": "Audio:" in info,
        "has_h264": "h264" in info.lower(),
        "raw": info,
    }


def render_video_template_preview(video_template):
    """Generate and attach real MP4 preview_video and PNG thumbnail for a VideoTemplate."""
    scenes_data = []
    for sc in video_template.scenes.all().order_by("order", "id"):
        scenes_data.append({
            "name": sc.name,
            "duration": sc.duration,
            "background_type": sc.background_type,
            "background_color": sc.background_color,
            "background_secondary_color": sc.background_secondary_color,
            "background_url": sc.background_url or (sc.background_asset.file.url if sc.background_asset and sc.background_asset.file else ""),
            "background_motion": sc.background_motion,
            "transition_type": sc.transition_type,
            "transition_duration": sc.transition_duration,
            "effect_type": sc.effect_type,
            "effect_speed": sc.effect_speed,
            "effect_intensity": sc.effect_intensity,
            "accent_color": video_template.accent_color,
            "elements": sc.elements_json or [],
        })
    if not scenes_data:
        ef = video_template.editable_fields or {}
        scenes_data = [{
            "name": "Intro",
            "duration": max(2.0, float(video_template.duration or 8.0)),
            "background_type": "gradient",
            "background_color": video_template.theme_color,
            "background_secondary_color": "#16080a",
            "effect_type": (video_template.animation_settings or {}).get("effect_type", "golden_particles"),
            "accent_color": video_template.accent_color,
            "elements": [
                {
                    "type": "text",
                    "text": ef.get("host_names") or video_template.title,
                    "x": video_template.width / 2,
                    "y": video_template.height * 0.45,
                    "width": video_template.width * 0.8,
                    "height": 140,
                    "fontSize": 64 if video_template.aspect_ratio != "16:9" else 72,
                    "fontFamily": "Playfair Display",
                    "fontWeight": "700",
                    "color": video_template.text_color,
                    "animation": {"type": "fade_in", "duration": 0.9, "speed": 1.0},
                },
                {
                    "type": "text",
                    "text": ef.get("event_date") or "Save The Date",
                    "x": video_template.width / 2,
                    "y": video_template.height * 0.62,
                    "width": video_template.width * 0.75,
                    "height": 80,
                    "fontSize": 34,
                    "fontFamily": "DM Sans",
                    "fontWeight": "600",
                    "color": video_template.accent_color,
                    "animation": {"type": "slide_up", "duration": 0.9, "speed": 1.0},
                },
            ],
        }]

    total_dur = sum(max(0.5, float(s["duration"])) for s in scenes_data)
    audio_tracks = []
    if video_template.default_music and video_template.default_music.audio_file:
        audio_tracks.append({
            "url": video_template.default_music.audio_file.url,
            "startTime": 0.0,
            "trimStart": 0.0,
            "trimEnd": total_dur,
            "volume": 0.75,
            "fadeIn": 0.6,
            "fadeOut": 1.0,
        })

    # Preview resolution: 540px short side for crisp, fast-loading MP4 previews
    pw, ph = (540, 960) if video_template.aspect_ratio == "9:16" else (
        (960, 540) if video_template.aspect_ratio == "16:9" else (540, 540)
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        mp4_path = os.path.join(tmpdir, f"{video_template.slug}.mp4")
        thumb_path = os.path.join(tmpdir, f"{video_template.slug}.png")
        render_scenes_to_mp4(
            scenes_data,
            pw,
            ph,
            mp4_path,
            out_thumb_path=thumb_path,
            audio_tracks=audio_tracks,
            fps=12,
            ref_w=video_template.width,
            ref_h=video_template.height,
        )
        with open(mp4_path, "rb") as vf:
            video_template.preview_video.save(f"{video_template.slug}_preview.mp4", ContentFile(vf.read()), save=False)
        if not video_template.thumbnail and os.path.exists(thumb_path):
            with open(thumb_path, "rb") as tf:
                video_template.thumbnail.save(f"{video_template.slug}_thumb.png", ContentFile(tf.read()), save=False)
        video_template.duration = round(total_dur, 2)
        video_template.save()
    return video_template
