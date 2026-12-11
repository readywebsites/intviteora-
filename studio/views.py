import base64
import io
import json
import re

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from PIL import Image

from .category_detector import ensure_supported_categories
from .models import Category, Design, DesignAsset, DesignCategory, DesignFont, Invitation, InvitationTemplate, UserFavorite
from .seed_assets import sync_assets_and_fonts
from .seed_data import sync_seed_data

LAYOUT_CHOICES = [
    ("mughal-arch", "Mughal Royal Arch"),
    ("floral-wreath", "Luxury Floral Wreath"),
    ("pastel-scallop", "Pastel Scalloped Arch"),
    ("gujarati-bandhani", "Gujarati Bandhani & Toran"),
    ("palace-domes", "Royal Palace Skyline"),
    ("marigold-toran", "Marigold & Temple Bells"),
    ("mehndi-mandala", "Mehndi Henna Mandala"),
    ("sangeet-stage", "Sangeet Stage & Chandelier"),
    ("art-deco-gold", "Art-Deco Gold Foil"),
    ("baby-cloud-frame", "Baby Clouds & Bunting"),
    ("watercolor-wash", "Watercolor Floral Wash"),
    ("minimal-editorial", "Modern Minimal Editorial"),
]

MOTIF_CHOICES = [
    ("bride_groom_royal", "Royal Bride & Groom"),
    ("couple_haldi", "Illustrated Couple (Haldi)"),
    ("mehndi_bride", "Illustrated Mehndi Bride"),
    ("dancing_couple", "Dancing Couple (Sangeet)"),
    ("reception_couple", "Evening Reception Couple"),
    ("kalash_diya", "Sacred Kalash & Diyas"),
    ("ganesh_mandala", "Auspicious Gold Mandala"),
    ("palace_royal", "Royal Palace Silhouette"),
    ("floral_bouquet", "Floral Rose Bouquet"),
    ("lotus_blossom", "Sacred Lotus Blossom"),
    ("rings_floral", "Engagement Rings Crest"),
    ("marigold_urli", "Marigold Brass Urli"),
    ("dholak_mehndi", "Dholak & Henna Lantern"),
    ("music_stage", "Musical Notes & Sitar"),
    ("dj_turntable", "DJ Turntable & Beats"),
    ("baby_cradle", "Ornate Baby Cradle (Jhula)"),
    ("cute_animals", "Cute Baby Elephant & Balloon"),
    ("baby_footprints", "Golden Baby Footprints"),
    ("birthday_cake", "Celebration Cake"),
    ("wedding_car", "Decorated Wedding Car"),
    ("housewarming_door", "Griha Pravesh Doorway"),
    ("champagne_floral", "Champagne Toast & Pearls"),
    ("calendar_crest", "Save The Date Heart Crest"),
    ("none", "No Center Illustration"),
]

TEXTURE_CHOICES = [
    ("silk", "Luxury Silk Glow"),
    ("watercolor", "Watercolor Wash"),
    ("damask", "Royal Damask Pattern"),
    ("starry", "Starry Night Shimmer"),
    ("linen", "Fine Linen Paper"),
]

HEADING_FONTS = ["Playfair Display", "Cinzel", "Cormorant Garamond", "Rozha One", "Georgia"]
SCRIPT_FONTS = ["Great Vibes", "Dancing Script", "Cormorant Garamond", "Playfair Display"]
BODY_FONTS = ["DM Sans", "Poppins", "Cormorant Garamond", "Georgia"]

PALETTE_FILTERS = [
    "Royal Red & Gold",
    "Pink & Rose Gold",
    "Ivory & Champagne Gold",
    "Lavender & Purple",
    "Peach & Pastel",
    "Blue & White",
    "Orange & Yellow",
    "Emerald Green & Gold",
    "Dark Purple & Gold",
]


def seed_demo_data():
    sync_seed_data(force=False)
    sync_assets_and_fonts(force=False)
    ensure_supported_categories()


