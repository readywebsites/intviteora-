import json
import posixpath
from urllib.parse import urlsplit
import uuid
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import models
from django.utils.text import slugify


class Category(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=100, unique=True, blank=True)
    description = models.CharField(max_length=220, blank=True)
    icon = models.CharField(max_length=30, default="✦")
    accent_color = models.CharField(max_length=20, default="#c89d54")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "categories"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class InvitationTemplate(models.Model):
    ORIENTATION_CHOICES = [
        ("portrait", "Portrait"),
        ("landscape", "Landscape"),
        ("square", "Square"),
        ("custom", "Custom"),
    ]

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="templates")
    title = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    subtitle = models.CharField(max_length=180, blank=True)
    description = models.TextField(blank=True)
    preview_image = models.ImageField(upload_to="templates/", blank=True, null=True)
    thumbnail_image = models.ImageField(upload_to="templates/thumbnails/", blank=True, null=True)
    canvas_json = models.JSONField(default=dict, blank=True, verbose_name="Design JSON")
    canvas_width = models.PositiveIntegerField(default=500)
    canvas_height = models.PositiveIntegerField(default=700)
    orientation = models.CharField(max_length=20, choices=ORIENTATION_CHOICES, default="portrait")
    theme_color = models.CharField(max_length=20, default="#ead9c5")
    secondary_color = models.CharField(max_length=20, default="#fffaf2")
    accent_color = models.CharField(max_length=20, default="#c89d54")
    text_color = models.CharField(max_length=20, default="#49382f")
    font_family = models.CharField(max_length=80, default="DM Sans")
    heading_font = models.CharField(max_length=80, default="Playfair Display")
    script_font = models.CharField(max_length=80, default="Great Vibes")
    layout_style = models.CharField(max_length=60, default="mughal-arch")
    motif_key = models.CharField(max_length=60, default="ganesh-mandala")
    texture_style = models.CharField(max_length=40, default="silk")
    palette_name = models.CharField(max_length=80, blank=True, default="Ivory & Champagne Gold")
    is_premium = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    is_trending = models.BooleanField(default=False)
    is_new = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)
    default_data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "-is_featured", "category__sort_order", "-is_trending", "title"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)
        w = int(self.canvas_width or 500)
        h = int(self.canvas_height or 700)
        if self.orientation != "custom":
            if w > h:
                self.orientation = "landscape"
            elif h > w:
                self.orientation = "portrait"
            else:
                self.orientation = "square"
        super().save(*args, **kwargs)

    def has_editable_design_json(self):
        """Return True only when the template contains actual Fabric canvas objects."""
        if isinstance(self.canvas_json, dict):
            objects = self.canvas_json.get("objects")
            pages = self.canvas_json.get("pages")
            if isinstance(objects, list) and len(objects) > 0:
                return True
            if isinstance(pages, list) and any(
                isinstance(p, dict)
                and (
                    (isinstance(p.get("objects"), list) and len(p["objects"]) > 0)
                    or (
                        isinstance(p.get("canvas_json"), dict)
                        and isinstance(p["canvas_json"].get("objects"), list)
                        and len(p["canvas_json"]["objects"]) > 0
                    )
                )
                for p in pages
            ):
                return True
        return False

    def has_valid_design_json(self):
        """Return True for explicit Fabric JSON or the supported procedural template data."""
        if self.has_editable_design_json():
            return True
        if isinstance(self.default_data, dict) and len(self.default_data) > 0:
            return True
        return False

    def referenced_asset_paths(self):
        """Return local image/vector files referenced by this template's Fabric JSON."""
        paths = set()

        def walk(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key in {"src", "href", "xlink:href"} and isinstance(child, str):
                        parsed = urlsplit(child.strip())
                        if parsed.scheme or not parsed.path:
                            continue
                        path = parsed.path.lstrip("/")
                        media_url = settings.MEDIA_URL.lstrip("/")
                        if media_url and path.startswith(media_url):
                            path = path[len(media_url):]
                        elif path.startswith("static/"):
                            continue
                        if posixpath.splitext(path)[1].lower() in {".png", ".jpg", ".jpeg", ".webp", ".svg"}:
                            paths.add(path)
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)

        walk(self.canvas_json if isinstance(self.canvas_json, dict) else {})
        return sorted(paths)

    def missing_asset_paths(self):
        return [path for path in self.referenced_asset_paths() if not default_storage.exists(path)]

    def has_available_assets(self):
        return len(self.missing_asset_paths()) == 0

    def has_preview_available(self):
        return any(
            image and default_storage.exists(image.name)
            for image in (self.preview_image, self.thumbnail_image)
        )

    def get_template_mode(self):
        """Return 'flattened' for static JPG/PNG designs awaiting/using OCR conversion, else 'editable'."""
        defs = self.default_data if isinstance(self.default_data, dict) else {}
        explicit = defs.get("template_mode")
        if explicit in {"editable", "flattened"}:
            return explicit
        if isinstance(self.canvas_json, dict):
            objs = self.canvas_json.get("objects")
            if isinstance(objs, list) and objs:
                if any(isinstance(o, dict) and o.get("isFlattenedOriginal") for o in objs):
                    return "flattened"
                if len(objs) == 1 and isinstance(objs[0], dict) and objs[0].get("type") == "image":
                    return "flattened"
        return "editable"

    def is_flattened_template(self):
        return self.get_template_mode() == "flattened"

    def is_editor_ready(self):
        return self.has_valid_design_json() and self.has_available_assets()

    def editor_readiness_status(self):
        if not self.has_valid_design_json():
            return "Incomplete: no editable design or procedural defaults"
        missing_assets = self.missing_asset_paths()
        if missing_assets:
            return f"Incomplete: {len(missing_assets)} asset file(s) missing"
        if self.is_flattened_template():
            return "Ready (Flattened — OCR Convertible)"
        return "Ready (Fabric JSON)" if self.has_editable_design_json() else "Ready (procedural)"

    def get_design_config(self):
        missing_assets = self.missing_asset_paths()
        has_valid_json = self.has_valid_design_json()
        defs = self.default_data if isinstance(self.default_data, dict) else {}
        tpl_mode = self.get_template_mode()
        return {
            "id": self.id,
            "slug": self.slug,
            "title": self.title,
            "subtitle": self.subtitle,
            "description": self.description,
            "category": self.category.name,
            "category_slug": self.category.slug,
            "canvas_width": self.canvas_width or 500,
            "canvas_height": self.canvas_height or 700,
            "orientation": self.orientation or "portrait",
            "template_mode": tpl_mode,
            "is_flattened": tpl_mode == "flattened",
            "ocr_regions": defs.get("ocr_regions") if isinstance(defs.get("ocr_regions"), list) else [],
            "original_flattened_url": defs.get("original_flattened_url") or (self.preview_image.url if self.preview_image else ""),
            "preview_image_url": self.preview_image.url if self.preview_image else "",
            "thumbnail_url": (
                self.thumbnail_image.url
                if self.thumbnail_image
                else (self.preview_image.url if self.preview_image else "")
            ),
            "canvas_json": self.canvas_json if isinstance(self.canvas_json, dict) else {},
            "has_design_json": self.has_editable_design_json(),
            "has_procedural_design": bool(self.default_data),
            "has_preview": self.has_preview_available(),
            "has_available_assets": len(missing_assets) == 0,
            "missing_assets": missing_assets,
            "is_editor_ready": has_valid_json and len(missing_assets) == 0,
            "readiness_status": self.editor_readiness_status(),
            "theme_color": self.theme_color,
            "secondary_color": self.secondary_color,
            "accent_color": self.accent_color,
            "text_color": self.text_color,
            "font_family": self.font_family,
            "heading_font": self.heading_font,
            "script_font": self.script_font,
            "layout_style": self.layout_style,
            "motif_key": self.motif_key,
            "texture_style": self.texture_style,
            "palette_name": self.palette_name,
            "is_featured": self.is_featured,
            "defaults": defs,
        }

    def design_json(self):
        return json.dumps(self.get_design_config())

    def __str__(self):
        return self.title


