from dataclasses import dataclass
import hashlib
import io
import json
import os
import posixpath
import re
import tempfile
import uuid
import zipfile

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils.text import slugify
from PIL import Image, ImageOps

from .api_views import _sanitize_svg
from .category_detector import (
    CategoryDetectionResult,
    detect_template_category,
    ensure_supported_categories,
    humanize_template_title,
)
from .models import (
    Category,
    DesignTemplate,
    InvitationTemplate,
    VideoAudio,
    VideoScene,
    VideoTemplate,
    resolve_video_dimensions,
)
from .ocr_service import (
    _infer_universal_region_role,
    detect_image_text_regions,
)
from .template_builder import (
    build_editable_design_json_for_template,
    build_raster_template_design_json,
    deduplicate_canvas_objects,
    is_single_image_canvas,
    parse_svg_to_editable_design_json,
    validate_template_composition,
)
from .video_renderer import (
    extract_video_thumbnail_bytes,
    render_video_template_preview,
)
from .video_views import (
    ALLOWED_AUDIO_EXTS,
    ALLOWED_IMAGE_EXTS,
    ALLOWED_VIDEO_EXTS,
    _infer_asset_aspect,
    _probe_media_dimensions,
    _probe_media_duration,
)

SUPPORTED_ARCHIVE_EXTS = {".zip", ".json"}
ALL_SUPPORTED_EXTS = ALLOWED_IMAGE_EXTS | ALLOWED_VIDEO_EXTS | ALLOWED_AUDIO_EXTS | SUPPORTED_ARCHIVE_EXTS

CATEGORY_STYLE_PRESETS = {
    "wedding": {
        "theme_color": "#580c16",
        "secondary_color": "#240409",
        "accent_color": "#e5be73",
        "text_color": "#fff8eb",
        "effect": "golden_particles",
        "top_blessing": "|| SHRI GANESHAYA NAMAH ||",
        "host_names": "Aarav & Ananya",
        "event_date": "Sunday, 18 February 2027 · 7:00 PM",
        "venue": "Rambagh Royal Courtyard, Jaipur",
    },
    "engagement": {
        "theme_color": "#1e1b4b",
        "secondary_color": "#0f0d29",
        "accent_color": "#f3d28f",
        "text_color": "#ffffff",
        "effect": "golden_particles",
        "top_blessing": "ENGAGEMENT CEREMONY",
        "host_names": "Rohan & Meera",
        "event_date": "Saturday, 12 December 2026 · 6:30 PM",
        "venue": "Taj Skyline Ballroom, Mumbai",
    },
    "birthday": {
        "theme_color": "#3b0764",
        "secondary_color": "#1e0438",
        "accent_color": "#fbbf24",
        "text_color": "#fdf4ff",
        "effect": "confetti",
        "top_blessing": "YOU ARE INVITED TO CELEBRATE",
        "host_names": "Aadhya's Birthday Bash",
        "event_date": "Saturday, 24 October 2026 · 6:00 PM",
        "venue": "The Crystal Garden Terrace",
    },
    "baby-shower": {
        "theme_color": "#701a45",
        "secondary_color": "#3b0a22",
        "accent_color": "#fbcfe8",
        "text_color": "#fff1f2",
        "effect": "floating_flowers",
        "top_blessing": "A SWEET LITTLE BLESSING",
        "host_names": "Baby Shower Celebration",
        "event_date": "Sunday, 15 November 2026 · 4:00 PM",
        "venue": "Rosewood Garden Pavilion",
    },
    "anniversary": {
        "theme_color": "#4c0519",
        "secondary_color": "#25030c",
        "accent_color": "#f5d08a",
        "text_color": "#fffbeb",
        "effect": "golden_particles",
        "top_blessing": "CELEBRATING YEARS OF LOVE",
        "host_names": "25th Anniversary Gala",
        "event_date": "Friday, 20 November 2026 · 7:30 PM",
        "venue": "The Heritage Ballroom",
    },
    "save-the-date": {
        "theme_color": "#292524",
        "secondary_color": "#141110",
        "accent_color": "#e5be73",
        "text_color": "#fafaf9",
        "effect": "golden_particles",
        "top_blessing": "SAVE THE DATE",
        "host_names": "Kabir & Tara",
        "event_date": "18 February 2027",
        "venue": "Formal Invitation To Follow",
    },
    "housewarming": {
        "theme_color": "#064e3b",
        "secondary_color": "#022c22",
        "accent_color": "#fcd34d",
        "text_color": "#ecfdf5",
        "effect": "floating_flowers",
        "top_blessing": "GRIHA PRAVESH & BLESSINGS",
        "host_names": "Welcome To Our New Home",
        "event_date": "Sunday, 6 December 2026 · 10:30 AM",
        "venue": "Villa 24, Lotus Enclave",
    },
    "festival": {
        "theme_color": "#7c2d12",
        "secondary_color": "#3f1407",
        "accent_color": "#fde047",
        "text_color": "#fffbeb",
        "effect": "fireworks",
        "top_blessing": "WARM FESTIVE GREETINGS",
        "host_names": "Festival Celebration",
        "event_date": "Join Us For Lights & Joy",
        "venue": "Grand Courtyard Celebration",
    },
    "business-invitation": {
        "theme_color": "#0f172a",
        "secondary_color": "#020617",
        "accent_color": "#d4af37",
        "text_color": "#f8fafc",
        "effect": "golden_particles",
        "top_blessing": "EXECUTIVE INVITATION",
        "host_names": "Annual Launch & Gala",
        "event_date": "Thursday, 10 December 2026 · 5:00 PM",
        "venue": "Grand Convention Hall",
    },
    "invitation": {
        "theme_color": "#3c2a1e",
        "secondary_color": "#1e140e",
        "accent_color": "#e5be73",
        "text_color": "#fffaf2",
        "effect": "golden_particles",
        "top_blessing": "CORDIALLY INVITED",
        "host_names": "Celebrate With Us",
        "event_date": "Saturday, 28 November 2026 · 7:00 PM",
        "venue": "The Royal Lounge",
    },
    "other": {
        "theme_color": "#312e2b",
        "secondary_color": "#181614",
        "accent_color": "#e5be73",
        "text_color": "#ffffff",
        "effect": "golden_particles",
        "top_blessing": "YOU ARE INVITED",
        "host_names": "Special Celebration",
        "event_date": "Save The Date",
        "venue": "Venue Details Here",
    },
}


class TemplateUploadError(Exception):
    pass


