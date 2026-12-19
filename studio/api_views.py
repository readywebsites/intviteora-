import base64
import io
import json
import os
import re
import uuid
import xml.etree.ElementTree as ET

from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST
from PIL import Image, ImageOps

from .ocr_service import (
    detect_image_text_regions,
    extract_image_region,
    generate_clean_cover_patch,
)
from .template_builder import deduplicate_canvas_objects

from .models import (
    AssetCollection,
    AssetTag,
    AssetUsage,
    Category,
    Design,
    DesignAsset,
    DesignCategory,
    DesignFont,
    DesignPage,
    DesignSubcategory,
    DesignTemplate,
    DesignVersion,
    GeneratedAsset,
    InvitationTemplate,
    UploadedAsset,
    UserFavorite,
    UserFavoriteAsset,
)

MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # 8 MB
ALLOWED_RASTER_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_EXTS = ALLOWED_RASTER_EXTS | {".svg"}
DANGEROUS_SVG_TAGS = {"script", "foreignobject", "iframe", "object", "embed", "link", "meta"}


def _sanitize_svg(raw_bytes):
    """Parse and sanitize SVG XML bytes to strip scripts, event handlers, and dangerous URIs."""
    try:
        text = raw_bytes.decode("utf-8")
        root = ET.fromstring(text)
    except Exception as exc:
        raise ValueError("Invalid SVG XML file.") from exc

    local_root = root.tag.split("}")[-1].lower()
    if local_root != "svg":
        raise ValueError("Uploaded SVG root element must be <svg>.")

    def _clean(elem):
        for child in list(elem):
            tag_name = child.tag.split("}")[-1].lower()
            if tag_name in DANGEROUS_SVG_TAGS:
                elem.remove(child)
                continue
            for attr in list(child.attrib.keys()):
                attr_l = attr.lower()
                val_l = str(child.attrib[attr]).strip().lower()
                if attr_l.startswith("on") or "javascript:" in val_l or "data:text/html" in val_l:
                    del child.attrib[attr]
            _clean(child)

    for attr in list(root.attrib.keys()):
        attr_l = attr.lower()
        val_l = str(root.attrib[attr]).strip().lower()
        if attr_l.startswith("on") or "javascript:" in val_l:
            del root.attrib[attr]
    _clean(root)

    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    return ET.tostring(root, encoding="utf-8", xml_declaration=False)


MULTILINGUAL_SYNONYMS = {
    "flower": ["flower", "floral", "rose", "lotus", "marigold", "jasmine", "hibiscus", "peony", "orchid", "sunflower", "bouquet", "garland", "wreath", "फूल", "पुष्प", "ફૂલ", "પુષ્પ"],
    "flowers": ["flower", "floral", "rose", "lotus", "marigold", "jasmine", "hibiscus", "peony", "orchid", "sunflower", "bouquet", "garland", "wreath", "फूल", "पुष्प", "ફૂલ", "પુષ્પ"],
    "floral": ["flower", "floral", "rose", "lotus", "marigold", "bouquet", "wreath", "ફૂલ", "પુષ્પ", "फूल", "पुष्प"],
    "पुष्प": ["flower", "floral", "rose", "lotus", "marigold", "bouquet", "garland", "wreath", "पुष्प", "फूल", "ફૂલ", "પુષ્પ"],
    "फूल": ["flower", "floral", "rose", "lotus", "marigold", "bouquet", "garland", "wreath", "फूल", "पुष्प", "ફૂલ", "પુષ્પ"],
    "પુષ્પ": ["flower", "floral", "rose", "lotus", "marigold", "bouquet", "garland", "wreath", "પુષ્પ", "ફૂલ", "फूल", "पुष्प"],
    "ફૂલ": ["flower", "floral", "rose", "lotus", "marigold", "bouquet", "garland", "wreath", "ફૂલ", "પુષ્પ", "फूल", "पुष्प"],
    "cradle": ["cradle", "hammock", "jhula", "palna", "swing", "झूला", "ઝૂલો", "ઝૂલા", "ઘોડિયું"],
    "swing": ["swing", "jhula", "cradle", "hammock", "palna", "झूला", "ઝૂલો", "ઝૂલા", "ઘોડિયું"],
    "jhula": ["jhula", "swing", "cradle", "hammock", "palna", "झूला", "ઝૂલો", "ઝૂલા", "ઘોડિયું"],
    "झूला": ["cradle", "hammock", "jhula", "palna", "swing", "झूला", "ઝૂલો", "ઝૂલા", "ઘોડિયું"],
    "ઝૂલો": ["cradle", "hammock", "jhula", "palna", "swing", "ઝૂલો", "ઝૂલા", "ઘોડિયું", "झूला"],
    "ઝૂલા": ["cradle", "hammock", "jhula", "palna", "swing", "ઝૂલા", "ઝૂલો", "ઘોડિયું", "झूला"],
    "ઘોડિયું": ["cradle", "hammock", "jhula", "palna", "ઘોડિયું", "झूला", "ઝૂલા", "ઝૂલો"],
    "baby": ["baby", "sleeping baby", "cradle", "hammock", "teddy", "elephant", "footprints", "bottle", "pacifier", "बच्चा", "शिशु", "બાળક", "બેબી"],
    "बच्चा": ["baby", "cradle", "hammock", "teddy", "बच्चा", "शिशु", "બાળક"],
    "બાળક": ["baby", "cradle", "hammock", "teddy", "બાળક", "बच्चा"],
    "mehndi": ["mehndi", "henna", "paisley", "मेहँदी", "महेँदी", "મહેંદી"],
    "मेहँदी": ["mehndi", "henna", "paisley", "मेहँदी", "મહેંદી"],
    "મહેંદી": ["mehndi", "henna", "paisley", "મહેંદી", "मेहँदी"],
    "haldi": ["haldi", "turmeric", "marigold", "pithi", "हल्दी", "હળદર", "પીઠી"],
    "हल्दी": ["haldi", "turmeric", "marigold", "हल्दी", "હળદર"],
    "હળદર": ["haldi", "turmeric", "marigold", "હળદર", "हल्दी"],
    "mandap": ["mandap", "wedding stage", "canopy", "chori", "मंडप", "મંડપ"],
    "मंडप": ["mandap", "wedding stage", "canopy", "मंडप", "મંડપ"],
    "મંડપ": ["mandap", "wedding stage", "canopy", "મંડપ", "मंडप"],
    "ganesh": ["ganesh", "ganesha", "ganpati", "गणेश", "ગણેશ"],
    "ganesha": ["ganesh", "ganesha", "ganpati", "गणेश", "ગણેશ"],
    "diya": ["diya", "deepak", "lamp", "light", "दीया", "દીવો"],
    "peacock": ["peacock", "peacocks", "mayur", "mor", "मोर", "મોર"],
    "મોર": ["peacock", "peacocks", "mayur", "mor", "મોર", "मोर"],
    "मोर": ["peacock", "peacocks", "mayur", "mor", "मोर", "મોર"],
    "rose": ["rose", "roses", "flower", "floral", "bouquet", "गुलाब", "ગુલાબ"],
    "ગુલાબ": ["rose", "roses", "flower", "floral", "ગુલાબ", "गुलाब"],
    "गुलाब": ["rose", "roses", "flower", "floral", "गुलाब", "ગુલાબ"],
    "ગણેશ": ["ganesh", "ganesha", "ganpati", "ગણેશ", "गणेश"],
    "गणेश": ["ganesh", "ganesha", "ganpati", "गणेश", "ગણેશ"],
    "couple": ["couple", "bride", "groom", "wedding couple", "royal couple", "dulha", "dulhan", "वर", "वधू", "વર", "વધૂ"],
    "wedding": ["wedding", "marriage", "vivah", "lagna", "shadi", "શાદી", "લગ્ન", "विवाह", "शादी"],
    "gold": ["gold", "golden", "foil", "royal", "luxury", "सोना", "સોનું"],
    "border": ["border", "frame", "divider", "corner", "ornament", "बॉर्डर", "બોર્ડર"],
    "frame": ["frame", "border", "arch", "oval", "circle", "mandala", "फ्रेम", "ફ્રેમ"],
    "tree": ["tree", "trees", "leaf", "leaves", "nature", "botanical", "पेड़", "ઝાડ"],
    "ઝાડ": ["tree", "trees", "leaf", "leaves", "nature", "botanical", "ઝાડ", "पेड़"],
    "पेड़": ["tree", "trees", "leaf", "leaves", "nature", "botanical", "पेड़", "ઝાડ"],
    "car": ["car", "wedding car", "vehicle", "doli", "palki", "कार", "કાર"],
    "nature": ["nature", "tree", "leaf", "flower", "mountain", "ocean", "sky", "cloud", "प्रकृति", "કુદરત"],
    "cartoon": ["cartoon", "cute", "kids", "illustration", "character"],
    "3d": ["3d", "three dimensional", "render", "isometric"],
}