class Invitation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="invitations")
    template = models.ForeignKey(InvitationTemplate, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=140, default="My invitation")
    top_blessing = models.CharField(max_length=160, blank=True)
    invite_line = models.CharField(max_length=200, blank=True)
    host_names = models.CharField(max_length=180, blank=True)
    event_date = models.CharField(max_length=80, blank=True)
    event_time = models.CharField(max_length=80, blank=True)
    venue = models.CharField(max_length=240, blank=True)
    message = models.TextField(blank=True)
    rsvp_text = models.CharField(max_length=180, blank=True)
    background_color = models.CharField(max_length=20, default="#f3e9dc")
    secondary_color = models.CharField(max_length=20, default="#fffaf2")
    accent_color = models.CharField(max_length=20, default="#c89d54")
    text_color = models.CharField(max_length=20, default="#49382f")
    font_family = models.CharField(max_length=80, default="DM Sans")
    heading_font = models.CharField(max_length=80, default="Playfair Display")
    script_font = models.CharField(max_length=80, default="Great Vibes")
    layout_style = models.CharField(max_length=60, blank=True)
    motif_key = models.CharField(max_length=60, blank=True)
    texture_style = models.CharField(max_length=40, default="silk")
    custom_state = models.JSONField(default=dict, blank=True)
    share_token = models.CharField(max_length=36, blank=True, db_index=True)
    photo = models.ImageField(upload_to="invitations/", blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-updated_at"]

    def save(self, *args, **kwargs):
        if not self.share_token:
            self.share_token = uuid.uuid4().hex[:16]
        super().save(*args, **kwargs)

    def get_design_config(self):
        return {
            "background_color": self.background_color,
            "secondary_color": self.secondary_color,
            "accent_color": self.accent_color,
            "text_color": self.text_color,
            "font_family": self.font_family,
            "heading_font": self.heading_font,
            "script_font": self.script_font,
            "layout_style": self.layout_style or (self.template.layout_style if self.template else "mughal-arch"),
            "motif_key": self.motif_key or (self.template.motif_key if self.template else "ganesh_mandala"),
            "texture_style": self.texture_style or "silk",
            "hide_motif": bool((self.custom_state or {}).get("hide_motif")) or bool(self.photo),
        }

    def design_json(self):
        return json.dumps(self.get_design_config())

    def __str__(self):
        return f"{self.title} — {self.user}"


# ============================================================================
# CANVA-STYLE DESIGN STUDIO MODELS
# ============================================================================

class DesignCategory(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=100, unique=True, blank=True)
    icon = models.CharField(max_length=30, default="✦")
    description = models.CharField(max_length=220, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_primary = models.BooleanField(default=True, db_index=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "design categories"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class DesignSubcategory(models.Model):
    category = models.ForeignKey(
        DesignCategory, on_delete=models.CASCADE, related_name="subcategories"
    )
    name = models.CharField(max_length=100, db_index=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category__sort_order", "sort_order", "name"]
        unique_together = [("category", "name")]
        verbose_name_plural = "design subcategories"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(f"{self.category.slug}-{self.name}") if self.category_id else slugify(self.name)
            self.slug = base or f"sub-{uuid.uuid4().hex[:6]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.category.name} → {self.name}"


class AssetTag(models.Model):
    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=80, unique=True, blank=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class DesignAsset(models.Model):
    ASSET_TYPES = [
        ("element", "Element"),
        ("graphic", "Graphic / Border"),
        ("illustration", "Illustration"),
        ("3d", "3D Element"),
        ("photo", "Photo / Illustration"),
        ("sticker", "Sticker"),
        ("frame", "Frame"),
        ("shape", "Shape"),
        ("background", "Background"),
        ("pattern", "Pattern / Texture"),
        ("video", "Video"),
        ("audio", "Audio"),
    ]

    name = models.CharField(max_length=140, db_index=True, verbose_name="Element name")
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    category = models.ForeignKey(
        DesignCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="assets"
    )
    subcategory = models.ForeignKey(
        DesignSubcategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="assets"
    )
    subcategories = models.ManyToManyField(
        DesignSubcategory, blank=True, related_name="multi_assets", verbose_name="Additional subcategories"
    )
    tags = models.ManyToManyField(AssetTag, blank=True, related_name="assets")
    tags_text = models.CharField(max_length=400, blank=True, db_index=True, verbose_name="Tags (comma-separated)")
    alt_names = models.CharField(max_length=400, blank=True, db_index=True, verbose_name="Alternative names")
    search_keywords = models.TextField(blank=True, verbose_name="Search keywords (English)")
    gujarati_keywords = models.TextField(blank=True, verbose_name="Gujarati keywords")
    hindi_keywords = models.TextField(blank=True, verbose_name="Hindi keywords")
    description = models.TextField(blank=True)
    asset_type = models.CharField(max_length=24, choices=ASSET_TYPES, default="element", db_index=True)
    svg_content = models.TextField(blank=True)
    file = models.FileField(
        upload_to="design_assets/files/", blank=True, null=True, verbose_name="Main image / SVG file"
    )
    thumbnail = models.ImageField(
        upload_to="design_assets/thumbnails/", blank=True, null=True, verbose_name="Thumbnail image"
    )
    frame_shape = models.CharField(max_length=40, blank=True)
    default_color = models.CharField(max_length=20, default="#c89d54")
    color_palette = models.CharField(max_length=60, blank=True, db_index=True, verbose_name="Color family")
    style = models.CharField(max_length=40, blank=True, db_index=True, verbose_name="Illustration style")
    orientation = models.CharField(max_length=20, blank=True, default="square", db_index=True)
    is_vector = models.BooleanField(default=True)
    is_animated = models.BooleanField(default=False, db_index=True)
    has_transparent_bg = models.BooleanField(default=True, db_index=True)
    is_premium = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False, db_index=True)
    is_trending = models.BooleanField(default=False, db_index=True)
    is_popular = models.BooleanField(default=False, db_index=True)
    source_provider = models.CharField(max_length=40, default="admin", db_index=True)
    license_info = models.CharField(max_length=160, blank=True, default="Inviteora Standard License")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0, verbose_name="Display order")
    use_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "-is_featured", "name"]

    def save(self, *args, **kwargs):
        if self.subcategory and not self.category_id:
            self.category = self.subcategory.category
        if not self.slug:
            base = slugify(self.name) or "asset"
            self.slug = f"{base}-{uuid.uuid4().hex[:6]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.asset_type})"


class DesignFont(models.Model):
    FONT_CATEGORIES = [
        ("elegant-serif", "Elegant Serif"),
        ("modern-sans", "Modern Sans Serif"),
        ("handwritten", "Handwritten"),
        ("calligraphy", "Calligraphy"),
        ("traditional-indian", "Traditional Indian"),
        ("gujarati", "Gujarati Fonts"),
        ("hindi", "Hindi Fonts"),
    ]

    name = models.CharField(max_length=100)
    family = models.CharField(max_length=100, unique=True)
    category = models.CharField(max_length=32, choices=FONT_CATEGORIES, default="elegant-serif")
    sample_text = models.CharField(max_length=120, default="Aarav & Ananya")
    font_file = models.FileField(upload_to="fonts/", blank=True, null=True)
    font_preview = models.ImageField(upload_to="fonts/previews/", blank=True, null=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return f"{self.name} ({self.get_category_display()})"


class DesignTemplate(models.Model):
    title = models.CharField(max_length=140)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="design_templates"
    )
    design_category = models.ForeignKey(
        DesignCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="design_templates"
    )
    legacy_template = models.OneToOneField(
        InvitationTemplate, on_delete=models.SET_NULL, null=True, blank=True, related_name="canvas_template"
    )
    subtitle = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    width = models.PositiveIntegerField(default=500)
    height = models.PositiveIntegerField(default=700)
    size_preset = models.CharField(max_length=60, default="Wedding Invitation Portrait")
    thumbnail = models.ImageField(upload_to="design_templates/thumbnails/", blank=True, null=True)
    canvas_json = models.JSONField(default=dict, blank=True)
    palette_name = models.CharField(max_length=80, blank=True)
    is_trending = models.BooleanField(default=False)
    is_new = models.BooleanField(default=False)
    is_premium = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_trending", "title"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class Design(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="designs")
    template = models.ForeignKey(
        DesignTemplate, on_delete=models.SET_NULL, null=True, blank=True, related_name="designs"
    )
    legacy_template = models.ForeignKey(
        InvitationTemplate, on_delete=models.SET_NULL, null=True, blank=True, related_name="canvas_designs"
    )
    title = models.CharField(max_length=160, default="Untitled Design")
    width = models.PositiveIntegerField(default=500)
    height = models.PositiveIntegerField(default=700)
    size_preset = models.CharField(max_length=80, default="Wedding Invitation Portrait")
    thumbnail_data_url = models.TextField(blank=True)
    share_token = models.CharField(max_length=36, blank=True, db_index=True)
    is_trashed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-updated_at"]

    def save(self, *args, **kwargs):
        if not self.share_token:
            self.share_token = uuid.uuid4().hex[:16]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} ({self.width}x{self.height})"


class DesignPage(models.Model):
    design = models.ForeignKey(Design, on_delete=models.CASCADE, related_name="pages")
    page_number = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=80, default="Page 1")
    background_color = models.CharField(max_length=30, default="#fbf6ee")
    canvas_json = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["page_number", "id"]
        unique_together = [("design", "page_number")]

    def __str__(self):
        return f"{self.design.title} — {self.name}"


class UploadedAsset(models.Model):
    UPLOAD_KINDS = [
        ("photo", "Photo"),
        ("logo", "Logo"),
        ("graphic", "Decorative Graphic"),
        ("background", "Custom Background"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="uploaded_assets")
    title = models.CharField(max_length=140, blank=True)
    asset_kind = models.CharField(max_length=24, choices=UPLOAD_KINDS, default="photo")
    file = models.FileField(upload_to="user_uploads/%Y/%m/")
    mime_type = models.CharField(max_length=60, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title or self.file.name


class UserFavorite(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="favorites")
    template = models.ForeignKey(
        InvitationTemplate, on_delete=models.CASCADE, null=True, blank=True, related_name="favorited_by"
    )
    design_template = models.ForeignKey(
        DesignTemplate, on_delete=models.CASCADE, null=True, blank=True, related_name="favorited_by"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        unique_together = [("user", "template")]

    def __str__(self):
        return f"{self.user} ♥ {self.template or self.design_template}"


class DesignVersion(models.Model):
    design = models.ForeignKey(Design, on_delete=models.CASCADE, related_name="versions")
    label = models.CharField(max_length=120, default="Auto Snapshot")
    snapshot_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.design.title} @ {self.created_at:%Y-%m-%d %H:%M}"


# =============================================================================
# VIDEO INVITATION STUDIO MODELS (SEPARATE FROM STATIC DESIGN RECORDS)
# =============================================================================

VIDEO_ASPECT_DIMENSIONS = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}


def resolve_video_dimensions(aspect_ratio, resolution="1080p"):
    """Return (width, height) pixels for a supported aspect ratio and resolution."""
    base_w, base_h = VIDEO_ASPECT_DIMENSIONS.get(aspect_ratio, (1080, 1920))
    if resolution == "720p":
        scale = 720 / 1080
        return (int(round(base_w * scale / 2) * 2), int(round(base_h * scale / 2) * 2))
    return (base_w, base_h)


class VideoAsset(models.Model):
    ASSET_TYPES = [
        ("video", "Video Clip"),
        ("image", "Photo / Image"),
        ("animated_element", "Animated Element"),
        ("sticker", "Sticker"),
        ("background", "Motion / Image Background"),
        ("frame", "Animated Frame"),
        ("effect", "Overlay Effect"),
    ]

    name = models.CharField(max_length=140)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    asset_type = models.CharField(max_length=24, choices=ASSET_TYPES, default="animated_element", db_index=True)
    category = models.CharField(max_length=80, blank=True, default="general")
    file = models.FileField(upload_to="video_assets/%Y/%m/", blank=True, null=True)
    thumbnail = models.ImageField(upload_to="video_assets/thumbs/", blank=True, null=True)
    svg_content = models.TextField(blank=True)
    duration = models.FloatField(default=5.0)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["asset_type", "name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or "video-asset"
            self.slug = f"{base}-{uuid.uuid4().hex[:6]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.get_asset_type_display()})"


class VideoAudio(models.Model):
    AUDIO_CATEGORIES = [
        ("wedding", "Wedding & Shehnai"),
        ("haldi", "Haldi & Folk"),
        ("mehndi", "Mehndi & Acoustic"),
        ("sangeet", "Sangeet & Dance"),
        ("celebration", "Celebration & Party"),
        ("instrumental", "Soft Instrumental"),
        ("ambient", "Romantic Ambient"),
        ("uploaded", "User Upload"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="video_audios"
    )
    title = models.CharField(max_length=160)
    category = models.CharField(max_length=32, choices=AUDIO_CATEGORIES, default="wedding")
    audio_file = models.FileField(upload_to="video_audio/%Y/%m/")
    duration = models.FloatField(default=15.0)
    is_curated = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_curated", "-created_at", "title"]

    def __str__(self):
        return f"{self.title} ({self.duration:.1f}s)"


class VideoTemplate(models.Model):
    ASPECT_CHOICES = [
        ("9:16", "9:16 Vertical (Reels / Story / WhatsApp)"),
        ("16:9", "16:9 Landscape (Widescreen)"),
        ("1:1", "1:1 Square (Instagram Post)"),
    ]

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="video_templates")
    title = models.CharField(max_length=140)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    subtitle = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    thumbnail = models.ImageField(upload_to="video_templates/thumbnails/", blank=True, null=True)
    preview_video = models.FileField(upload_to="video_templates/previews/", blank=True, null=True)
    default_music = models.ForeignKey(
        VideoAudio, on_delete=models.SET_NULL, null=True, blank=True, related_name="templates"
    )
    duration = models.FloatField(default=12.0)
    aspect_ratio = models.CharField(max_length=10, choices=ASPECT_CHOICES, default="9:16")
    width = models.PositiveIntegerField(default=1080)
    height = models.PositiveIntegerField(default=1920)
    theme_color = models.CharField(max_length=20, default="#4a0e17")
    accent_color = models.CharField(max_length=20, default="#d4af37")
    text_color = models.CharField(max_length=20, default="#fff8eb")
    editable_fields = models.JSONField(default=dict, blank=True)
    animation_settings = models.JSONField(default=dict, blank=True)
    is_premium = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    is_trending = models.BooleanField(default=False)
    is_new = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_order", "-is_featured", "-is_trending", "title"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title) or "video-template"
            self.slug = base if not VideoTemplate.objects.filter(slug=base).exclude(pk=self.pk).exists() else f"{base}-{uuid.uuid4().hex[:5]}"
        self.width, self.height = resolve_video_dimensions(self.aspect_ratio, "1080p")
        super().save(*args, **kwargs)

    def sync_duration_from_scenes(self):
        total = sum(max(0.5, float(s.duration or 0)) for s in self.scenes.all())
        if total > 0 and abs(total - (self.duration or 0)) > 0.05:
            self.duration = round(total, 2)
            VideoTemplate.objects.filter(pk=self.pk).update(duration=self.duration)

    def __str__(self):
        return f"{self.title} ({self.aspect_ratio}, {self.duration:.1f}s)"


class VideoProject(models.Model):
    ASPECT_CHOICES = VideoTemplate.ASPECT_CHOICES

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="video_projects")
    template = models.ForeignKey(
        VideoTemplate, on_delete=models.SET_NULL, null=True, blank=True, related_name="projects"
    )
    title = models.CharField(max_length=160, default="Untitled Video Invitation")
    aspect_ratio = models.CharField(max_length=10, choices=ASPECT_CHOICES, default="9:16")
    width = models.PositiveIntegerField(default=1080)
    height = models.PositiveIntegerField(default=1920)
    duration = models.FloatField(default=12.0)
    thumbnail = models.ImageField(upload_to="video_projects/thumbnails/", blank=True, null=True)
    thumbnail_data_url = models.TextField(blank=True)
    timeline_json = models.JSONField(default=dict, blank=True)
    share_token = models.CharField(max_length=36, blank=True, db_index=True)
    is_trashed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def save(self, *args, **kwargs):
        if not self.share_token:
            self.share_token = uuid.uuid4().hex[:16]
        self.width, self.height = resolve_video_dimensions(self.aspect_ratio, "1080p")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} ({self.aspect_ratio}, {self.duration:.1f}s)"


class VideoScene(models.Model):
    BACKGROUND_TYPES = [
        ("color", "Solid Color"),
        ("gradient", "Gradient"),
        ("image", "Image"),
        ("video", "Video"),
    ]
    MOTION_CHOICES = [
        ("none", "None"),
        ("ken_burns_in", "Ken Burns Zoom In"),
        ("ken_burns_out", "Ken Burns Zoom Out"),
        ("pan_left", "Gentle Pan Left"),
        ("pan_right", "Gentle Pan Right"),
        ("shimmer", "Luxury Shimmer"),
    ]
    TRANSITION_CHOICES = [
        ("fade", "Crossfade"),
        ("slide_left", "Slide Left"),
        ("slide_right", "Slide Right"),
        ("zoom", "Zoom Dissolve"),
        ("wipe", "Golden Wipe"),
        ("none", "Cut (None)"),
    ]
    EFFECT_CHOICES = [
        ("none", "None"),
        ("floating_flowers", "Floating Flowers"),
        ("falling_petals", "Falling Petals"),
        ("golden_particles", "Golden Particles"),
        ("confetti", "Confetti"),
        ("fireworks", "Fireworks"),
        ("animated_frames", "Animated Frames"),
    ]

    template = models.ForeignKey(
        VideoTemplate, on_delete=models.CASCADE, null=True, blank=True, related_name="scenes"
    )
    project = models.ForeignKey(
        VideoProject, on_delete=models.CASCADE, null=True, blank=True, related_name="scenes"
    )
    order = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=100, default="Scene 1")
    duration = models.FloatField(default=4.0)
    background_type = models.CharField(max_length=20, choices=BACKGROUND_TYPES, default="gradient")
    background_color = models.CharField(max_length=20, default="#4a0e17")
    background_secondary_color = models.CharField(max_length=20, default="#1f050a")
    background_asset = models.ForeignKey(
        VideoAsset, on_delete=models.SET_NULL, null=True, blank=True, related_name="scene_backgrounds"
    )
    background_url = models.CharField(max_length=500, blank=True)
    background_motion = models.CharField(max_length=24, choices=MOTION_CHOICES, default="ken_burns_in")
    transition_type = models.CharField(max_length=24, choices=TRANSITION_CHOICES, default="fade")
    transition_duration = models.FloatField(default=0.6)
    effect_type = models.CharField(max_length=32, choices=EFFECT_CHOICES, default="golden_particles")
    effect_speed = models.FloatField(default=1.0)
    effect_intensity = models.FloatField(default=1.0)
    elements_json = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        owner = self.template.title if self.template_id else (self.project.title if self.project_id else "Orphan")
        return f"{owner} — {self.name} (#{self.order})"


