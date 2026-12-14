import json
import os
import shutil
from functools import wraps

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, RequestDataTooBig, TooManyFilesSent
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.http.multipartparser import MultiPartParserError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.csrf import csrf_failure as default_csrf_failure
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .category_detector import (
    CATEGORY_DETECTION_RULES,
    CORE_SUPPORTED_CATEGORIES,
    detect_template_category,
    ensure_supported_categories,
    humanize_template_title,
)
from .models import (
    Category,
    DesignAsset,
    DesignTemplate,
    InvitationTemplate,
    UploadedAsset,
    VideoAsset,
    VideoAudio,
    VideoProject,
    VideoTemplate,
)
from .template_builder import validate_template_composition
from .template_services import (
    DuplicateTemplateError,
    TemplateUploadError,
    create_uploaded_template,
)
from .video_renderer import get_ffmpeg_exe


def _is_ajax_request(request):
    """Detect AJAX/JSON requests strictly from headers before parsing POST/multipart body."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = (request.headers.get("Accept") or "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


def _require_staff(request):
    if not (request.user.is_authenticated and request.user.is_active and request.user.is_staff):
        raise PermissionDenied


def admin_ajax_or_page_view(view_func):
    """
    Preserve Django Admin login redirects for normal browser navigation while returning
    structured 401/403 JSON for unauthenticated or unauthorized AJAX requests.
    """
    standard_admin_view = admin.site.admin_view(view_func)

    @wraps(view_func)
    @never_cache
    def _wrapped(request, *args, **kwargs):
        if _is_ajax_request(request):
            user = getattr(request, "user", None)
            if not user or not user.is_authenticated:
                return JsonResponse(
                    {
                        "ok": False,
                        "code": "auth_required",
                        "error": "Your admin session has expired or you are not signed in. Please log in and retry.",
                        "login_url": f"{reverse('admin:login')}?next={request.path}",
                    },
                    status=401,
                )
            if not (user.is_active and user.is_staff):
                return JsonResponse(
                    {
                        "ok": False,
                        "code": "permission_denied",
                        "error": "Staff admin permission is required to upload templates.",
                    },
                    status=403,
                )
            return view_func(request, *args, **kwargs)
        return standard_admin_view(request, *args, **kwargs)

    return _wrapped


def admin_csrf_failure(request, reason=""):
    """Return structured JSON 403 on CSRF errors for AJAX/API calls; preserve HTML otherwise."""
    if _is_ajax_request(request) or request.path.startswith("/api/"):
        msg = "Security check (CSRF) failed. Please refresh the page and try uploading again."
        if reason:
            msg = f"Security check (CSRF) failed ({reason}). Please refresh the page and retry."
        return JsonResponse(
            {"ok": False, "code": "csrf_failed", "error": msg},
            status=403,
        )
    return default_csrf_failure(request, reason=reason)


def _serialize_admin_template_row(obj, kind):
    if kind == "video":
        anim = obj.animation_settings if isinstance(obj.animation_settings, dict) else {}
        t_type = anim.get("template_type") or ("video" if obj.preview_video else "animated")
        type_label = "Animated" if t_type == "animated" else "Video"
        thumb_url = obj.thumbnail.url if obj.thumbnail else ""
        preview_video_url = obj.preview_video.url if obj.preview_video else ""
        edit_url = reverse("admin:studio_videotemplate_change", args=[obj.pk])
        studio_url = reverse("video_studio_template", kwargs={"slug": obj.slug})
        builder_url = ""
        template_mode = "video"
        public_url = f"{reverse('video_template_gallery')}?category={obj.category.slug if obj.category else ''}"
        dims = f"{obj.aspect_ratio} ({obj.width}×{obj.height})"
        dur = float(obj.duration or 0.0)
    else:
        type_label = "Image"
        thumb_url = (
            obj.thumbnail_image.url
            if obj.thumbnail_image
            else (
                obj.preview_image.url
                if obj.preview_image
                else (obj.default_data or {}).get("svg_url", "")
            )
        )
        preview_video_url = ""
        edit_url = reverse("admin:studio_invitationtemplate_change", args=[obj.pk])
        studio_url = f"{reverse('editor', kwargs={'slug': obj.slug})}?template_id={obj.pk}"
        builder_url = reverse("admin:admin_template_builder_edit", args=[obj.pk])
        template_mode = obj.get_template_mode() if hasattr(obj, "get_template_mode") else "editable"
        public_url = reverse("category_detail", kwargs={"slug": obj.category.slug}) if obj.category else reverse("template_list")
        dims = f"{obj.canvas_width}×{obj.canvas_height}"
        dur = 0.0

    if kind == "video":
        file_type = (
            os.path.splitext(getattr(obj.preview_video, "name", "") or "")[1].lstrip(".").upper()
            or ("ANIM" if type_label == "Animated" else "MP4")
        )
        layer_count = obj.scenes.count() if obj.pk else 0
        text_count = 0
        editable_status = f"Video ({layer_count} scenes)"
        processing_status = "Ready (Video)"
        proc_rep = None
    else:
        defs = obj.default_data if isinstance(obj.default_data, dict) else {}
        proc_rep = defs.get("processing_report") if isinstance(defs.get("processing_report"), dict) else {}
        file_type = (proc_rep.get("file_type") or "").upper()
        if not file_type and obj.preview_image:
            file_type = os.path.splitext(obj.preview_image.name)[1].lstrip(".").upper()
        if not file_type and defs.get("svg_url"):
            file_type = "SVG"
        if not file_type:
            file_type = "JSON" if obj.has_editable_design_json() else "PRESET"
        cjson = obj.canvas_json if isinstance(obj.canvas_json, dict) else {}
        objs = cjson.get("objects") if isinstance(cjson.get("objects"), list) else []
        layer_count = len(objs)
        text_count = sum(1 for o in objs if isinstance(o, dict) and str(o.get("type", "")).lower() in {"textbox", "i-text", "text"})
        if template_mode == "flattened":
            editable_status = "Flattened (OCR)"
        elif obj.has_editable_design_json() and obj.has_available_assets():
            editable_status = f"Editable ({text_count}T / {layer_count}L)"
        elif obj.is_editor_ready():
            editable_status = "Procedural"
        else:
            editable_status = "Incomplete"
        val = proc_rep.get("validation") if isinstance(proc_rep.get("validation"), dict) else {}
        if proc_rep.get("processing_status"):
            processing_status = str(proc_rep.get("processing_status"))
        elif val and not val.get("passed", True):
            processing_status = "Needs Fix"
        else:
            pmode_labels = {
                "auto_ocr_reconstructed": "Auto OCR Ready",
                "svg_editable": "SVG Editable",
                "category_layered": "Category Layered",
                "layered_json": "Layered JSON",
                "preserved_flattened": "Flattened Kept",
            }
            processing_status = pmode_labels.get(proc_rep.get("processing_mode", "")) or (
                "Ready (Fabric)" if obj.has_editable_design_json() and obj.has_available_assets()
                else ("Ready (Preset)" if obj.is_editor_ready() else "Incomplete")
            )

    return {
        "uid": f"{kind}:{obj.pk}",
        "id": obj.pk,
        "model_kind": kind,
        "template_type": type_label,
        "type_key": type_label.lower(),
        "template_mode": template_mode,
        "file_type": file_type,
        "editable_status": editable_status,
        "processing_status": processing_status,
        "layer_count": layer_count,
        "text_count": text_count,
        "title": obj.title,
        "slug": obj.slug,
        "description": obj.description or obj.subtitle or "",
        "category_id": obj.category_id,
        "category_name": obj.category.name if obj.category else "Other",
        "category_slug": obj.category.slug if obj.category else "other",
        "is_active": obj.is_active,
        "status_label": "Published" if obj.is_active else "Draft",
        "thumbnail_url": thumb_url,
        "preview_video_url": preview_video_url,
        "edit_url": edit_url,
        "studio_url": studio_url,
        "builder_url": builder_url,
        "public_url": public_url,
        "dimensions": dims,
        "duration": dur,
        "created_at": obj.created_at,
        "created_date_short": obj.created_at.strftime("%d %b %Y") if obj.created_at else "—",
        "review_url": reverse("admin:admin_template_quick_review", args=[obj.pk]) if kind == "invitation" else "",
        "processing_report": proc_rep,
    }


def build_dashboard_stats():
    ensure_supported_categories()
    inv_qs = InvitationTemplate.objects.select_related("category")
    vid_qs = VideoTemplate.objects.select_related("category")

    inv_total = inv_qs.count()
    vid_total = vid_qs.count()
    inv_pub = inv_qs.filter(is_active=True).count()
    vid_pub = vid_qs.filter(is_active=True).count()
    inv_draft = inv_total - inv_pub
    vid_draft = vid_total - vid_pub

    def _cat_count(slug):
        return inv_qs.filter(category__slug=slug).count() + vid_qs.filter(category__slug=slug).count()

    recent_rows = [
        *(_serialize_admin_template_row(t, "video") for t in vid_qs.order_by("-created_at")[:15]),
        *(_serialize_admin_template_row(t, "invitation") for t in inv_qs.order_by("-created_at")[:15]),
    ]
    recent_rows.sort(key=lambda r: r["created_at"].timestamp() if r["created_at"] else 0, reverse=True)

    return {
        "total_templates": inv_total + vid_total,
        "published_templates": inv_pub + vid_pub,
        "draft_templates": inv_draft + vid_draft,
        "wedding_templates": _cat_count("wedding"),
        "birthday_templates": _cat_count("birthday"),
        "engagement_templates": _cat_count("engagement"),
        "baby_shower_templates": _cat_count("baby-shower"),
        "video_templates_count": vid_total,
        "image_templates_count": inv_total,
        "categories_count": Category.objects.filter(is_active=True).count(),
        "projects_count": VideoProject.objects.filter(is_trashed=False).count(),
        "recent_templates": recent_rows[:12],
    }


def admin_templates_hub(request):
    _require_staff(request)
    ensure_supported_categories()

    q = (request.GET.get("q") or "").strip()
    cat_slug = (request.GET.get("category") or "").strip()
    t_type = (request.GET.get("type") or "all").strip().lower()
    status_filter = (request.GET.get("status") or "all").strip().lower()

    inv_qs = InvitationTemplate.objects.select_related("category")
    vid_qs = VideoTemplate.objects.select_related("category")

    if q:
        q_filter = Q(title__icontains=q) | Q(description__icontains=q) | Q(subtitle__icontains=q) | Q(category__name__icontains=q)
        inv_qs = inv_qs.filter(q_filter)
        vid_qs = vid_qs.filter(q_filter)
    if cat_slug and cat_slug != "all":
        inv_qs = inv_qs.filter(category__slug=cat_slug)
        vid_qs = vid_qs.filter(category__slug=cat_slug)
    if status_filter == "published":
        inv_qs = inv_qs.filter(is_active=True)
        vid_qs = vid_qs.filter(is_active=True)
    elif status_filter == "draft":
        inv_qs = inv_qs.filter(is_active=False)
        vid_qs = vid_qs.filter(is_active=False)

    rows = []
    if t_type in {"all", "video", "animated"}:
        for vt in vid_qs.order_by("-created_at"):
            row = _serialize_admin_template_row(vt, "video")
            if t_type == "all" or row["type_key"] == t_type:
                rows.append(row)
    if t_type in {"all", "image"}:
        for it in inv_qs.order_by("-created_at"):
            rows.append(_serialize_admin_template_row(it, "invitation"))

    rows.sort(key=lambda r: r["created_at"].timestamp() if r["created_at"] else 0, reverse=True)
    paginator = Paginator(rows, 20)
    page_obj = paginator.get_page(request.GET.get("page") or 1)

    ctx = {
        **admin.site.each_context(request),
        "title": "Templates",
        "rows": page_obj.object_list,
        "page_obj": page_obj,
        "total_count": len(rows),
        "categories": Category.objects.filter(is_active=True).order_by("sort_order", "name"),
        "q": q,
        "selected_category": cat_slug,
        "selected_type": t_type,
        "selected_status": status_filter,
    }
    return render(request, "admin/studio/templates_hub.html", ctx)


def admin_template_upload(request):
    header_ajax = _is_ajax_request(request)
    if request.method != "POST":
        _require_staff(request)
        ensure_supported_categories()

    categories = list(Category.objects.filter(is_active=True).order_by("sort_order", "name"))
    upload_result = None
    form_values = {
        "title": "",
        "template_type": "auto",
        "template_mode": "auto",
        "category": "auto",
        "description": "",
        "status": "published",
    }

    if request.method == "POST":
        is_ajax = header_ajax
        try:
            _require_staff(request)
            ensure_supported_categories()
            is_ajax = header_ajax or request.POST.get("ajax") == "1"

            title = (request.POST.get("title") or "").strip()
            template_type = (request.POST.get("template_type") or "auto").strip().lower()
            template_mode = (request.POST.get("template_mode") or "auto").strip().lower()
            cat_choice = (request.POST.get("category") or "auto").strip()
            description = (request.POST.get("description") or "").strip()
            status = (request.POST.get("status") or "published").strip().lower()
            allow_duplicate = request.POST.get("allow_duplicate") == "1"

            form_values = {
                "title": title,
                "template_type": template_type,
                "template_mode": template_mode,
                "category": cat_choice,
                "description": description,
                "status": status,
            }

            category_override = None
            if cat_choice and cat_choice != "auto":
                if not cat_choice.isdigit():
                    raise TemplateUploadError(f"Invalid category selection '{cat_choice}'.")
                category_override = Category.objects.filter(pk=int(cat_choice), is_active=True).first()
                if category_override is None:
                    raise TemplateUploadError("Selected category does not exist or is inactive.")

            preview_image = request.FILES.get("preview_image")
            template_video = request.FILES.get("template_video")
            template_files = list(request.FILES.getlist("template_files"))

            # Single universal file dropzone support (routes automatically by file extension)
            universal_file = request.FILES.get("template_file") or request.FILES.get("universal_file")
            if universal_file:
                u_ext = os.path.splitext(universal_file.name)[1].lower()
                if u_ext in {".mp4", ".mov", ".webm", ".m4v", ".ogv"} and not template_video:
                    template_video = universal_file
                elif u_ext in {".png", ".jpg", ".jpeg", ".webp", ".svg"} and not preview_image:
                    preview_image = universal_file
                else:
                    template_files.append(universal_file)

            upload_result = create_uploaded_template(
                title=title,
                template_type=template_type,
                template_mode=template_mode,
                preview_image=preview_image,
                template_video=template_video,
                template_files=template_files,
                description=description,
                status=status,
                category_override=category_override,
                allow_duplicate=allow_duplicate,
            )
            inst = upload_result.instance
            msg = f"Template '{inst.title}' saved to '{upload_result.category.name}' ({upload_result.status.title()})."
            if is_ajax:
                row = _serialize_admin_template_row(inst, upload_result.model_kind)
                if "created_at" in row and row["created_at"]:
                    row["created_at"] = row["created_at"].isoformat()
                return JsonResponse({
                    "ok": True,
                    "message": msg,
                    "result_row": row,
                    "processing_report": upload_result.processing_report or {},
                })
            messages.success(request, msg)
            detail_url = (
                reverse("admin:studio_videotemplate_change", args=[inst.pk])
                if upload_result.model_kind == "video"
                else reverse("admin:studio_invitationtemplate_change", args=[inst.pk])
            )
            return redirect(detail_url)
        except PermissionDenied:
            if is_ajax:
                return JsonResponse({"ok": False, "code": "permission_denied", "error": "Staff admin permission required."}, status=403)
            raise
        except DuplicateTemplateError as exc:
            if is_ajax:
                return JsonResponse({"ok": False, "code": "duplicate_template", "error": str(exc), "duplicate": True}, status=409)
            messages.warning(request, str(exc))
        except TemplateUploadError as exc:
            if is_ajax:
                return JsonResponse({"ok": False, "code": "upload_error", "error": str(exc)}, status=400)
            messages.error(request, str(exc))
        except RequestDataTooBig as exc:
            err_msg = f"Uploaded payload exceeds request size limit: {exc}"
            if is_ajax:
                return JsonResponse({"ok": False, "code": "payload_too_large", "error": err_msg}, status=413)
            messages.error(request, err_msg)
        except (TooManyFilesSent, MultiPartParserError) as exc:
            err_msg = f"Invalid multipart upload data: {exc}"
            if is_ajax:
                return JsonResponse({"ok": False, "code": "invalid_multipart", "error": err_msg}, status=400)
            messages.error(request, err_msg)
        except Exception as exc:
            if is_ajax:
                return JsonResponse({"ok": False, "code": "server_error", "error": f"Upload failed: {exc}"}, status=500)
            messages.error(request, f"Upload failed: {exc}")

    result_row = (
        _serialize_admin_template_row(upload_result.instance, upload_result.model_kind)
        if upload_result
        else None
    )

    ctx = {
        **admin.site.each_context(request),
        "title": "Universal Template Upload",
        "categories": categories,
        "form_values": form_values,
        "upload_result": upload_result,
        "result_row": result_row,
    }
    return render(request, "admin/studio/template_upload.html", ctx)


@require_POST
def admin_template_quick_review(request, pk):
    """Apply quick inline category/title/OCR-text corrections and validation-gated Publish/Draft."""
    try:
        _require_staff(request)
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except Exception:
            payload = request.POST

        kind = (payload.get("model_kind") or "invitation").strip().lower()
        if kind == "video":
            vt = get_object_or_404(VideoTemplate, pk=pk)
            new_title = (payload.get("title") or "").strip()
            if new_title:
                vt.title = new_title[:120]
            cat_id = payload.get("category_id")
            if cat_id and str(cat_id).isdigit():
                cat = Category.objects.filter(pk=int(cat_id), is_active=True).first()
                if cat:
                    vt.category = cat
            if "is_active" in payload:
                vt.is_active = bool(payload["is_active"])
            vt.save()
            row = _serialize_admin_template_row(vt, "video")
            if row.get("created_at"):
                row["created_at"] = row["created_at"].isoformat()
            return JsonResponse({"ok": True, "result_row": row})

        tpl = get_object_or_404(InvitationTemplate, pk=pk)
        new_title = (payload.get("title") or "").strip()
        if new_title:
            tpl.title = new_title[:120]

        cat_id = payload.get("category_id")
        if cat_id and str(cat_id).isdigit():
            cat = Category.objects.filter(pk=int(cat_id), is_active=True).first()
            if cat:
                tpl.category = cat
                tpl.subtitle = f"{cat.name} Invitation"

        text_updates = payload.get("text_updates")
        if isinstance(text_updates, list) and isinstance(tpl.canvas_json, dict):
            objs = list(tpl.canvas_json.get("objects") or [])
            text_indices = [i for i, o in enumerate(objs) if isinstance(o, dict) and str(o.get("type", "")).lower() in {"textbox", "i-text", "text"}]
            for upd in text_updates:
                if not isinstance(upd, dict):
                    continue
                new_txt = upd.get("text")
                if new_txt is None:
                    continue
                idx_val = upd.get("text_index")
                target_layer = None
                if idx_val is not None:
                    try:
                        ti = int(idx_val)
                        if 0 <= ti < len(text_indices):
                            target_layer = objs[text_indices[ti]]
                    except (ValueError, TypeError):
                        target_layer = None
                if target_layer is None and upd.get("layer_name"):
                    orig = upd.get("original_text")
                    for ti in text_indices:
                        if objs[ti].get("layerName") == upd["layer_name"] and (
                            orig is None or objs[ti].get("text") == orig
                        ):
                            target_layer = objs[ti]
                            break
                if target_layer is not None:
                    target_layer["text"] = str(new_txt)
                    target_layer["needsReview"] = False
            tpl.canvas_json["objects"] = objs

        defs = dict(tpl.default_data) if isinstance(tpl.default_data, dict) else {}
        validation = validate_template_composition(tpl)
        requested_active = payload.get("is_active")
        if requested_active is not None:
            if bool(requested_active) and not validation["passed"]:
                tpl.is_active = False
            else:
                tpl.is_active = bool(requested_active)

        if isinstance(defs.get("processing_report"), dict):
            processing_report = defs["processing_report"]
            processing_report["validation"] = validation
            processing_report["category_slug"] = tpl.category.slug if tpl.category else "other"
            processing_report["category_name"] = tpl.category.name if tpl.category else "Other"
            processing_report["needs_review_count"] = len([
                o for o in ((tpl.canvas_json or {}).get("objects") or [])
                if isinstance(o, dict) and o.get("needsReview")
            ])
            processing_status = (
                "Processing Failed" if not validation["passed"]
                else (
                    "Ready to Edit"
                    if tpl.is_active or not processing_report.get("manual_review_required")
                    else "Manual Review Required"
                )
            )
            processing_report["processing_status"] = processing_status
            processing_report["manual_review_required"] = processing_status == "Manual Review Required"
            processing_report["manual_review_reason"] = (
                "" if processing_status == "Ready to Edit"
                else (
                    "Fix validation errors before publishing."
                    if processing_status == "Processing Failed"
                    else processing_report.get("manual_review_reason") or "Review this draft in the Builder."
                )
            )
            processing_report["stages"] = list(dict.fromkeys([
                *(processing_report.get("stages") or []),
                processing_status,
            ]))
        tpl.default_data = defs
        tpl.save()

        DesignTemplate.objects.filter(legacy_template=tpl).update(
            title=tpl.title,
            category=tpl.category,
            is_active=tpl.is_active,
            canvas_json=tpl.canvas_json,
        )
        row = _serialize_admin_template_row(tpl, "invitation")
        if row.get("created_at"):
            row["created_at"] = row["created_at"].isoformat()
        return JsonResponse({
            "ok": True,
            "result_row": row,
            "validation": validation,
            "published": tpl.is_active,
        })
    except PermissionDenied:
        return JsonResponse({"ok": False, "error": "Staff admin permission required."}, status=403)
    except Http404:
        return JsonResponse({"ok": False, "error": "Template not found."}, status=404)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": f"Review save failed: {exc}"}, status=500)


def admin_template_bulk_upload(request):
    _require_staff(request)
    ensure_supported_categories()
    categories = list(Category.objects.filter(is_active=True).order_by("sort_order", "name"))
    batch_results = []

    if request.method == "POST":
        files = request.FILES.getlist("files")
        default_status = (request.POST.get("status") or "published").strip().lower()
        default_type = (request.POST.get("template_type") or "auto").strip().lower()
        cat_choice = (request.POST.get("category") or "auto").strip()
        allow_duplicate = request.POST.get("allow_duplicate") == "1"

        category_override = None
        if cat_choice and cat_choice != "auto":
            category_override = Category.objects.filter(pk=cat_choice, is_active=True).first()

        if not files:
            messages.error(request, "Please select at least one template file to upload.")
        else:
            ok_count = 0
            err_count = 0
            for idx, fobj in enumerate(files):
                ext = os.path.splitext(fobj.name)[1].lower()
                is_vid = ext in {".mp4", ".mov", ".webm", ".m4v", ".ogv"}
                is_img = ext in {".png", ".jpg", ".jpeg", ".webp", ".svg"}
                item_title = (request.POST.get(f"title_{idx}") or "").strip() or humanize_template_title(fobj.name)
                item_cat_id = (request.POST.get(f"category_{idx}") or "").strip()
                item_cat = category_override
                if item_cat_id and item_cat_id != "auto":
                    item_cat = Category.objects.filter(pk=item_cat_id, is_active=True).first() or item_cat

                try:
                    res = create_uploaded_template(
                        title=item_title,
                        template_type=default_type,
                        preview_image=fobj if is_img else None,
                        template_video=fobj if is_vid else None,
                        template_files=[] if (is_img or is_vid) else [fobj],
                        status=default_status,
                        category_override=item_cat,
                        allow_duplicate=allow_duplicate,
                    )
                    row = _serialize_admin_template_row(res.instance, res.model_kind)
                    rep = res.processing_report or {}
                    batch_results.append({
                        "ok": True,
                        "filename": fobj.name,
                        "title": res.instance.title,
                        "category": res.category.name,
                        "template_type": res.template_type.title(),
                        "status": res.status.title(),
                        "processing_status": rep.get("processing_status", res.status.title()),
                        "manual_review_required": rep.get("manual_review_required", False),
                        "manual_review_reason": rep.get("manual_review_reason", ""),
                        "reason": res.detection.reason,
                        "processing_mode": rep.get("processing_mode", ""),
                        "detected_text_count": rep.get("detected_text_count", 0),
                        "detected_visual_count": rep.get("detected_visual_count", 0),
                        "edit_url": row["edit_url"],
                        "studio_url": row["studio_url"],
                        "builder_url": row["builder_url"],
                    })
                    ok_count += 1
                except Exception as exc:
                    batch_results.append({
                        "ok": False,
                        "filename": fobj.name,
                        "title": item_title,
                        "error": str(exc),
                    })
                    err_count += 1

            if ok_count:
                messages.success(request, f"Bulk upload complete: {ok_count} template(s) uploaded successfully.")
            if err_count:
                messages.warning(request, f"{err_count} file(s) failed or were skipped; all valid files were saved.")

    ctx = {
        **admin.site.each_context(request),
        "title": "Bulk Template Upload",
        "categories": categories,
        "batch_results": batch_results,
    }
    return render(request, "admin/studio/template_bulk_upload.html", ctx)


@require_POST
def admin_template_bulk_upload_item(request):
    _require_staff(request)
    fobj = request.FILES.get("file")
    if not fobj:
        return JsonResponse({"ok": False, "error": "No file received."}, status=400)

    ext = os.path.splitext(fobj.name)[1].lower()
    is_vid = ext in {".mp4", ".mov", ".webm", ".m4v", ".ogv"}
    is_img = ext in {".png", ".jpg", ".jpeg", ".webp", ".svg"}

    title = (request.POST.get("title") or "").strip() or humanize_template_title(fobj.name)
    template_type = (request.POST.get("template_type") or "auto").strip().lower()
    status = (request.POST.get("status") or "published").strip().lower()
    cat_choice = (request.POST.get("category") or "auto").strip()
    allow_duplicate = request.POST.get("allow_duplicate") == "1"

    category_override = None
    if cat_choice and cat_choice != "auto":
        category_override = Category.objects.filter(pk=cat_choice, is_active=True).first()

    try:
        res = create_uploaded_template(
            title=title,
            template_type=template_type,
            preview_image=fobj if is_img else None,
            template_video=fobj if is_vid else None,
            template_files=[] if (is_img or is_vid) else [fobj],
            status=status,
            category_override=category_override,
            allow_duplicate=allow_duplicate,
        )
        row = _serialize_admin_template_row(res.instance, res.model_kind)
        rep = res.processing_report or {}
        return JsonResponse({
            "ok": True,
            "filename": fobj.name,
            "title": res.instance.title,
            "category": res.category.name,
            "category_slug": res.category.slug,
            "template_type": res.template_type.title(),
            "status": res.status.title(),
            "processing_status": rep.get("processing_status", res.status.title()),
            "manual_review_required": rep.get("manual_review_required", False),
            "manual_review_reason": rep.get("manual_review_reason", ""),
            "reason": res.detection.reason,
            "thumbnail_url": row["thumbnail_url"],
            "edit_url": row["edit_url"],
            "studio_url": row["studio_url"],
            "builder_url": row["builder_url"],
            "dimensions": row["dimensions"],
            "processing_report": rep,
        })
    except DuplicateTemplateError as exc:
        return JsonResponse({"ok": False, "filename": fobj.name, "error": str(exc), "duplicate": True}, status=409)
    except TemplateUploadError as exc:
        return JsonResponse({"ok": False, "filename": fobj.name, "error": str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({"ok": False, "filename": fobj.name, "error": f"Upload failed: {exc}"}, status=500)


def admin_detect_category_api(request):
    _require_staff(request)
    if request.method == "POST":
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except Exception:
            payload = request.POST
    else:
        payload = request.GET

    filename = str(payload.get("filename") or "")
    title = str(payload.get("title") or "")
    description = str(payload.get("description") or "")
    res = detect_template_category(filename=filename, title=title, description=description)
    return JsonResponse({
        "category_id": res.category.id,
        "category_slug": res.category_slug,
        "category_name": res.category_name,
        "confidence": res.confidence,
        "matched_terms": res.matched_terms,
        "reason": res.reason,
        "is_fallback": res.is_fallback,
        "suggested_title": humanize_template_title(filename) if filename else "",
    })


@require_POST
def admin_template_quick_action(request):
    _require_staff(request)
    action = (request.POST.get("action") or "").strip()
    uids = request.POST.getlist("uid")
    if not uids and request.POST.get("single_uid"):
        uids = [request.POST.get("single_uid")]

    if not uids:
        messages.warning(request, "No templates selected.")
        return redirect(request.POST.get("next") or "admin:admin_templates_hub")

    changed = 0
    for uid in uids:
        if ":" not in str(uid):
            continue
        kind, raw_id = str(uid).split(":", 1)
        try:
            pk = int(raw_id)
        except ValueError:
            continue

        if kind == "video":
            obj = VideoTemplate.objects.filter(pk=pk).first()
        elif kind == "invitation":
            obj = InvitationTemplate.objects.filter(pk=pk).first()
        else:
            obj = None
        if not obj:
            continue

        if action == "toggle_publish":
            obj.is_active = not obj.is_active
            obj.save(update_fields=["is_active"])
            if kind == "invitation":
                DesignTemplate.objects.filter(legacy_template=obj).update(is_active=obj.is_active)
            changed += 1
        elif action == "publish":
            obj.is_active = True
            obj.save(update_fields=["is_active"])
            if kind == "invitation":
                DesignTemplate.objects.filter(legacy_template=obj).update(is_active=True)
            changed += 1
        elif action == "unpublish":
            obj.is_active = False
            obj.save(update_fields=["is_active"])
            if kind == "invitation":
                DesignTemplate.objects.filter(legacy_template=obj).update(is_active=False)
            changed += 1
        elif action == "delete":
            if kind == "invitation":
                DesignTemplate.objects.filter(legacy_template=obj).delete()
            obj.delete()
            changed += 1
        elif action == "set_category":
            cat_id = request.POST.get("target_category")
            cat = Category.objects.filter(pk=cat_id, is_active=True).first()
            if cat:
                obj.category = cat
                obj.save(update_fields=["category"])
                if kind == "invitation":
                    DesignTemplate.objects.filter(legacy_template=obj).update(category=cat)
                changed += 1

    messages.success(request, f"Updated {changed} template(s).")
    next_url = request.POST.get("next") or reverse("admin:admin_templates_hub")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = reverse("admin:admin_templates_hub")
    return redirect(next_url)


@require_GET
def admin_media_library(request):
    _require_staff(request)
    kind = (request.GET.get("kind") or "all").strip().lower()
    q = (request.GET.get("q") or "").strip()

    video_assets = VideoAsset.objects.all().order_by("-created_at")
    user_uploads = UploadedAsset.objects.select_related("user").order_by("-created_at")
    design_assets = DesignAsset.objects.select_related("category").order_by("-created_at")

    if q:
        video_assets = video_assets.filter(Q(name__icontains=q) | Q(category__icontains=q))
        user_uploads = user_uploads.filter(Q(title__icontains=q) | Q(user__username__icontains=q))
        design_assets = design_assets.filter(Q(name__icontains=q) | Q(tags_text__icontains=q))

    ctx = {
        **admin.site.each_context(request),
        "title": "Uploaded Media",
        "kind": kind,
        "q": q,
        "video_assets_count": VideoAsset.objects.count(),
        "user_uploads_count": UploadedAsset.objects.count(),
        "design_assets_count": DesignAsset.objects.count(),
        "audio_count": VideoAudio.objects.count(),
        "video_assets": video_assets[:30] if kind in {"all", "video"} else [],
        "user_uploads": user_uploads[:30] if kind in {"all", "uploads"} else [],
        "design_assets": design_assets[:30] if kind in {"all", "elements"} else [],
    }
    return render(request, "admin/studio/media_library.html", ctx)


@require_GET
def admin_site_settings(request):
    _require_staff(request)
    ensure_supported_categories()
    try:
        ffmpeg_path = get_ffmpeg_exe()
        ffmpeg_ok = True
    except Exception as exc:
        ffmpeg_path = str(exc)
        ffmpeg_ok = False

    media_files_count = 0
    media_bytes = 0
    if os.path.isdir(settings.MEDIA_ROOT):
        for root, _dirs, files in os.walk(settings.MEDIA_ROOT):
            media_files_count += len(files)
            for fn in files:
                try:
                    media_bytes += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass

    ctx = {
        **admin.site.each_context(request),
        "title": "Site Settings",
        "ffmpeg_ok": ffmpeg_ok,
        "ffmpeg_path": ffmpeg_path,
        "social_links": getattr(settings, "INVITEORA_SOCIAL_LINKS", {}),
        "media_root": str(settings.MEDIA_ROOT),
        "media_url": settings.MEDIA_URL,
        "media_files_count": media_files_count,
        "media_mb": round(media_bytes / (1024 * 1024), 2),
        "time_zone": settings.TIME_ZONE,
        "language_code": settings.LANGUAGE_CODE,
        "core_categories": CORE_SUPPORTED_CATEGORIES,
        "detection_rules_count": len(CATEGORY_DETECTION_RULES),
        "active_categories": Category.objects.filter(is_active=True).order_by("sort_order", "name"),
    }
    return render(request, "admin/studio/site_settings.html", ctx)


def admin_template_builder(request, pk=None):
    """Visual Editable Template Builder inside Django Admin for creating or converting templates."""
    _require_staff(request)
    from .views import _canva_studio_context

    tpl = get_object_or_404(InvitationTemplate, pk=pk) if pk else None
    ctx = _canva_studio_context(request, template=tpl, admin_builder_mode=True)
    ctx["title"] = f"Editable Template Builder — {tpl.title}" if tpl else "Editable Template Builder"
    return render(request, "studio/canva_studio.html", ctx)