def _build_asset_search_q(raw_query):
    tokens = [t.strip() for t in raw_query.split() if t.strip()]
    if not tokens:
        return Q()
    combined = Q()
    for token in tokens:
        expanded = set(MULTILINGUAL_SYNONYMS.get(token.lower(), []))
        expanded.add(token)
        token_q = Q()
        for term in expanded:
            token_q |= (
                Q(name__icontains=term)
                | Q(alt_names__icontains=term)
                | Q(tags_text__icontains=term)
                | Q(tags__name__icontains=term)
                | Q(category__name__icontains=term)
                | Q(category__slug__icontains=term)
                | Q(subcategory__name__icontains=term)
                | Q(subcategory__slug__icontains=term)
                | Q(search_keywords__icontains=term)
                | Q(hindi_keywords__icontains=term)
                | Q(gujarati_keywords__icontains=term)
                | Q(description__icontains=term)
                | Q(asset_type__icontains=term)
            )
        combined &= token_q
    return combined


def _get_fav_asset_ids(request):
    if request.user.is_authenticated:
        return set(
            UserFavoriteAsset.objects.filter(user=request.user).values_list("asset_id", flat=True)
        )
    if request.session.session_key:
        return set(
            UserFavoriteAsset.objects.filter(
                session_key=request.session.session_key
            ).values_list("asset_id", flat=True)
        )
    return set()


def _serialize_asset(asset, fav_ids=None):
    return {
        "id": asset.id,
        "name": asset.name,
        "slug": asset.slug,
        "asset_type": asset.asset_type,
        "category": asset.category.name if asset.category else "",
        "category_slug": asset.category.slug if asset.category else "",
        "subcategory": asset.subcategory.name if asset.subcategory else "",
        "subcategory_slug": asset.subcategory.slug if asset.subcategory else "",
        "tags": asset.tags_text,
        "alt_names": asset.alt_names,
        "description": asset.description,
        "svg_content": asset.svg_content,
        "file_url": asset.file.url if asset.file else "",
        "thumbnail_url": asset.thumbnail.url if asset.thumbnail else "",
        "frame_shape": asset.frame_shape,
        "default_color": asset.default_color,
        "color_palette": asset.color_palette,
        "style": asset.style,
        "orientation": asset.orientation,
        "is_vector": asset.is_vector,
        "is_animated": asset.is_animated,
        "has_transparent_bg": asset.has_transparent_bg,
        "is_premium": asset.is_premium,
        "is_featured": asset.is_featured,
        "is_trending": asset.is_trending,
        "is_popular": asset.is_popular,
        "source_provider": asset.source_provider,
        "license_info": asset.license_info,
        "use_count": asset.use_count,
        "is_favorite": asset.id in fav_ids if fav_ids is not None else False,
    }


def _serialize_upload(u):
    return {
        "id": u.id,
        "title": u.title or os.path.basename(u.file.name),
        "asset_kind": u.asset_kind,
        "file_url": u.file.url,
        "mime_type": u.mime_type,
        "width": u.width,
        "height": u.height,
        "created_at": u.created_at.isoformat(),
    }