class DuplicateTemplateError(TemplateUploadError):
    def __init__(self, existing_template, message=None):
        self.existing_template = existing_template
        super().__init__(message or f"Duplicate template detected: '{existing_template.title}' already exists.")


@dataclass
class TemplateUploadResult:
    template_type: str  # "image" | "video" | "animated"
    model_kind: str     # "invitation" | "video"
    instance: object
    category: Category
    detection: CategoryDetectionResult
    thumbnail_generated: bool
    duration: float
    width: int
    height: int
    status: str         # "published" | "draft"
    processing_report: object = None


def _read_uploaded_file(fobj):
    if fobj is None:
        return b""
    try:
        fobj.seek(0)
    except Exception:
        pass
    data = fobj.read()
    try:
        fobj.seek(0)
    except Exception:
        pass
    return data


def _safe_filename(name, fallback="file"):
    base = os.path.basename(str(name or fallback))
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "-", base)
    return cleaned or fallback


def _unique_slug(model_cls, title, fallback="template"):
    base = slugify(title or "") or fallback
    base = base[:130]
    candidate = base
    idx = 2
    while model_cls.objects.filter(slug=candidate).exists():
        suffix = f"-{idx}"
        candidate = f"{base[:135 - len(suffix)]}{suffix}"
        idx += 1
    return candidate


def _clamp_dims_preserve_aspect(w, h, max_side=4000, min_side=120):
    w = max(1, int(w or 500))
    h = max(1, int(h or 700))
    if max(w, h) > max_side:
        s = max_side / float(max(w, h))
        w = round(w * s)
        h = round(h * s)
    if min(w, h) < min_side:
        s = min_side / float(min(w, h))
        w = round(w * s)
        h = round(h * s)
    return max(min_side, min(max_side, int(w))), max(min_side, min(max_side, int(h)))


def _make_image_thumbnail_bytes(raw_bytes, ext=".png", max_side=460):
    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    img.load()
    w, h = img.size
    img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    if img.mode not in ("RGBA", "RGB"):
        img = img.convert("RGBA")
    buf = io.BytesIO()
    fmt = "WEBP" if ext.lower() == ".webp" else "PNG"
    out_ext = ".webp" if fmt == "WEBP" else ".png"
    img.save(buf, format=fmt, optimize=True)
    return buf.getvalue(), out_ext, int(w), int(h)


def _rewrite_json_paths(obj, path_map):
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if k in {"src", "href", "xlink:href", "background_url", "url"} and isinstance(v, str):
                norm = v.strip().lstrip("./").lstrip("/").replace("\\", "/")
                if norm in path_map:
                    obj[k] = path_map[norm]
                else:
                    bname = posixpath.basename(norm)
                    if bname in path_map:
                        obj[k] = path_map[bname]
            else:
                _rewrite_json_paths(v, path_map)
    elif isinstance(obj, list):
        for item in obj:
            _rewrite_json_paths(item, path_map)


def _save_support_asset(slug, filename, raw_bytes, prefix="templates/assets"):
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".svg":
        raw_bytes = _sanitize_svg(raw_bytes)
    safe = _safe_filename(filename)
    rel = f"{prefix}/{slug}/{safe}"
    if default_storage.exists(rel):
        default_storage.delete(rel)
    saved_rel = default_storage.save(rel, ContentFile(raw_bytes))
    return default_storage.url(saved_rel)


def _fabric_to_video_scenes(fabric_json, width, height, category_slug="other"):
    preset = CATEGORY_STYLE_PRESETS.get(category_slug, CATEGORY_STYLE_PRESETS["other"])
    pages = fabric_json.get("pages") if isinstance(fabric_json.get("pages"), list) and fabric_json.get("pages") else [
        {"name": "Scene 1", "background_color": fabric_json.get("background", preset["theme_color"]), "canvas_json": fabric_json}
    ]
    fw = float(fabric_json.get("width") or width or 1080)
    fh = float(fabric_json.get("height") or height or 1920)
    sx = width / max(1.0, fw)
    sy = height / max(1.0, fh)
    su = min(sx, sy)

    scenes = []
    for idx, page in enumerate(pages, start=1):
        cjson = page.get("canvas_json") if isinstance(page.get("canvas_json"), dict) else page
        bg_col = page.get("background_color") or cjson.get("background") or preset["theme_color"]
        if not isinstance(bg_col, str) or not bg_col.startswith("#"):
            bg_col = preset["theme_color"]
        elements = []
        bg_url = ""
        bg_type = "gradient"
        for obj_i, obj in enumerate(cjson.get("objects") or []):
            otype = (obj.get("type") or "").lower()
            left = float(obj.get("left", fw / 2) or fw / 2) * sx
            top = float(obj.get("top", fh / 2) or fh / 2) * sy
            ow = max(24.0, float(obj.get("width", 200) or 200) * float(obj.get("scaleX", 1) or 1) * sx)
            oh = max(24.0, float(obj.get("height", 80) or 80) * float(obj.get("scaleY", 1) or 1) * sy)
            if otype in {"textbox", "i-text", "text"}:
                elements.append({
                    "id": f"fab_txt_{idx}_{obj_i}",
                    "type": "text",
                    "layerName": obj.get("layerName") or f"Text {obj_i + 1}",
                    "text": obj.get("text") or "",
                    "x": round(left, 1),
                    "y": round(top, 1),
                    "width": round(ow, 1),
                    "height": round(oh, 1),
                    "fontFamily": obj.get("fontFamily") or "Playfair Display",
                    "fontSize": max(14, int(round(float(obj.get("fontSize", 36) or 36) * su))),
                    "fontWeight": str(obj.get("fontWeight") or "600"),
                    "color": obj.get("fill") if isinstance(obj.get("fill"), str) else preset["text_color"],
                    "textAlign": obj.get("textAlign") or "center",
                    "lineHeight": float(obj.get("lineHeight", 1.2) or 1.2),
                    "opacity": float(obj.get("opacity", 1.0) or 1.0),
                    "startTime": round(min(1.0, obj_i * 0.15), 2),
                    "endTime": 5.0,
                    "animation": {"type": "fade_in" if obj_i % 2 == 0 else "slide_up", "duration": 0.8, "speed": 1.0},
                })
            elif otype == "image" and obj.get("src"):
                if obj.get("layerName") == "Template Background" and not bg_url:
                    bg_url = obj["src"]
                    bg_type = "image"
                else:
                    elements.append({
                        "id": f"fab_img_{idx}_{obj_i}",
                        "type": "image",
                        "layerName": obj.get("layerName") or f"Image {obj_i + 1}",
                        "src": obj["src"],
                        "x": round(left, 1),
                        "y": round(top, 1),
                        "width": round(ow, 1),
                        "height": round(oh, 1),
                        "opacity": float(obj.get("opacity", 1.0) or 1.0),
                        "startTime": 0.0,
                        "endTime": 5.0,
                        "animation": {"type": "zoom_in", "duration": 0.8, "speed": 1.0},
                    })
            elif otype in {"rect", "circle"}:
                elements.append({
                    "id": f"fab_shp_{idx}_{obj_i}",
                    "type": "shape",
                    "shape": "circle" if otype == "circle" else "rect",
                    "layerName": obj.get("layerName") or f"Shape {obj_i + 1}",
                    "fill": obj.get("fill") if isinstance(obj.get("fill"), str) else preset["accent_color"],
                    "stroke": obj.get("stroke") if isinstance(obj.get("stroke"), str) else preset["accent_color"],
                    "x": round(left, 1),
                    "y": round(top, 1),
                    "width": round(ow, 1),
                    "height": round(oh, 1),
                    "opacity": float(obj.get("opacity", 0.9) or 0.9),
                    "startTime": 0.0,
                    "endTime": 5.0,
                    "animation": {"type": "fade_in", "duration": 0.6, "speed": 1.0},
                })

        scenes.append({
            "name": page.get("name") or f"Scene {idx}",
            "duration": 5.0,
            "background_type": bg_type,
            "background_color": bg_col,
            "background_secondary_color": preset["secondary_color"],
            "background_url": bg_url,
            "background_motion": "ken_burns_in" if bg_type == "image" else "shimmer",
            "transition_type": "fade",
            "transition_duration": 0.6,
            "effect_type": preset["effect"],
            "elements": elements,
        })
    return scenes