def _attach_preview_payloads(templates):
    """Attach serialized modal preview JSON (with exact editor URL & template ID) to each template."""
    items = list(templates)
    for t in items:
        cfg = t.get_design_config()
        cfg.pop("canvas_json", None)
        cfg["editor_url"] = f"{reverse('editor', kwargs={'slug': t.slug})}?template_id={t.id}"
        t.preview_payload_json = json.dumps(cfg)
    return items


def home(request):
    seed_demo_data()
    categories = list(
        Category.objects.filter(is_active=True)
        .annotate(template_count=Count("templates", filter=Q(templates__is_active=True)))
        .prefetch_related("templates")
    )
    ordered_slugs = [
        "wedding", "engagement", "haldi", "mehndi", "sangeet", "reception",
        "baby-shower", "chhathi", "naming-ceremony", "birthday", "anniversary",
        "housewarming", "pujan", "bridal-shower", "save-the-date", "dj-night", "wedding-car",
    ]
    cat_by_slug = {c.slug: c for c in categories}
    showcase_categories = [cat_by_slug[s] for s in ordered_slugs if s in cat_by_slug]

    for c in showcase_categories:
        rep = c.templates.filter(is_active=True).first()
        if rep:
            c.preview_json = rep.design_json()
            c.preview_text_color = rep.text_color
            c.preview_accent_color = rep.accent_color
            c.preview_heading_font = rep.heading_font
            c.preview_hosts = (rep.default_data or {}).get("host_names", c.name)
            c.preview_blessing = (rep.default_data or {}).get("top_blessing", c.name.upper())
        else:
            c.preview_json = ""

    base_qs = InvitationTemplate.objects.filter(is_active=True).select_related("category")
    # Build a balanced 12-card trending showcase covering All, Wedding, Engagement, Haldi, Mehndi, Baby, Birthday
    wanted_groups = [
        ("wedding", ["wedding"], 3),
        ("engagement", ["engagement"], 2),
        ("haldi", ["haldi"], 2),
        ("mehndi", ["mehndi"], 2),
        ("baby", ["baby-shower", "chhathi", "naming-ceremony", "baby-ceremonies"], 2),
        ("birthday", ["birthday"], 1),
    ]
    trending_list = []
    seen_ids = set()
    for group_key, slugs, limit in wanted_groups:
        qs_g = base_qs.filter(category__slug__in=slugs).order_by("-is_trending", "-is_new", "title")[:limit]
        for t in qs_g:
            if t.id not in seen_ids:
                t.filter_group = group_key
                trending_list.append(t)
                seen_ids.add(t.id)

    trending = _attach_preview_payloads(trending_list[:12])
    newest = _attach_preview_payloads(base_qs.filter(is_new=True).order_by("-created_at", "title")[:8])
    featured = _attach_preview_payloads(base_qs[:8])
    suite_slugs = ["royal-indian-wedding", "luxury-floral-wedding", "yellow-marigold-haldi"]
    suite_map = {t.slug: t for t in base_qs.filter(slug__in=suite_slugs)}
    showcase_suite = _attach_preview_payloads([suite_map[s] for s in suite_slugs if s in suite_map])

    why_slugs = ["pink-floral-mehndi", "couple-illustration-wedding", "traditional-gujarati-wedding"]
    why_map = {t.slug: t for t in base_qs.filter(slug__in=why_slugs)}
    why_cards = [why_map.get(s) for s in why_slugs]

    return render(
        request,
        "studio/home.html",
        {
            "categories": showcase_categories,
            "all_categories": categories,
            "trending": trending,
            "newest": newest,
            "featured": featured,
            "showcase_suite": showcase_suite,
            "why_cards": why_cards,
            "palettes": PALETTE_FILTERS,
            "size_presets": DESIGN_SIZE_PRESETS,
            "fav_ids": set(UserFavorite.objects.filter(user=request.user).values_list("template_id", flat=True))
            if request.user.is_authenticated
            else set(),
        },
    )