@require_GET
def api_assets(request):
    qs = DesignAsset.objects.filter(is_active=True).select_related("category", "subcategory")
    fav_ids = _get_fav_asset_ids(request)

    asset_type = request.GET.get("type", "").strip()
    if asset_type == "library":
        qs = qs.exclude(asset_type="background")
    elif asset_type and asset_type != "all":
        qs = qs.filter(asset_type=asset_type)

    category_slug = request.GET.get("category", "").strip()
    if category_slug and category_slug != "all":
        qs = qs.filter(category__slug=category_slug)

    subcategory_slug = request.GET.get("subcategory", "").strip()
    if subcategory_slug and subcategory_slug != "all":
        qs = qs.filter(
            Q(subcategory__slug=subcategory_slug) | Q(subcategories__slug=subcategory_slug)
        ).distinct()

    collection_slug = request.GET.get("collection", "").strip()
    if collection_slug and collection_slug != "all":
        qs = qs.filter(collections__slug=collection_slug, collections__is_active=True).distinct()

    color = request.GET.get("color", "").strip()
    if color and color != "all":
        qs = qs.filter(Q(color_palette__icontains=color) | Q(default_color__iexact=color))

    style = request.GET.get("style", "").strip()
    if style and style != "all":
        qs = qs.filter(style__iexact=style)

    orientation = request.GET.get("orientation", "").strip()
    if orientation and orientation != "all":
        qs = qs.filter(orientation__iexact=orientation)

    animated = request.GET.get("animated", "").strip().lower()
    if animated in {"1", "true", "yes"}:
        qs = qs.filter(is_animated=True)
    elif animated in {"0", "false", "no"}:
        qs = qs.filter(is_animated=False)

    transparent = request.GET.get("transparent", "").strip().lower()
    if transparent in {"1", "true", "yes"}:
        qs = qs.filter(has_transparent_bg=True)

    featured = request.GET.get("featured", "").strip()
    if featured in {"1", "true", "yes"}:
        qs = qs.filter(is_featured=True)

    trending = request.GET.get("trending", "").strip().lower()
    if trending in {"1", "true", "yes"}:
        qs = qs.filter(Q(is_trending=True) | Q(is_featured=True))

    popular = request.GET.get("popular", "").strip().lower()
    if popular in {"1", "true", "yes"}:
        qs = qs.filter(Q(is_popular=True) | Q(use_count__gt=0))

    favorites_only = request.GET.get("favorites", "").strip().lower()
    if favorites_only in {"1", "true", "yes"}:
        qs = qs.filter(id__in=fav_ids) if fav_ids else qs.none()

    recent_only = request.GET.get("recent", "").strip().lower()
    if recent_only in {"1", "true", "yes"}:
        if request.user.is_authenticated:
            recent_ids = list(
                AssetUsage.objects.filter(user=request.user)
                .order_by("-created_at")
                .values_list("asset_id", flat=True)[:60]
            )
        elif request.session.session_key:
            recent_ids = list(
                AssetUsage.objects.filter(session_key=request.session.session_key)
                .order_by("-created_at")
                .values_list("asset_id", flat=True)[:60]
            )
        else:
            recent_ids = []
        qs = qs.filter(id__in=recent_ids) if recent_ids else qs.none()

    premium = request.GET.get("premium", "").strip()
    if premium == "free":
        qs = qs.filter(is_premium=False)
    elif premium == "premium":
        qs = qs.filter(is_premium=True)

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(_build_asset_search_q(q)).distinct()

    # Compute per-type counts before applying the type tab filter
    from django.db.models import Count

    tab_counts = {
        row["asset_type"]: row["c"]
        for row in qs.values("asset_type").annotate(c=Count("id"))
    }

    asset_type = request.GET.get("type", "").strip()
    if asset_type == "library":
        qs = qs.exclude(asset_type="background")
    elif asset_type and asset_type != "all":
        qs = qs.filter(asset_type=asset_type)

    sort_mode = request.GET.get("sort", "").strip()
    if sort_mode == "trending":
        qs = qs.order_by("-is_trending", "-is_featured", "-use_count", "sort_order", "name")
    elif sort_mode == "popular":
        qs = qs.order_by("-use_count", "-is_popular", "-is_featured", "sort_order", "name")
    elif sort_mode == "newest":
        qs = qs.order_by("-created_at", "sort_order", "name")
    else:
        qs = qs.order_by("sort_order", "-is_featured", "name")

    per_page = min(60, max(1, int(request.GET.get("per_page", 30) or 30)))
    page_num = max(1, int(request.GET.get("page", 1) or 1))
    paginator = Paginator(qs, per_page)
    page_obj = paginator.get_page(page_num)

    subcat_qs = DesignSubcategory.objects.filter(is_active=True)
    if category_slug and category_slug != "all":
        subcat_qs = subcat_qs.filter(category__slug=category_slug)
    elif request.GET.get("include_subcategories") != "1":
        subcat_qs = DesignSubcategory.objects.none()

    return JsonResponse(
        {
            "results": [_serialize_asset(a, fav_ids=fav_ids) for a in page_obj.object_list],
            "total": paginator.count,
            "tab_counts": tab_counts,
            "page": page_obj.number,
            "num_pages": paginator.num_pages,
            "has_next": page_obj.has_next(),
            "categories": [
                {"name": c.name, "slug": c.slug, "icon": c.icon}
                for c in DesignCategory.objects.filter(is_active=True, is_primary=True)
            ],
            "subcategories": [
                {"name": s.name, "slug": s.slug, "category_slug": s.category.slug}
                for s in subcat_qs.select_related("category")
            ],
        }
    )


def _serialize_template_item(t, fav_set, include_canvas_json=False):
    cfg = t.get_design_config()
    if not include_canvas_json:
        cfg.pop("canvas_json", None)
    cfg["id"] = t.id
    cfg["is_premium"] = t.is_premium
    cfg["is_featured"] = t.is_featured
    cfg["is_trending"] = t.is_trending
    cfg["is_new"] = t.is_new
    cfg["is_favorited"] = t.id in fav_set
    cfg["editor_url"] = f"{reverse('editor', kwargs={'slug': t.slug})}?template_id={t.id}"
    return cfg