class VideoExport(models.Model):
    RESOLUTION_CHOICES = [
        ("720p", "720p HD"),
        ("1080p", "1080p Full HD"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    ]

    project = models.ForeignKey(
        VideoProject, on_delete=models.SET_NULL, null=True, blank=True, related_name="exports"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="video_exports"
    )
    resolution = models.CharField(max_length=10, choices=RESOLUTION_CHOICES, default="1080p")
    aspect_ratio = models.CharField(max_length=10, choices=VideoTemplate.ASPECT_CHOICES, default="9:16")
    format = models.CharField(max_length=10, default="mp4")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    video_file = models.FileField(upload_to="video_exports/%Y/%m/", blank=True, null=True)
    file_size = models.PositiveBigIntegerField(default=0)
    duration = models.FloatField(default=0.0)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Export #{self.pk} ({self.resolution} {self.aspect_ratio} - {self.status})"



class AssetCollection(models.Model):
    name = models.CharField(max_length=140, unique=True)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    description = models.TextField(blank=True)
    cover_image = models.ImageField(upload_to="design_assets/collections/", blank=True, null=True)
    assets = models.ManyToManyField(DesignAsset, blank=True, related_name="collections")
    is_featured = models.BooleanField(default=False, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "-is_featured", "name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name) or f"col-{uuid.uuid4().hex[:6]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class UserFavoriteAsset(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="favorite_assets"
    )
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    asset = models.ForeignKey(DesignAsset, on_delete=models.CASCADE, related_name="favorited_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "asset"), ("session_key", "asset")]
        ordering = ["-created_at"]

    def __str__(self):
        return f"FavAsset({self.asset_id})"


class AssetUsage(models.Model):
    asset = models.ForeignKey(DesignAsset, on_delete=models.CASCADE, related_name="usage_logs")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="asset_usages"
    )
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    design = models.ForeignKey(
        Design, on_delete=models.SET_NULL, null=True, blank=True, related_name="asset_usages"
    )
    action = models.CharField(max_length=32, default="add_to_canvas")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Usage({self.asset_id} - {self.action})"


class GeneratedAsset(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    ]
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="generated_assets"
    )
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    prompt = models.TextField()
    style = models.CharField(max_length=60, blank=True, default="illustration")
    image = models.ImageField(upload_to="design_assets/ai_generated/%Y/%m/", blank=True, null=True)
    is_transparent = models.BooleanField(default=True)
    provider = models.CharField(max_length=60, blank=True, default="inviteora-ai")
    estimated_cost = models.DecimalField(max_digits=8, decimal_places=4, default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="completed")
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"AI Asset #{self.pk}: {self.prompt[:40]}"