def _render_catalog(request, active_category=None):
    seed_demo_data()
    templates = InvitationTemplate.objects.filter(is_active=True).select_related("category")

    selected_category = active_category.slug if active_category else request.GET.get("category", "")
    if selected_category:
        templates = templates.filter(category__slug=selected_category)

    query = request.GET.get("q", "").strip()
    if query:
        templates = templates.filter(
            Q(title__icontains=query)
            | Q(subtitle__icontains=query)
            | Q(description__icontains=query)
            | Q(palette_name__icontains=query)
            | Q(category__name__icontains=query)
            | Q(layout_style__icontains=query)
            | Q(motif_key__icontains=query)
        )

    filter_mode = request.GET.get("filter", "all")
    if filter_mode == "featured":
        templates = templates.filter(is_featured=True)
    elif filter_mode == "trending":
        templates = templates.filter(is_trending=True)
    elif filter_mode == "new":
        templates = templates.filter(is_new=True)
    elif filter_mode == "premium":
        templates = templates.filter(is_premium=True)
    elif filter_mode == "free":
        templates = templates.filter(is_premium=False)
    elif filter_mode == "favorites":
        if request.user.is_authenticated:
            fav_tpl_ids = UserFavorite.objects.filter(user=request.user).values_list("template_id", flat=True)
            templates = templates.filter(id__in=fav_tpl_ids)
        else:
            templates = templates.none()

    orientation = request.GET.get("orientation", "").strip()
    if orientation in {"portrait", "landscape", "square", "custom"}:
        templates = templates.filter(orientation=orientation)

    palette = request.GET.get("palette", "").strip()
    if palette:
        templates = templates.filter(palette_name__iexact=palette)

    sort_mode = request.GET.get("sort", "default").strip()
    if sort_mode == "featured":
        templates = templates.order_by("-is_featured", "display_order", "-is_trending", "title")
    elif sort_mode == "trending":
        templates = templates.order_by("-is_trending", "-is_featured", "title")
    elif sort_mode == "newest":
        templates = templates.order_by("-created_at", "title")
    elif sort_mode == "name":
        templates = templates.order_by("title")
    elif sort_mode == "free":
        templates = templates.order_by("is_premium", "-is_featured", "title")

    categories = Category.objects.filter(is_active=True).annotate(
        template_count=Count("templates", filter=Q(templates__is_active=True))
    )
    rendered_templates = _attach_preview_payloads(templates)
    fav_ids = (
        set(UserFavorite.objects.filter(user=request.user).values_list("template_id", flat=True))
        if request.user.is_authenticated
        else set()
    )

    return render(
        request,
        "studio/templates.html",
        {
            "templates": rendered_templates,
            "categories": categories,
            "selected_category": selected_category,
            "active_category": active_category,
            "search_query": query,
            "filter_mode": filter_mode,
            "selected_palette": palette,
            "selected_orientation": orientation,
            "sort_mode": sort_mode,
            "palettes": PALETTE_FILTERS,
            "result_count": len(rendered_templates),
            "fav_ids": fav_ids,
        },
    )


def template_list(request):
    return _render_catalog(request, active_category=None)


def category_detail(request, slug):
    seed_demo_data()
    category = get_object_or_404(Category, slug=slug, is_active=True)
    return _render_catalog(request, active_category=category)


def _parse_custom_state(raw_json):
    if not raw_json:
        return {}
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _apply_invitation_post(invitation, request, fallback_template=None):
    t = fallback_template
    invitation.title = request.POST.get("title", invitation.title or (t.title if t else "My invitation"))[:140]
    invitation.top_blessing = request.POST.get("top_blessing", "")[:160]
    invitation.invite_line = request.POST.get("invite_line", "")[:200]
    invitation.host_names = request.POST.get("host_names", "")[:180]
    invitation.event_date = request.POST.get("event_date", "")[:80]
    invitation.event_time = request.POST.get("event_time", "")[:80]
    invitation.venue = request.POST.get("venue", "")[:240]
    invitation.message = request.POST.get("message", "")
    invitation.rsvp_text = request.POST.get("rsvp_text", "")[:180]
    invitation.background_color = request.POST.get(
        "background_color", invitation.background_color or (t.theme_color if t else "#fbf6ee")
    )[:20]
    invitation.secondary_color = request.POST.get(
        "secondary_color", invitation.secondary_color or (t.secondary_color if t else "#efe4d2")
    )[:20]
    invitation.accent_color = request.POST.get(
        "accent_color", invitation.accent_color or (t.accent_color if t else "#c89d54")
    )[:20]
    invitation.text_color = request.POST.get(
        "text_color", invitation.text_color or (t.text_color if t else "#3c2a1e")
    )[:20]
    invitation.font_family = request.POST.get(
        "font_family", invitation.font_family or (t.font_family if t else "DM Sans")
    )[:80]
    invitation.heading_font = request.POST.get(
        "heading_font", invitation.heading_font or (t.heading_font if t else "Playfair Display")
    )[:80]
    invitation.script_font = request.POST.get(
        "script_font", invitation.script_font or (t.script_font if t else "Great Vibes")
    )[:80]
    invitation.layout_style = request.POST.get(
        "layout_style", invitation.layout_style or (t.layout_style if t else "mughal-arch")
    )[:60]
    invitation.motif_key = request.POST.get(
        "motif_key", invitation.motif_key or (t.motif_key if t else "ganesh_mandala")
    )[:60]
    invitation.texture_style = request.POST.get(
        "texture_style", invitation.texture_style or (t.texture_style if t else "silk")
    )[:40]

    custom_state = _parse_custom_state(request.POST.get("custom_state_json"))
    if custom_state:
        invitation.custom_state = custom_state

    if request.POST.get("clear_photo") == "1" and not request.FILES.get("photo"):
        if invitation.photo:
            invitation.photo.delete(save=False)
        invitation.photo = None
    elif request.FILES.get("photo"):
        invitation.photo = request.FILES["photo"]


def _editor_context(request, template, invitation=None):
    defaults = (template.default_data if template else {}) or {}
    fields = {
        "title": invitation.title if invitation else (template.title if template else "My Invitation"),
        "top_blessing": (
            invitation.top_blessing if invitation else defaults.get("top_blessing", "YOU ARE INVITED")
        ),
        "invite_line": (
            invitation.invite_line if invitation else defaults.get("invite_line", "Warmly invite you to celebrate")
        ),
        "host_names": invitation.host_names if invitation else defaults.get("host_names", "Your Special Day"),
        "event_date": invitation.event_date if invitation else defaults.get("event_date", "Sunday, 18 February 2027"),
        "event_time": invitation.event_time if invitation else defaults.get("event_time", "7:00 PM Onwards"),
        "venue": invitation.venue if invitation else defaults.get("venue", "The Grand Palace Courtyard"),
        "message": (
            invitation.message
            if invitation
            else defaults.get("message", "Your presence and blessings will make our celebration unforgettable.")
        ),
        "rsvp_text": invitation.rsvp_text if invitation else defaults.get("rsvp_text", "With Love & Warmth"),
        "background_color": (
            invitation.background_color if invitation else (template.theme_color if template else "#fbf6ee")
        ),
        "secondary_color": (
            invitation.secondary_color if invitation else (template.secondary_color if template else "#efe4d2")
        ),
        "accent_color": (
            invitation.accent_color if invitation else (template.accent_color if template else "#c89d54")
        ),
        "text_color": invitation.text_color if invitation else (template.text_color if template else "#3c2a1e"),
        "font_family": invitation.font_family if invitation else (template.font_family if template else "DM Sans"),
        "heading_font": (
            invitation.heading_font if invitation else (template.heading_font if template else "Playfair Display")
        ),
        "script_font": (
            invitation.script_font if invitation else (template.script_font if template else "Great Vibes")
        ),
        "layout_style": (
            invitation.layout_style
            if (invitation and invitation.layout_style)
            else (template.layout_style if template else "mughal-arch")
        ),
        "motif_key": (
            invitation.motif_key
            if (invitation and invitation.motif_key)
            else (template.motif_key if template else "ganesh_mandala")
        ),
        "texture_style": (
            invitation.texture_style
            if (invitation and invitation.texture_style)
            else (template.texture_style if template else "silk")
        ),
    }
    initial_config = {
        "template_slug": template.slug if template else "",
        "is_saved_invitation": bool(invitation),
        "is_authenticated": request.user.is_authenticated,
        "photo_url": invitation.photo.url if (invitation and invitation.photo) else "",
        "custom_state": (invitation.custom_state if invitation else {}) or {},
    }
    return {
        "template": template,
        "invitation": invitation,
        "fields": fields,
        "initial_config": initial_config,
        "layout_choices": LAYOUT_CHOICES,
        "motif_choices": MOTIF_CHOICES,
        "texture_choices": TEXTURE_CHOICES,
        "heading_fonts": HEADING_FONTS,
        "script_fonts": SCRIPT_FONTS,
        "body_fonts": BODY_FONTS,
    }


DESIGN_SIZE_PRESETS = [
    {"name": "Wedding Portrait", "width": 500, "height": 700, "label": "5 × 7 inches (Print Portrait)", "kind": "Print"},
    {"name": "Wedding Landscape", "width": 700, "height": 500, "label": "7 × 5 inches (Print Landscape)", "kind": "Print"},
    {"name": "A4 Portrait", "width": 620, "height": 877, "label": "A4 Portrait (210 × 297 mm)", "kind": "Print"},
    {"name": "A4 Landscape", "width": 877, "height": 620, "label": "A4 Landscape (297 × 210 mm)", "kind": "Print"},
    {"name": "Poster Portrait", "width": 1480, "height": 2100, "label": "1480 × 2100 px (High-Res Print)", "kind": "Print"},
    {"name": "Instagram Post", "width": 1080, "height": 1080, "label": "1080 × 1080 px (1:1)", "kind": "Social"},
    {"name": "Instagram Story", "width": 1080, "height": 1920, "label": "1080 × 1920 px (9:16)", "kind": "Digital"},
    {"name": "Widescreen Invitation", "width": 1920, "height": 1080, "label": "1920 × 1080 px (16:9 Landscape)", "kind": "Digital"},
    {"name": "WhatsApp Invitation", "width": 1080, "height": 1920, "label": "1080 × 1920 px (Mobile Fullscreen)", "kind": "Digital"},
    {"name": "Square Invitation", "width": 600, "height": 600, "label": "600 × 600 px (Square 1:1)", "kind": "Card"},
]


def _canva_studio_context(request, template=None, design=None, admin_builder_mode=False):
    seed_demo_data()
    raw_w = request.GET.get("width", "").strip()
    raw_h = request.GET.get("height", "").strip()
    try:
        q_width = max(120, min(4000, int(raw_w))) if raw_w else 0
    except ValueError:
        q_width = 0
    try:
        q_height = max(120, min(4000, int(raw_h))) if raw_h else 0
    except ValueError:
        q_height = 0
    preset = request.GET.get("preset", "").strip()

    if design:
        width = design.width
        height = design.height
        preset = design.size_preset
        pages = [
            {
                "page_number": p.page_number,
                "name": p.name,
                "background_color": p.background_color,
                "canvas_json": p.canvas_json,
            }
            for p in design.pages.all()
        ]
    else:
        design_tpl = getattr(template, "canvas_template", None) if template else None
        preset_match = next((p for p in DESIGN_SIZE_PRESETS if p["name"].lower() == preset.lower()), None) if preset else None
        tpl_w = (template.canvas_width if template else 0) or (design_tpl.width if design_tpl else 0)
        tpl_h = (template.canvas_height if template else 0) or (design_tpl.height if design_tpl else 0)
        default_w = tpl_w or (preset_match["width"] if preset_match else 500)
        default_h = tpl_h or (preset_match["height"] if preset_match else 700)
        width = q_width or default_w
        height = q_height or default_h
        if not preset:
            if design_tpl and not (q_width or q_height) and not (template and (template.canvas_width != 500 or template.canvas_height != 700)):
                preset = design_tpl.size_preset
            else:
                size_match = next(
                    (p["name"] for p in DESIGN_SIZE_PRESETS if p["width"] == width and p["height"] == height),
                    None,
                )
                preset = size_match or (
                    f"{template.get_orientation_display()} ({width}×{height})"
                    if template
                    else ("Custom Dimensions" if (q_width or q_height) else "Wedding Invitation Portrait")
                )
        pages = []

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
    font_categories = DesignFont.FONT_CATEGORIES
    design_categories = list(
        DesignCategory.objects.filter(is_active=True, is_primary=True).values("name", "slug", "icon")
    )
    template_categories = list(
        Category.objects.filter(is_active=True).values("name", "slug", "icon")
    )

    raw_bg = request.GET.get("bg", "").strip()
    initial_bg = raw_bg if re.fullmatch(r"#[0-9a-fA-F]{6}", raw_bg) else "#ffffff"
    force_blank = (
        not design
        and not template
        and (request.GET.get("blank") == "1" or bool(raw_w or raw_h or preset or raw_bg))
    )

    studio_boot = {
        "design_id": design.id if design else None,
        "title": design.title if design else (template.title if template else "Untitled Invitation"),
        "width": width,
        "height": height,
        "size_preset": preset,
        "initial_bg": initial_bg,
        "force_blank": force_blank,
        "share_url": reverse("design_share", kwargs={"token": design.share_token}) if design else "",
        "is_authenticated": request.user.is_authenticated,
        "is_staff": request.user.is_authenticated and request.user.is_staff,
        "admin_builder_mode": bool(admin_builder_mode and request.user.is_authenticated and request.user.is_staff),
        "edit_template_id": template.id if (admin_builder_mode and template) else None,
        "template_id": template.id if template else None,
        "template_slug": template.slug if template else "",
        "template_config": template.get_design_config() if template else None,
        "pages": pages,
        "fonts": fonts,
        "size_presets": DESIGN_SIZE_PRESETS,
    }
    return {
        "studio_boot": studio_boot,
        "design": design,
        "template": template,
        "font_categories": font_categories,
        "fonts": fonts,
        "custom_font_faces": custom_font_faces,
        "design_categories": design_categories,
        "template_categories": template_categories,
        "size_presets": DESIGN_SIZE_PRESETS,
    }


def create_design(request):
    """Canvas Size Selection & Start From Scratch screen (Choose Template / Create Blank / Custom Size)."""
    seed_demo_data()
    categories = Category.objects.filter(is_active=True)[:8]
    return render(
        request,
        "studio/create_design.html",
        {
            "size_presets": DESIGN_SIZE_PRESETS,
            "categories": categories,
        },
    )


def studio_blank(request):
    """Open the Canva-style visual editor with a blank canvas, or an exact requested template."""
    seed_demo_data()
    template = None
    tid = (request.GET.get("template_id") or "").strip()
    tslug = (request.GET.get("template") or "").strip()
    if tid:
        try:
            template = get_object_or_404(InvitationTemplate, pk=int(tid), is_active=True)
        except ValueError:
            raise Http404("Invalid template ID.")
    elif tslug:
        template = get_object_or_404(InvitationTemplate, slug=tslug, is_active=True)
    return render(request, "studio/canva_studio.html", _canva_studio_context(request, template=template))


def editor(request, slug):
    """Open any template inside the full Canva-style Fabric.js editor (with legacy POST fallback preserved)."""
    seed_demo_data()
    lookup = {"slug": slug, "is_active": True}
    tid = (request.GET.get("template_id") or "").strip()
    if tid:
        try:
            lookup["pk"] = int(tid)
        except ValueError:
            raise Http404("Invalid template ID.")
    template = get_object_or_404(InvitationTemplate, **lookup)
    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Please sign in to save your invitation.")
            return redirect(f"{reverse('login')}?next={request.path}")
        invitation = Invitation(user=request.user, template=template)
        _apply_invitation_post(invitation, request, fallback_template=template)
        invitation.save()
        messages.success(request, "Your invitation has been saved to My Invitations.")
        return redirect("edit_saved", pk=invitation.pk)
    if request.GET.get("classic") == "1":
        return render(request, "studio/editor.html", _editor_context(request, template))
    return render(request, "studio/canva_studio.html", _canva_studio_context(request, template=template))


@login_required
def studio_edit_design(request, pk):
    design = get_object_or_404(Design, pk=pk, user=request.user, is_trashed=False)
    return render(request, "studio/canva_studio.html", _canva_studio_context(request, design=design))


def design_share(request, token):
    design = get_object_or_404(Design, share_token=token, is_trashed=False)
    pages = list(design.pages.all())
    pages_data = [
        {
            "page_number": p.page_number,
            "name": p.name,
            "background_color": p.background_color,
            "canvas_json": p.canvas_json,
        }
        for p in pages
    ]
    custom_font_faces = [
        {"family": f.family, "font_file_url": f.font_file.url}
        for f in DesignFont.objects.filter(is_active=True).exclude(font_file="")
        if f.font_file
    ]
    return render(
        request,
        "studio/design_share.html",
        {
            "design": design,
            "pages": pages,
            "pages_data": pages_data,
            "custom_font_faces": custom_font_faces,
        },
    )


@login_required
def edit_saved(request, pk):
    invitation = get_object_or_404(Invitation, pk=pk, user=request.user)
    if request.method == "POST":
        _apply_invitation_post(invitation, request, fallback_template=invitation.template)
        invitation.save()
        messages.success(request, "Your invitation changes have been saved.")
        return redirect("edit_saved", pk=invitation.pk)
    return render(request, "studio/editor.html", _editor_context(request, invitation.template, invitation=invitation))


@login_required
def dashboard(request):
    invitations = request.user.invitations.select_related("template", "template__category")
    designs = request.user.designs.filter(is_trashed=False).prefetch_related("pages")
    video_projects = request.user.video_projects.filter(is_trashed=False).prefetch_related("scenes")
    favorites = InvitationTemplate.objects.filter(
        favorited_by__user=request.user, is_active=True
    ).select_related("category")
    return render(
        request,
        "studio/dashboard.html",
        {
            "invitations": invitations,
            "designs": designs,
            "video_projects": video_projects,
            "favorites": _attach_preview_payloads(favorites),
        },
    )


@login_required
@require_POST
def delete_invitation(request, pk):
    invitation = get_object_or_404(Invitation, pk=pk, user=request.user)
    invitation.delete()
    messages.success(request, "Invitation deleted.")
    return redirect("dashboard")


def public_card(request, token):
    """Public shareable digital invitation card view."""
    invitation = get_object_or_404(Invitation, share_token=token)
    custom = invitation.custom_state or {}
    return render(
        request,
        "studio/public_card.html",
        {
            "invitation": invitation,
            "heading_size": custom.get("heading_size", 38),
            "body_size": custom.get("body_size", 13),
            "photo_shape": custom.get("photo_shape", "circle"),
            "photo_size": custom.get("photo_size", 105),
            "offsets": custom.get("offsets", {}),
        },
    )


@require_POST
def export_pdf(request):
    """Convert exported high-res PNG canvas(es) into a single or multi-page print-ready PDF."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    raw_pages = payload.get("pages_data")
    if isinstance(raw_pages, list) and raw_pages:
        data_urls = raw_pages[:20]
    else:
        single = payload.get("image_data", "")
        data_urls = [single] if single else []

    if not data_urls:
        return JsonResponse({"error": "Invalid image data."}, status=400)

    images = []
    try:
        for data_url in data_urls:
            if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
                return JsonResponse({"error": "Invalid image data."}, status=400)
            if len(data_url) > 16 * 1024 * 1024:
                return JsonResponse({"error": "Image payload too large."}, status=400)
            _, encoded = data_url.split(",", 1)
            raw_bytes = base64.b64decode(encoded)
            images.append(Image.open(io.BytesIO(raw_bytes)).convert("RGB"))

        pdf_buf = io.BytesIO()
        if len(images) == 1:
            images[0].save(pdf_buf, format="PDF", resolution=300.0)
        else:
            images[0].save(
                pdf_buf,
                format="PDF",
                resolution=300.0,
                save_all=True,
                append_images=images[1:],
            )
        pdf_buf.seek(0)
    except Exception:
        return JsonResponse({"error": "Could not render PDF."}, status=400)

    raw_name = payload.get("filename", "inviteora-card.pdf")
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "-", str(raw_name))
    if not safe_name.lower().endswith(".pdf"):
        safe_name += ".pdf"

    response = HttpResponse(pdf_buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    return response


def signup(request):
    form = UserCreationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        next_url = request.GET.get("next") or request.POST.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect("dashboard")
    return render(request, "registration/signup.html", {"form": form})


INFO_PAGES = {
    "about": {
        "eyebrow": "ABOUT INVITEORA",
        "title": "About Us",
        "subtitle": "Beautiful invitations for life's most meaningful celebrations.",
        "sections": [
            {
                "heading": "Our Studio Philosophy",
                "body": "Inviteora is built to help families and hosts craft bespoke digital and print-ready invitations across Indian weddings, Haldi, Mehndi, Sangeet, Baby Ceremonies, and milestones without needing complex desktop software.",
            },
            {
                "heading": "Multilingual & Cultural Craft",
                "body": "We combine traditional Indian ornaments—Mughal arches, marigold garlands, kalash, and cradles—with full English, Gujarati, and Hindi Unicode typography.",
            },
        ],
    },
    "contact": {
        "eyebrow": "GET IN TOUCH",
        "title": "Contact",
        "subtitle": "Questions about custom invitations, studio features, or exports? We are glad to help.",
        "sections": [
            {
                "heading": "Studio Support",
                "body": "Sign in to your account to manage saved designs, or open the interactive studio directly to test templates, fonts, uploads, and high-resolution PNG/JPG/PDF exports.",
            },
        ],
    },
    "faqs": {
        "eyebrow": "FREQUENTLY ASKED QUESTIONS",
        "title": "FAQs",
        "subtitle": "Quick answers on customizing templates, uploading photos, and downloading your cards.",
        "sections": [
            {
                "heading": "Can I edit every text, flower, and border on a template?",
                "body": "Yes. Opening any template launches our Canva-style Fabric.js studio where every text block, decorative border, shape, and uploaded photo can be moved, resized, recolored, or layered freely.",
            },
            {
                "heading": "Do you support Gujarati and Hindi invitations?",
                "body": "Yes. Select Gujarati or Hindi presets in the Text panel or choose native Gujarati and Devanagari fonts directly on the canvas.",
            },
            {
                "heading": "What download formats are supported?",
                "body": "You can export high-resolution PNG (3x), crisp JPG (3x), and multi-page print-ready PDF documents directly from the studio top bar.",
            },
        ],
    },
    "privacy": {
        "eyebrow": "LEGAL",
        "title": "Privacy Policy",
        "subtitle": "How Inviteora handles your account, uploaded photos, and saved designs.",
        "sections": [
            {
                "heading": "Your Designs & Uploads",
                "body": "Uploaded photos, graphics, and saved designs remain private to your authenticated account unless you explicitly generate and share a public invitation link.",
            },
        ],
    },
    "terms": {
        "eyebrow": "LEGAL",
        "title": "Terms & Conditions",
        "subtitle": "Guidelines for using Inviteora invitation templates and studio tools.",
        "sections": [
            {
                "heading": "Personal & Event Use",
                "body": "Templates, vector elements, and exported invitation files are provided for creating personal event invitations, print cards, and digital shares.",
            },
        ],
    },
}


def info_page(request, page_key):
    cfg = INFO_PAGES[page_key]
    return render(
        request,
        "studio/info_page.html",
        {
            "page_eyebrow": cfg["eyebrow"],
            "page_title": cfg["title"],
            "page_subtitle": cfg["subtitle"],
            "sections": cfg["sections"],
        },
    )