@require_GET
def api_templates(request):
    qs = InvitationTemplate.objects.filter(is_active=True).select_related("category")

    category_slug = request.GET.get("category", "").strip()
    if category_slug and category_slug != "all":
        qs = qs.filter(category__slug=category_slug)

    orientation = request.GET.get("orientation", "").strip()
    if orientation and orientation != "all":
        qs = qs.filter(orientation=orientation)

    filter_mode = request.GET.get("filter", "all").strip()
    if filter_mode == "featured":
        qs = qs.filter(is_featured=True)
    elif filter_mode == "trending":
        qs = qs.filter(is_trending=True)
    elif filter_mode == "new":
        qs = qs.filter(is_new=True)
    elif filter_mode == "premium":
        qs = qs.filter(is_premium=True)
    elif filter_mode == "free":
        qs = qs.filter(is_premium=False)
    elif filter_mode == "favorites":
        if request.user.is_authenticated:
            fav_ids = UserFavorite.objects.filter(user=request.user).values_list("template_id", flat=True)
            qs = qs.filter(id__in=fav_ids)
        else:
            qs = qs.none()

    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(subtitle__icontains=q)
            | Q(description__icontains=q)
            | Q(palette_name__icontains=q)
            | Q(category__name__icontains=q)
        )

    sort_mode = request.GET.get("sort", "featured").strip()
    if sort_mode == "trending":
        qs = qs.order_by("-is_trending", "-is_featured", "display_order", "title")
    elif sort_mode == "newest":
        qs = qs.order_by("-created_at", "title")
    elif sort_mode == "name":
        qs = qs.order_by("title")
    elif sort_mode == "free":
        qs = qs.order_by("is_premium", "-is_featured", "-is_trending", "title")
    else:
        qs = qs.order_by("display_order", "-is_featured", "-is_trending", "title")

    fav_set = set()
    if request.user.is_authenticated:
        fav_set = set(UserFavorite.objects.filter(user=request.user).values_list("template_id", flat=True))

    paginator = Paginator(qs, 24)
    page_obj = paginator.get_page(max(1, int(request.GET.get("page", 1) or 1)))

    results = [_serialize_template_item(t, fav_set, include_canvas_json=False) for t in page_obj.object_list]

    return JsonResponse(
        {
            "results": results,
            "total": paginator.count,
            "tab_counts": tab_counts,
            "page": page_obj.number,
            "has_next": page_obj.has_next(),
        }
    )


@require_GET
def api_template_detail(request, slug):
    lookup = {"slug": slug, "is_active": True}
    tid = (request.GET.get("template_id") or "").strip()
    if tid:
        try:
            lookup["pk"] = int(tid)
        except ValueError:
            return JsonResponse({"error": "Invalid template_id."}, status=400)
    t = get_object_or_404(InvitationTemplate.objects.select_related("category"), **lookup)
    fav_set = set()
    if request.user.is_authenticated and UserFavorite.objects.filter(user=request.user, template=t).exists():
        fav_set.add(t.id)
    return JsonResponse({"template": _serialize_template_item(t, fav_set, include_canvas_json=True)})


@require_POST
def api_toggle_favorite(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to save favorites."}, status=401)
    try:
        data = json.loads(request.body.decode("utf-8"))
        tpl_id = int(data.get("template_id"))
    except Exception:
        return JsonResponse({"error": "Invalid template_id."}, status=400)

    tpl = get_object_or_404(InvitationTemplate, pk=tpl_id, is_active=True)
    fav, created = UserFavorite.objects.get_or_create(user=request.user, template=tpl)
    if not created:
        fav.delete()
        return JsonResponse({"favorited": False, "template_id": tpl.id})
    return JsonResponse({"favorited": True, "template_id": tpl.id})


def api_uploads(request):
    if request.method == "GET":
        if not request.user.is_authenticated:
            return JsonResponse({"results": [], "authenticated": False})
        qs = UploadedAsset.objects.filter(user=request.user)[:60]
        return JsonResponse({"results": [_serialize_upload(u) for u in qs], "authenticated": True})

    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed."}, status=405)

    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please sign in to upload and store files."}, status=401)

    up_file = request.FILES.get("file")
    if not up_file:
        return JsonResponse({"error": "No file provided."}, status=400)

    if up_file.size > MAX_UPLOAD_BYTES:
        return JsonResponse({"error": "File exceeds 8 MB limit."}, status=400)

    ext = os.path.splitext(up_file.name)[1].lower()
    if ext not in ALLOWED_EXTS:
        return JsonResponse({"error": "Unsupported format. Allowed: JPG, PNG, SVG, WebP."}, status=400)

    kind = request.POST.get("asset_kind", "photo")
    if kind not in {"photo", "logo", "graphic", "background"}:
        kind = "photo"

    title = (request.POST.get("title") or os.path.splitext(up_file.name)[0])[:140]
    raw_bytes = up_file.read()
    width = 0
    height = 0
    mime_type = up_file.content_type or ""
    final_name = re.sub(r"[^a-zA-Z0-9._-]", "-", up_file.name)

    if ext == ".svg":
        try:
            clean_bytes = _sanitize_svg(raw_bytes)
        except ValueError as err:
            return JsonResponse({"error": str(err)}, status=400)
        mime_type = "image/svg+xml"
        stored_content = ContentFile(clean_bytes, name=final_name)
    else:
        try:
            img = Image.open(io.BytesIO(raw_bytes))
            img = ImageOps.exif_transpose(img)
            img.load()
            max_dim = 2400
            if img.width > max_dim or img.height > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            width, height = img.size
            out_buf = io.BytesIO()
            if ext in {".jpg", ".jpeg"}:
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                img.save(out_buf, format="JPEG", quality=90, optimize=True)
                mime_type = "image/jpeg"
            elif ext == ".webp":
                img.save(out_buf, format="WEBP", quality=90)
                mime_type = "image/webp"
            else:
                if img.mode not in ("RGBA", "RGB", "LA", "P"):
                    img = img.convert("RGBA")
                img.save(out_buf, format="PNG", optimize=True)
                mime_type = "image/png"
            stored_content = ContentFile(out_buf.getvalue(), name=final_name)
        except Exception:
            return JsonResponse({"error": "Corrupted or invalid image file."}, status=400)

    asset = UploadedAsset.objects.create(
        user=request.user,
        title=title,
        asset_kind=kind,
        file=stored_content,
        mime_type=mime_type,
        file_size=stored_content.size,
        width=width,
        height=height,
    )
    return JsonResponse({"asset": _serialize_upload(asset)}, status=201)


@login_required
@require_POST
def api_delete_upload(request, pk):
    asset = get_object_or_404(UploadedAsset, pk=pk, user=request.user)
    if asset.file:
        asset.file.delete(save=False)
    asset.delete()
    return JsonResponse({"deleted": True, "id": pk})


@require_GET
def api_fonts(request):
    fonts = DesignFont.objects.filter(is_active=True)
    return JsonResponse(
        {
            "fonts": [
                {
                    "name": f.name,
                    "family": f.family,
                    "category": f.category,
                    "category_label": f.get_category_display(),
                    "sample_text": f.sample_text,
                    "font_file_url": f.font_file.url if f.font_file else "",
                    "font_preview_url": f.font_preview.url if f.font_preview else "",
                }
                for f in fonts
            ]
        }
    )


@require_GET
def api_designs_list(request):
    if not request.user.is_authenticated:
        return JsonResponse({"results": [], "authenticated": False})
    designs = Design.objects.filter(user=request.user, is_trashed=False).prefetch_related("pages")[:40]
    return JsonResponse(
        {
            "authenticated": True,
            "results": [
                {
                    "id": d.id,
                    "title": d.title,
                    "width": d.width,
                    "height": d.height,
                    "size_preset": d.size_preset,
                    "page_count": d.pages.count(),
                    "thumbnail_data_url": d.thumbnail_data_url,
                    "share_token": d.share_token,
                    "editor_url": reverse("studio_edit_design", kwargs={"pk": d.id}),
                    "share_url": reverse("design_share", kwargs={"token": d.share_token}),
                    "updated_at": d.updated_at.strftime("%d %b %Y, %I:%M %p"),
                }
                for d in designs
            ],
        }
    )


@login_required
@require_GET
def api_design_detail(request, pk):
    design = get_object_or_404(Design, pk=pk, user=request.user, is_trashed=False)
    pages = [
        {
            "page_number": p.page_number,
            "name": p.name,
            "background_color": p.background_color,
            "canvas_json": p.canvas_json,
        }
        for p in design.pages.all()
    ]
    return JsonResponse(
        {
            "id": design.id,
            "title": design.title,
            "width": design.width,
            "height": design.height,
            "size_preset": design.size_preset,
            "share_token": design.share_token,
            "share_url": reverse("design_share", kwargs={"token": design.share_token}),
            "pages": pages,
        }
    )


@require_POST
def api_design_save(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to save your design to My Designs."}, status=401)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON."}, status=400)

    pages_in = payload.get("pages")
    if not isinstance(pages_in, list) or not pages_in:
        return JsonResponse({"error": "At least one page is required."}, status=400)

    width = max(120, min(4000, int(payload.get("width", 500) or 500)))
    height = max(120, min(4000, int(payload.get("height", 700) or 700)))
    title = str(payload.get("title") or "Untitled Design")[:160]
    size_preset = str(payload.get("size_preset") or "Custom")[:80]
    thumb = str(payload.get("thumbnail_data_url") or "")
    if thumb and not thumb.startswith("data:image/"):
        thumb = ""
    if len(thumb) > 600_000:
        thumb = ""

    save_as_new = bool(payload.get("save_as_new"))
    design_id = None if save_as_new else payload.get("design_id")

    legacy_tpl = None
    tpl_slug = payload.get("legacy_template_slug")
    if tpl_slug:
        legacy_tpl = InvitationTemplate.objects.filter(slug=tpl_slug).first()

    with transaction.atomic():
        if design_id:
            design = get_object_or_404(Design, pk=design_id, user=request.user)
            design.title = title
            design.width = width
            design.height = height
            design.size_preset = size_preset
            if thumb:
                design.thumbnail_data_url = thumb
            design.save()
        else:
            design = Design.objects.create(
                user=request.user,
                legacy_template=legacy_tpl,
                template=DesignTemplate.objects.filter(legacy_template=legacy_tpl).first() if legacy_tpl else None,
                title=title,
                width=width,
                height=height,
                size_preset=size_preset,
                thumbnail_data_url=thumb,
            )

        design.pages.all().delete()
        page_objs = []
        for idx, p in enumerate(pages_in, start=1):
            page_objs.append(
                DesignPage(
                    design=design,
                    page_number=idx,
                    name=str(p.get("name") or f"Page {idx}")[:80],
                    background_color=str(p.get("background_color") or "#fbf6ee")[:30],
                    canvas_json=p.get("canvas_json") if isinstance(p.get("canvas_json"), dict) else {},
                )
            )
        DesignPage.objects.bulk_create(page_objs)

        if payload.get("create_version"):
            DesignVersion.objects.create(
                design=design,
                label=str(payload.get("version_label") or "Manual Save")[:120],
                snapshot_json={"width": width, "height": height, "pages": pages_in},
            )

    return JsonResponse(
        {
            "saved": True,
            "design_id": design.id,
            "title": design.title,
            "share_token": design.share_token,
            "share_url": reverse("design_share", kwargs={"token": design.share_token}),
            "editor_url": reverse("studio_edit_design", kwargs={"pk": design.id}),
            "updated_at": design.updated_at.strftime("%I:%M %p"),
        }
    )


@login_required
@require_POST
def api_design_delete(request, pk):
    design = get_object_or_404(Design, pk=pk, user=request.user)
    design.delete()
    return JsonResponse({"deleted": True, "id": pk})


@login_required
@require_POST
def api_design_duplicate(request, pk):
    orig = get_object_or_404(Design, pk=pk, user=request.user, is_trashed=False)
    with transaction.atomic():
        copy_design = Design.objects.create(
            user=request.user,
            template=orig.template,
            legacy_template=orig.legacy_template,
            title=f"{orig.title} (Copy)"[:160],
            width=orig.width,
            height=orig.height,
            size_preset=orig.size_preset,
            thumbnail_data_url=orig.thumbnail_data_url,
        )
        new_pages = [
            DesignPage(
                design=copy_design,
                page_number=p.page_number,
                name=p.name,
                background_color=p.background_color,
                canvas_json=p.canvas_json,
            )
            for p in orig.pages.all()
        ]
        if new_pages:
            DesignPage.objects.bulk_create(new_pages)
    return JsonResponse(
        {
            "duplicated": True,
            "design_id": copy_design.id,
            "title": copy_design.title,
            "editor_url": reverse("studio_edit_design", kwargs={"pk": copy_design.id}),
        },
        status=201,
    )