def _default_video_scene_elements(width, height, title, category_slug, duration, extra_image_urls=None):
    preset = CATEGORY_STYLE_PRESETS.get(category_slug, CATEGORY_STYLE_PRESETS["other"])
    dur = max(1.0, float(duration or 8.0))
    elements = [
        {
            "id": f"tpl_el_blessing_{uuid.uuid4().hex[:6]}",
            "type": "text",
            "layerName": "Top Blessing",
            "text": preset["top_blessing"],
            "x": round(width / 2, 1),
            "y": round(height * 0.24, 1),
            "width": round(width * 0.84, 1),
            "height": 70,
            "fontFamily": "DM Sans",
            "fontSize": 28 if width <= height else 30,
            "fontWeight": "700",
            "color": preset["accent_color"],
            "textAlign": "center",
            "lineHeight": 1.2,
            "letterSpacing": 2,
            "opacity": 1.0,
            "startTime": 0.2,
            "endTime": dur,
            "animation": {"type": "fade_in", "duration": 0.8, "speed": 1.0},
        },
        {
            "id": f"tpl_el_title_{uuid.uuid4().hex[:6]}",
            "type": "text",
            "layerName": "Main Heading",
            "text": title or preset["host_names"],
            "x": round(width / 2, 1),
            "y": round(height * 0.48, 1),
            "width": round(width * 0.86, 1),
            "height": 150,
            "fontFamily": "Playfair Display",
            "fontSize": 66 if width <= height else 72,
            "fontWeight": "700",
            "color": preset["text_color"],
            "textAlign": "center",
            "lineHeight": 1.18,
            "opacity": 1.0,
            "startTime": 0.35,
            "endTime": dur,
            "animation": {"type": "zoom_in", "duration": 0.9, "speed": 1.0},
        },
        {
            "id": f"tpl_el_details_{uuid.uuid4().hex[:6]}",
            "type": "text",
            "layerName": "Date & Venue",
            "text": f"{preset['event_date']}\n{preset['venue']}",
            "x": round(width / 2, 1),
            "y": round(height * 0.72, 1),
            "width": round(width * 0.82, 1),
            "height": 110,
            "fontFamily": "DM Sans",
            "fontSize": 32 if width <= height else 34,
            "fontWeight": "600",
            "color": preset["accent_color"],
            "textAlign": "center",
            "lineHeight": 1.35,
            "opacity": 1.0,
            "startTime": 0.5,
            "endTime": dur,
            "animation": {"type": "slide_up", "duration": 0.8, "speed": 1.0},
        },
    ]

    for idx, img_url in enumerate(extra_image_urls or []):
        sz = round(min(width, height) * 0.28)
        elements.append({
            "id": f"tpl_el_img_{idx}_{uuid.uuid4().hex[:5]}",
            "type": "image",
            "layerName": f"Overlay Image {idx + 1}",
            "src": img_url,
            "x": round(width * (0.25 if idx % 2 == 0 else 0.75), 1),
            "y": round(height * 0.16, 1),
            "width": sz,
            "height": sz,
            "opacity": 1.0,
            "startTime": 0.0,
            "endTime": dur,
            "animation": {"type": "fade_in", "duration": 0.8, "speed": 1.0},
        })
    return elements


def _inspect_archive_or_json(files_list):
    """Parse uploaded .json or .zip bundle if present; return (parsed_json, zip_bytes, extra_assets_bytes)."""
    parsed_json = None
    zip_bytes = None
    extracted_assets = {}  # norm_path -> raw_bytes
    extracted_preview = None
    extracted_thumb = None
    extracted_video = None

    for fobj in files_list:
        name = getattr(fobj, "name", "") or ""
        ext = os.path.splitext(name)[1].lower()
        raw = _read_uploaded_file(fobj)
        if ext == ".json" and parsed_json is None:
            try:
                parsed_json = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise TemplateUploadError(f"Invalid JSON file '{os.path.basename(name)}': {exc}") from exc
        elif ext == ".zip" and zip_bytes is None:
            zip_bytes = raw
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    members = [m for m in zf.namelist() if not m.endswith("/")]
                    json_candidates = [m for m in members if posixpath.basename(m).lower() in {"design.json", "template.json", "video.json"}]
                    if not json_candidates:
                        json_candidates = [m for m in members if m.lower().endswith(".json")]
                    if json_candidates:
                        parsed_json = json.loads(zf.read(json_candidates[0]).decode("utf-8"))
                    for m in members:
                        norm = m.lstrip("./").replace("\\", "/")
                        if ".." in norm.split("/"):
                            continue
                        bname = posixpath.basename(norm)
                        m_ext = posixpath.splitext(bname)[1].lower()
                        m_raw = zf.read(m)
                        low = bname.lower()
                        if low.startswith("preview.") and m_ext in ALLOWED_IMAGE_EXTS:
                            extracted_preview = (bname, m_raw)
                        elif low.startswith("thumbnail.") and m_ext in ALLOWED_IMAGE_EXTS:
                            extracted_thumb = (bname, m_raw)
                        elif m_ext in ALLOWED_VIDEO_EXTS and extracted_video is None:
                            extracted_video = (bname, m_raw)
                        elif m_ext in (ALLOWED_IMAGE_EXTS | ALLOWED_AUDIO_EXTS):
                            extracted_assets[norm] = m_raw
            except zipfile.BadZipFile as exc:
                raise TemplateUploadError(f"Invalid ZIP archive '{os.path.basename(name)}'.") from exc
    return parsed_json, extracted_assets, extracted_preview, extracted_thumb, extracted_video


def _infer_template_type(requested_type, video_file, preview_image, parsed_json, extra_files):
    req = (requested_type or "auto").strip().lower()
    if req in {"image", "video", "animated"}:
        return req
    if video_file:
        return "video"
    if isinstance(parsed_json, dict) and isinstance(parsed_json.get("scenes"), list):
        return "animated" if not video_file else "video"
    for fobj in extra_files or []:
        ext = os.path.splitext(getattr(fobj, "name", ""))[1].lower()
        if ext in ALLOWED_VIDEO_EXTS:
            return "video"
    return "image"


@transaction.atomic
def create_uploaded_template(
    *,
    title="",
    template_type="auto",
    template_mode="auto",
    preview_image=None,
    template_video=None,
    template_files=None,
    description="",
    status="published",
    category_override=None,
    allow_duplicate=False,
):
    """
    Central automated template ingestion pipeline:
    1. Validates & parses media, JSON, and ZIP assets.
    2. Auto-detects category (unless explicitly overridden by admin).
    3. Probes dimensions/duration and generates thumbnails automatically.
    4. Stores original files cleanly without flattening editable layers.
    5. Registers & publishes (or saves as Draft) into InvitationTemplate / VideoTemplate.
    """
    ensure_supported_categories()
    extra_files = list(template_files or [])

    # Validate uploaded file extensions early
    for fobj in [preview_image, template_video, *extra_files]:
        if not fobj:
            continue
        ext = os.path.splitext(getattr(fobj, "name", "") or "")[1].lower()
        if ext and ext not in ALL_SUPPORTED_EXTS:
            raise TemplateUploadError(f"Unsupported file format '{ext}' for '{fobj.name}'.")

    if preview_image:
        pext = os.path.splitext(preview_image.name)[1].lower()
        if pext not in ALLOWED_IMAGE_EXTS:
            raise TemplateUploadError("Template Preview Image must be PNG, JPG, WebP, or SVG.")

    if template_video:
        vext = os.path.splitext(template_video.name)[1].lower()
        if vext not in ALLOWED_VIDEO_EXTS:
            raise TemplateUploadError("Template Video must be MP4, MOV, WebM, M4V, or OGV.")

    parsed_json, zip_assets, zip_preview, zip_thumb, zip_video = _inspect_archive_or_json(extra_files)

    # Promote video/image from template_files if admin dropped everything into files
    loose_images = []
    loose_audios = []
    for fobj in extra_files:
        ext = os.path.splitext(fobj.name)[1].lower()
        if ext in ALLOWED_VIDEO_EXTS and not template_video:
            template_video = fobj
        elif ext in ALLOWED_IMAGE_EXTS:
            loose_images.append(fobj)
        elif ext in ALLOWED_AUDIO_EXTS:
            loose_audios.append(fobj)

    if not preview_image and not zip_preview and loose_images and template_type in {"image", "auto"} and not template_video:
        preview_image = loose_images.pop(0)

    resolved_type = _infer_template_type(template_type, template_video, preview_image, parsed_json, extra_files)

    if resolved_type == "image" and not preview_image and not zip_preview and not parsed_json and not loose_images:
        raise TemplateUploadError("Please upload a Preview Image, Design JSON, or ZIP bundle for an Image template.")
    if resolved_type == "video" and not template_video and not zip_video and not (isinstance(parsed_json, dict) and parsed_json.get("scenes")):
        raise TemplateUploadError("Please upload a Template Video file (MP4/MOV/WebM) or a Video JSON/ZIP bundle.")

    # Resolve primary filename & title
    primary_file = template_video or preview_image or (extra_files[0] if extra_files else None)
    primary_filename = getattr(primary_file, "name", "") or (zip_video[0] if zip_video else (zip_preview[0] if zip_preview else ""))
    clean_title = (title or "").strip()
    if not clean_title:
        if isinstance(parsed_json, dict) and parsed_json.get("title"):
            clean_title = str(parsed_json["title"]).strip()[:120]
        else:
            clean_title = humanize_template_title(primary_filename)
    clean_title = clean_title[:120]

    # Compute source hash of primary content early to fail fast on duplicate template uploads
    primary_bytes = b""
    if template_video:
        primary_bytes = _read_uploaded_file(template_video)
    elif zip_video:
        primary_bytes = zip_video[1]
    elif preview_image:
        primary_bytes = _read_uploaded_file(preview_image)
    elif zip_preview:
        primary_bytes = zip_preview[1]
    elif parsed_json is not None:
        primary_bytes = json.dumps(parsed_json, sort_keys=True).encode("utf-8")

    source_hash = hashlib.sha256(primary_bytes).hexdigest() if primary_bytes else ""
    if source_hash and not allow_duplicate:
        if resolved_type in {"video", "animated"}:
            dup = VideoTemplate.objects.filter(animation_settings__source_hash=source_hash).first()
            if dup:
                raise DuplicateTemplateError(dup)
        else:
            dup = InvitationTemplate.objects.filter(default_data__source_hash=source_hash).first()
            if dup:
                raise DuplicateTemplateError(dup)

    # Pre-scan image/SVG text content so automatic category detection works even on generic filenames
    pre_ocr_res = None
    pre_cw, pre_ch = 500, 700
    pre_ocr_hint = ""
    if resolved_type == "image" and primary_bytes and not (isinstance(parsed_json, dict) and ("objects" in parsed_json or "pages" in parsed_json)):
        p_ext_early = os.path.splitext(primary_filename or "")[1].lower()
        if p_ext_early == ".svg":
            try:
                raw_svg_str = primary_bytes.decode("utf-8", errors="ignore")
                pre_ocr_hint = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_svg_str)).strip()[:1200]
            except Exception:
                pre_ocr_hint = ""
        elif p_ext_early in {".png", ".jpg", ".jpeg", ".webp"}:
            try:
                with Image.open(io.BytesIO(primary_bytes)) as im_probe:
                    im_probe = ImageOps.exif_transpose(im_probe)
                    ew, eh = im_probe.size
                pre_cw, pre_ch = _clamp_dims_preserve_aspect(ew or 500, eh or 700)
                pre_ocr_res = detect_image_text_regions(primary_bytes, target_width=pre_cw, target_height=pre_ch)
                pre_ocr_hint = " ".join(r.get("text", "") for r in (pre_ocr_res.get("regions") or []) if r.get("text")).strip()
            except Exception as exc:
                pre_ocr_res = {
                    "ocr_available": False,
                    "regions": [],
                    "error": f"OCR pre-scan failed: {exc}",
                }

    all_filenames = [getattr(f, "name", "") for f in [template_video, preview_image, *extra_files] if f]
    cat_metadata = dict(parsed_json) if isinstance(parsed_json, dict) else {}
    if pre_ocr_hint:
        cat_metadata["ocr_text"] = pre_ocr_hint

    detection = detect_template_category(
        filename=primary_filename,
        title=clean_title,
        description=description or "",
        metadata=cat_metadata,
        extra_filenames=all_filenames,
    )

    if category_override is not None:
        chosen_cat = category_override
    else:
        chosen_cat = detection.category

    is_published = str(status or "published").strip().lower() != "draft"
    status_label = "published" if is_published else "draft"

    # Re-tag pre-OCR region roles using the resolved category slug (Avoids running WinRT OCR twice)
    if pre_ocr_res and pre_ocr_res.get("regions"):
        for reg in pre_ocr_res["regions"]:
            cy_ratio = (float(reg.get("y") or 0) + float(reg.get("height") or 0) / 2.0) / max(1.0, float(pre_ch))
            reg["role"] = _infer_universal_region_role(reg.get("text", ""), cy_ratio, category_slug=chosen_cat.slug)

    # -------------------------------------------------------------------------
    # PATH A: VIDEO OR ANIMATED TEMPLATE (VideoTemplate + editable VideoScene)
    # -------------------------------------------------------------------------
    if resolved_type in {"video", "animated"}:
        slug = _unique_slug(VideoTemplate, clean_title, fallback="video-template")
        preset = CATEGORY_STYLE_PRESETS.get(chosen_cat.slug, CATEGORY_STYLE_PRESETS["other"])

        video_bytes = b""
        video_name = ""
        if template_video:
            video_bytes = _read_uploaded_file(template_video)
            video_name = _safe_filename(template_video.name, f"{slug}.mp4")
        elif zip_video:
            video_name, video_bytes = zip_video
            video_name = _safe_filename(video_name, f"{slug}.mp4")

        probed_w, probed_h = 0, 0
        probed_dur = 8.0
        auto_thumb_bytes = None

        if video_bytes:
            v_ext = os.path.splitext(video_name)[1].lower() or ".mp4"
            with tempfile.NamedTemporaryFile(suffix=v_ext, delete=False) as tf:
                tf.write(video_bytes)
                tmp_vpath = tf.name
            try:
                probed_w, probed_h = _probe_media_dimensions(tmp_vpath)
                probed_dur = _probe_media_duration(tmp_vpath, default_sec=8.0)
                if not preview_image and not zip_thumb and not zip_preview:
                    auto_thumb_bytes = extract_video_thumbnail_bytes(tmp_vpath, duration=probed_dur)
            finally:
                try:
                    os.remove(tmp_vpath)
                except OSError:
                    pass

        aspect_ratio, std_w, std_h = _infer_asset_aspect(probed_w, probed_h)
        if isinstance(parsed_json, dict) and parsed_json.get("aspect_ratio") in {"9:16", "16:9", "1:1"}:
            aspect_ratio = parsed_json["aspect_ratio"]
            std_w, std_h = resolve_video_dimensions(aspect_ratio, "1080p")

        # Save supporting assets from ZIP or loose images/audio
        path_map = {}
        extra_image_urls = []
        default_music = None

        for norm_path, raw_b in zip_assets.items():
            ext = os.path.splitext(norm_path)[1].lower()
            if ext in ALLOWED_IMAGE_EXTS:
                url = _save_support_asset(slug, posixpath.basename(norm_path), raw_b, prefix="video_templates/assets")
                path_map[norm_path] = url
                path_map[posixpath.basename(norm_path)] = url
                extra_image_urls.append(url)
            elif ext in ALLOWED_AUDIO_EXTS and default_music is None:
                aud = VideoAudio(
                    title=humanize_template_title(posixpath.basename(norm_path)),
                    category="wedding" if chosen_cat.slug == "wedding" else "celebration",
                    duration=probed_dur,
                    is_curated=False,
                    is_active=True,
                )
                aud.audio_file.save(f"{slug}_{_safe_filename(norm_path)}", ContentFile(raw_b), save=True)
                default_music = aud

        for img_f in loose_images:
            raw_b = _read_uploaded_file(img_f)
            url = _save_support_asset(slug, img_f.name, raw_b, prefix="video_templates/assets")
            path_map[img_f.name] = url
            extra_image_urls.append(url)

        for aud_f in loose_audios:
            if default_music is None:
                raw_b = _read_uploaded_file(aud_f)
                aud = VideoAudio(
                    title=humanize_template_title(aud_f.name),
                    category="wedding" if chosen_cat.slug == "wedding" else "celebration",
                    duration=probed_dur,
                    is_curated=False,
                    is_active=True,
                )
                aud.audio_file.save(f"{slug}_{_safe_filename(aud_f.name)}", ContentFile(raw_b), save=True)
                default_music = aud

        # Handle preview image if provided (for video thumbnail or animated image background)
        preview_bg_url = ""
        thumb_content = None
        thumb_generated = False

        if preview_image:
            raw_prev = _read_uploaded_file(preview_image)
            p_ext = os.path.splitext(preview_image.name)[1].lower()
            if p_ext == ".svg":
                clean_svg = _sanitize_svg(raw_prev)
                preview_bg_url = _save_support_asset(slug, preview_image.name, clean_svg, prefix="video_templates/assets")
            else:
                try:
                    t_bytes, t_ext, iw, ih = _make_image_thumbnail_bytes(raw_prev, p_ext, max_side=560)
                    thumb_content = ContentFile(t_bytes, name=f"{slug}_thumb{t_ext}")
                    thumb_generated = True
                    if not video_bytes:
                        aspect_ratio, std_w, std_h = _infer_asset_aspect(iw, ih)
                        preview_bg_url = _save_support_asset(slug, preview_image.name, raw_prev, prefix="video_templates/assets")
                except Exception as exc:
                    raise TemplateUploadError(f"Invalid preview image '{preview_image.name}': {exc}") from exc
        elif zip_thumb or zip_preview:
            z_name, z_bytes = zip_thumb or zip_preview
            z_ext = os.path.splitext(z_name)[1].lower()
            if z_ext in {".png", ".jpg", ".jpeg", ".webp"}:
                t_bytes, t_ext, iw, ih = _make_image_thumbnail_bytes(z_bytes, z_ext, max_side=560)
                thumb_content = ContentFile(t_bytes, name=f"{slug}_thumb{t_ext}")
                thumb_generated = True
                if not video_bytes:
                    aspect_ratio, std_w, std_h = _infer_asset_aspect(iw, ih)
                    preview_bg_url = _save_support_asset(slug, z_name, z_bytes, prefix="video_templates/assets")
        elif auto_thumb_bytes:
            thumb_content = ContentFile(auto_thumb_bytes, name=f"{slug}_thumb.png")
            thumb_generated = True

        # Build VideoTemplate record
        vt = VideoTemplate(
            category=chosen_cat,
            title=clean_title,
            slug=slug,
            subtitle=f"{chosen_cat.name} · {resolved_type.title()} Invitation",
            description=(description or "").strip(),
            default_music=default_music,
            duration=round(max(1.0, probed_dur), 2),
            aspect_ratio=aspect_ratio,
            width=std_w,
            height=std_h,
            theme_color=preset["theme_color"],
            accent_color=preset["accent_color"],
            text_color=preset["text_color"],
            editable_fields={
                "top_blessing": preset["top_blessing"],
                "host_names": clean_title,
                "event_date": preset["event_date"],
                "venue": preset["venue"],
            },
            animation_settings={
                "template_type": resolved_type,
                "source_hash": source_hash,
                "source_width": probed_w,
                "source_height": probed_h,
                "source_filename": primary_filename,
                "effect_type": preset["effect"] if resolved_type == "animated" else "none",
                "detection": {
                    "category_slug": detection.category_slug,
                    "confidence": detection.confidence,
                    "reason": detection.reason,
                    "overridden": category_override is not None,
                },
            },
            is_new=True,
            is_active=is_published,
        )
        if thumb_content:
            vt.thumbnail.save(thumb_content.name, thumb_content, save=False)
        if video_bytes:
            vt.preview_video.save(f"{slug}_{video_name}", ContentFile(video_bytes), save=False)
        vt.save()

        # Construct editable scenes without flattening!
        scenes_payload = None
        if isinstance(parsed_json, dict) and isinstance(parsed_json.get("scenes"), list) and parsed_json["scenes"]:
            scenes_payload = parsed_json["scenes"]
            if path_map:
                _rewrite_json_paths(scenes_payload, path_map)
        elif isinstance(parsed_json, dict) and ("objects" in parsed_json or "pages" in parsed_json):
            if path_map:
                _rewrite_json_paths(parsed_json, path_map)
            scenes_payload = _fabric_to_video_scenes(parsed_json, vt.width, vt.height, chosen_cat.slug)

        if scenes_payload:
            for idx, sc in enumerate(scenes_payload, start=1):
                VideoScene.objects.create(
                    template=vt,
                    order=int(sc.get("order") or idx),
                    name=str(sc.get("name") or f"Scene {idx}")[:100],
                    duration=max(0.5, float(sc.get("duration") or 4.0)),
                    background_type=sc.get("background_type") or ("video" if video_bytes else "gradient"),
                    background_color=str(sc.get("background_color") or preset["theme_color"])[:20],
                    background_secondary_color=str(sc.get("background_secondary_color") or preset["secondary_color"])[:20],
                    background_url=str(sc.get("background_url") or (vt.preview_video.url if video_bytes else preview_bg_url))[:500],
                    background_motion=sc.get("background_motion") or "ken_burns_in",
                    transition_type=sc.get("transition_type") or "fade",
                    transition_duration=float(sc.get("transition_duration") or 0.6),
                    effect_type=sc.get("effect_type") or ("none" if video_bytes else preset["effect"]),
                    effect_speed=float(sc.get("effect_speed") or 1.0),
                    effect_intensity=float(sc.get("effect_intensity") or 1.0),
                    elements_json=sc.get("elements") if isinstance(sc.get("elements"), list) else [],
                )
        else:
            bg_type = "video" if video_bytes else ("image" if preview_bg_url else "gradient")
            bg_url = vt.preview_video.url if video_bytes else preview_bg_url
            scene_dur = max(2.0, float(vt.duration or 8.0))
            VideoScene.objects.create(
                template=vt,
                order=1,
                name="Main Scene",
                duration=scene_dur,
                background_type=bg_type,
                background_color=preset["theme_color"],
                background_secondary_color=preset["secondary_color"],
                background_url=bg_url,
                background_motion="none" if video_bytes else "ken_burns_in",
                transition_type="fade",
                transition_duration=0.6,
                effect_type="none" if video_bytes else preset["effect"],
                elements_json=_default_video_scene_elements(
                    vt.width, vt.height, clean_title, chosen_cat.slug, scene_dur, extra_image_urls=extra_image_urls
                ),
            )

        vt.sync_duration_from_scenes()

        # If animated template has no uploaded video file, render a real MP4 preview + thumbnail
        if not vt.preview_video:
            try:
                render_video_template_preview(vt)
                if vt.thumbnail:
                    thumb_generated = True
            except Exception:
                pass

        video_report = {
            "file_type": (os.path.splitext(primary_filename)[1].lower().lstrip(".") or "video"),
            "processing_mode": "video_scenes",
            "category_slug": chosen_cat.slug,
            "category_name": chosen_cat.name,
            "category_confidence": detection.confidence,
            "category_reason": detection.reason,
            "detected_text_count": sum(
                len([el for el in (sc.elements_json or []) if isinstance(el, dict) and el.get("type") == "text"])
                for sc in vt.scenes.all()
            ),
            "detected_visual_count": vt.scenes.count(),
            "needs_review_count": 0,
            "review_items": [],
            "validation": {
                "passed": bool(vt.width and vt.height and vt.scenes.exists()),
                "errors": [] if vt.scenes.exists() else ["No video scenes created."],
                "warnings": [],
                "metrics": {
                    "total_layers": vt.scenes.count(),
                    "text_layers": 0,
                    "image_or_frame_layers": vt.scenes.count(),
                    "canvas_width": int(vt.width),
                    "canvas_height": int(vt.height),
                },
            },
            "stages": [
                "Uploading",
                "Analyzing",
                "Preparing Layers",
                "Ready for Review" if not is_published else "Published",
            ],
        }

        return TemplateUploadResult(
            template_type=resolved_type,
            model_kind="video",
            instance=vt,
            category=chosen_cat,
            detection=detection,
            thumbnail_generated=thumb_generated or bool(vt.thumbnail),
            duration=float(vt.duration or 0.0),
            width=int(vt.width),
            height=int(vt.height),
            status=status_label,
            processing_report=video_report,
        )

    # -------------------------------------------------------------------------
    # PATH B: IMAGE / STATIC DESIGN TEMPLATE (InvitationTemplate + DesignTemplate)
    # -------------------------------------------------------------------------
    slug = _unique_slug(InvitationTemplate, clean_title, fallback="template")
    preset = CATEGORY_STYLE_PRESETS.get(chosen_cat.slug, CATEGORY_STYLE_PRESETS["other"])

    img_w, img_h = 500, 700
    preview_bytes = None
    preview_name = ""
    if preview_image:
        preview_bytes = _read_uploaded_file(preview_image)
        preview_name = _safe_filename(preview_image.name, f"{slug}.png")
    elif zip_preview:
        preview_name, preview_bytes = zip_preview
        preview_name = _safe_filename(preview_name, f"{slug}.png")

    thumb_bytes = None
    thumb_ext = ".png"
    thumb_generated = False

    if preview_bytes:
        p_ext = os.path.splitext(preview_name)[1].lower()
        if p_ext == ".svg":
            try:
                preview_bytes = _sanitize_svg(preview_bytes)
            except ValueError as exc:
                raise TemplateUploadError(f"Invalid SVG preview: {exc}") from exc
        else:
            try:
                thumb_bytes, thumb_ext, img_w, img_h = _make_image_thumbnail_bytes(preview_bytes, p_ext, max_side=440)
                thumb_generated = True
            except Exception as exc:
                raise TemplateUploadError(f"Invalid preview image '{preview_name}': {exc}") from exc

    if zip_thumb:
        zt_name, zt_raw = zip_thumb
        zt_ext = os.path.splitext(zt_name)[1].lower()
        try:
            thumb_bytes, thumb_ext, _, _ = _make_image_thumbnail_bytes(zt_raw, zt_ext, max_side=440)
            thumb_generated = True
        except Exception:
            pass

    # Clamp canvas dimensions to studio range while preserving aspect ratio
    cw, ch = _clamp_dims_preserve_aspect(img_w or 500, img_h or 700)
    if isinstance(parsed_json, dict):
        if isinstance(parsed_json.get("width"), (int, float)):
            cw = max(120, min(4000, int(parsed_json["width"])))
        if isinstance(parsed_json.get("height"), (int, float)):
            ch = max(120, min(4000, int(parsed_json["height"])))

    path_map = {}
    for norm_path, raw_b in zip_assets.items():
        if os.path.splitext(norm_path)[1].lower() in ALLOWED_IMAGE_EXTS:
            url = _save_support_asset(slug, posixpath.basename(norm_path), raw_b, prefix="templates/assets")
            path_map[norm_path] = url
            path_map[posixpath.basename(norm_path)] = url

    for extra_img in loose_images:
        raw_b = _read_uploaded_file(extra_img)
        url = _save_support_asset(slug, extra_img.name, raw_b, prefix="templates/assets")
        path_map[extra_img.name] = url

    canvas_json = parsed_json if isinstance(parsed_json, dict) and ("objects" in parsed_json or "pages" in parsed_json) else {}
    if canvas_json and path_map:
        _rewrite_json_paths(canvas_json, path_map)

    tpl = InvitationTemplate(
        category=chosen_cat,
        title=clean_title,
        slug=slug,
        subtitle=f"{chosen_cat.name} Invitation",
        description=(description or "").strip(),
        canvas_json=canvas_json,
        canvas_width=cw,
        canvas_height=ch,
        theme_color=preset["theme_color"],
        secondary_color=preset["secondary_color"],
        accent_color=preset["accent_color"],
        text_color=preset["text_color"],
        is_new=True,
        is_active=is_published,
        default_data={
            "top_blessing": preset["top_blessing"],
            "host_names": preset["host_names"],
            "event_date": preset["event_date"],
            "venue": preset["venue"],
            "source_hash": source_hash,
            "template_type": "image",
            "detection": {
                "category_slug": detection.category_slug,
                "confidence": detection.confidence,
                "reason": detection.reason,
                "overridden": category_override is not None,
            },
        },
    )
    if preview_bytes and os.path.splitext(preview_name)[1].lower() != ".svg":
        tpl.preview_image.save(f"{slug}_{preview_name}", ContentFile(preview_bytes), save=False)
    if thumb_bytes:
        tpl.thumbnail_image.save(f"{slug}_thumb{thumb_ext}", ContentFile(thumb_bytes), save=False)
    tpl.save()

    # Construct editable/universal layers without flattening layered uploads!
    p_ext_final = os.path.splitext(preview_name)[1].lower() if preview_name else ""
    svg_asset_url = ""
    processing_mode = "layered_json"
    detected_visual_count = 0
    detected_text_count = 0
    review_items = []
    manual_review_required = False
    ocr_available = None
    ocr_error = ""
    stages_completed = ["Uploaded"]

    def _asset_saver(fname, raw_b):
        return _save_support_asset(slug, fname, raw_b, prefix="templates/assets")

    raster_exts = {".png", ".jpg", ".jpeg", ".webp"}
    raster_upload = bool(preview_bytes and p_ext_final in raster_exts)
    single_image_json = is_single_image_canvas(tpl.canvas_json)
    needs_layer_conversion = (
        not tpl.has_editable_design_json()
        or (raster_upload and single_image_json)
    )
    if needs_layer_conversion:
        if p_ext_final == ".svg" and preview_bytes:
            stages_completed.append("Editable Layers Generated")
            svg_json, svg_texts = parse_svg_to_editable_design_json(
                preview_bytes, _asset_saver, default_bg=preset["theme_color"]
            )
            tpl.canvas_json = svg_json
            tpl.canvas_width = svg_json.get("width", cw)
            tpl.canvas_height = svg_json.get("height", ch)
            tpl.default_data["template_mode"] = "editable"
            svg_asset_url = next(
                (o.get("src", "") for o in (svg_json.get("objects") or []) if o.get("src")),
                "",
            )
            if svg_asset_url:
                tpl.default_data["svg_url"] = svg_asset_url
            detected_text_count = len(svg_texts)
            detected_visual_count = 1
            processing_mode = "svg_editable"
            tpl.save()
        else:
            if raster_upload:
                stages_completed.append("OCR Processing")
                if pre_ocr_res is None:
                    pre_ocr_res = detect_image_text_regions(
                        preview_bytes,
                        target_width=cw,
                        target_height=ch,
                        category_slug=chosen_cat.slug,
                    )
                else:
                    ocr_h_ref = float(pre_ocr_res.get("canvas_height") or ch or 1.0)
                    for region in pre_ocr_res.get("regions") or []:
                        cy_ratio = (float(region.get("y") or 0) + float(region.get("height") or 0) / 2.0) / max(1.0, ocr_h_ref)
                        region["role"] = _infer_universal_region_role(
                            region.get("text", ""), cy_ratio, category_slug=chosen_cat.slug
                        )

                ocr_regions_list = (pre_ocr_res or {}).get("regions") or []
                img_url_for_conv = tpl.preview_image.url if tpl.preview_image else ""
                conv_json, copy_defaults = build_raster_template_design_json(
                    tpl,
                    preview_bytes,
                    img_url_for_conv,
                    img_w,
                    img_h,
                    _asset_saver,
                    ocr_res=pre_ocr_res,
                )
                tpl.canvas_json = conv_json
                tpl.canvas_width = conv_json.get("width", tpl.canvas_width)
                tpl.canvas_height = conv_json.get("height", tpl.canvas_height)
                tpl.default_data.update(copy_defaults)
                processing_mode = copy_defaults.get("processing_mode", "category_layered")
                detected_text_count = int(copy_defaults.get("detected_text_count") or 0)
                detected_visual_count = int(copy_defaults.get("detected_visual_count") or 0)
                review_items = list(copy_defaults.get("review_items") or [])
                manual_review_required = bool(copy_defaults.get("manual_review_required"))
                ocr_available = bool(copy_defaults.get("ocr_available"))
                ocr_error = str(copy_defaults.get("ocr_error") or "")
                if ocr_regions_list or detected_visual_count:
                    stages_completed.append("Background Reconstruction")
                stages_completed.append("Editable Layers Generated")
                tpl.save()
            elif not tpl.has_editable_design_json():
                reconstructed_json, copy_defaults = build_editable_design_json_for_template(
                    tpl, include_photo_frame=False
                )
                tpl.canvas_json = reconstructed_json
                tpl.canvas_width = reconstructed_json.get("width", tpl.canvas_width)
                tpl.canvas_height = reconstructed_json.get("height", tpl.canvas_height)
                tpl.default_data.update(copy_defaults)
                processing_mode = "category_layered"
                detected_text_count = 0
                stages_completed.append("Editable Layers Generated")
                tpl.save()
    else:
        stages_completed.append("Editable Layers Generated")
        if isinstance(tpl.canvas_json, dict) and isinstance(tpl.canvas_json.get("objects"), list):
            tpl.canvas_json["objects"] = deduplicate_canvas_objects(tpl.canvas_json["objects"])
        tpl.default_data.setdefault("template_mode", "editable")
        detected_text_count = len([
            o for o in (tpl.canvas_json.get("objects") or [])
            if isinstance(o, dict) and o.get("type") in {"textbox", "i-text", "text"}
        ])
        tpl.save(update_fields=["canvas_json", "default_data"])

    # Mandatory Validation Gate before Publishing
    validation = validate_template_composition(tpl)
    if is_published and not validation["passed"]:
        tpl.is_active = False
        status_label = "draft"

    aspect_w = max(1, int(tpl.canvas_width or cw))
    aspect_h = max(1, int(tpl.canvas_height or ch))
    ratio_val = round(aspect_w / aspect_h, 3)

    if not validation["passed"]:
        processing_status = "Processing Failed"
    elif manual_review_required:
        processing_status = "Manual Review Required"
    else:
        processing_status = "Ready to Edit"
    stages_completed.append(processing_status)

    processing_report = {
        "file_type": (p_ext_final.lstrip(".") or ("json" if parsed_json else "image")),
        "processing_mode": processing_mode,
        "dimensions": f"{aspect_w}x{aspect_h}",
        "aspect_ratio": ratio_val,
        "category_slug": chosen_cat.slug,
        "category_name": chosen_cat.name,
        "category_confidence": detection.confidence,
        "category_reason": detection.reason,
        "detected_text_count": detected_text_count,
        "detected_visual_count": detected_visual_count,
        "editable_text_layer_count": validation["metrics"].get("text_layers", 0),
        "needs_review_count": max(len(review_items), int(manual_review_required)),
        "manual_review_required": manual_review_required,
        "processing_status": processing_status,
        "ocr_available": ocr_available,
        "ocr_error": ocr_error,
        "review_items": review_items,
        "validation": validation,
        "stages": stages_completed,
    }
    tpl.default_data["processing_report"] = processing_report
    tpl.save(update_fields=["is_active", "default_data"])

    dt, _ = DesignTemplate.objects.update_or_create(
        slug=tpl.slug,
        defaults={
            "title": tpl.title,
            "category": tpl.category,
            "legacy_template": tpl,
            "subtitle": tpl.subtitle,
            "description": tpl.description,
            "width": tpl.canvas_width or 500,
            "height": tpl.canvas_height or 700,
            "size_preset": f"{tpl.get_orientation_display()} ({tpl.canvas_width}×{tpl.canvas_height})",
            "palette_name": tpl.palette_name,
            "is_trending": tpl.is_trending,
            "is_new": tpl.is_new,
            "is_premium": tpl.is_premium,
            "is_active": tpl.is_active,
            "canvas_json": tpl.canvas_json,
        },
    )
    if thumb_bytes and not dt.thumbnail:
        dt.thumbnail.save(f"{slug}_dt_thumb{thumb_ext}", ContentFile(thumb_bytes), save=True)

    return TemplateUploadResult(
        template_type="image",
        model_kind="invitation",
        instance=tpl,
        category=chosen_cat,
        detection=detection,
        thumbnail_generated=thumb_generated,
        duration=0.0,
        width=int(tpl.canvas_width),
        height=int(tpl.canvas_height),
        status=status_label,
        processing_report=processing_report,
    )
