import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import wave

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST
from PIL import Image, ImageOps

from .api_views import _sanitize_svg
from .models import (
    Category,
    DesignAsset,
    DesignFont,
    VideoAsset,
    VideoAudio,
    VideoExport,
    VideoProject,
    VideoScene,
    VideoTemplate,
    resolve_video_dimensions,
)
from .seed_assets import sync_assets_and_fonts
from .seed_data import sync_seed_data
from .seed_video_data import VIDEO_CATEGORIES, sync_video_seed_data
from .video_renderer import encode_frames_to_mp4, get_ffmpeg_exe, render_scenes_to_mp4

VIDEO_CATEGORY_SLUGS = [slug for _, slug, _, _, _ in VIDEO_CATEGORIES]
GALLERY_CATEGORY_CHOICES = [
    ("wedding", "Wedding", "💍"),
    ("engagement", "Engagement", "💎"),
    ("haldi", "Haldi", "🌼"),
    ("mehndi", "Mehndi", "🌿"),
    ("sangeet", "Sangeet", "🎶"),
    ("reception", "Reception", "✨"),
    ("birthday", "Birthday", "🎂"),
    ("anniversary", "Anniversary", "🥂"),
    ("baby-shower", "Baby Shower", "🍼"),
    ("chhathi", "Chhathi", "🪔"),
    ("naming-ceremony", "Naming Ceremony", "🌙"),
    ("baby-ceremonies", "Baby Ceremonies", "👶"),
    ("bridal-shower", "Bridal Shower", "❀"),
    ("dj-night", "DJ Night", "🎧"),
    ("housewarming", "Housewarming", "🏡"),
    ("pujan", "Pujan", "🪷"),
    ("save-the-date", "Save The Date", "📅"),
    ("festival", "Festival", "🪔"),
    ("business-invitation", "Business Invitation", "💼"),
    ("invitation", "Invitation", "💌"),
    ("wedding-car", "Wedding Car", "🚘"),
    ("other", "Other", "🎬"),
]
_GALLERY_CAT_META = {slug: (label, icon) for slug, label, icon in GALLERY_CATEGORY_CHOICES}
_CATEGORY_ALIAS_MAP = {
    **{slug: slug for slug, _, _ in GALLERY_CATEGORY_CHOICES},
    "chhathi ceremony": "chhathi",
    "chhathi-ceremony": "chhathi",
    "baby shower": "baby-shower",
    "dj night": "dj-night",
    "save the date": "save-the-date",
    "business invitation": "business-invitation",
    "naming ceremony": "naming-ceremony",
    "baby ceremonies": "baby-ceremonies",
    "bridal shower": "bridal-shower",
    "wedding car": "wedding-car",
}
ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".aac"}
ALLOWED_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v", ".ogv"}
ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".svg"}
MAX_AUDIO_BYTES = 20 * 1024 * 1024
MAX_VIDEO_BYTES = 45 * 1024 * 1024


def _is_video_file_url(url):
    if not url:
        return False
    clean = str(url).split("?", 1)[0].lower()
    return os.path.splitext(clean)[1] in ALLOWED_VIDEO_EXTS


def _resolve_video_asset_category(raw_cat):
    key = (raw_cat or "").strip().lower()
    slug_key = _CATEGORY_ALIAS_MAP.get(key) or _CATEGORY_ALIAS_MAP.get(slugify(key)) or "other"
    label, icon = _GALLERY_CAT_META[slug_key]
    return slug_key, label, icon


def _infer_asset_aspect(width, height):
    w = int(width or 0)
    h = int(height or 0)
    if w > 0 and h > 0:
        if w >= h * 1.18:
            rw, rh = resolve_video_dimensions("16:9", "1080p")
            return "16:9", rw, rh
        if h >= w * 1.18:
            rw, rh = resolve_video_dimensions("9:16", "1080p")
            return "9:16", rw, rh
        rw, rh = resolve_video_dimensions("1:1", "1080p")
        return "1:1", rw, rh
    rw, rh = resolve_video_dimensions("9:16", "1080p")
    return "9:16", rw, rh