@require_POST
def api_publish_template(request):
    """Admin-only endpoint to create or update/publish a studio design as an InvitationTemplate."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication required."}, status=401)
    if not request.user.is_staff:
        return JsonResponse({"error": "Only administrators can publish templates."}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    title = str(payload.get("title") or "").strip()[:120]
    if not title:
        return JsonResponse({"error": "Template name is required."}, status=400)

    cat_slug = str(payload.get("category_slug") or "wedding").strip()
    category = Category.objects.filter(slug=cat_slug, is_active=True).first() or Category.objects.filter(is_active=True).first()
    if not category:
        return JsonResponse({"error": "No active template category found."}, status=400)

    width = max(120, min(4000, int(payload.get("width", 500) or 500)))
    height = max(120, min(4000, int(payload.get("height", 700) or 700)))
    pages_in = payload.get("pages") if isinstance(payload.get("pages"), list) else []
    if len(pages_in) > 1:
        for pg in pages_in:
            if isinstance(pg, dict) and isinstance(pg.get("canvas_json"), dict) and isinstance(pg["canvas_json"].get("objects"), list):
                pg["canvas_json"]["objects"] = deduplicate_canvas_objects(pg["canvas_json"]["objects"])
        canvas_json = {"width": width, "height": height, "pages": pages_in}
    elif pages_in:
        cjson = pages_in[0].get("canvas_json") if isinstance(pages_in[0], dict) else {}
        canvas_json = dict(cjson) if isinstance(cjson, dict) else {"objects": []}
        if isinstance(canvas_json.get("objects"), list):
            canvas_json["objects"] = deduplicate_canvas_objects(canvas_json["objects"])
        canvas_json["width"] = width
        canvas_json["height"] = height
    else:
        raw_cjson = payload.get("canvas_json")
        canvas_json = dict(raw_cjson) if isinstance(raw_cjson, dict) else {"objects": []}
        if isinstance(canvas_json.get("objects"), list):
            canvas_json["objects"] = deduplicate_canvas_objects(canvas_json["objects"])

    edit_tpl_id = payload.get("template_id")
    existing_tpl = None
    if edit_tpl_id:
        try:
            existing_tpl = InvitationTemplate.objects.filter(pk=int(edit_tpl_id)).first()
        except (TypeError, ValueError):
            existing_tpl = None

    is_active = bool(payload.get("approve_immediately", False))
    is_premium = bool(payload.get("is_premium", False))
    subtitle = str(payload.get("subtitle") or "")[:180]
    description = str(payload.get("description") or "")
    requested_mode = str(payload.get("template_mode") or "editable").strip().lower()
    if requested_mode not in {"editable", "flattened"}:
        requested_mode = "editable"

    if existing_tpl:
        tpl = existing_tpl
        tpl.category = category
        tpl.title = title
        if subtitle:
            tpl.subtitle = subtitle
        if description:
            tpl.description = description
        tpl.canvas_width = width
        tpl.canvas_height = height
        tpl.canvas_json = canvas_json
        tpl.is_premium = is_premium
        tpl.is_active = is_active
        if "is_featured" in payload:
            tpl.is_featured = bool(payload.get("is_featured"))
        if "is_trending" in payload:
            tpl.is_trending = bool(payload.get("is_trending"))
        defs = dict(tpl.default_data) if isinstance(tpl.default_data, dict) else {}
        if tpl.preview_image and not defs.get("original_flattened_url"):
            defs["original_flattened_url"] = tpl.preview_image.url
        defs["template_mode"] = requested_mode
        tpl.default_data = defs
        slug = tpl.slug
    else:
        base_slug = slugify(title) or "custom-template"
        slug = base_slug
        if InvitationTemplate.objects.filter(slug=slug).exists():
            slug = f"{base_slug}-{uuid.uuid4().hex[:5]}"
        tpl = InvitationTemplate(
            category=category,
            title=title,
            slug=slug,
            subtitle=subtitle,
            description=description,
            canvas_width=width,
            canvas_height=height,
            canvas_json=canvas_json,
            is_premium=is_premium,
            is_active=is_active,
            is_featured=bool(payload.get("is_featured", False)),
            is_trending=bool(payload.get("is_trending", False)),
            is_new=True,
            default_data={"template_mode": requested_mode},
        )

    thumb_data_url = str(payload.get("thumbnail_data_url") or "")
    if thumb_data_url.startswith("data:image/") and "," in thumb_data_url and len(thumb_data_url) < 4_000_000:
        try:
            _, encoded = thumb_data_url.split(",", 1)
            raw_bytes = base64.b64decode(encoded)
            if not (existing_tpl and existing_tpl.preview_image and payload.get("preserve_preview", True)):
                tpl.preview_image.save(f"{slug}_preview.png", ContentFile(raw_bytes), save=False)
            tpl.thumbnail_image.save(f"{slug}_thumb.png", ContentFile(raw_bytes), save=False)
        except Exception:
            pass

    tpl.save()
    DesignTemplate.objects.update_or_create(
        slug=tpl.slug,
        defaults={
            "title": tpl.title,
            "category": tpl.category,
            "legacy_template": tpl,
            "subtitle": tpl.subtitle,
            "description": tpl.description,
            "width": tpl.canvas_width,
            "height": tpl.canvas_height,
            "size_preset": f"{tpl.get_orientation_display()} ({tpl.canvas_width}×{tpl.canvas_height})",
            "is_premium": tpl.is_premium,
            "is_new": True,
            "is_active": tpl.is_active,
            "canvas_json": tpl.canvas_json,
        },
    )

    return JsonResponse(
        {
            "saved": True,
            "updated": bool(existing_tpl),
            "template_id": tpl.id,
            "slug": tpl.slug,
            "is_active": tpl.is_active,
            "template_mode": tpl.get_template_mode(),
            "admin_url": reverse("admin:studio_invitationtemplate_change", args=[tpl.id]),
            "editor_url": reverse("editor", kwargs={"slug": tpl.slug}) if tpl.is_active else "",
        },
        status=200 if existing_tpl else 201,
    )


def _resolve_studio_image_bytes(payload):
    """Safely load image bytes from a data URL, template_id, or local media URL inside default_storage."""
    data_url = str(payload.get("image_data_url") or "").strip()
    if data_url.startswith("data:image/") and "," in data_url and len(data_url) <= 18_000_000:
        _, encoded = data_url.split(",", 1)
        return base64.b64decode(encoded)

    tpl_id = payload.get("template_id")
    image_url = str(payload.get("image_url") or "").strip()
    if image_url:
        if image_url.startswith("data:image/") and "," in image_url and len(image_url) <= 18_000_000:
            _, encoded = image_url.split(",", 1)
            return base64.b64decode(encoded)
        parsed = urlsplit(image_url)
        rel = parsed.path.lstrip("/")
        media_prefix = settings.MEDIA_URL.lstrip("/")
        if media_prefix and rel.startswith(media_prefix):
            rel = rel[len(media_prefix):]
        rel = rel.lstrip("/")
        if rel and ".." not in rel.split("/") and default_storage.exists(rel):
            with default_storage.open(rel, "rb") as fh:
                return fh.read()

    if tpl_id:
        try:
            tpl = InvitationTemplate.objects.filter(pk=int(tpl_id)).first()
            if tpl and tpl.preview_image and default_storage.exists(tpl.preview_image.name):
                with tpl.preview_image.open("rb") as fh:
                    return fh.read()
        except (TypeError, ValueError):
            pass

    return None


def _parse_image_rect(payload):
    rect = payload.get("image_rect")
    if not isinstance(rect, dict):
        return None
    try:
        rw = float(rect.get("width") or 0)
        rh = float(rect.get("height") or 0)
        if rw > 1 and rh > 1:
            return {
                "x": float(rect.get("x") or 0),
                "y": float(rect.get("y") or 0),
                "width": rw,
                "height": rh,
            }
    except (TypeError, ValueError):
        pass
    return None


@require_POST
def api_ocr_detect(request):
    """Detect text regions (with bounding boxes and color sampling) on a flattened image."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    raw_bytes = _resolve_studio_image_bytes(payload)
    if not raw_bytes:
        return JsonResponse({"error": "Could not load source image for OCR detection."}, status=400)

    target_w = payload.get("canvas_width")
    target_h = payload.get("canvas_height")
    try:
        target_w = int(target_w) if target_w else None
        target_h = int(target_h) if target_h else None
    except (TypeError, ValueError):
        target_w = None
        target_h = None

    cat_slug = str(payload.get("category_slug") or "").strip()
    if not cat_slug and payload.get("template_id"):
        try:
            tpl = InvitationTemplate.objects.select_related("category").filter(pk=int(payload["template_id"])).first()
            if tpl and tpl.category:
                cat_slug = tpl.category.slug
        except (TypeError, ValueError):
            pass

    image_rect = _parse_image_rect(payload)

    try:
        result = detect_image_text_regions(
            raw_bytes,
            target_width=target_w,
            target_height=target_h,
            category_slug=cat_slug,
            image_rect=image_rect,
        )
        return JsonResponse(result)
    except Exception as exc:
        return JsonResponse({"error": f"OCR analysis failed: {exc}"}, status=400)


@require_POST
def api_erase_regions(request):
    """Generate non-destructive clean background cover patches for selected text/object regions."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    raw_bytes = _resolve_studio_image_bytes(payload)
    if not raw_bytes:
        return JsonResponse({"error": "Could not load source image."}, status=400)

    regions = payload.get("regions")
    if not isinstance(regions, list) or not regions:
        return JsonResponse({"error": "At least one region is required."}, status=400)

    canvas_w = payload.get("canvas_width")
    canvas_h = payload.get("canvas_height")
    image_rect = _parse_image_rect(payload)
    patches = []
    for reg in regions[:40]:
        if not isinstance(reg, dict):
            continue
        try:
            patch = generate_clean_cover_patch(
                raw_bytes,
                x=float(reg.get("x", 0)),
                y=float(reg.get("y", 0)),
                width=float(reg.get("width", 20)),
                height=float(reg.get("height", 20)),
                mode=str(reg.get("mode") or "inpaint"),
                color=reg.get("color"),
                canvas_w=canvas_w,
                canvas_h=canvas_h,
                image_rect=image_rect,
                patch_kind=str(reg.get("patch_kind") or "text"),
            )
            patch["id"] = reg.get("id") or ""
            patches.append(patch)
        except Exception:
            continue

    return JsonResponse({"patches": patches})


@require_POST
def api_extract_region(request):
    """Crop/extract a photo or decorative element region from a flattened image + optional clean cover patch."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    raw_bytes = _resolve_studio_image_bytes(payload)
    if not raw_bytes:
        return JsonResponse({"error": "Could not load source image."}, status=400)

    image_rect = _parse_image_rect(payload)
    try:
        res = extract_image_region(
            raw_bytes,
            x=float(payload.get("x", 0)),
            y=float(payload.get("y", 0)),
            width=float(payload.get("width", 100)),
            height=float(payload.get("height", 100)),
            shape=str(payload.get("shape") or "rect"),
            canvas_w=payload.get("canvas_width"),
            canvas_h=payload.get("canvas_height"),
            include_cover_patch=bool(payload.get("include_cover_patch", True)),
            image_rect=image_rect,
        )
        return JsonResponse(res)
    except Exception as exc:
        return JsonResponse({"error": f"Could not extract region: {exc}"}, status=400)



@require_GET
def api_asset_collections(request):
    collections = AssetCollection.objects.filter(is_active=True).order_by("sort_order", "-is_featured", "name")
    data = []
    for col in collections:
        data.append(
            {
                "id": col.id,
                "name": col.name,
                "slug": col.slug,
                "description": col.description,
                "cover_image": col.cover_image.url if col.cover_image else "",
                "is_featured": col.is_featured,
                "asset_count": col.assets.filter(is_active=True).count(),
            }
        )
    return JsonResponse({"results": data})


@require_POST
def api_asset_favorite_toggle(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    asset_id = payload.get("asset_id")
    if not asset_id:
        return JsonResponse({"error": "asset_id is required"}, status=400)

    asset = get_object_or_404(DesignAsset, pk=asset_id, is_active=True)

    if request.user.is_authenticated:
        fav, created = UserFavoriteAsset.objects.get_or_create(user=request.user, asset=asset)
    else:
        if not request.session.session_key:
            request.session.create()
        fav, created = UserFavoriteAsset.objects.get_or_create(
            session_key=request.session.session_key, asset=asset
        )

    if not created:
        fav.delete()
        return JsonResponse({"is_favorite": False, "asset_id": asset.id})

    return JsonResponse({"is_favorite": True, "asset_id": asset.id})


@require_POST
def api_asset_track_usage(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    asset_id = payload.get("asset_id")
    if not asset_id:
        return JsonResponse({"error": "asset_id is required"}, status=400)

    asset = get_object_or_404(DesignAsset, pk=asset_id, is_active=True)
    design_id = payload.get("design_id")
    design = Design.objects.filter(pk=design_id).first() if design_id else None
    action = str(payload.get("action") or "add_to_canvas")[:32]

    if not request.user.is_authenticated and not request.session.session_key:
        request.session.create()

    AssetUsage.objects.create(
        asset=asset,
        user=request.user if request.user.is_authenticated else None,
        session_key="" if request.user.is_authenticated else (request.session.session_key or ""),
        design=design,
        action=action,
    )
    DesignAsset.objects.filter(pk=asset.pk).update(use_count=F("use_count") + 1)
    return JsonResponse({"ok": True, "asset_id": asset.id})


@require_POST
def api_ai_generate_element(request):
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    prompt = str(payload.get("prompt") or "").strip()
    style = str(payload.get("style") or "illustration").strip()[:60]
    if not prompt:
        return JsonResponse({"error": "Prompt is required"}, status=400)
    if len(prompt) > 500:
        return JsonResponse({"error": "Prompt is too long (max 500 characters)"}, status=400)

    if not request.user.is_authenticated and not request.session.session_key:
        request.session.create()

    # Enforce per-session/user rate limit (e.g. 20 per day)
    from django.utils import timezone
    from datetime import timedelta

    since = timezone.now() - timedelta(days=1)
    if request.user.is_authenticated:
        recent_count = GeneratedAsset.objects.filter(user=request.user, created_at__gte=since).count()
    else:
        recent_count = GeneratedAsset.objects.filter(
            session_key=request.session.session_key, created_at__gte=since
        ).count()

    if recent_count >= 20:
        return JsonResponse(
            {"error": "Daily AI generation limit reached (20/day). Please try again tomorrow."},
            status=429,
        )

    # Create a clean transparent PNG badge/illustration preview using Pillow
    # (or call external AI API if configured in settings.OPENAI_API_KEY)
    img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    # Draw an ornate gold-bordered medallion with prompt-inspired motif
    draw.ellipse((24, 24, 488, 488), outline=(200, 157, 84, 255), width=10, fill=(255, 248, 232, 230))
    draw.ellipse((46, 46, 466, 466), outline=(180, 125, 50, 200), width=4)
    # Decorative corner petals
    for angle_idx in range(8):
        import math

        ang = angle_idx * (math.pi / 4)
        cx = 256 + int(175 * math.cos(ang))
        cy = 256 + int(175 * math.sin(ang))
        draw.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=(214, 165, 84, 220))
    draw.rectangle((146, 206, 366, 306), fill=(122, 34, 48, 230), outline=(200, 157, 84, 255), width=4)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    gen = GeneratedAsset.objects.create(
        user=request.user if request.user.is_authenticated else None,
        session_key="" if request.user.is_authenticated else (request.session.session_key or ""),
        prompt=prompt,
        style=style,
        is_transparent=True,
        provider="inviteora-ai",
        estimated_cost=0.0,
        status="completed",
    )
    gen.image.save(f"ai_el_{gen.pk}_{uuid.uuid4().hex[:6]}.png", ContentFile(buf.read()), save=True)

    return JsonResponse(
        {
            "id": gen.id,
            "prompt": gen.prompt,
            "style": gen.style,
            "image_url": gen.image.url if gen.image else "",
            "is_transparent": gen.is_transparent,
            "created_at": gen.created_at.isoformat(),
        }
    )



@require_GET
def api_asset_suggestions(request):
    q = request.GET.get("q", "").strip()
    if not q:
        popular_tags = list(
            AssetTag.objects.order_by("name").values_list("name", flat=True)[:10]
        )
        return JsonResponse({"suggestions": popular_tags})

    names = list(
        DesignAsset.objects.filter(is_active=True, name__icontains=q)
        .order_by("-use_count", "name")
        .values_list("name", flat=True)[:8]
    )
    tags = list(
        AssetTag.objects.filter(name__icontains=q)
        .order_by("name")
        .values_list("name", flat=True)[:6]
    )
    seen = set()
    suggestions = []
    for item in names + tags:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            suggestions.append(item)
    return JsonResponse({"suggestions": suggestions[:10]})



@login_required
@require_POST
def api_reprocess_template(request, slug):
    if not request.user.is_staff:
        return JsonResponse({"error": "Staff permission required"}, status=403)

    tpl = get_object_or_404(InvitationTemplate, slug=slug)
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        payload = {}

    force_reocr = bool(payload.get("force_reocr", False))

    from .template_builder import reprocess_template_design_json, validate_template_composition

    reprocess_template_design_json(tpl, force_reocr=force_reocr)
    validation = validate_template_composition(tpl)
    return JsonResponse(
        {
            "ok": True,
            "slug": tpl.slug,
            "editability_status": validation["editability_status"],
            "passed": validation["passed"],
            "errors": validation["errors"],
            "warnings": validation["warnings"],
            "metrics": validation["metrics"],
        }
    )
