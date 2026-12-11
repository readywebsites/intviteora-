import base64
import io
import json
import os
import posixpath
import re
import uuid
import zipfile

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.text import slugify
from PIL import Image, ImageOps

from .admin_views import (
    admin_detect_category_api,
    admin_media_library,
    admin_site_settings,
    admin_template_builder,
    admin_template_bulk_upload,
    admin_template_bulk_upload_item,
    admin_template_quick_action,
    admin_template_quick_review,
    admin_template_upload,
    admin_templates_hub,
    build_dashboard_stats,
)
from .api_views import _sanitize_svg
from .category_detector import detect_template_category
from .models import (
    AssetTag,
    Category,
    Design,
    DesignAsset,
    DesignCategory,
    DesignFont,
    DesignPage,
    DesignSubcategory,
    DesignTemplate,
    DesignVersion,
    Invitation,
    InvitationTemplate,
    UploadedAsset,
    UserFavorite,
    VideoAsset,
    VideoAudio,
    VideoExport,
    VideoProject,
    VideoScene,
    VideoTemplate,
)
from .ocr_service import detect_image_text_regions, detect_visual_regions
from .video_renderer import render_video_template_preview
from .template_builder import (
    build_auto_converted_design_json,
    build_editable_design_json_for_template,
    build_flattened_design_json_for_template,
    validate_template_composition,
)
from .video_views import (
    GALLERY_CATEGORY_CHOICES,
    _is_video_file_url,
    _probe_media_dimensions,
    _probe_media_duration,
    _resolve_video_asset_category,
)

ALLOWED_ASSET_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}
ALLOWED_FONT_EXTS = {".ttf", ".otf", ".woff", ".woff2"}


def _make_thumbnail_content(raw_bytes, base_name, max_side=400):
    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    img.load()
    img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    if img.mode not in ("RGBA", "RGB"):
        img = img.convert("RGBA")
    buf = io.BytesIO()
    fmt = "WEBP" if base_name.lower().endswith(".webp") else "PNG"
    ext = ".webp" if fmt == "WEBP" else ".png"
    img.save(buf, format=fmt, optimize=True)
    stem = os.path.splitext(os.path.basename(base_name))[0] or "thumb"
    return ContentFile(buf.getvalue(), name=f"{stem}_thumb{ext}")


def _validate_fabric_design_json(data):
    if not isinstance(data, dict):
        raise ValidationError("Design JSON must be a JSON object (e.g. {\"version\":\"5.3.0\",\"objects\":[...]}).")
    if "objects" in data:
        if not isinstance(data["objects"], list):
            raise ValidationError("Design JSON 'objects' field must be a list.")
        return data
    if "pages" in data and isinstance(data["pages"], list) and data["pages"]:
        first = data["pages"][0]
        if isinstance(first, dict) and isinstance(first.get("canvas_json"), dict):
            return data
    raise ValidationError(
        "Design JSON must contain an 'objects' array (Fabric.js canvas JSON) or a 'pages' list."
    )


def _rewrite_asset_paths_in_json(obj, path_map):
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if k in ("src", "xlink:href") and isinstance(v, str):
                norm = v.strip().lstrip("./").lstrip("/").replace("\\", "/")
                if norm in path_map:
                    obj[k] = path_map[norm]
                else:
                    base = posixpath.basename(norm)
                    if base in path_map:
                        obj[k] = path_map[base]
            else:
                _rewrite_asset_paths_in_json(v, path_map)
    elif isinstance(obj, list):
        for item in obj:
            _rewrite_asset_paths_in_json(item, path_map)


class InvitationTemplateAdminForm(forms.ModelForm):
    json_file = forms.FileField(
        required=False,
        label="Upload Design JSON (.json)",
        help_text="Optional: upload a Fabric.js .json file to populate Design JSON automatically.",
    )
    zip_bundle = forms.FileField(
        required=False,
        label="Import Template ZIP (.zip)",
        help_text="Optional: upload a .zip containing design.json, preview.webp/.png/.jpg, and assets/ folder.",
    )
    auto_generate_design_json = forms.BooleanField(
        required=False,
        initial=True,
        label="Auto-build editable Design JSON when empty",
        help_text="When checked and Design JSON is empty, automatically constructs editable Fabric.js layers using the uploaded preview background and colors/fonts.",
    )

    class Meta:
        model = InvitationTemplate
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "category" in self.fields:
            self.fields["category"].required = False
            self.fields["category"].empty_label = "Auto-detect category"

    def clean_canvas_json(self):
        val = self.cleaned_data.get("canvas_json")
        if val in (None, "", {}):
            return {}
        return _validate_fabric_design_json(val)

    def clean(self):
        cleaned = super().clean()
        json_file = cleaned.get("json_file")
        zip_bundle = cleaned.get("zip_bundle")

        if json_file:
            if not json_file.name.lower().endswith(".json"):
                self.add_error("json_file", "Uploaded file must have a .json extension.")
            else:
                try:
                    raw = json_file.read().decode("utf-8")
                    parsed = json.loads(raw)
                    _validate_fabric_design_json(parsed)
                    cleaned["canvas_json"] = parsed
                    if isinstance(parsed.get("width"), (int, float)) and not self.data.get("canvas_width"):
                        cleaned["canvas_width"] = max(120, min(4000, int(parsed["width"])))
                    if isinstance(parsed.get("height"), (int, float)) and not self.data.get("canvas_height"):
                        cleaned["canvas_height"] = max(120, min(4000, int(parsed["height"])))
                except UnicodeDecodeError:
                    self.add_error("json_file", "Design JSON file must be UTF-8 encoded.")
                except json.JSONDecodeError as exc:
                    self.add_error("json_file", f"Invalid JSON syntax: {exc}")
                except ValidationError as exc:
                    self.add_error("json_file", exc.message)

        if zip_bundle:
            if not zip_bundle.name.lower().endswith(".zip"):
                self.add_error("zip_bundle", "Template bundle must be a .zip archive.")
            else:
                try:
                    zip_bytes = zip_bundle.read()
                    cleaned["_zip_bytes"] = zip_bytes
                    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                        names = [n for n in zf.namelist() if not n.endswith("/")]
                        json_names = [n for n in names if posixpath.basename(n).lower() == "design.json"]
                        if not json_names:
                            json_names = [n for n in names if n.lower().endswith(".json")]
                        if not json_names:
                            raise ValidationError("ZIP bundle must contain a design.json file.")
                        parsed = json.loads(zf.read(json_names[0]).decode("utf-8"))
                        _validate_fabric_design_json(parsed)
                        cleaned["canvas_json"] = parsed
                        if isinstance(parsed.get("width"), (int, float)):
                            cleaned["canvas_width"] = max(120, min(4000, int(parsed["width"])))
                        if isinstance(parsed.get("height"), (int, float)):
                            cleaned["canvas_height"] = max(120, min(4000, int(parsed["height"])))
                except zipfile.BadZipFile:
                    self.add_error("zip_bundle", "Uploaded file is not a valid ZIP archive.")
                except json.JSONDecodeError as exc:
                    self.add_error("zip_bundle", f"Invalid design.json inside ZIP: {exc}")
                except ValidationError as exc:
                    self.add_error("zip_bundle", exc.message)
                except Exception as exc:
                    self.add_error("zip_bundle", f"Could not read ZIP bundle: {exc}")

        return cleaned


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "icon", "is_active", "sort_order")
    prepopulated_fields = {"slug": ("name",)}
    list_editable = ("is_active", "sort_order")


class TemplateReadinessFilter(admin.SimpleListFilter):
    title = "Template Readiness"
    parameter_name = "readiness"

    def lookups(self, request, model_admin):
        return [
            ("ready_fabric", "Ready (Fabric JSON)"),
            ("ready_procedural", "Ready (Procedural)"),
            ("incomplete", "Incomplete (Missing Design / Assets)"),
            ("preview_without_json", "Has Preview, No Editable JSON"),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if not val:
            return queryset
        matched_ids = []
        for tpl in queryset.iterator():
            if val == "ready_fabric" and tpl.has_editable_design_json() and tpl.has_available_assets():
                matched_ids.append(tpl.id)
            elif val == "ready_procedural" and not tpl.has_editable_design_json() and tpl.is_editor_ready():
                matched_ids.append(tpl.id)
            elif val == "incomplete" and not tpl.is_editor_ready():
                matched_ids.append(tpl.id)
            elif val == "preview_without_json" and tpl.has_preview_available() and not tpl.has_editable_design_json():
                matched_ids.append(tpl.id)
        return queryset.filter(id__in=matched_ids)


class EditableModeFilter(admin.SimpleListFilter):
    title = "Editable Mode"
    parameter_name = "editable_mode"

    def lookups(self, request, model_admin):
        return [
            ("editable", "Editable Layers"),
            ("flattened", "Flattened (Needs OCR)"),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if not val:
            return queryset
        ids = [t.id for t in queryset.iterator() if t.get_template_mode() == val]
        return queryset.filter(id__in=ids)


@admin.register(InvitationTemplate)
class InvitationTemplateAdmin(admin.ModelAdmin):
    form = InvitationTemplateAdminForm
    list_per_page = 25
    list_display = (
        "preview_thumb",
        "title",
        "category",
        "file_type_badge",
        "editable_status_badge",
        "processing_status_badge",
        "published_status_badge",
        "created_date_short",
    )
    list_display_links = ("preview_thumb", "title")
    list_filter = (
        "category",
        EditableModeFilter,
        TemplateReadinessFilter,
        "is_active",
        "orientation",
        "is_featured",
        "is_trending",
        "is_premium",
        "created_at",
    )
    search_fields = ("title", "subtitle", "description", "palette_name", "category__name")
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = (
        "admin_actions_bar",
        "visual_comparison_panel",
        "processing_summary_panel",
        "preview_thumb",
        "open_in_builder_link",
        "preview_available_status",
        "editable_design_json_status",
        "assets_available_status",
        "template_readiness_status",
        "design_json_status",
        "created_at",
        "updated_at",
    )
    actions = ["reconstruct_editable_design_json", "mark_as_flattened_with_ocr"]
    fieldsets = (
        (
            "Template Summary & Quick Actions",
            {
                "fields": (
                    "admin_actions_bar",
                    ("title", "slug", "category"),
                    ("subtitle",),
                    "description",
                    ("is_active", "is_featured", "is_trending", "is_new", "is_premium"),
                    "display_order",
                )
            },
        ),
        (
            "Original Artwork & Generated Preview",
            {
                "fields": (
                    "visual_comparison_panel",
                    ("preview_image", "thumbnail_image"),
                )
            },
        ),
        (
            "Processing Status, Dimensions & File Imports",
            {
                "fields": (
                    "processing_summary_panel",
                    "open_in_builder_link",
                    ("canvas_width", "canvas_height", "orientation"),
                    "auto_generate_design_json",
                    ("zip_bundle", "json_file"),
                    ("created_at", "updated_at"),
                ),
            },
        ),
        (
            "Technical Design JSON & Layer Configuration (Collapsed)",
            {
                "classes": ("collapse",),
                "fields": (
                    "design_json_status",
                    (
                        "preview_available_status",
                        "editable_design_json_status",
                        "assets_available_status",
                        "template_readiness_status",
                    ),
                    "canvas_json",
                ),
                "description": "Raw Fabric.js layer configuration. Kept collapsed to keep the detail page clean.",
            },
        ),
        (
            "Raw OCR Metadata, Theme Colors & Fallback Config (Collapsed)",
            {
                "classes": ("collapse",),
                "fields": (
                    ("theme_color", "secondary_color", "accent_color", "text_color"),
                    ("font_family", "heading_font", "script_font"),
                    ("layout_style", "motif_key", "texture_style", "palette_name"),
                    "default_data",
                ),
            },
        ),
    )

    @admin.display(description="Thumbnail")
    def preview_thumb(self, obj):
        url = ""
        if obj.thumbnail_image:
            url = obj.thumbnail_image.url
        elif obj.preview_image:
            url = obj.preview_image.url
        elif isinstance(obj.default_data, dict) and obj.default_data.get("svg_url"):
            url = obj.default_data["svg_url"]
        if url:
            return format_html(
                '<img src="{}" alt="{}" style="width:42px;height:56px;object-fit:cover;border-radius:6px;border:1px solid #d6d3cd;display:block;">',
                url,
                obj.title,
            )
        return format_html(
            '<span style="display:inline-flex;align-items:center;justify-content:center;width:42px;height:56px;border-radius:6px;background:{};color:{};border:1px solid {};font-size:10px;font-weight:700;">{}</span>',
            obj.theme_color or "#fbf6ee",
            obj.text_color or "#3c2a1e",
            obj.accent_color or "#c89d54",
            (obj.orientation or "P")[0].upper(),
        )

    @admin.display(description="File Type")
    def file_type_badge(self, obj):
        defs = obj.default_data if isinstance(obj.default_data, dict) else {}
        rep = defs.get("processing_report") if isinstance(defs.get("processing_report"), dict) else {}
        ext = (rep.get("file_type") or "").upper()
        if not ext and obj.preview_image:
            ext = os.path.splitext(obj.preview_image.name)[1].lstrip(".").upper()
        if not ext and defs.get("svg_url"):
            ext = "SVG"
        if not ext:
            ext = "JSON" if obj.has_editable_design_json() else "PRESET"
        return format_html(
            '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#e0f2fe;color:#075985;">{}</span>',
            ext,
        )

    @admin.display(description="Editable Status")
    def editable_status_badge(self, obj):
        cjson = obj.canvas_json if isinstance(obj.canvas_json, dict) else {}
        objs = cjson.get("objects") if isinstance(cjson.get("objects"), list) else []
        text_cnt = sum(1 for o in objs if isinstance(o, dict) and str(o.get("type", "")).lower() in {"textbox", "i-text", "text"})
        if obj.is_flattened_template():
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#fef3c7;color:#92400e;">Flattened (OCR)</span>'
            )
        if obj.has_editable_design_json() and obj.has_available_assets():
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#dcfce7;color:#166534;">Editable ({}T / {}L)</span>',
                text_cnt,
                len(objs),
            )
        if obj.is_editor_ready():
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#e0f2fe;color:#0369a1;">Procedural</span>'
            )
        return format_html(
            '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#fee2e2;color:#991b1b;">Incomplete</span>'
        )

    @admin.display(description="Processing Status")
    def processing_status_badge(self, obj):
        defs = obj.default_data if isinstance(obj.default_data, dict) else {}
        rep = defs.get("processing_report") if isinstance(defs.get("processing_report"), dict) else {}
        val = rep.get("validation") if isinstance(rep.get("validation"), dict) else {}
        if val and not val.get("passed", True):
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#fee2e2;color:#991b1b;">Needs Fix</span>'
            )
        mode_map = {
            "auto_ocr_reconstructed": ("Auto OCR Ready", "#dcfce7", "#166534"),
            "svg_editable": ("SVG Editable", "#dcfce7", "#166534"),
            "category_layered": ("Category Layered", "#e0f2fe", "#075985"),
            "layered_json": ("Layered JSON", "#dcfce7", "#166534"),
            "preserved_flattened": ("Flattened Kept", "#fef3c7", "#92400e"),
        }
        pmode = rep.get("processing_mode", "")
        if pmode in mode_map:
            lbl, bg, fg = mode_map[pmode]
        elif obj.has_editable_design_json() and obj.has_available_assets():
            lbl, bg, fg = ("Ready (Fabric JSON)", "#dcfce7", "#166534")
        elif obj.is_editor_ready():
            lbl, bg, fg = ("Ready (Procedural)", "#e0f2fe", "#075985")
        else:
            lbl, bg, fg = ("Incomplete", "#fee2e2", "#991b1b")
        return format_html(
            '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:{};color:{};">{}</span>',
            bg,
            fg,
            lbl,
        )

    @admin.display(description="Published Status", ordering="is_active")
    def published_status_badge(self, obj):
        if obj.is_active:
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#dcfce7;color:#166534;">Published</span>'
            )
        return format_html(
            '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#fef3c7;color:#92400e;">Draft</span>'
        )

    @admin.display(description="Created Date", ordering="created_at")
    def created_date_short(self, obj):
        if obj.created_at:
            return obj.created_at.strftime("%d %b %Y")
        return "—"

    @admin.display(description="Quick Actions")
    def admin_actions_bar(self, obj):
        if not obj or not obj.pk:
            return format_html(
                '<span style="font-size:12.5px;color:#6b6056;">Upload a template below or use the <a href="{}">Universal Template Uploader</a>.</span>',
                reverse("admin:admin_template_upload"),
            )
        studio_url = f"{reverse('editor', kwargs={'slug': obj.slug})}?template_id={obj.pk}"
        builder_url = reverse("admin:admin_template_builder_edit", args=[obj.pk])
        public_url = reverse("category_detail", kwargs={"slug": obj.category.slug}) if obj.category else reverse("template_list")
        hub_url = reverse("admin:admin_templates_hub")
        return format_html(
            '<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">'
            '<a class="inv-btn inv-btn-sm inv-btn-primary" href="{}" target="_blank">&#9654; Preview / Edit in Studio</a>'
            '<a class="inv-btn inv-btn-sm inv-btn-gold" href="{}" target="_blank">&#9998; Open in Layer Builder</a>'
            '<a class="inv-btn inv-btn-sm" href="{}" target="_blank">View on Website</a>'
            '<a class="inv-btn inv-btn-sm" href="{}">All Templates Hub</a>'
            '</div>',
            studio_url,
            builder_url,
            public_url,
            hub_url,
        )

    @admin.display(description="Visual Preview Comparison")
    def visual_comparison_panel(self, obj):
        if not obj or not obj.pk:
            return "Previews appear after saving."
        defs = obj.default_data if isinstance(obj.default_data, dict) else {}
        orig_url = defs.get("original_flattened_url") or (obj.preview_image.url if obj.preview_image else "") or defs.get("svg_url", "")
        gen_url = (obj.thumbnail_image.url if obj.thumbnail_image else "") or (obj.preview_image.url if obj.preview_image else "") or defs.get("svg_url", "")
        orig_html = (
            format_html('<img src="{}" style="max-height:220px;max-width:100%;border-radius:8px;border:1px solid #d7cfc2;">', orig_url)
            if orig_url
            else format_html('<span style="font-size:12px;color:#7c6f62;">No original image stored</span>')
        )
        gen_html = (
            format_html('<img src="{}" style="max-height:220px;max-width:100%;border-radius:8px;border:1px solid #d7cfc2;">', gen_url)
            if gen_url
            else format_html('<span style="font-size:12px;color:#7c6f62;">No generated thumbnail yet</span>')
        )
        return format_html(
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;padding:12px;background:#faf8f4;border:1px solid #e4ddd2;border-radius:10px;">'
            '<div><div style="font-size:11.5px;font-weight:700;text-transform:uppercase;color:#6b6056;margin-bottom:6px;">Original Uploaded Design</div>{}</div>'
            '<div><div style="font-size:11.5px;font-weight:700;text-transform:uppercase;color:#6b6056;margin-bottom:6px;">Generated Thumbnail / Card</div>{}</div>'
            '</div>',
            orig_html,
            gen_html,
        )

    @admin.display(description="Layers & Processing Summary")
    def processing_summary_panel(self, obj):
        if not obj or not obj.pk:
            return "Automatic OCR, layer breakdown, and validation summary will appear once saved."
        val = validate_template_composition(obj)
        m = val.get("metrics") or {}
        defs = obj.default_data if isinstance(obj.default_data, dict) else {}
        rep = defs.get("processing_report") if isinstance(defs.get("processing_report"), dict) else {}
        cjson = obj.canvas_json if isinstance(obj.canvas_json, dict) else {}
        objs = cjson.get("objects") if isinstance(cjson.get("objects"), list) else []
        patch_cnt = sum(1 for o in objs if isinstance(o, dict) and o.get("isTextCoverPatch"))
        vis_cnt = sum(1 for o in objs if isinstance(o, dict) and o.get("type") == "image" and not o.get("isTextCoverPatch") and not o.get("isFlattenedOriginal"))

        err_html = "".join(format_html('<li style="color:#991b1b;">{}</li>', e) for e in (val.get("errors") or []))
        warn_html = "".join(format_html('<li style="color:#92400e;">{}</li>', w) for w in (val.get("warnings") or []))
        alerts = format_html('<ul style="margin:8px 0 0 18px;font-size:12px;">{}{}</ul>', err_html, warn_html) if (err_html or warn_html) else ""

        return format_html(
            '<div style="padding:12px 14px;background:#fcfaf6;border:1px solid #e4ddd2;border-radius:10px;font-size:12.5px;">'
            '<div style="display:flex;flex-wrap:wrap;gap:14px;">'
            '<span>Mode: <strong>{}</strong></span>'
            '<span>Total Layers: <strong>{}</strong></span>'
            '<span>Editable Textboxes: <strong>{}</strong></span>'
            '<span>Visual / Photo Layers: <strong>{}</strong></span>'
            '<span>Cover Patches: <strong>{}</strong></span>'
            '<span>Canvas: <strong>{}×{}</strong></span>'
            '<span>Validation: <strong style="color:{};">{}</strong></span>'
            '</div>{}'
            '</div>',
            rep.get("processing_mode") or obj.get_template_mode(),
            m.get("total_layers", len(objs)),
            m.get("text_layers", 0),
            vis_cnt,
            patch_cnt,
            obj.canvas_width,
            obj.canvas_height,
            "#15803d" if val.get("passed") else "#b91c1c",
            "Passed" if val.get("passed") else "Draft (Validation Failed)",
            alerts,
        )

    @admin.display(description="Canvas")
    def dimensions_badge(self, obj):
        return f"{obj.canvas_width}×{obj.canvas_height} ({obj.get_orientation_display()})"

    @admin.display(description="Preview Available", boolean=True)
    def preview_available_status(self, obj):
        return obj.has_preview_available()

    @admin.display(description="Editable Design JSON Available", boolean=True)
    def editable_design_json_status(self, obj):
        return obj.has_editable_design_json()

    @admin.display(description="Assets Available", boolean=True)
    def assets_available_status(self, obj):
        return obj.has_available_assets()

    @admin.display(description="Template Ready")
    def template_readiness_status(self, obj):
        if obj.has_editable_design_json() and obj.has_available_assets():
            return format_html('<span style="color:#15803d;font-weight:700;">Ready (Fabric JSON)</span>')
        if obj.is_editor_ready():
            return format_html('<span style="color:#0369a1;font-weight:700;">Ready (Procedural)</span>')
        return format_html('<span style="color:#b91c1c;font-weight:700;">{}</span>', obj.editor_readiness_status())

    @admin.display(description="Visual Builder")
    def open_in_builder_link(self, obj):
        if not obj or not obj.pk:
            return format_html(
                '<a class="button" href="{}" target="_blank">Open Blank Editable Template Builder &rarr;</a>',
                reverse("admin:admin_template_builder"),
            )
        url = reverse("admin:admin_template_builder_edit", args=[obj.pk])
        mode_lbl = "Flattened (Convert with OCR)" if obj.is_flattened_template() else "Editable Layered"
        return format_html(
            '<a class="button" href="{}" target="_blank" style="background:#b58a55;color:#fff;font-weight:700;">Open in Visual Template Builder &rarr;</a>'
            ' <span style="margin-left:8px;font-size:12px;color:#6b6056;">Mode: <strong>{}</strong></span>',
            url,
            mode_lbl,
        )

    @admin.display(description="Design JSON")
    def design_json_status(self, obj):
        if obj.has_editable_design_json():
            return format_html('<span style="color:#15803d;font-weight:700;">&#10003; Fabric.js design JSON</span>')
        if isinstance(obj.default_data, dict) and len(obj.default_data) > 0:
            return format_html('<span style="color:#0369a1;font-weight:600;">Procedural editable design (no Fabric JSON)</span>')
        return format_html('<span style="color:#b45309;font-weight:700;">&#9888; Missing editable design</span>')

    def save_model(self, request, obj, form, change):
        if not obj.category_id:
            fname = getattr(obj.preview_image, "name", "") or ""
            det = detect_template_category(
                filename=fname,
                title=obj.title or "",
                description=obj.description or obj.subtitle or "",
                metadata=obj.canvas_json,
            )
            obj.category = det.category
            messages.info(request, f"Auto-detected category '{det.category_name}' ({det.reason}).")
        if not obj.slug:
            obj.slug = slugify(obj.title) or "template"

        zip_bytes = form.cleaned_data.get("_zip_bytes")
        if zip_bytes:
            path_map = {}
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                for member in zf.namelist():
                    if member.endswith("/"):
                        continue
                    norm = member.lstrip("./").replace("\\", "/")
                    if ".." in norm.split("/"):
                        continue
                    base = posixpath.basename(norm)
                    low = norm.lower()
                    ext = posixpath.splitext(base)[1].lower()
                    raw = zf.read(member)

                    if low.startswith("preview.") and ext in {".png", ".jpg", ".jpeg", ".webp"}:
                        safe_prev = re.sub(r"[^a-zA-Z0-9._-]", "-", f"{obj.slug}-{base}")
                        obj.preview_image.save(safe_prev, ContentFile(raw), save=False)
                    elif low.startswith("thumbnail.") and ext in {".png", ".jpg", ".jpeg", ".webp"}:
                        safe_th = re.sub(r"[^a-zA-Z0-9._-]", "-", f"{obj.slug}-{base}")
                        obj.thumbnail_image.save(safe_th, ContentFile(raw), save=False)
                    elif ext in ALLOWED_ASSET_EXTS and not low.endswith(".json"):
                        if ext == ".svg":
                            try:
                                raw = _sanitize_svg(raw)
                            except ValueError:
                                continue
                        safe_asset = re.sub(r"[^a-zA-Z0-9._-]", "-", base)
                        rel_storage = f"templates/assets/{obj.slug}/{safe_asset}"
                        if default_storage.exists(rel_storage):
                            default_storage.delete(rel_storage)
                        saved_rel = default_storage.save(rel_storage, ContentFile(raw))
                        url = default_storage.url(saved_rel)
                        path_map[norm] = url
                        path_map[base] = url

            if isinstance(obj.canvas_json, dict) and path_map:
                _rewrite_asset_paths_in_json(obj.canvas_json, path_map)

        if obj.preview_image and (
            not obj.thumbnail_image
            or ("preview_image" in form.changed_data and "thumbnail_image" not in form.changed_data)
        ):
            try:
                obj.preview_image.open("rb")
                raw_prev = obj.preview_image.read()
                thumb_file = _make_thumbnail_content(raw_prev, obj.preview_image.name, max_side=420)
                obj.thumbnail_image.save(thumb_file.name, thumb_file, save=False)
            except Exception:
                pass
            finally:
                try:
                    if getattr(obj.preview_image, "file", None) and hasattr(obj.preview_image.file, "seek"):
                        obj.preview_image.file.seek(0)
                except Exception:
                    pass

        will_auto_build = (
            form.cleaned_data.get("auto_generate_design_json")
            and not obj.has_editable_design_json()
            and bool(obj.preview_image or obj.thumbnail_image or obj.default_data)
        )

        if not obj.is_editor_ready() and not will_auto_build and (obj.is_featured or obj.is_trending):
            obj.is_featured = False
            obj.is_trending = False
            messages.warning(
                request,
                f"Cleared Featured/Trending flags on '{obj.title}' because incomplete templates cannot be promoted as fully editable.",
            )

        super().save_model(request, obj, form, change)

        if will_auto_build:
            converted = False
            if obj.preview_image:
                try:
                    was_closed = getattr(obj.preview_image, "closed", True)
                    obj.preview_image.open("rb")
                    raw_prev = obj.preview_image.read()
                    if was_closed:
                        obj.preview_image.close()
                    else:
                        obj.preview_image.seek(0)
                    with Image.open(io.BytesIO(raw_prev)) as im_p:
                        im_p = ImageOps.exif_transpose(im_p)
                        nat_w, nat_h = im_p.size
                    cw_t = max(120, min(4000, int(nat_w or obj.canvas_width or 500)))
                    ch_t = max(120, min(4000, int(nat_h or obj.canvas_height or 700)))
                    cat_s = obj.category.slug if obj.category_id and obj.category else "other"
                    ocr_res = detect_image_text_regions(raw_prev, target_width=cw_t, target_height=ch_t, category_slug=cat_s)
                    if ocr_res.get("regions"):
                        vis_res = detect_visual_regions(raw_prev, ocr_regions=ocr_res["regions"], canvas_w=cw_t, canvas_h=ch_t)

                        def _save_adm_asset(fname, rb):
                            rel = f"templates/assets/{obj.slug}/{fname}"
                            if default_storage.exists(rel):
                                default_storage.delete(rel)
                            return default_storage.url(default_storage.save(rel, ContentFile(rb)))

                        conv_json, copy_defs = build_auto_converted_design_json(
                            obj, raw_prev, obj.preview_image.url, nat_w, nat_h, ocr_res, vis_res, _save_adm_asset
                        )
                        obj.canvas_json = conv_json
                        obj.canvas_width = conv_json.get("width", cw_t)
                        obj.canvas_height = conv_json.get("height", ch_t)
                        defs = dict(obj.default_data) if isinstance(obj.default_data, dict) else {}
                        defs.update(copy_defs)
                        obj.default_data = defs
                        converted = True
                except Exception:
                    converted = False

            if not converted:
                reconstructed_json, copy_defaults = build_editable_design_json_for_template(obj)
                obj.canvas_json = reconstructed_json
                obj.canvas_width = reconstructed_json.get("width", obj.canvas_width)
                obj.canvas_height = reconstructed_json.get("height", obj.canvas_height)
                if not obj.default_data:
                    obj.default_data = copy_defaults
            obj.save()
            messages.info(
                request,
                f"Prepared editable composition ({len((obj.canvas_json or {}).get('objects') or [])} layers) for '{obj.title}'.",
            )

        val = validate_template_composition(obj)
        if not val["passed"]:
            messages.warning(
                request,
                f"Validation issues for '{obj.title}': {'; '.join(val['errors'])}",
            )

        if not obj.is_editor_ready():
            messages.warning(
                request,
                f"'{obj.title}' is incomplete: {obj.editor_readiness_status()}. "
                "The gallery will identify it as unavailable for editing until its design data and referenced assets are complete.",
            )

        DesignTemplate.objects.update_or_create(
            slug=obj.slug,
            defaults={
                "title": obj.title,
                "category": obj.category,
                "legacy_template": obj,
                "subtitle": obj.subtitle,
                "description": obj.description,
                "width": obj.canvas_width or 500,
                "height": obj.canvas_height or 700,
                "size_preset": f"{obj.get_orientation_display()} ({obj.canvas_width}×{obj.canvas_height})",
                "palette_name": obj.palette_name,
                "is_trending": obj.is_trending,
                "is_new": obj.is_new,
                "is_premium": obj.is_premium,
                "is_active": obj.is_active,
                "canvas_json": (
                    obj.canvas_json
                    if isinstance(obj.canvas_json, dict) and obj.canvas_json
                    else (obj.get_design_config() if obj.default_data else {})
                ),
            },
        )

    def response_add(self, request, obj, post_url_continue=None):
        """Redirect directly to the saved template detail page instead of dumping onto a large list page."""
        if "_addanother" in request.POST or "_popup" in request.POST:
            return super().response_add(request, obj, post_url_continue=post_url_continue)
        self.message_user(
            request,
            f"Template '{obj.title}' was saved cleanly. Review previews, layer counts, or publish below.",
            level=messages.SUCCESS,
        )
        return HttpResponseRedirect(reverse("admin:studio_invitationtemplate_change", args=[obj.pk]))

    def response_change(self, request, obj):
        """Keep admin anchored on the clean Template Detail Page after Save unless adding another."""
        if "_addanother" in request.POST or "_saveasnew" in request.POST or "_popup" in request.POST:
            return super().response_change(request, obj)
        self.message_user(
            request,
            f"Changes to '{obj.title}' saved cleanly.",
            level=messages.SUCCESS,
        )
        return HttpResponseRedirect(reverse("admin:studio_invitationtemplate_change", args=[obj.pk]))

    @admin.action(description="Reconstruct editable Fabric.js Design JSON from preview / defaults")
    def reconstruct_editable_design_json(self, request, queryset):
        repaired = 0
        for tpl in queryset:
            reconstructed_json, copy_defaults = build_editable_design_json_for_template(tpl)
            tpl.canvas_json = reconstructed_json
            tpl.canvas_width = reconstructed_json.get("width", tpl.canvas_width)
            tpl.canvas_height = reconstructed_json.get("height", tpl.canvas_height)
            if not tpl.default_data:
                tpl.default_data = copy_defaults
            tpl.save()
            DesignTemplate.objects.update_or_create(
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
            repaired += 1
        self.message_user(request, f"Reconstructed editable Design JSON for {repaired} template(s).")

    @admin.action(description="Preserve as Flattened Design & run OCR text region detection")
    def mark_as_flattened_with_ocr(self, request, queryset):
        updated = 0
        for tpl in queryset:
            flat_json, flat_defs = build_flattened_design_json_for_template(tpl, run_ocr=True)
            tpl.canvas_json = flat_json
            tpl.canvas_width = flat_json.get("width", tpl.canvas_width)
            tpl.canvas_height = flat_json.get("height", tpl.canvas_height)
            defs = dict(tpl.default_data) if isinstance(tpl.default_data, dict) else {}
            defs.update(flat_defs)
            tpl.default_data = defs
            tpl.save()
            updated += 1
        self.message_user(request, f"Preserved {updated} template(s) as Flattened with OCR regions detected.")


@admin.register(Invitation)
class InvitationAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "template", "host_names", "event_date", "updated_at")
    search_fields = ("title", "user__username", "host_names", "venue")
    list_filter = ("layout_style", "created_at")


class DesignSubcategoryInline(admin.TabularInline):
    model = DesignSubcategory
    extra = 1
    prepopulated_fields = {"slug": ("name",)}


@admin.register(DesignCategory)
class DesignCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "icon", "is_primary", "is_active", "sort_order")
    list_filter = ("is_primary", "is_active")
    search_fields = ("name", "description")
    prepopulated_fields = {"slug": ("name",)}
    list_editable = ("is_primary", "is_active", "sort_order")
    inlines = [DesignSubcategoryInline]


@admin.register(DesignSubcategory)
class DesignSubcategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "slug", "is_active", "sort_order")
    list_filter = ("category", "is_active")
    search_fields = ("name", "category__name")
    list_editable = ("is_active", "sort_order")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(AssetTag)
class AssetTagAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


class DesignAssetAdminForm(forms.ModelForm):
    class Meta:
        model = DesignAsset
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        cat = cleaned.get("category")
        subcat = cleaned.get("subcategory")
        if subcat and not cat:
            cleaned["category"] = subcat.category
        elif subcat and cat and subcat.category_id != cat.id:
            self.add_error(
                "subcategory",
                f"Subcategory '{subcat.name}' belongs to '{subcat.category.name}', not '{cat.name}'.",
            )
        return cleaned

    def clean_file(self):
        f = self.cleaned_data.get("file")
        if not f:
            return f
        ext = os.path.splitext(f.name)[1].lower()
        if ext not in ALLOWED_ASSET_EXTS:
            raise ValidationError("Allowed formats: PNG, SVG, JPG, WebP.")
        if ext == ".svg":
            try:
                raw = f.read()
                clean_svg = _sanitize_svg(raw)
                self.cleaned_data["_sanitized_svg_text"] = clean_svg.decode("utf-8")
                return ContentFile(clean_svg, name=f.name)
            except ValueError as exc:
                raise ValidationError(str(exc))
        else:
            try:
                raw = f.read()
                img = Image.open(io.BytesIO(raw))
                img.verify()
                self.cleaned_data["_raster_bytes"] = raw
                f.seek(0)
            except Exception:
                raise ValidationError("Uploaded file is not a valid image.")
        return f


@admin.register(DesignAsset)
class DesignAssetAdmin(admin.ModelAdmin):
    form = DesignAssetAdminForm
    list_display = (
        "asset_thumb",
        "name",
        "asset_type",
        "category",
        "subcategory",
        "is_vector",
        "is_featured",
        "is_premium",
        "is_active",
        "sort_order",
    )
    list_display_links = ("asset_thumb", "name")
    list_filter = ("asset_type", "category", "subcategory", "is_featured", "is_premium", "is_vector", "is_active")
    search_fields = (
        "name",
        "alt_names",
        "search_keywords",
        "gujarati_keywords",
        "hindi_keywords",
        "tags_text",
        "tags__name",
        "category__name",
        "subcategory__name",
        "description",
    )
    list_editable = ("is_featured", "is_premium", "is_active", "sort_order")
    filter_horizontal = ("tags",)
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("asset_thumb",)
    actions = ["activate_elements", "deactivate_elements", "feature_elements", "unfeature_elements"]
    fieldsets = (
        (
            "Element Identity",
            {"fields": ("asset_thumb", "name", "slug", "asset_type", ("category", "subcategory"), "description")},
        ),
        (
            "Asset File / Vector SVG & Thumbnail",
            {
                "fields": ("file", "thumbnail", "svg_content", "default_color", "frame_shape", "is_vector"),
                "description": "Upload a transparent PNG, SVG, WebP, or JPG file. SVG files preserve vector quality and are sanitized automatically; raster uploads auto-generate thumbnails.",
            },
        ),
        (
            "Multilingual Search & Tags",
            {
                "fields": (
                    "alt_names",
                    "search_keywords",
                    "gujarati_keywords",
                    "hindi_keywords",
                    "tags_text",
                    "tags",
                ),
            },
        ),
        (
            "Publishing & Display Order",
            {"fields": (("is_active", "is_featured", "is_premium"), "sort_order")},
        ),
    )

    @admin.action(description="Activate selected elements")
    def activate_elements(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(request, f"Activated {count} element(s).")

    @admin.action(description="Deactivate selected elements")
    def deactivate_elements(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(request, f"Deactivated {count} element(s).")

    @admin.action(description="Mark selected elements as Featured")
    def feature_elements(self, request, queryset):
        count = queryset.update(is_featured=True)
        self.message_user(request, f"Marked {count} element(s) as featured.")

    @admin.action(description="Remove Featured badge from selected elements")
    def unfeature_elements(self, request, queryset):
        count = queryset.update(is_featured=False)
        self.message_user(request, f"Unfeatured {count} element(s).")

    @admin.display(description="Thumbnail")
    def asset_thumb(self, obj):
        if obj.thumbnail:
            return format_html(
                '<img src="{}" alt="{}" style="width:46px;height:46px;object-fit:contain;background:#faf8f4;border:1px solid #e2ddd5;border-radius:6px;padding:3px;">',
                obj.thumbnail.url,
                obj.name,
            )
        if obj.file and obj.file.url:
            return format_html(
                '<img src="{}" alt="{}" style="width:46px;height:46px;object-fit:contain;background:#faf8f4;border:1px solid #e2ddd5;border-radius:6px;padding:3px;">',
                obj.file.url,
                obj.name,
            )
        if obj.svg_content:
            return format_html(
                '<span style="display:inline-flex;width:46px;height:46px;align-items:center;justify-content:center;background:#faf8f4;border:1px solid #e2ddd5;border-radius:6px;padding:4px;">{}</span>',
                format_html("{}", obj.svg_content),
            )
        return "—"

    def save_model(self, request, obj, form, change):
        svg_txt = form.cleaned_data.get("_sanitized_svg_text")
        if svg_txt:
            obj.svg_content = svg_txt
            obj.is_vector = True

        raster_bytes = form.cleaned_data.get("_raster_bytes")
        if raster_bytes:
            obj.is_vector = False
            if "file" in form.changed_data and "svg_content" not in form.changed_data:
                obj.svg_content = ""
            if not obj.thumbnail or ("file" in form.changed_data and "thumbnail" not in form.changed_data):
                try:
                    thumb = _make_thumbnail_content(raster_bytes, obj.file.name, max_side=320)
                    obj.thumbnail.save(thumb.name, thumb, save=False)
                except Exception:
                    pass

        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        obj = form.instance
        if obj.tags_text:
            parsed_tags = [t.strip().lower() for t in obj.tags_text.split(",") if t.strip()]
            tag_objs = []
            for tname in parsed_tags:
                tag_obj, _ = AssetTag.objects.get_or_create(name=tname[:60])
                tag_objs.append(tag_obj)
            if tag_objs:
                obj.tags.add(*tag_objs)


class DesignFontAdminForm(forms.ModelForm):
    class Meta:
        model = DesignFont
        fields = "__all__"

    def clean_font_file(self):
        f = self.cleaned_data.get("font_file")
        if not f:
            return f
        ext = os.path.splitext(f.name)[1].lower()
        if ext not in ALLOWED_FONT_EXTS:
            raise ValidationError("Allowed font formats: TTF, OTF, WOFF, WOFF2.")
        return f


@admin.register(DesignFont)
class DesignFontAdmin(admin.ModelAdmin):
    form = DesignFontAdminForm
    list_display = ("name", "family", "category", "font_preview_cell", "has_font_file", "is_active", "sort_order")
    list_filter = ("category", "is_active")
    search_fields = ("name", "family", "sample_text")
    list_editable = ("is_active", "sort_order")

    @admin.display(description="Preview")
    def font_preview_cell(self, obj):
        if obj.font_preview:
            return format_html('<img src="{}" alt="{}" style="height:26px;">', obj.font_preview.url, obj.name)
        return format_html('<span style="font-family:\'{}\',serif;font-size:15px;">{}</span>', obj.family, obj.sample_text)

    @admin.display(boolean=True, description="Custom File")
    def has_font_file(self, obj):
        return bool(obj.font_file)


@admin.register(DesignTemplate)
class DesignTemplateAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "category",
        "size_preset",
        "width",
        "height",
        "editable_json_status",
        "readiness_status",
        "is_trending",
        "is_new",
        "is_premium",
        "is_active",
    )
    list_filter = ("category", "is_trending", "is_new", "is_premium", "is_active")
    search_fields = ("title", "subtitle", "palette_name")
    list_editable = ("is_trending", "is_new", "is_premium", "is_active")
    prepopulated_fields = {"slug": ("title",)}

    @admin.display(description="Editable JSON", boolean=True)
    def editable_json_status(self, obj):
        if obj.legacy_template:
            return obj.legacy_template.has_editable_design_json()
        return isinstance(obj.canvas_json, dict) and bool(obj.canvas_json.get("objects"))

    @admin.display(description="Template Ready")
    def readiness_status(self, obj):
        if obj.legacy_template:
            status = obj.legacy_template.editor_readiness_status()
            color = "#15803d" if obj.legacy_template.is_editor_ready() else "#b91c1c"
            return format_html('<span style="color:{};font-weight:700;">{}</span>', color, status)
        has_obj = isinstance(obj.canvas_json, dict) and bool(obj.canvas_json.get("objects"))
        return format_html(
            '<span style="color:{};font-weight:700;">{}</span>',
            "#15803d" if has_obj else "#b91c1c",
            "Ready" if has_obj else "Incomplete",
        )


class DesignPageInline(admin.TabularInline):
    model = DesignPage
    extra = 0


@admin.register(Design)
class DesignAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "size_preset", "width", "height", "updated_at")
    search_fields = ("title", "user__username")
    list_filter = ("size_preset", "created_at")
    inlines = [DesignPageInline]
    actions = ["publish_as_public_templates"]

    @admin.action(description="Publish selected designs as public templates")
    def publish_as_public_templates(self, request, queryset):
        default_cat = Category.objects.filter(is_active=True).first()
        if not default_cat:
            return
        published = 0
        for design in queryset.prefetch_related("pages"):
            pages = list(design.pages.all())
            if not pages:
                continue
            slug_base = slugify(design.title) or "community-template"
            slug = slug_base if not InvitationTemplate.objects.filter(slug=slug_base).exists() else f"{slug_base}-{uuid.uuid4().hex[:5]}"
            if len(pages) > 1:
                cjson = {
                    "width": design.width,
                    "height": design.height,
                    "pages": [{"page_number": p.page_number, "name": p.name, "background_color": p.background_color, "canvas_json": p.canvas_json} for p in pages],
                }
            else:
                cjson = dict(pages[0].canvas_json) if isinstance(pages[0].canvas_json, dict) else {"objects": []}
                cjson["width"] = design.width
                cjson["height"] = design.height

            tpl = InvitationTemplate(
                category=default_cat,
                title=design.title[:120],
                slug=slug,
                subtitle=f"{design.size_preset} template",
                canvas_width=design.width,
                canvas_height=design.height,
                canvas_json=cjson,
                is_active=True,
                is_new=True,
            )
            if design.thumbnail_data_url and design.thumbnail_data_url.startswith("data:image/") and "," in design.thumbnail_data_url:
                try:
                    _, enc = design.thumbnail_data_url.split(",", 1)
                    raw = base64.b64decode(enc)
                    tpl.preview_image.save(f"{slug}_preview.png", ContentFile(raw), save=False)
                    tpl.thumbnail_image.save(f"{slug}_thumb.png", ContentFile(raw), save=False)
                except Exception:
                    pass
            tpl.save()
            published += 1
        self.message_user(request, f"Published {published} design(s) as active public templates.")


@admin.register(UploadedAsset)
class UploadedAssetAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "asset_kind", "mime_type", "width", "height", "created_at")
    list_filter = ("asset_kind", "mime_type")
    search_fields = ("title", "user__username")


@admin.register(UserFavorite)
class UserFavoriteAdmin(admin.ModelAdmin):
    list_display = ("user", "template", "design_template", "created_at")


@admin.register(DesignVersion)
class DesignVersionAdmin(admin.ModelAdmin):
    list_display = ("design", "label", "created_at")


# =============================================================================
# VIDEO INVITATION STUDIO ADMIN
# =============================================================================

class VideoSceneInline(admin.StackedInline):
    model = VideoScene
    extra = 0
    fields = (
        ("order", "name", "duration"),
        ("background_type", "background_color", "background_secondary_color"),
        ("background_asset", "background_url", "background_motion"),
        ("transition_type", "transition_duration"),
        ("effect_type", "effect_speed", "effect_intensity"),
        "elements_json",
    )
    ordering = ("order", "id")


class VideoTemplateAdminForm(forms.ModelForm):
    class Meta:
        model = VideoTemplate
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "category" in self.fields:
            self.fields["category"].required = False
            self.fields["category"].empty_label = "Auto-detect category"


@admin.register(VideoTemplate)
class VideoTemplateAdmin(admin.ModelAdmin):
    form = VideoTemplateAdminForm
    list_per_page = 25
    list_display = (
        "thumb_preview",
        "title",
        "category",
        "aspect_ratio",
        "duration",
        "has_preview_video",
        "is_active",
        "created_date_short",
    )
    list_display_links = ("thumb_preview", "title")
    list_filter = ("category", "aspect_ratio", "is_featured", "is_trending", "is_new", "is_premium", "is_active")
    search_fields = ("title", "subtitle", "description", "category__name")
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = ("width", "height", "created_at", "updated_at", "preview_video_player")
    inlines = [VideoSceneInline]
    actions = ["render_mp4_previews"]
    fieldsets = (
        ("Template Details", {
            "fields": ("title", "slug", "category", "subtitle", "description", "display_order")
        }),
        ("Format, Duration & Media", {
            "fields": ("aspect_ratio", ("width", "height"), "duration", "default_music", "thumbnail", "preview_video", "preview_video_player")
        }),
        ("Colors, Editable Fields & Animation Settings", {
            "classes": ("collapse",),
            "fields": (("theme_color", "accent_color", "text_color"), "editable_fields", "animation_settings")
        }),
        ("Visibility & Flags", {
            "fields": (("is_active", "is_featured", "is_trending", "is_new", "is_premium"), ("created_at", "updated_at"))
        }),
    )

    def save_model(self, request, obj, form, change):
        if not obj.category_id:
            fname = getattr(obj.preview_video, "name", "") or getattr(obj.thumbnail, "name", "") or ""
            det = detect_template_category(
                filename=fname,
                title=obj.title or "",
                description=obj.description or obj.subtitle or "",
                metadata=obj.editable_fields,
            )
            obj.category = det.category
            messages.info(request, f"Auto-detected category '{det.category_name}' ({det.reason}).")
        super().save_model(request, obj, form, change)

    @admin.display(description="Thumbnail")
    def thumb_preview(self, obj):
        if obj.thumbnail:
            return format_html('<img src="{}" alt="{}" style="width:44px;height:60px;object-fit:cover;border-radius:6px;">', obj.thumbnail.url, obj.title)
        return "—"

    @admin.display(boolean=True, description="MP4 Ready")
    def has_preview_video(self, obj):
        return bool(obj.preview_video)

    @admin.display(description="Created Date", ordering="created_at")
    def created_date_short(self, obj):
        return obj.created_at.strftime("%d %b %Y") if obj.created_at else "—"

    def response_add(self, request, obj, post_url_continue=None):
        if "_addanother" in request.POST or "_popup" in request.POST:
            return super().response_add(request, obj, post_url_continue=post_url_continue)
        self.message_user(request, f"Video template '{obj.title}' saved cleanly.", level=messages.SUCCESS)
        return HttpResponseRedirect(reverse("admin:studio_videotemplate_change", args=[obj.pk]))

    @admin.display(description="Live Video Preview")
    def preview_video_player(self, obj):
        if obj.preview_video:
            return format_html(
                '<video src="{}" controls muted playsinline style="max-width:260px;max-height:320px;border-radius:10px;background:#000;"></video>',
                obj.preview_video.url,
            )
        return "Preview MP4 will be generated automatically on save if not uploaded manually."

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        obj = form.instance
        # Ensure at least one default scene exists from editable_fields if admin created template without inline scenes
        if not obj.scenes.exists():
            ef = obj.editable_fields if isinstance(obj.editable_fields, dict) else {}
            anim = obj.animation_settings if isinstance(obj.animation_settings, dict) else {}
            eff = anim.get("effect_type", "golden_particles")
            eff_speed = float(anim.get("effect_speed", 1.0) or 1.0)
            dur = max(3.0, float(obj.duration or 8.0))
            half = round(dur / 2, 2)
            VideoScene.objects.create(
                template=obj,
                order=1,
                name="Opening Scene",
                duration=half,
                background_type="gradient",
                background_color=obj.theme_color,
                background_secondary_color="#14070a",
                effect_type=eff,
                effect_speed=eff_speed,
                elements_json=[
                    {
                        "id": "adm_blessing",
                        "type": "text",
                        "layerName": "Top Blessing",
                        "text": ef.get("top_blessing") or "YOU ARE INVITED",
                        "x": obj.width / 2,
                        "y": obj.height * 0.30,
                        "width": obj.width * 0.8,
                        "height": 80,
                        "fontFamily": "DM Sans",
                        "fontSize": 28,
                        "fontWeight": "700",
                        "color": obj.accent_color,
                        "textAlign": "center",
                        "animation": {"type": "fade_in", "duration": 0.8, "speed": 1.0},
                    },
                    {
                        "id": "adm_hosts",
                        "type": "text",
                        "layerName": "Couple / Host Names",
                        "text": ef.get("host_names") or obj.title,
                        "x": obj.width / 2,
                        "y": obj.height * 0.50,
                        "width": obj.width * 0.82,
                        "height": 150,
                        "fontFamily": "Playfair Display",
                        "fontSize": 74,
                        "fontWeight": "700",
                        "color": obj.text_color,
                        "textAlign": "center",
                        "animation": {"type": "zoom_in", "duration": 0.9, "speed": 1.0},
                    },
                ],
            )
            VideoScene.objects.create(
                template=obj,
                order=2,
                name="Date & Venue",
                duration=round(dur - half, 2),
                background_type="gradient",
                background_color="#14070a",
                background_secondary_color=obj.theme_color,
                transition_type="fade",
                effect_type=eff,
                effect_speed=eff_speed,
                elements_json=[
                    {
                        "id": "adm_date",
                        "type": "text",
                        "layerName": "Event Date",
                        "text": ef.get("event_date") or "Sunday, 18 February 2027",
                        "x": obj.width / 2,
                        "y": obj.height * 0.42,
                        "width": obj.width * 0.8,
                        "height": 120,
                        "fontFamily": "Playfair Display",
                        "fontSize": 54,
                        "fontWeight": "700",
                        "color": obj.accent_color,
                        "textAlign": "center",
                        "animation": {"type": "slide_up", "duration": 0.8, "speed": 1.0},
                    },
                    {
                        "id": "adm_venue",
                        "type": "text",
                        "layerName": "Venue",
                        "text": ef.get("venue") or "The Grand Palace Courtyard",
                        "x": obj.width / 2,
                        "y": obj.height * 0.58,
                        "width": obj.width * 0.8,
                        "height": 110,
                        "fontFamily": "DM Sans",
                        "fontSize": 36,
                        "fontWeight": "600",
                        "color": obj.text_color,
                        "textAlign": "center",
                        "animation": {"type": "fade_in", "duration": 0.8, "speed": 1.0},
                    },
                ],
            )
        obj.sync_duration_from_scenes()
        if not obj.preview_video:
            try:
                render_video_template_preview(obj)
            except Exception as exc:
                self.message_user(request, f"Template saved, but auto preview render skipped: {exc}", level=messages.WARNING)

    @admin.action(description="Render / Refresh real MP4 preview videos")
    def render_mp4_previews(self, request, queryset):
        rendered = 0
        for tpl in queryset:
            try:
                render_video_template_preview(tpl)
                rendered += 1
            except Exception as exc:
                self.message_user(request, f"Failed rendering {tpl.title}: {exc}", level=messages.ERROR)
        if rendered:
            self.message_user(request, f"Rendered MP4 preview(s) for {rendered} template(s).")


@admin.register(VideoScene)
class VideoSceneAdmin(admin.ModelAdmin):
    list_display = ("__str__", "template", "project", "order", "duration", "background_type", "effect_type", "transition_type")
    list_filter = ("background_type", "effect_type", "transition_type")
    search_fields = ("name", "template__title", "project__title")


class VideoAssetAdminForm(forms.ModelForm):
    category = forms.ChoiceField(
        choices=[(slug, label) for slug, label, _ in GALLERY_CATEGORY_CHOICES],
        help_text="Occasion category shown on the Video Templates page.",
    )

    class Meta:
        model = VideoAsset
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        base_choices = [(slug, label) for slug, label, _ in GALLERY_CATEGORY_CHOICES]
        if self.instance and self.instance.pk:
            norm_slug, _, _ = _resolve_video_asset_category(self.instance.category)
            if not self.initial.get("category") or self.instance.category not in dict(base_choices):
                self.initial["category"] = norm_slug
            if self.instance.category and self.instance.category not in dict(base_choices):
                base_choices = [(self.instance.category, f"{self.instance.category} (Legacy)")] + base_choices
        self.fields["category"].choices = base_choices


@admin.register(VideoAsset)
class VideoAssetAdmin(admin.ModelAdmin):
    form = VideoAssetAdminForm
    list_display = ("thumb_preview", "name", "asset_type", "category_badge", "duration", "has_media_file", "is_active", "created_at")
    list_display_links = ("thumb_preview", "name")
    list_filter = ("asset_type", "category", "is_active")
    search_fields = ("name", "slug", "category")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("media_preview_player", "created_at")
    list_editable = ("is_active",)
    fieldsets = (
        ("Asset Details", {
            "fields": ("name", "slug", "asset_type", "category", "is_active")
        }),
        ("Uploaded Media & Preview", {
            "fields": ("file", "thumbnail", "media_preview_player", "svg_content")
        }),
        ("Format & Metadata", {
            "fields": ("duration", ("width", "height"), "metadata", "created_at")
        }),
    )

    @admin.display(description="Preview")
    def thumb_preview(self, obj):
        if obj.thumbnail:
            return format_html('<img src="{}" alt="{}" style="width:44px;height:60px;object-fit:cover;border-radius:6px;">', obj.thumbnail.url, obj.name)
        if obj.file and not _is_video_file_url(obj.file.url):
            return format_html('<img src="{}" alt="{}" style="width:44px;height:60px;object-fit:cover;border-radius:6px;">', obj.file.url, obj.name)
        return "🎬" if (obj.file and _is_video_file_url(obj.file.url)) else "—"

    @admin.display(description="Gallery Category")
    def category_badge(self, obj):
        _, label, _ = _resolve_video_asset_category(obj.category)
        return label

    @admin.display(boolean=True, description="File Uploaded")
    def has_media_file(self, obj):
        return bool(obj.file or obj.thumbnail)

    @admin.display(description="Live Asset Preview")
    def media_preview_player(self, obj):
        if obj.file and _is_video_file_url(obj.file.url):
            poster_attr = format_html(' poster="{}"', obj.thumbnail.url) if obj.thumbnail else ""
            return format_html(
                '<video src="{}"{} controls muted playsinline style="max-width:280px;max-height:340px;border-radius:10px;background:#000;"></video>',
                obj.file.url,
                poster_attr,
            )
        if obj.file:
            return format_html('<img src="{}" alt="{}" style="max-width:260px;max-height:300px;border-radius:10px;background:#111;">', obj.file.url, obj.name)
        if obj.thumbnail:
            return format_html('<img src="{}" alt="{}" style="max-width:260px;max-height:300px;border-radius:10px;background:#111;">', obj.thumbnail.url, obj.name)
        return "Upload a video/media file or thumbnail to preview."

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.file and os.path.exists(obj.file.path):
            updated_fields = []
            w, h = _probe_media_dimensions(obj.file.path)
            if w > 0 and h > 0 and (not obj.width or not obj.height):
                obj.width, obj.height = w, h
                updated_fields.extend(["width", "height"])
            if _is_video_file_url(obj.file.url) and (not obj.duration or abs(obj.duration - 5.0) < 0.01):
                probed_dur = _probe_media_duration(obj.file.path, default_sec=obj.duration or 5.0)
                if probed_dur > 0 and abs(probed_dur - obj.duration) > 0.05:
                    obj.duration = probed_dur
                    updated_fields.append("duration")
            if updated_fields:
                obj.save(update_fields=updated_fields)


@admin.register(VideoAudio)
class VideoAudioAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "duration", "is_curated", "user", "is_active", "created_at")
    list_filter = ("category", "is_curated", "is_active")
    search_fields = ("title", "user__username")
    list_editable = ("is_curated", "is_active")


@admin.register(VideoProject)
class VideoProjectAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "aspect_ratio", "duration", "updated_at")
    list_filter = ("aspect_ratio", "created_at")
    search_fields = ("title", "user__username")
    inlines = [VideoSceneInline]


@admin.register(VideoExport)
class VideoExportAdmin(admin.ModelAdmin):
    list_display = ("id", "project", "user", "resolution", "aspect_ratio", "status", "file_size", "created_at")
    list_filter = ("resolution", "aspect_ratio", "status")
    readonly_fields = ("created_at", "completed_at")


# =============================================================================
# SIMPLIFIED DJANGO ADMIN CONFIGURATION & CENTRAL TEMPLATE HUB
# =============================================================================

_REDUNDANT_ADMIN_MODELS = [
    Group,
    DesignTemplate,
    UserFavorite,
    DesignVersion,
    VideoScene,
    AssetTag,
    DesignSubcategory,
    DesignCategory,
    DesignFont,
    Design,
    Invitation,
    VideoAudio,
    VideoExport,
]
for _redundant_model in _REDUNDANT_ADMIN_MODELS:
    if admin.site.is_registered(_redundant_model):
        admin.site.unregister(_redundant_model)

admin.site.site_header = "Inviteora Admin"
admin.site.site_title = "Inviteora Studio Admin"
admin.site.index_title = "Template Management Dashboard"
admin.site.index_template = "admin/index.html"

if not getattr(admin.site, "_inviteora_customized", False):
    admin.site._inviteora_customized = True
    _orig_get_urls = admin.site.get_urls
    _orig_index = admin.site.index

    def _inviteora_get_urls():
        custom_urls = [
            path("templates/", admin.site.admin_view(admin_templates_hub), name="admin_templates_hub"),
            path("templates/builder/", admin.site.admin_view(admin_template_builder), name="admin_template_builder"),
            path("templates/builder/<int:pk>/", admin.site.admin_view(admin_template_builder), name="admin_template_builder_edit"),
            path("templates/upload/", admin.site.admin_view(admin_template_upload), name="admin_template_upload"),
            path("templates/<int:pk>/review/", admin.site.admin_view(admin_template_quick_review), name="admin_template_quick_review"),
            path("templates/bulk-upload/", admin.site.admin_view(admin_template_bulk_upload), name="admin_template_bulk_upload"),
            path("templates/bulk-upload/item/", admin.site.admin_view(admin_template_bulk_upload_item), name="admin_template_bulk_upload_item"),
            path("templates/detect-category/", admin.site.admin_view(admin_detect_category_api), name="admin_detect_category_api"),
            path("templates/action/", admin.site.admin_view(admin_template_quick_action), name="admin_template_quick_action"),
            path("media-library/", admin.site.admin_view(admin_media_library), name="admin_media_library"),
            path("site-settings/", admin.site.admin_view(admin_site_settings), name="admin_site_settings"),
        ]
        return custom_urls + _orig_get_urls()

    def _inviteora_index(request, extra_context=None):
        ctx = dict(extra_context or {})
        ctx["dashboard_stats"] = build_dashboard_stats()
        return _orig_index(request, extra_context=ctx)

    def _inviteora_get_app_list(request, app_label=None):
        if app_label:
            return []
        return [
            {
                "name": "Templates",
                "app_label": "templates_hub",
                "app_url": reverse("admin:admin_templates_hub"),
                "has_module_perms": True,
                "models": [
                    {
                        "name": "All Templates",
                        "object_name": "TemplatesHub",
                        "admin_url": reverse("admin:admin_templates_hub"),
                        "add_url": reverse("admin:admin_template_upload"),
                        "view_only": False,
                    },
                    {
                        "name": "Upload Template",
                        "object_name": "UploadTemplate",
                        "admin_url": reverse("admin:admin_template_upload"),
                        "view_only": False,
                    },
                    {
                        "name": "Editable Template Builder",
                        "object_name": "TemplateBuilder",
                        "admin_url": reverse("admin:admin_template_builder"),
                        "view_only": False,
                    },
                    {
                        "name": "Bulk Upload",
                        "object_name": "BulkUpload",
                        "admin_url": reverse("admin:admin_template_bulk_upload"),
                        "view_only": False,
                    },
                    {
                        "name": "Image & Card Templates",
                        "object_name": "InvitationTemplate",
                        "admin_url": reverse("admin:studio_invitationtemplate_changelist"),
                        "add_url": reverse("admin:studio_invitationtemplate_add"),
                        "view_only": False,
                    },
                    {
                        "name": "Video & Animated Templates",
                        "object_name": "VideoTemplate",
                        "admin_url": reverse("admin:studio_videotemplate_changelist"),
                        "add_url": reverse("admin:studio_videotemplate_add"),
                        "view_only": False,
                    },
                ],
            },
            {
                "name": "Template Categories",
                "app_label": "categories",
                "app_url": reverse("admin:studio_category_changelist"),
                "has_module_perms": True,
                "models": [
                    {
                        "name": "Categories",
                        "object_name": "Category",
                        "admin_url": reverse("admin:studio_category_changelist"),
                        "add_url": reverse("admin:studio_category_add"),
                        "view_only": False,
                    },
                ],
            },
            {
                "name": "Uploaded Media",
                "app_label": "media_library",
                "app_url": reverse("admin:admin_media_library"),
                "has_module_perms": True,
                "models": [
                    {
                        "name": "Media Library",
                        "object_name": "MediaLibrary",
                        "admin_url": reverse("admin:admin_media_library"),
                        "view_only": True,
                    },
                    {
                        "name": "Video Assets",
                        "object_name": "VideoAsset",
                        "admin_url": reverse("admin:studio_videoasset_changelist"),
                        "add_url": reverse("admin:studio_videoasset_add"),
                        "view_only": False,
                    },
                    {
                        "name": "Design Elements",
                        "object_name": "DesignAsset",
                        "admin_url": reverse("admin:studio_designasset_changelist"),
                        "add_url": reverse("admin:studio_designasset_add"),
                        "view_only": False,
                    },
                    {
                        "name": "User Uploads",
                        "object_name": "UploadedAsset",
                        "admin_url": reverse("admin:studio_uploadedasset_changelist"),
                        "view_only": False,
                    },
                ],
            },
            {
                "name": "Video Projects",
                "app_label": "video_projects",
                "app_url": reverse("admin:studio_videoproject_changelist"),
                "has_module_perms": True,
                "models": [
                    {
                        "name": "Video Projects",
                        "object_name": "VideoProject",
                        "admin_url": reverse("admin:studio_videoproject_changelist"),
                        "view_only": False,
                    },
                ],
            },
            {
                "name": "Users",
                "app_label": "auth",
                "app_url": reverse("admin:auth_user_changelist"),
                "has_module_perms": True,
                "models": [
                    {
                        "name": "Users",
                        "object_name": "User",
                        "admin_url": reverse("admin:auth_user_changelist"),
                        "add_url": reverse("admin:auth_user_add"),
                        "view_only": False,
                    },
                ],
            },
            {
                "name": "Site Settings",
                "app_label": "site_settings",
                "app_url": reverse("admin:admin_site_settings"),
                "has_module_perms": True,
                "models": [
                    {
                        "name": "Site Settings",
                        "object_name": "SiteSettings",
                        "admin_url": reverse("admin:admin_site_settings"),
                        "view_only": True,
                    },
                ],
            },
        ]

    admin.site.get_urls = _inviteora_get_urls
    admin.site.index = _inviteora_index
    admin.site.get_app_list = _inviteora_get_app_list