def _probe_media_dimensions(file_path):
    ext = os.path.splitext(file_path)[1].lower()
    if ext in {".jpg", ".jpeg", ".png", ".webp"}:
        try:
            with Image.open(file_path) as im:
                return int(im.width), int(im.height)
        except Exception:
            return 0, 0
    try:
        ffmpeg = get_ffmpeg_exe()
        proc = subprocess.run([ffmpeg, "-i", file_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=12)
        m = re.search(r",\s*(\d{2,5})x(\d{2,5})\b", proc.stderr or "")
        if m:
            return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return 0, 0


def _probe_media_duration(file_path, default_sec=15.0):
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".wav":
        try:
            with wave.open(file_path, "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate() or 22050
                return max(0.5, round(frames / float(rate), 2))
        except Exception:
            pass
    try:
        ffmpeg = get_ffmpeg_exe()
        proc = subprocess.run([ffmpeg, "-i", file_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
        if m:
            hrs, mins, secs = int(m.group(1)), int(m.group(2)), float(m.group(3))
            return max(0.5, round(hrs * 3600 + mins * 60 + secs, 2))
    except Exception:
        pass
    return default_sec


def _serialize_video_scene(sc, meta=None):
    bg_url = sc.background_url or ""
    if not bg_url and sc.background_asset and sc.background_asset.file:
        bg_url = sc.background_asset.file.url
    meta = meta if isinstance(meta, dict) else {}
    return {
        "id": sc.id,
        "order": sc.order,
        "name": sc.name,
        "duration": float(sc.duration or 4.0),
        "background_type": sc.background_type,
        "background_color": sc.background_color,
        "background_secondary_color": sc.background_secondary_color,
        "background_asset_id": sc.background_asset_id,
        "background_url": bg_url,
        "background_motion": sc.background_motion,
        "background_fit": meta.get("background_fit") if meta.get("background_fit") in {"cover", "contain", "fill"} else "cover",
        "background_transparent": bool(meta.get("background_transparent", False)),
        "background_muted": bool(meta.get("background_muted", True)),
        "background_volume": float(meta.get("background_volume", 1.0) if meta.get("background_volume") is not None else 1.0),
        "background_loop": bool(meta.get("background_loop", True)),
        "transition_type": sc.transition_type,
        "transition_duration": float(sc.transition_duration or 0.6),
        "effect_type": sc.effect_type,
        "effect_speed": float(sc.effect_speed or 1.0),
        "effect_intensity": float(sc.effect_intensity or 1.0),
        "elements": sc.elements_json if isinstance(sc.elements_json, list) else [],
    }


def _serialize_audio(aud):
    return {
        "id": aud.id,
        "title": aud.title,
        "category": aud.category,
        "category_label": aud.get_category_display(),
        "url": aud.audio_file.url if aud.audio_file else "",
        "duration": float(aud.duration or 15.0),
        "is_curated": aud.is_curated,
    }


def _serialize_video_template(tpl, include_scenes=True):
    cat_slug = tpl.category.slug if tpl.category else "other"
    if cat_slug not in _GALLERY_CAT_META and not tpl.category:
        cat_slug = "other"
    cat_name = _GALLERY_CAT_META.get(cat_slug, (tpl.category.name if tpl.category else "Other", "🎬"))[0]
    if tpl.category and tpl.category.name and cat_slug != "other":
        cat_name = "Chhathi" if cat_slug == "chhathi" else tpl.category.name

    data = {
        "id": tpl.id,
        "source_type": "template",
        "asset_type": "template",
        "asset_type_label": "Video Template",
        "title": tpl.title,
        "slug": tpl.slug,
        "subtitle": tpl.subtitle,
        "description": tpl.description,
        "category": cat_name,
        "category_slug": cat_slug,
        "duration": float(tpl.duration or 12.0),
        "aspect_ratio": tpl.aspect_ratio,
        "width": tpl.width,
        "height": tpl.height,
        "theme_color": tpl.theme_color,
        "accent_color": tpl.accent_color,
        "text_color": tpl.text_color,
        "thumbnail_url": tpl.thumbnail.url if tpl.thumbnail else "",
        "preview_video_url": tpl.preview_video.url if tpl.preview_video else "",
        "media_url": tpl.preview_video.url if tpl.preview_video else (tpl.thumbnail.url if tpl.thumbnail else ""),
        "media_kind": "video" if tpl.preview_video else ("image" if tpl.thumbnail else "none"),
        "svg_content": "",
        "editable_fields": tpl.editable_fields if isinstance(tpl.editable_fields, dict) else {},
        "animation_settings": tpl.animation_settings if isinstance(tpl.animation_settings, dict) else {},
        "default_music": _serialize_audio(tpl.default_music) if tpl.default_music else None,
        "is_premium": tpl.is_premium,
        "is_featured": tpl.is_featured,
        "is_trending": tpl.is_trending,
        "is_new": tpl.is_new,
        "display_order": tpl.display_order,
        "created_ts": tpl.created_at.timestamp() if tpl.created_at else 0,
        "studio_url": reverse("video_studio_template", kwargs={"slug": tpl.slug}),
    }
    if include_scenes:
        data["scenes"] = [_serialize_video_scene(s) for s in tpl.scenes.all().order_by("order", "id")]
    return data


def _serialize_video_asset_as_template(asset):
    cat_slug, cat_name, _ = _resolve_video_asset_category(asset.category)
    file_url = asset.file.url if asset.file else ""
    thumb_url = asset.thumbnail.url if asset.thumbnail else ""
    is_video = _is_video_file_url(file_url)
    aspect_ratio, width, height = _infer_asset_aspect(asset.width, asset.height)
    preview_video_url = file_url if is_video else ""
    effective_thumb = thumb_url or ("" if is_video else file_url)
    media_kind = "video" if is_video else ("svg" if asset.svg_content and not file_url else ("image" if (file_url or thumb_url) else "none"))
    subtitle = f"{aspect_ratio} · {asset.get_asset_type_display()}"
    return {
        "id": f"asset-{asset.id}",
        "source_type": "asset",
        "asset_type": asset.asset_type,
        "asset_type_label": asset.get_asset_type_display(),
        "title": asset.name,
        "slug": asset.slug,
        "subtitle": subtitle,
        "description": f"{asset.get_asset_type_display()} ready to customize in Video Studio.",
        "category": cat_name,
        "category_slug": cat_slug,
        "duration": float(asset.duration or 5.0),
        "aspect_ratio": aspect_ratio,
        "width": width,
        "height": height,
        "theme_color": "#4a0e17",
        "accent_color": "#d4af37",
        "text_color": "#fff8eb",
        "thumbnail_url": effective_thumb,
        "preview_video_url": preview_video_url,
        "media_url": file_url or thumb_url,
        "media_kind": media_kind,
        "svg_content": asset.svg_content or "",
        "editable_fields": {},
        "animation_settings": asset.metadata if isinstance(asset.metadata, dict) else {},
        "default_music": None,
        "is_premium": False,
        "is_featured": False,
        "is_trending": False,
        "is_new": True,
        "display_order": 500,
        "created_ts": asset.created_at.timestamp() if asset.created_at else 0,
        "studio_url": reverse("video_studio_asset", kwargs={"asset_slug": asset.slug}),
    }


def _collect_gallery_items(selected_category="", selected_aspect="", q="", sort_mode="featured"):
    tpl_qs = VideoTemplate.objects.filter(is_active=True).select_related("category", "default_music")
    asset_qs = VideoAsset.objects.filter(is_active=True).exclude(Q(file="") & Q(thumbnail=""))

    all_items = [_serialize_video_template(t, include_scenes=False) for t in tpl_qs]
    all_items.extend(_serialize_video_asset_as_template(a) for a in asset_qs)

    # Build available category filters ONLY from categories present in DB records
    counts_by_slug = {}
    for item in all_items:
        cs = item["category_slug"]
        counts_by_slug[cs] = counts_by_slug.get(cs, 0) + 1

    db_cats = {c.slug: c for c in Category.objects.filter(is_active=True)}
    available_categories = []
    seen_cat_slugs = set()
    for slug, label, default_icon in GALLERY_CATEGORY_CHOICES:
        cnt = counts_by_slug.get(slug, 0)
        if cnt > 0:
            db_cat = db_cats.get(slug)
            available_categories.append({
                "slug": slug,
                "name": label,
                "icon": db_cat.icon if db_cat else default_icon,
                "video_count": cnt,
            })
            seen_cat_slugs.add(slug)
    for slug, cnt in counts_by_slug.items():
        if cnt > 0 and slug not in seen_cat_slugs:
            db_cat = db_cats.get(slug)
            available_categories.append({
                "slug": slug,
                "name": db_cat.name if db_cat else slug.replace("-", " ").title(),
                "icon": db_cat.icon if db_cat else "✦",
                "video_count": cnt,
            })

    filtered = list(all_items)
    if selected_category and selected_category != "all":
        norm_cat = _CATEGORY_ALIAS_MAP.get(selected_category.lower(), selected_category.lower())
        filtered = [it for it in filtered if it["category_slug"] == norm_cat]
    if selected_aspect in {"9:16", "16:9", "1:1"}:
        filtered = [it for it in filtered if it["aspect_ratio"] == selected_aspect]
    if q:
        ql = q.lower()
        filtered = [
            it for it in filtered
            if ql in (it["title"] or "").lower()
            or ql in (it["subtitle"] or "").lower()
            or ql in (it["description"] or "").lower()
            or ql in (it["category"] or "").lower()
            or ql in (it["asset_type_label"] or "").lower()
        ]

    if sort_mode == "trending":
        filtered.sort(key=lambda it: (not it["is_trending"], not it["is_featured"], it["display_order"], it["title"].lower()))
    elif sort_mode == "newest":
        filtered.sort(key=lambda it: (-it["created_ts"], it["title"].lower()))
    elif sort_mode == "duration":
        filtered.sort(key=lambda it: (it["duration"], it["title"].lower()))
    else:
        filtered.sort(key=lambda it: (it["source_type"] != "asset" and it["display_order"] or 0, not it["is_new"], -it["created_ts"], it["title"].lower()))

    return filtered, available_categories


def _build_asset_studio_scenes(asset):
    cat_slug, _, _ = _resolve_video_asset_category(asset.category)
    aspect_ratio, boot_w, boot_h = _infer_asset_aspect(asset.width, asset.height)
    dur = max(5.0, float(asset.duration or 8.0))
    file_url = asset.file.url if asset.file else ""
    thumb_url = asset.thumbnail.url if asset.thumbnail else ""
    is_video = _is_video_file_url(file_url)
    display_name = asset.name.strip() or "Animated Video Invitation"
    title_text = display_name if len(display_name.split()) > 1 else f"{display_name.title()} Celebration"

    palette_map = {
        "haldi": ("#7c4a03", "#2b1600", "#fef3c7", "#fbbf24"),
        "mehndi": ("#064e3b", "#022c22", "#ecfdf5", "#d4af37"),
        "sangeet": ("#1e1b4b", "#0f0d2e", "#f5f3ff", "#e879f9"),
        "dj-night": ("#111827", "#030712", "#f8fafc", "#38bdf8"),
        "baby-shower": ("#701a45", "#2d091b", "#fdf2f8", "#f9a8d4"),
    }
    bg_primary, bg_secondary, txt_col, accent_col = palette_map.get(
        cat_slug, ("#4a0e17", "#1c050a", "#fff8eb", "#e5be73")
    )

    elements = []
    if is_video:
        bg_type = "video"
        bg_url = file_url
    elif asset.asset_type in {"image", "background"} and file_url:
        bg_type = "image"
        bg_url = file_url
    else:
        bg_type = "gradient"
        bg_url = ""
        visual_src = file_url or thumb_url
        if visual_src or asset.svg_content:
            el_size = round(min(boot_w, boot_h) * (0.78 if asset.asset_type == "frame" else 0.44))
            elements.append({
                "id": f"el_asset_{asset.id}",
                "type": "animated_element" if (asset.asset_type in {"animated_element", "frame", "effect"} or asset.svg_content) else "image",
                "layerName": display_name,
                "src": visual_src,
                "svg_content": asset.svg_content or "",
                "x": boot_w / 2,
                "y": boot_h * (0.50 if asset.asset_type == "frame" else 0.31),
                "width": el_size,
                "height": el_size,
                "opacity": 1.0,
                "rotation": 0,
                "startTime": 0.0,
                "endTime": dur,
                "motionStyle": (asset.metadata or {}).get("animation", "pulse") if isinstance(asset.metadata, dict) else "pulse",
                "animation": {"type": "zoom_in", "duration": 0.9, "speed": 1.0},
            })

    text_y_base = 0.61 if elements and asset.asset_type != "frame" else 0.43
    elements.extend([
        {
            "id": f"el_asset_kicker_{asset.id}",
            "type": "text",
            "layerName": "Invitation Eyebrow",
            "text": "YOU ARE CORDIALLY INVITED",
            "x": boot_w / 2,
            "y": boot_h * max(0.20, text_y_base - 0.08),
            "width": boot_w * 0.82,
            "height": 64,
            "fontFamily": "DM Sans",
            "fontSize": 28,
            "fontWeight": "600",
            "color": accent_col,
            "textAlign": "center",
            "lineHeight": 1.2,
            "letterSpacing": 4,
            "opacity": 1.0,
            "rotation": 0,
            "startTime": 0.2,
            "endTime": dur,
            "animation": {"type": "fade_in", "duration": 0.7, "speed": 1.0},
        },
        {
            "id": f"el_asset_title_{asset.id}",
            "type": "text",
            "layerName": "Invitation Heading",
            "text": title_text,
            "x": boot_w / 2,
            "y": boot_h * text_y_base,
            "width": boot_w * 0.84,
            "height": 150,
            "fontFamily": "Playfair Display",
            "fontSize": 70,
            "fontWeight": "700",
            "color": txt_col,
            "textAlign": "center",
            "lineHeight": 1.18,
            "letterSpacing": 1,
            "opacity": 1.0,
            "rotation": 0,
            "startTime": 0.15,
            "endTime": dur,
            "animation": {"type": "fade_in", "duration": 0.7, "speed": 1.0},
        },
        {
            "id": f"el_asset_details_{asset.id}",
            "type": "text",
            "layerName": "Date & Venue",
            "text": "Sunday, 18 February 2027 · 7:00 PM\nRoyal Heritage Courtyard, Jaipur",
            "x": boot_w / 2,
            "y": boot_h * min(0.84, text_y_base + 0.14),
            "width": boot_w * 0.80,
            "height": 110,
            "fontFamily": "DM Sans",
            "fontSize": 32,
            "fontWeight": "500",
            "color": txt_col,
            "textAlign": "center",
            "lineHeight": 1.35,
            "letterSpacing": 1,
            "opacity": 0.95,
            "rotation": 0,
            "startTime": 0.3,
            "endTime": dur,
            "animation": {"type": "fade_in", "duration": 0.8, "speed": 1.0},
        },
    ])

    scene = {
        "id": f"sc_asset_{asset.id}",
        "order": 1,
        "name": display_name,
        "duration": dur,
        "background_type": bg_type,
        "background_color": bg_primary,
        "background_secondary_color": bg_secondary,
        "background_url": bg_url,
        "background_motion": "ken_burns_in",
        "transition_type": "fade",
        "transition_duration": 0.6,
        "effect_type": "golden_particles",
        "effect_speed": 1.0,
        "effect_intensity": 1.0,
        "elements": elements,
    }
    return aspect_ratio, boot_w, boot_h, display_name, [scene]


def _serialize_video_project(proj):
    tl = proj.timeline_json if isinstance(proj.timeline_json, dict) else {}
    scene_meta = tl.get("scene_meta") if isinstance(tl.get("scene_meta"), list) else []
    raw_scenes = list(proj.scenes.all().order_by("order", "id"))
    return {
        "id": proj.id,
        "title": proj.title,
        "template_id": proj.template_id,
        "template_slug": proj.template.slug if proj.template else "",
        "aspect_ratio": proj.aspect_ratio,
        "width": proj.width,
        "height": proj.height,
        "duration": float(proj.duration or 12.0),
        "thumbnail_url": proj.thumbnail.url if proj.thumbnail else proj.thumbnail_data_url,
        "share_token": proj.share_token,
        "share_url": reverse("video_project_share", kwargs={"token": proj.share_token}),
        "editor_url": reverse("video_project_edit", kwargs={"pk": proj.pk}),
        "audio_tracks": tl.get("audio_tracks", []),
        "scenes": [
            _serialize_video_scene(s, scene_meta[i] if i < len(scene_meta) else None)
            for i, s in enumerate(raw_scenes)
        ],
    }


def _ensure_video_bootstrap():
    sync_seed_data(force=False)
    sync_assets_and_fonts(force=False)
    sync_video_seed_data(force=False, render_previews=True)


def video_template_gallery(request):
    _ensure_video_bootstrap()
    selected_category = request.GET.get("category", "").strip()
    selected_aspect = request.GET.get("aspect", "").strip()
    q = request.GET.get("q", "").strip()
    sort_mode = request.GET.get("sort", "featured").strip()

    items_list, available_categories = _collect_gallery_items(
        selected_category=selected_category,
        selected_aspect=selected_aspect,
        q=q,
        sort_mode=sort_mode,
    )
    for item in items_list:
        item["serialized_json"] = json.dumps(item)

    return render(
        request,
        "studio/video_gallery.html",
        {
            "templates": items_list,
            "categories": available_categories,
            "selected_category": selected_category,
            "selected_aspect": selected_aspect,
            "search_query": q,
            "sort_mode": sort_mode,
            "result_count": len(items_list),
        },
    )


def _video_studio_context(request, template=None, project=None, asset=None):
    _ensure_video_bootstrap()
    aspect = request.GET.get("aspect", "").strip()
    if aspect not in {"9:16", "16:9", "1:1"}:
        aspect = "9:16"

    fonts_qs = DesignFont.objects.filter(is_active=True)
    fonts = [
        {
            "name": f.name,
            "family": f.family,
            "category": f.category,
            "category_display": f.get_category_display(),
            "sample_text": f.sample_text,
            "font_file_url": f.font_file.url if f.font_file else "",
        }
        for f in fonts_qs
    ]
    custom_font_faces = [f for f in fonts if f["font_file_url"]]

    curated_audios = [_serialize_audio(a) for a in VideoAudio.objects.filter(is_active=True, is_curated=True)]
    user_audios = (
        [_serialize_audio(a) for a in VideoAudio.objects.filter(is_active=True, user=request.user)]
        if request.user.is_authenticated
        else []
    )

    if project:
        proj_data = _serialize_video_project(project)
        boot_aspect = proj_data["aspect_ratio"]
        boot_w, boot_h = proj_data["width"], proj_data["height"]
        boot_title = proj_data["title"]
        scenes = proj_data["scenes"]
        audio_tracks = proj_data["audio_tracks"]
        editable_fields = project.template.editable_fields if project.template else {}
    elif template:
        tpl_data = _serialize_video_template(template, include_scenes=True)
        boot_aspect = tpl_data["aspect_ratio"]
        boot_w, boot_h = tpl_data["width"], tpl_data["height"]
        boot_title = tpl_data["title"]
        scenes = tpl_data["scenes"]
        audio_tracks = []
        if tpl_data["default_music"]:
            dm = tpl_data["default_music"]
            audio_tracks.append({
                "id": f"aud_{dm['id']}",
                "audioId": dm["id"],
                "title": dm["title"],
                "url": dm["url"],
                "duration": dm["duration"],
                "startTime": 0.0,
                "trimStart": 0.0,
                "trimEnd": min(dm["duration"], tpl_data["duration"]),
                "volume": 0.8,
                "fadeIn": 0.6,
                "fadeOut": 1.0,
                "muted": False,
            })
        editable_fields = tpl_data["editable_fields"]
    elif asset:
        boot_aspect, boot_w, boot_h, boot_title, scenes = _build_asset_studio_scenes(asset)
        audio_tracks = []
        editable_fields = {}
    else:
        boot_aspect = aspect
        boot_w, boot_h = resolve_video_dimensions(boot_aspect, "1080p")
        boot_title = "Untitled Video Invitation"
        scenes = [{
            "id": "sc_blank_1",
            "order": 1,
            "name": "Scene 1",
            "duration": 5.0,
            "background_type": "gradient",
            "background_color": "#4a0e17",
            "background_secondary_color": "#1c050a",
            "background_url": "",
            "background_motion": "ken_burns_in",
            "transition_type": "fade",
            "transition_duration": 0.6,
            "effect_type": "golden_particles",
            "effect_speed": 1.0,
            "effect_intensity": 1.0,
            "elements": [
                {
                    "id": "el_blank_title",
                    "type": "text",
                    "layerName": "Invitation Heading",
                    "text": "You Are Invited",
                    "x": boot_w / 2,
                    "y": boot_h * 0.44,
                    "width": boot_w * 0.8,
                    "height": 140,
                    "fontFamily": "Playfair Display",
                    "fontSize": 72,
                    "fontWeight": "700",
                    "color": "#fff8eb",
                    "textAlign": "center",
                    "lineHeight": 1.2,
                    "letterSpacing": 1,
                    "opacity": 1.0,
                    "rotation": 0,
                    "startTime": 0.0,
                    "endTime": 5.0,
                    "animation": {"type": "fade_in", "duration": 0.9, "speed": 1.0},
                },
                {
                    "id": "el_blank_sub",
                    "type": "text",
                    "layerName": "Event Details",
                    "text": "Sunday, 18 February 2027 • 7:00 PM",
                    "x": boot_w / 2,
                    "y": boot_h * 0.58,
                    "width": boot_w * 0.78,
                    "height": 90,
                    "fontFamily": "DM Sans",
                    "fontSize": 34,
                    "fontWeight": "600",
                    "color": "#e5be73",
                    "textAlign": "center",
                    "lineHeight": 1.25,
                    "letterSpacing": 2,
                    "opacity": 1.0,
                    "rotation": 0,
                    "startTime": 0.4,
                    "endTime": 5.0,
                    "animation": {"type": "slide_up", "duration": 0.8, "speed": 1.0},
                },
            ],
        }]
        audio_tracks = []
        editable_fields = {}

    video_boot = {
        "project_id": project.id if project else None,
        "template_id": template.id if template else (project.template_id if project else None),
        "template_slug": template.slug if template else (project.template.slug if project and project.template else ""),
        "title": boot_title,
        "aspect_ratio": boot_aspect,
        "width": boot_w,
        "height": boot_h,
        "share_url": reverse("video_project_share", kwargs={"token": project.share_token}) if project else "",
        "is_authenticated": request.user.is_authenticated,
        "is_staff": request.user.is_authenticated and request.user.is_staff,
        "scenes": scenes,
        "audio_tracks": audio_tracks,
        "editable_fields": editable_fields,
        "fonts": fonts,
        "curated_audios": curated_audios,
        "user_audios": user_audios,
    }
    return {
        "video_boot": video_boot,
        "fonts": fonts,
        "custom_font_faces": custom_font_faces,
        "font_categories": DesignFont.FONT_CATEGORIES,
        "template_categories": Category.objects.filter(is_active=True).order_by("sort_order", "name"),
    }


def video_studio(request, slug=None, asset_slug=None):
    _ensure_video_bootstrap()
    tpl = None
    asset = None
    explicit_asset_slug = asset_slug or request.GET.get("asset", "").strip()
    tpl_slug = slug or request.GET.get("template", "").strip()
    if explicit_asset_slug:
        asset = get_object_or_404(VideoAsset, slug=explicit_asset_slug, is_active=True)
    elif tpl_slug:
        tpl = VideoTemplate.objects.filter(slug=tpl_slug, is_active=True).first()
        if not tpl:
            asset = get_object_or_404(VideoAsset, slug=tpl_slug, is_active=True)
    return render(request, "studio/video_studio.html", _video_studio_context(request, template=tpl, asset=asset))


@login_required
def video_project_edit(request, pk):
    _ensure_video_bootstrap()
    proj = get_object_or_404(VideoProject, pk=pk, user=request.user, is_trashed=False)
    return render(request, "studio/video_studio.html", _video_studio_context(request, project=proj))


def video_project_share(request, token):
    proj = get_object_or_404(VideoProject, share_token=token, is_trashed=False)
    latest_export = proj.exports.filter(status="completed").exclude(video_file="").first()
    proj_data = _serialize_video_project(proj)
    return render(
        request,
        "studio/video_share.html",
        {
            "project": proj,
            "project_data": proj_data,
            "latest_export": latest_export,
        },
    )


# =============================================================================
# VIDEO STUDIO API ENDPOINTS
# =============================================================================

@require_GET
def api_video_templates(request):
    _ensure_video_bootstrap()
    cat = request.GET.get("category", "").strip()
    aspect = request.GET.get("aspect", "").strip()
    q = request.GET.get("q", "").strip()
    sort_mode = request.GET.get("sort", "featured").strip()
    items, categories = _collect_gallery_items(selected_category=cat, selected_aspect=aspect, q=q, sort_mode=sort_mode)
    return JsonResponse({"results": items[:60], "categories": categories})


@require_GET
def api_video_template_detail(request, slug):
    tpl = VideoTemplate.objects.select_related("category", "default_music").filter(slug=slug, is_active=True).first()
    if tpl:
        return JsonResponse({"template": _serialize_video_template(tpl, include_scenes=True)})
    asset = get_object_or_404(VideoAsset, slug=slug, is_active=True)
    data = _serialize_video_asset_as_template(asset)
    aspect_ratio, boot_w, boot_h, boot_title, scenes = _build_asset_studio_scenes(asset)
    data["aspect_ratio"] = aspect_ratio
    data["width"] = boot_w
    data["height"] = boot_h
    data["title"] = boot_title
    data["scenes"] = scenes
    return JsonResponse({"template": data})


@require_GET
def api_video_assets(request):
    _ensure_video_bootstrap()
    kind = request.GET.get("type", "").strip()
    q = request.GET.get("q", "").strip()

    v_qs = VideoAsset.objects.filter(is_active=True)
    if kind and kind != "all":
        v_qs = v_qs.filter(asset_type=kind)
    if q:
        v_qs = v_qs.filter(Q(name__icontains=q) | Q(category__icontains=q))

    results = [
        {
            "id": f"va_{a.id}",
            "name": a.name,
            "asset_type": a.asset_type,
            "category": a.category,
            "file_url": a.file.url if a.file else "",
            "thumbnail_url": a.thumbnail.url if a.thumbnail else (a.file.url if a.file and a.asset_type == "image" else ""),
            "svg_content": a.svg_content,
            "duration": float(a.duration or 5.0),
            "width": a.width,
            "height": a.height,
            "metadata": a.metadata if isinstance(a.metadata, dict) else {},
        }
        for a in v_qs[:40]
    ]

    # Also bridge existing DesignAssets for elements, stickers, backgrounds, photos
    if kind in {"element", "sticker", "background", "image", ""}:
        d_qs = DesignAsset.objects.filter(is_active=True)
        if kind == "sticker":
            d_qs = d_qs.filter(asset_type="sticker")
        elif kind == "background":
            d_qs = d_qs.filter(asset_type="background")
        elif kind == "element":
            d_qs = d_qs.filter(asset_type__in=["element", "graphic"])
        elif kind == "image":
            d_qs = d_qs.filter(asset_type="element")
        if q:
            d_qs = d_qs.filter(Q(name__icontains=q) | Q(tags_text__icontains=q))
        for da in d_qs[:30]:
            results.append({
                "id": f"da_{da.id}",
                "name": da.name,
                "asset_type": da.asset_type,
                "category": da.category.slug if da.category else "general",
                "file_url": da.file.url if da.file else "",
                "thumbnail_url": da.thumbnail.url if da.thumbnail else "",
                "svg_content": da.svg_content,
                "duration": 5.0,
                "width": 240,
                "height": 240,
                "metadata": {},
            })

    return JsonResponse({"results": results})


def api_video_audio(request):
    _ensure_video_bootstrap()
    if request.method == "GET":
        qs = VideoAudio.objects.filter(is_active=True).filter(
            Q(is_curated=True) | (Q(user=request.user) if request.user.is_authenticated else Q(pk__isnull=True))
        )
        cat = request.GET.get("category", "").strip()
        if cat and cat != "all":
            qs = qs.filter(category=cat)
        return JsonResponse({"results": [_serialize_audio(a) for a in qs]})

    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed."}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to upload music tracks."}, status=401)

    up_file = request.FILES.get("file")
    if not up_file:
        return JsonResponse({"error": "No audio file provided."}, status=400)
    if up_file.size > MAX_AUDIO_BYTES:
        return JsonResponse({"error": "Audio file exceeds 20 MB limit."}, status=400)
    ext = os.path.splitext(up_file.name)[1].lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        return JsonResponse({"error": "Allowed audio formats: MP3, WAV, OGG, M4A, AAC."}, status=400)

    title = (request.POST.get("title") or os.path.splitext(up_file.name)[0])[:150]
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "-", up_file.name)
    raw = up_file.read()
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
        tf.write(raw)
        tmp_path = tf.name
    try:
        dur = _probe_media_duration(tmp_path, default_sec=15.0)
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass

    aud = VideoAudio(
        user=request.user,
        title=title,
        category="uploaded",
        duration=dur,
        is_curated=False,
        is_active=True,
    )
    aud.audio_file.save(safe_name, ContentFile(raw), save=True)
    return JsonResponse({"audio": _serialize_audio(aud)}, status=201)


@require_POST
def api_video_upload_media(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to upload photos or video clips."}, status=401)
    up_file = request.FILES.get("file")
    if not up_file:
        return JsonResponse({"error": "No file provided."}, status=400)
    ext = os.path.splitext(up_file.name)[1].lower()
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "-", up_file.name)
    title = (request.POST.get("title") or os.path.splitext(up_file.name)[0])[:140]

    if ext in ALLOWED_VIDEO_EXTS:
        if up_file.size > MAX_VIDEO_BYTES:
            return JsonResponse({"error": "Video exceeds 45 MB limit."}, status=400)
        raw = up_file.read()
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
            tf.write(raw)
            tmp_path = tf.name
        try:
            dur = _probe_media_duration(tmp_path, default_sec=6.0)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        va = VideoAsset(
            name=title,
            asset_type="video",
            category="uploaded",
            duration=dur,
            is_active=True,
        )
        va.file.save(safe_name, ContentFile(raw), save=True)
        return JsonResponse({
            "asset": {
                "id": f"va_{va.id}",
                "name": va.name,
                "asset_type": "video",
                "file_url": va.file.url,
                "thumbnail_url": "",
                "duration": va.duration,
            }
        }, status=201)

    if ext in ALLOWED_IMAGE_EXTS:
        if up_file.size > 10 * 1024 * 1024:
            return JsonResponse({"error": "Image exceeds 10 MB limit."}, status=400)
        raw = up_file.read()
        width = 0
        height = 0
        if ext == ".svg":
            try:
                clean = _sanitize_svg(raw)
            except ValueError as err:
                return JsonResponse({"error": str(err)}, status=400)
            content = ContentFile(clean, name=safe_name)
        else:
            img = Image.open(io.BytesIO(raw))
            img = ImageOps.exif_transpose(img)
            img.load()
            if img.width > 2160 or img.height > 2160:
                img.thumbnail((2160, 2160), Image.Resampling.LANCZOS)
            width, height = img.size
            out = io.BytesIO()
            fmt = "PNG" if ext == ".png" else ("WEBP" if ext == ".webp" else "JPEG")
            if fmt == "JPEG" and img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(out, format=fmt, quality=90)
            content = ContentFile(out.getvalue(), name=safe_name)

        va = VideoAsset(
            name=title,
            asset_type="image",
            category="uploaded",
            width=width,
            height=height,
            is_active=True,
        )
        va.file.save(safe_name, content, save=True)
        return JsonResponse({
            "asset": {
                "id": f"va_{va.id}",
                "name": va.name,
                "asset_type": "image",
                "file_url": va.file.url,
                "thumbnail_url": va.file.url,
                "width": width,
                "height": height,
            }
        }, status=201)

    return JsonResponse({"error": "Unsupported file format."}, status=400)


@require_GET
def api_video_projects_list(request):
    if not request.user.is_authenticated:
        return JsonResponse({"results": [], "authenticated": False})
    qs = VideoProject.objects.filter(user=request.user, is_trashed=False).prefetch_related("scenes")[:40]
    return JsonResponse({
        "authenticated": True,
        "results": [
            {
                "id": p.id,
                "title": p.title,
                "aspect_ratio": p.aspect_ratio,
                "duration": p.duration,
                "scene_count": p.scenes.count(),
                "thumbnail_url": p.thumbnail.url if p.thumbnail else p.thumbnail_data_url,
                "editor_url": reverse("video_project_edit", kwargs={"pk": p.pk}),
                "share_url": reverse("video_project_share", kwargs={"token": p.share_token}),
                "updated_at": p.updated_at.strftime("%d %b %Y, %I:%M %p"),
            }
            for p in qs
        ],
    })


@require_POST
def api_video_project_save(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to save your video invitation."}, status=401)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    scenes_in = payload.get("scenes")
    if not isinstance(scenes_in, list) or not scenes_in:
        return JsonResponse({"error": "At least one scene is required."}, status=400)

    aspect = payload.get("aspect_ratio", "9:16")
    if aspect not in {"9:16", "16:9", "1:1"}:
        aspect = "9:16"
    width, height = resolve_video_dimensions(aspect, "1080p")
    title = str(payload.get("title") or "Untitled Video Invitation")[:160]
    total_dur = round(sum(max(0.5, float(s.get("duration") or 4.0)) for s in scenes_in), 2)
    audio_tracks = payload.get("audio_tracks") if isinstance(payload.get("audio_tracks"), list) else []

    thumb = str(payload.get("thumbnail_data_url") or "")
    if thumb and not thumb.startswith("data:image/"):
        thumb = ""
    if len(thumb) > 650_000:
        thumb = ""

    proj_id = None if payload.get("save_as_new") else payload.get("project_id")
    tpl = None
    tpl_slug = payload.get("template_slug")
    if tpl_slug:
        tpl = VideoTemplate.objects.filter(slug=tpl_slug).first()

    scene_meta = [
        {
            "background_fit": sc.get("background_fit") if sc.get("background_fit") in {"cover", "contain", "fill"} else "cover",
            "background_transparent": bool(sc.get("background_transparent", False)),
            "background_muted": bool(sc.get("background_muted", True)),
            "background_volume": float(sc.get("background_volume", 1.0) if sc.get("background_volume") is not None else 1.0),
            "background_loop": bool(sc.get("background_loop", True)),
        }
        for sc in scenes_in
    ]
    timeline_data = {"audio_tracks": audio_tracks, "scene_meta": scene_meta}

    with transaction.atomic():
        if proj_id:
            proj = get_object_or_404(VideoProject, pk=proj_id, user=request.user)
            proj.title = title
            proj.aspect_ratio = aspect
            proj.width = width
            proj.height = height
            proj.duration = total_dur
            proj.timeline_json = timeline_data
            if thumb:
                proj.thumbnail_data_url = thumb
            proj.save()
        else:
            proj = VideoProject.objects.create(
                user=request.user,
                template=tpl,
                title=title,
                aspect_ratio=aspect,
                width=width,
                height=height,
                duration=total_dur,
                thumbnail_data_url=thumb,
                timeline_json=timeline_data,
            )

        proj.scenes.all().delete()
        scene_objs = []
        for idx, sc in enumerate(scenes_in, start=1):
            scene_objs.append(
                VideoScene(
                    project=proj,
                    order=idx,
                    name=str(sc.get("name") or f"Scene {idx}")[:100],
                    duration=max(0.5, min(60.0, float(sc.get("duration") or 4.0))),
                    background_type=sc.get("background_type") if sc.get("background_type") in {"color", "gradient", "image", "video"} else "gradient",
                    background_color=str(sc.get("background_color") or "#4a0e17")[:20],
                    background_secondary_color=str(sc.get("background_secondary_color") or "#1f050a")[:20],
                    background_url=str(sc.get("background_url") or "")[:500],
                    background_motion=sc.get("background_motion") or "none",
                    transition_type=sc.get("transition_type") or "fade",
                    transition_duration=max(0.0, min(2.5, float(sc.get("transition_duration") or 0.6))),
                    effect_type=sc.get("effect_type") or "none",
                    effect_speed=max(0.2, min(3.0, float(sc.get("effect_speed") or 1.0))),
                    effect_intensity=max(0.2, min(2.5, float(sc.get("effect_intensity") or 1.0))),
                    elements_json=sc.get("elements") if isinstance(sc.get("elements"), list) else [],
                )
            )
        VideoScene.objects.bulk_create(scene_objs)

    return JsonResponse({
        "saved": True,
        "project_id": proj.id,
        "title": proj.title,
        "duration": proj.duration,
        "share_url": reverse("video_project_share", kwargs={"token": proj.share_token}),
        "editor_url": reverse("video_project_edit", kwargs={"pk": proj.id}),
        "updated_at": proj.updated_at.strftime("%I:%M %p"),
    })


@login_required
@require_POST
def api_video_project_delete(request, pk):
    proj = get_object_or_404(VideoProject, pk=pk, user=request.user)
    proj.delete()
    return JsonResponse({"deleted": True, "id": pk})


def _export_temp_dir(export_id):
    base = os.path.join(str(settings.MEDIA_ROOT), "tmp_video_exports")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, f"exp_{export_id}")


@require_POST
def api_video_export_init(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    resolution = payload.get("resolution", "1080p")
    if resolution not in {"720p", "1080p"}:
        resolution = "1080p"
    aspect = payload.get("aspect_ratio", "9:16")
    if aspect not in {"9:16", "16:9", "1:1"}:
        aspect = "9:16"
    dur = max(0.5, min(180.0, float(payload.get("duration") or 12.0)))

    proj = None
    if request.user.is_authenticated and payload.get("project_id"):
        proj = VideoProject.objects.filter(pk=payload.get("project_id"), user=request.user).first()

    exp = VideoExport.objects.create(
        project=proj,
        user=request.user if request.user.is_authenticated else None,
        resolution=resolution,
        aspect_ratio=aspect,
        format="mp4",
        status="processing",
        duration=dur,
    )
    tdir = _export_temp_dir(exp.id)
    os.makedirs(tdir, exist_ok=True)
    return JsonResponse({"export_id": exp.id, "resolution": resolution, "aspect_ratio": aspect})


@require_POST
def api_video_export_frames(request, pk):
    exp = get_object_or_404(VideoExport, pk=pk)
    if exp.user_id and request.user.is_authenticated and exp.user_id != request.user.id:
        return JsonResponse({"error": "Forbidden"}, status=403)
    tdir = _export_temp_dir(exp.id)
    os.makedirs(tdir, exist_ok=True)

    saved_count = 0
    for key, fobj in request.FILES.items():
        if not re.fullmatch(r"frame_\d{5}\.(jpg|jpeg|png)", fobj.name.lower()):
            continue
        out_path = os.path.join(tdir, fobj.name.lower())
        with open(out_path, "wb") as dest:
            for chunk in fobj.chunks():
                dest.write(chunk)
        saved_count += 1
    return JsonResponse({"received": saved_count})


@require_POST
def api_video_export_finalize(request, pk):
    exp = get_object_or_404(VideoExport, pk=pk)
    if exp.user_id and request.user.is_authenticated and exp.user_id != request.user.id:
        return JsonResponse({"error": "Forbidden"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        payload = {}

    fps = max(10, min(30, int(payload.get("fps") or 20)))
    total_dur = max(0.5, float(payload.get("duration") or exp.duration or 12.0))
    audio_tracks = payload.get("audio_tracks") if isinstance(payload.get("audio_tracks"), list) else []
    tdir = _export_temp_dir(exp.id)

    try:
        out_mp4 = os.path.join(tdir, f"inviteora_{exp.id}.mp4")
        encode_frames_to_mp4(tdir, fps, out_mp4, total_dur, audio_tracks=audio_tracks)
        with open(out_mp4, "rb") as vf:
            exp.video_file.save(f"inviteora_video_{exp.id}_{exp.resolution}.mp4", ContentFile(vf.read()), save=False)
        exp.file_size = exp.video_file.size
        exp.duration = total_dur
        exp.status = "completed"
        exp.completed_at = timezone.now()
        exp.save()
    except Exception as exc:
        exp.status = "failed"
        exp.error_message = str(exc)
        exp.save()
        return JsonResponse({"error": f"MP4 rendering failed: {exc}"}, status=500)
    finally:
        shutil.rmtree(tdir, ignore_errors=True)

    return JsonResponse({
        "export_id": exp.id,
        "status": exp.status,
        "file_size": exp.file_size,
        "video_url": exp.video_file.url,
        "download_url": reverse("api_video_export_download", kwargs={"pk": exp.id}),
    })


@require_POST
def api_video_export_server(request):
    """Pure server-side MP4 render endpoint (Pillow + FFmpeg) for headless/API export."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    resolution = payload.get("resolution", "720p")
    if resolution not in {"720p", "1080p"}:
        resolution = "720p"
    aspect = payload.get("aspect_ratio", "9:16")
    if aspect not in {"9:16", "16:9", "1:1"}:
        aspect = "9:16"
    scenes = payload.get("scenes") if isinstance(payload.get("scenes"), list) else []
    audio_tracks = payload.get("audio_tracks") if isinstance(payload.get("audio_tracks"), list) else []

    proj = None
    if request.user.is_authenticated and payload.get("project_id"):
        proj = VideoProject.objects.filter(pk=payload.get("project_id"), user=request.user).first()
        if not scenes and proj:
            scenes = [_serialize_video_scene(s) for s in proj.scenes.all().order_by("order", "id")]
            if not audio_tracks and isinstance(proj.timeline_json, dict):
                audio_tracks = proj.timeline_json.get("audio_tracks", [])

    if not scenes:
        return JsonResponse({"error": "At least one scene is required to render MP4."}, status=400)

    w, h = resolve_video_dimensions(aspect, resolution)
    ref_w, ref_h = resolve_video_dimensions(aspect, "1080p")
    total_dur = sum(max(0.5, float(s.get("duration") or 4.0)) for s in scenes)

    exp = VideoExport.objects.create(
        project=proj,
        user=request.user if request.user.is_authenticated else None,
        resolution=resolution,
        aspect_ratio=aspect,
        format="mp4",
        status="processing",
        duration=total_dur,
    )
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_mp4 = os.path.join(tmpdir, f"export_{exp.id}.mp4")
            render_scenes_to_mp4(
                scenes,
                w,
                h,
                out_mp4,
                audio_tracks=audio_tracks,
                fps=int(payload.get("fps") or 18),
                ref_w=ref_w,
                ref_h=ref_h,
            )
            with open(out_mp4, "rb") as vf:
                exp.video_file.save(f"inviteora_video_{exp.id}_{resolution}.mp4", ContentFile(vf.read()), save=False)
        exp.file_size = exp.video_file.size
        exp.status = "completed"
        exp.completed_at = timezone.now()
        exp.save()
    except Exception as exc:
        exp.status = "failed"
        exp.error_message = str(exc)
        exp.save()
        return JsonResponse({"error": f"Server MP4 render failed: {exc}"}, status=500)

    return JsonResponse({
        "export_id": exp.id,
        "status": exp.status,
        "file_size": exp.file_size,
        "video_url": exp.video_file.url,
        "download_url": reverse("api_video_export_download", kwargs={"pk": exp.id}),
    })


def api_video_export_download(request, pk):
    exp = get_object_or_404(VideoExport, pk=pk, status="completed")
    if not exp.video_file:
        return HttpResponse(status=404)
    title_slug = slugify(exp.project.title) if exp.project else f"inviteora-video-{exp.id}"
    filename = f"{title_slug or 'inviteora-video'}-{exp.resolution}.mp4"
    resp = FileResponse(exp.video_file.open("rb"), content_type="video/mp4")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp
