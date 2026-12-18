import io
import os
import re
import statistics
import xml.etree.ElementTree as ET
from PIL import Image, ImageOps

from .ocr_service import (
    _to_image_coords,
    compute_image_placement,
    create_clean_background_image,
    detect_image_text_regions,
    detect_visual_regions,
    extract_transparent_visual_element,
    generate_clean_cover_patch,
    sample_dominant_background_hex,
)


def _sample_center_brightness(image_field):
    """Estimate mean center luminance (0..255) and dimensions of a template background image."""
    if not image_field:
        return None
    was_closed = getattr(image_field, "closed", True)
    try:
        image_field.open("rb")
        raw = image_field.read()
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
            crop = im.crop((int(w * 0.25), int(h * 0.30), int(w * 0.75), int(h * 0.70))).convert("L").resize((16, 16))
            pixels = list(crop.getdata())
            return sum(pixels) / max(1, len(pixels)), (w, h)
    except Exception:
        return None
    finally:
        try:
            if was_closed:
                image_field.close()
            elif getattr(image_field, "file", None) and hasattr(image_field.file, "seek"):
                image_field.file.seek(0)
        except Exception:
            pass


def _read_image_bytes_and_dims(image_field):
    if not image_field:
        return None, 0, 0
    was_closed = getattr(image_field, "closed", True)
    try:
        image_field.open("rb")
        raw = image_field.read()
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
        return raw, int(w), int(h)
    except Exception:
        return None, 0, 0
    finally:
        try:
            if was_closed:
                image_field.close()
            elif getattr(image_field, "file", None) and hasattr(image_field.file, "seek"):
                image_field.file.seek(0)
        except Exception:
            pass


def _hex_brightness(hex_color):
    clean = str(hex_color or "#ead9c5").strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return 200
    try:
        r, g, b = int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16)
        return 0.299 * r + 0.587 * g + 0.114 * b
    except ValueError:
        return 200


def _split_couple_names(host_names):
    txt = str(host_names or "").strip()
    if not txt:
        return None, None
    parts = re.split(r"\s*(?:&|\band\b|\+|♥)\s*", txt, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        return parts[0].strip(), parts[1].strip()
    return None, None


CATEGORY_COPY_DEFAULTS = {
    "wedding": {
        "heading": "Wedding Invitation",
        "top_blessing": "|| SHRI GANESHAYA NAMAH ||",
        "intro": "TOGETHER WITH THEIR FAMILIES",
        "host_names": "Aarav & Ananya",
        "groom_name": "Aarav",
        "bride_name": "Ananya",
        "invite_line": "Cordially invite you to celebrate their auspicious wedding ceremony",
        "event_date": "Sunday, 18 February 2027",
        "event_time": "10:30 AM Muhurat",
        "venue": "Sri Heritage Mandapam, Chennai",
        "rsvp_text": "RSVP • SHARMA & IYER FAMILIES",
        "photo_label": "Couple Photo",
        "supports_couple_split": True,
    },
    "engagement": {
        "heading": "Engagement Invitation",
        "top_blessing": "|| ENGAGEMENT CEREMONY ||",
        "intro": "TWO HEARTS, ONE PROMISE",
        "host_names": "Rohan & Meera",
        "groom_name": "Rohan",
        "bride_name": "Meera",
        "invite_line": "Request the pleasure of your company at the ring ceremony",
        "event_date": "Saturday, 12 December 2026",
        "event_time": "6:30 PM Onwards",
        "venue": "Taj Skyline Ballroom, Mumbai",
        "rsvp_text": "FOLLOWED BY COCKTAILS & DINNER",
        "photo_label": "Couple Photo",
        "supports_couple_split": True,
    },
    "haldi": {
        "heading": "Haldi Ceremony",
        "top_blessing": "|| SHUBH HALDI CEREMONY ||",
        "intro": "WITH BLESSINGS & JOY",
        "host_names": "Vivaan & Tara",
        "groom_name": "Vivaan",
        "bride_name": "Tara",
        "invite_line": "Join us for haldi, marigold showers & festive laughter",
        "event_date": "Friday, 16 February 2027",
        "event_time": "10:30 AM Onwards",
        "venue": "Lotus Poolside Courtyard, Udaipur",
        "rsvp_text": "DRESS CODE: SUNSHINE YELLOW",
        "photo_label": "Couple Photo",
        "supports_couple_split": True,
    },
    "mehndi": {
        "heading": "Mehndi Celebration",
        "top_blessing": "|| MEHNDI & DHOLKI AFTERNOON ||",
        "intro": "CELEBRATE WITH US",
        "host_names": "Aisha & Kabir",
        "groom_name": "Kabir",
        "bride_name": "Aisha",
        "invite_line": "Cordially invite you for henna, folk songs & sweet treats",
        "event_date": "Thursday, 15 February 2027",
        "event_time": "3:00 PM Onwards",
        "venue": "Chinar Heritage Courtyard, Ahmedabad",
        "rsvp_text": "RSVP • WARMEST WELCOME",
        "photo_label": "Couple Photo",
        "supports_couple_split": True,
    },
    "sangeet": {
        "heading": "Sangeet Night",
        "top_blessing": "|| SANGEET SANDHYA ||",
        "intro": "MUSIC • DANCE • CELEBRATION",
        "host_names": "Dev & Diya",
        "groom_name": "Dev",
        "bride_name": "Diya",
        "invite_line": "Put on your dancing shoes for a night of music & celebration",
        "event_date": "Saturday, 17 February 2027",
        "event_time": "7:30 PM Onwards",
        "venue": "The Grand Crystal Stage, New Delhi",
        "rsvp_text": "DRESS CODE: FESTIVE GLAM",
        "photo_label": "Couple Photo",
        "supports_couple_split": True,
    },
    "dj-night": {
        "heading": "Sangeet & DJ Night",
        "top_blessing": "|| SANGEET & DJ NIGHT ||",
        "intro": "MUSIC • DANCE • CELEBRATION",
        "host_names": "Dev & Diya",
        "groom_name": "Dev",
        "bride_name": "Diya",
        "invite_line": "Put on your dancing shoes for a night of beats & sparkle",
        "event_date": "Saturday, 17 February 2027",
        "event_time": "8:00 PM Onwards",
        "venue": "The Grand Crystal Stage, New Delhi",
        "rsvp_text": "DRESS CODE: GLAM & SPARKLE",
        "photo_label": "Event Photo",
        "supports_couple_split": False,
    },
    "birthday": {
        "heading": "Birthday Invitation",
        "top_blessing": "YOU ARE INVITED TO CELEBRATE",
        "intro": "TURNING 25 • MILESTONE BASH",
        "host_names": "Aadhya Sharma",
        "invite_line": "Join us for cake, laughter, music and memorable moments",
        "event_date": "Saturday, 24 October 2026",
        "event_time": "6:00 PM Onwards",
        "venue": "The Crystal Garden Terrace",
        "rsvp_text": "RSVP • SHARMA FAMILY",
        "photo_label": "Birthday Photo",
        "supports_couple_split": False,
    },
    "baby-shower": {
        "heading": "Baby Shower",
        "top_blessing": "A SWEET LITTLE BLESSING",
        "intro": "HONORING PARENTS-TO-BE",
        "host_names": "Priya & Arjun",
        "invite_line": "Please join us to shower love & blessings before baby arrives",
        "event_date": "Sunday, 15 November 2026",
        "event_time": "4:00 PM Onwards",
        "venue": "Rosewood Garden Pavilion",
        "rsvp_text": "RSVP • WITH LOVE & WARMTH",
        "photo_label": "Baby / Parents Photo",
        "supports_couple_split": False,
    },
    "anniversary": {
        "heading": "Anniversary Gala",
        "top_blessing": "CELEBRATING 25 YEARS OF LOVE",
        "intro": "SILVER JUBILEE CELEBRATION",
        "host_names": "Rajesh & Sunita",
        "groom_name": "Rajesh",
        "bride_name": "Sunita",
        "invite_line": "Joyfully invite you to celebrate our milestone years together",
        "event_date": "Friday, 20 November 2026",
        "event_time": "7:30 PM Onwards",
        "venue": "The Heritage Ballroom",
        "rsvp_text": "DINNER & CELEBRATIONS TO FOLLOW",
        "photo_label": "Couple Photo",
        "supports_couple_split": True,
    },
    "save-the-date": {
        "heading": "Save The Date",
        "top_blessing": "RESERVE THIS SPECIAL DAY",
        "intro": "FOR THE UPCOMING WEDDING OF",
        "host_names": "Kabir & Tara",
        "groom_name": "Kabir",
        "bride_name": "Tara",
        "invite_line": "Formal invitation with complete details to follow soon",
        "event_date": "18 February 2027",
        "event_time": "Save The Weekend",
        "venue": "Udaipur, Rajasthan",
        "rsvp_text": "WITH LOVE • BOTH FAMILIES",
        "photo_label": "Couple Photo",
        "supports_couple_split": True,
    },
    "housewarming": {
        "heading": "Housewarming",
        "top_blessing": "|| GRIHA PRAVESH & BLESSINGS ||",
        "intro": "NEW HOME • NEW BEGINNINGS",
        "host_names": "The Mehta Family",
        "invite_line": "Warmly invite you to bless our new home with your presence",
        "event_date": "Sunday, 6 December 2026",
        "event_time": "10:30 AM Muhurat",
        "venue": "Villa 24, Lotus Enclave",
        "rsvp_text": "LUNCH FOLLOWS THE PUJAN",
        "photo_label": "Home / Family Photo",
        "supports_couple_split": False,
    },
    "festival": {
        "heading": "Festive Greetings",
        "top_blessing": "WARM FESTIVE CELEBRATION",
        "intro": "LIGHTS • JOY • TOGETHERNESS",
        "host_names": "Diwali Milan & Dinner",
        "invite_line": "Celebrate the festival of lights, sweets and joyous company",
        "event_date": "Saturday, 7 November 2026",
        "event_time": "7:00 PM Onwards",
        "venue": "Grand Courtyard Pavilion",
        "rsvp_text": "RSVP • WARMEST WISHES",
        "photo_label": "Festive Image",
        "supports_couple_split": False,
    },
    "business-invitation": {
        "heading": "Executive Invitation",
        "top_blessing": "GRAND LAUNCH & GALA",
        "intro": "CORDIALLY INVITED BY",
        "host_names": "Annual Innovation Summit",
        "invite_line": "Join industry leaders for keynote insights, showcase & networking",
        "event_date": "Thursday, 10 December 2026",
        "event_time": "5:00 PM Onwards",
        "venue": "Grand Convention Hall, Tower B",
        "rsvp_text": "RSVP • CONTACT@INVITEORA.COM",
        "photo_label": "Brand / Product Photo",
        "supports_couple_split": False,
    },
}


def _category_copy_defaults(cat_slug, title="", subtitle=""):
    slug = (cat_slug or "wedding").lower()
    if slug in CATEGORY_COPY_DEFAULTS:
        return dict(CATEGORY_COPY_DEFAULTS[slug])
    return {
        "heading": f"{slug.replace('-', ' ').title()} Invitation" if slug not in {"other", "invitation"} else "You Are Invited",
        "top_blessing": "CORDIALLY INVITED",
        "intro": "TOGETHER WITH LOVED ONES",
        "host_names": title or "Special Celebration",
        "invite_line": "Request the pleasure of your company to celebrate this occasion",
        "event_date": "Saturday, 28 November 2026",
        "event_time": "7:00 PM Onwards",
        "venue": "The Royal Lounge Courtyard",
        "rsvp_text": "RSVP • WITH WARMTH",
        "photo_label": "Photo",
        "supports_couple_split": False,
    }


def _make_textbox(text, layer_name, left, top, width, font_family, font_size, fill, **extra):
    obj = {
        "type": "textbox",
        "version": "5.3.0",
        "originX": "center",
        "originY": "center",
        "left": round(left, 1),
        "top": round(top, 1),
        "width": round(width, 1),
        "fill": fill,
        "text": text,
        "fontFamily": font_family,
        "fontSize": round(font_size, 1),
        "fontWeight": extra.get("fontWeight", "400"),
        "fontStyle": extra.get("fontStyle", "normal"),
        "textAlign": extra.get("textAlign", "center"),
        "lineHeight": extra.get("lineHeight", 1.2),
        "charSpacing": extra.get("charSpacing", 0),
        "opacity": extra.get("opacity", 1),
        "selectable": True,
        "evented": True,
        "editable": True,
        "styles": {},
        "layerName": layer_name,
    }
    if extra.get("obj_id"):
        obj["id"] = extra["obj_id"]
    if extra.get("ocrRegionId"):
        obj["ocrRegionId"] = extra["ocrRegionId"]
    if extra.get("coverPatchId"):
        obj["coverPatchId"] = extra["coverPatchId"]
    if extra.get("layerRole"):
        obj["layerRole"] = extra["layerRole"]
    if extra.get("ocrConfidence") is not None:
        obj["ocrConfidence"] = extra["ocrConfidence"]
    if extra.get("needsReview"):
        obj["needsReview"] = True
    if extra.get("cleanBackgroundApplied"):
        obj["cleanBackgroundApplied"] = True
    return obj


def _make_photo_frame_placeholder(left, top, size, accent_color, label_text="Photo", shape="circle"):
    half = size / 2.0
    if shape == "circle":
        clip_obj = {
            "type": "circle",
            "version": "5.3.0",
            "originX": "center",
            "originY": "center",
            "left": 0,
            "top": 0,
            "radius": round(half, 1),
            "fill": "#f4ede1",
            "stroke": accent_color,
            "strokeWidth": 3,
        }
    else:
        clip_obj = {
            "type": "rect",
            "version": "5.3.0",
            "originX": "center",
            "originY": "center",
            "left": 0,
            "top": 0,
            "width": round(size, 1),
            "height": round(size, 1),
            "rx": 18,
            "ry": 18,
            "fill": "#f4ede1",
            "stroke": accent_color,
            "strokeWidth": 3,
        }
    txt_obj = {
        "type": "text",
        "version": "5.3.0",
        "originX": "center",
        "originY": "center",
        "left": 0,
        "top": 0,
        "text": label_text,
        "fontSize": max(11, round(size * 0.11, 1)),
        "fontFamily": "DM Sans",
        "fontWeight": "600",
        "fill": "#7c6a58",
    }
    return {
        "type": "group",
        "version": "5.3.0",
        "originX": "center",
        "originY": "center",
        "left": round(left, 1),
        "top": round(top, 1),
        "width": round(size, 1),
        "height": round(size, 1),
        "isFrame": True,
        "frameShape": shape,
        "layerName": label_text,
        "layerRole": "photo_placeholder",
        "selectable": True,
        "evented": True,
        "objects": [clip_obj, txt_obj],
    }


def _resolve_canvas_dims(tpl, nat_w, nat_h):
    raw_w = int(tpl.canvas_width or 500)
    raw_h = int(tpl.canvas_height or 700)
    if nat_w >= 360 and nat_h >= 360 and raw_w == 500 and raw_h == 700:
        max_side = 1400
        if max(nat_w, nat_h) > max_side:
            s = max_side / max(nat_w, nat_h)
            return round(nat_w * s), round(nat_h * s)
        return nat_w, nat_h
    return raw_w, raw_h


def _choose_font_for_role(role, category_slug, font_size):
    role_l = (role or "").lower()
    if "heading" in role_l:
        return "Playfair Display" if category_slug != "business-invitation" else "Montserrat"
    if "couple" in role_l or "honoree" in role_l or "groom" in role_l or "bride" in role_l:
        return "Playfair Display" if font_size >= 24 else "Cormorant Garamond"
    if "message" in role_l:
        return "Cormorant Garamond"
    return "DM Sans"


def build_flattened_design_json_for_template(tpl, run_ocr=True):
    """
    Preserve an uploaded flattened JPG/PNG template intact without slapping generic overlay text on top.
    Runs optional OCR to record detected text regions so users can convert it inside the Studio.
    """
    bg_field = tpl.preview_image or tpl.thumbnail_image
    raw_bytes, nat_w, nat_h = _read_image_bytes_and_dims(bg_field)
    img_url = bg_field.url if bg_field else ""
    canvas_w, canvas_h = _resolve_canvas_dims(tpl, nat_w or 500, nat_h or 700)
    img_w = nat_w or canvas_w
    img_h = nat_h or canvas_h

    cat_slug = tpl.category.slug if tpl.category_id and tpl.category else ""
    ocr_regions = []
    if run_ocr and raw_bytes:
        try:
            ocr_res = detect_image_text_regions(raw_bytes, target_width=canvas_w, target_height=canvas_h, category_slug=cat_slug)
            ocr_regions = ocr_res.get("regions") or []
        except Exception:
            ocr_regions = []

    bg_hex = "#ffffff" if img_url else (tpl.theme_color or "#ffffff")
    objects = []
    if img_url:
        contain_scale = min(canvas_w / max(1, img_w), canvas_h / max(1, img_h))
        objects.append({
            "type": "image",
            "version": "5.3.0",
            "originX": "center",
            "originY": "center",
            "left": round(canvas_w / 2.0, 1),
            "top": round(canvas_h / 2.0, 1),
            "width": img_w,
            "height": img_h,
            "scaleX": round(contain_scale, 4),
            "scaleY": round(contain_scale, 4),
            "crossOrigin": "anonymous",
            "src": img_url,
            "opacity": 1,
            "selectable": True,
            "evented": True,
            "isBackgroundArt": True,
            "isFlattenedOriginal": True,
            "layerName": "Original Design (Flattened)",
        })

    defaults = {
        "template_mode": "flattened",
        "original_flattened_url": img_url,
        "ocr_regions": ocr_regions,
    }
    return {
        "version": "5.3.0",
        "width": int(canvas_w),
        "height": int(canvas_h),
        "background": bg_hex,
        "objects": objects,
    }, defaults


def deduplicate_canvas_objects(objects):
    """
    Idempotently remove duplicate objects (by stable ID, ocrRegionId + role, or overlapping identical text/patch)
    while preserving visual layer ordering.
    """
    seen_ids = set()
    seen_ocr_keys = set()
    seen_text_sigs = set()
    seen_patch_sigs = set()
    cleaned = []

    for obj in (objects or []):
        if not isinstance(obj, dict):
            continue
        oid = obj.get("id")
        if oid:
            if oid in seen_ids:
                continue
            seen_ids.add(oid)

        otype = str(obj.get("type") or "").lower()
        is_text = otype in {"textbox", "i-text", "text"}
        is_patch = bool(obj.get("isTextCoverPatch"))
        ocr_rid = obj.get("ocrRegionId")
        if ocr_rid and (is_text or is_patch):
            okey = (ocr_rid, "patch" if is_patch else "text")
            if okey in seen_ocr_keys:
                continue
            seen_ocr_keys.add(okey)

        if is_text:
            txt_norm = re.sub(r"\s+", " ", str(obj.get("text") or "").strip().lower())
            tsig = (
                txt_norm,
                round(float(obj.get("left", 0) or 0) / 6.0),
                round(float(obj.get("top", 0) or 0) / 6.0),
            )
            if txt_norm and tsig in seen_text_sigs:
                continue
            if txt_norm:
                seen_text_sigs.add(tsig)
        elif is_patch:
            psig = (
                round(float(obj.get("left", 0) or 0) / 4.0),
                round(float(obj.get("top", 0) or 0) / 4.0),
                round(float(obj.get("width", 0) or 0) * float(obj.get("scaleX", 1) or 1) / 4.0),
                round(float(obj.get("height", 0) or 0) * float(obj.get("scaleY", 1) or 1) / 4.0),
            )
            if psig in seen_patch_sigs:
                continue
            seen_patch_sigs.add(psig)

        cleaned.append(obj)

    return cleaned


def is_single_image_canvas(canvas_json):
    if not isinstance(canvas_json, dict):
        return False
    objects = canvas_json.get("objects")
    if not isinstance(objects, list) or not objects:
        pages = canvas_json.get("pages")
        if isinstance(pages, list) and pages and isinstance(pages[0], dict):
            page = pages[0]
            page_objects = page.get("objects") or (page.get("canvas_json") or {}).get("objects")
            if page_objects:
                objects = page_objects
    return bool(
        isinstance(objects, list)
        and len(objects) == 1
        and isinstance(objects[0], dict)
        and str(objects[0].get("type") or "").lower() == "image"
    )


def _find_matching_existing_text(existing_objs, reg_id, cx_box, cy_box):
    """Locate an existing editable text layer matching ocrRegionId or spatial center for idempotent reprocessing."""
    text_objs = [
        o for o in (existing_objs or [])
        if isinstance(o, dict) and str(o.get("type") or "").lower() in {"textbox", "i-text", "text"}
    ]
    if reg_id:
        for o in text_objs:
            if o.get("ocrRegionId") == reg_id or o.get("id") == f"text_{reg_id}":
                return o
    for o in text_objs:
        ox = float(o.get("left", 0) or 0)
        oy = float(o.get("top", 0) or 0)
        if abs(ox - cx_box) <= 14.0 and abs(oy - cy_box) <= 12.0:
            return o
    return None


def build_auto_converted_design_json(
    tpl,
    raw_bytes,
    img_url,
    nat_w,
    nat_h,
    ocr_res,
    visual_res,
    save_asset_cb,
    existing_canvas_json=None,
):
    """
    Universal automatic composition builder for flattened raster uploads that contain OCR-detected text
    and/or visual regions. Visually removes detected text from a non-destructive background copy via
    stroke-aware inpainting (avoiding redundant cover patches), places independent editable text layers
    at exact coordinates, and remains idempotent across reprocessing.
    """
    canvas_w, canvas_h = _resolve_canvas_dims(tpl, nat_w or 500, nat_h or 700)
    img_w = nat_w or canvas_w
    img_h = nat_h or canvas_h
    cat_slug = tpl.category.slug if tpl.category_id and tpl.category else "other"

    paper_bg = (visual_res or {}).get("paper_bg_color") or sample_dominant_background_hex(raw_bytes)
    ocr_regions = (ocr_res or {}).get("regions") or []
    vis_regions = (visual_res or {}).get("visual_regions") or []

    off_x, off_y, contain_scale, _, _, _ = compute_image_placement(
        img_w, img_h, canvas_w=canvas_w, canvas_h=canvas_h
    )
    ocr_cw = float((ocr_res or {}).get("canvas_width") or img_w or 1.0)
    ocr_ch = float((ocr_res or {}).get("canvas_height") or img_h or 1.0)
    _, _, ocr_sx, ocr_sy, _, _ = compute_image_placement(img_w, img_h, canvas_w=ocr_cw, canvas_h=ocr_ch)

    existing_objs = (existing_canvas_json or {}).get("objects") if isinstance(existing_canvas_json, dict) else []

    # Separate confident convertible OCR regions from low-confidence/garbled fragments
    convertible_items = []
    review_items = []
    convertible_nat_regions = []
    for idx, reg in enumerate(ocr_regions):
        reg_id = reg.get("id") or f"ocr_{idx + 1}"
        if reg.get("nat_x") is not None and reg.get("nat_width") is not None:
            ix = float(reg["nat_x"])
            iy = float(reg["nat_y"])
            iw = max(4.0, float(reg["nat_width"]))
            ih = max(4.0, float(reg["nat_height"]))
        else:
            x0, y0, x1, y1 = _to_image_coords(
                reg.get("x", 0),
                reg.get("y", 0),
                reg.get("width", 10),
                reg.get("height", 10),
                img_w,
                img_h,
                canvas_w=ocr_cw,
                canvas_h=ocr_ch,
            )
            ix, iy, iw, ih = float(x0), float(y0), float(x1 - x0), float(y1 - y0)

        if reg.get("skip_auto_convert"):
            review_items.append({
                "id": reg_id,
                "text": reg.get("text", ""),
                "role": reg.get("role") or "Text Region",
                "confidence": reg.get("confidence", 0.4),
                "skipped": True,
            })
            continue

        nat_reg = dict(reg)
        nat_reg["nat_x"] = ix
        nat_reg["nat_y"] = iy
        nat_reg["nat_width"] = iw
        nat_reg["nat_height"] = ih
        convertible_nat_regions.append(nat_reg)
        convertible_items.append((idx, reg_id, reg, ix, iy, iw, ih))

    # 1. Extract only genuine isolated non-overlapping photo regions (never corner decor/calligraphy)
    extracted_visuals = []
    extracted_visual_objects = []
    extracted_photo_nat_boxes = []
    visual_extraction_errors = []
    vis_cw = float((visual_res or {}).get("canvas_width") or canvas_w or 1.0)
    vis_ch = float((visual_res or {}).get("canvas_height") or canvas_h or 1.0)
    for idx, vreg in enumerate(vis_regions[:4]):
        if vreg.get("kind") != "photo":
            continue
        if vreg.get("width", 0) > vis_cw * 0.40 or vreg.get("height", 0) > vis_ch * 0.40:
            continue
        vx0, vy0, vx1, vy1 = _to_image_coords(
            vreg.get("x", 0), vreg.get("y", 0), vreg.get("width", 10), vreg.get("height", 10),
            img_w, img_h, canvas_w=vis_cw, canvas_h=vis_ch,
        )
        # Skip if overlapping any OCR text box
        overlaps_text = any(
            not (vx1 <= nr["nat_x"] or vx0 >= nr["nat_x"] + nr["nat_width"] or vy1 <= nr["nat_y"] or vy0 >= nr["nat_y"] + nr["nat_height"])
            for nr in convertible_nat_regions
        )
        if overlaps_text:
            continue
        try:
            ext = extract_transparent_visual_element(
                raw_bytes,
                x=vx0,
                y=vy0,
                width=max(4, vx1 - vx0),
                height=max(4, vy1 - vy0),
                paper_bg_color=paper_bg,
                canvas_w=img_w,
                canvas_h=img_h,
                include_cover_patch=False,
            )
            vis_id = vreg.get("id") or f"vis_{idx + 1}"
            el_url = save_asset_cb(f"vis_el_{idx + 1}.png", ext["png_bytes"])
            ew_nat = max(8, round(ext["width"]))
            eh_nat = max(8, round(ext["height"]))
            extracted_photo_nat_boxes.append((vx0, vy0, vx1, vy1))
            extracted_visual_objects.append({
                "type": "image",
                "version": "5.3.0",
                "id": f"vis_el_{vis_id}",
                "originX": "center",
                "originY": "center",
                "left": round((ext["x"] + ew_nat / 2.0) * contain_scale + off_x, 1),
                "top": round((ext["y"] + eh_nat / 2.0) * contain_scale + off_y, 1),
                "width": ew_nat,
                "height": eh_nat,
                "scaleX": round(contain_scale, 4),
                "scaleY": round(contain_scale, 4),
                "crossOrigin": "anonymous",
                "src": el_url,
                "opacity": 1,
                "selectable": True,
                "evented": True,
                "isDecorativeElement": False,
                "layerRole": "photo_placeholder",
                "layerName": vreg["label"],
            })
            extracted_visuals.append(vreg)
        except Exception as exc:
            visual_extraction_errors.append(f"Visual region {vreg.get('id') or idx + 1} could not be extracted: {exc}")
            continue

    # 2. Create a non-destructive cleaned background copy with detected text (and extracted photo slots)
    #    visually removed via stroke-aware inpainting, keeping the original preview_image untouched.
    bg_src_url = img_url
    clean_bg_created = False
    reconstruction_errors = []
    if raw_bytes and (convertible_nat_regions or extracted_photo_nat_boxes):
        try:
            clean_bg_bytes = create_clean_background_image(
                raw_bytes,
                convertible_nat_regions,
                canvas_w=img_w,
                canvas_h=img_h,
                extra_erase_boxes=extracted_photo_nat_boxes,
            )
            if clean_bg_bytes:
                bg_src_url = save_asset_cb("clean_background.png", clean_bg_bytes)
                clean_bg_created = bool(bg_src_url)
        except Exception as exc:
            reconstruction_errors.append(f"Clean background reconstruction failed: {exc}")
            bg_src_url = img_url

    objects = []
    if bg_src_url:
        objects.append({
            "type": "image",
            "version": "5.3.0",
            "id": f"bg_art_{tpl.id or tpl.slug}",
            "originX": "center",
            "originY": "center",
            "left": round(canvas_w / 2.0, 1),
            "top": round(canvas_h / 2.0, 1),
            "width": img_w,
            "height": img_h,
            "scaleX": round(contain_scale, 4),
            "scaleY": round(contain_scale, 4),
            "crossOrigin": "anonymous",
            "src": bg_src_url,
            "opacity": 1,
            "selectable": False,
            "evented": False,
            "locked": True,
            "isBackgroundArt": True,
            "isFlattenedOriginal": True,
            "cleanBackgroundApplied": clean_bg_created,
            "layerName": "Cleaned Invitation Background" if clean_bg_created else "Original Invitation Image",
        })

    objects.extend(extracted_visual_objects)

    # 3. Only generate per-region cover patches if clean_background.png failed (never double-patch!)
    exclude_boxes = [
        (
            max(0, int(round(ix)) - 2),
            max(0, int(round(iy)) - 2),
            min(img_w, int(round(ix + iw)) + 2),
            min(img_h, int(round(iy + ih)) + 2),
        )
        for _idx, _rid, _reg, ix, iy, iw, ih in convertible_items
    ]

    converted_texts = []
    for idx, reg_id, reg, ix, iy, iw, ih in convertible_items:
        patch_id = ""
        if not clean_bg_created:
            patch_id = f"patch_{reg_id}"
            try:
                cp = generate_clean_cover_patch(
                    raw_bytes,
                    x=ix,
                    y=iy,
                    width=iw,
                    height=ih,
                    mode="inpaint",
                    canvas_w=img_w,
                    canvas_h=img_h,
                    pad_px=None,
                    return_bytes=True,
                    exclude_boxes=exclude_boxes,
                    patch_kind="text",
                )
                patch_url = save_asset_cb(f"txt_patch_{idx + 1}.png", cp["png_bytes"])
                pw_nat = int(cp.get("nat_width") or max(4, round(cp["width"])))
                ph_nat = int(cp.get("nat_height") or max(4, round(cp["height"])))
                objects.append({
                    "type": "image",
                    "version": "5.3.0",
                    "id": patch_id,
                    "ocrRegionId": reg_id,
                    "originX": "center",
                    "originY": "center",
                    "left": round((cp["x"] + pw_nat / 2.0) * contain_scale + off_x, 1),
                    "top": round((cp["y"] + ph_nat / 2.0) * contain_scale + off_y, 1),
                    "width": pw_nat,
                    "height": ph_nat,
                    "scaleX": round(contain_scale, 4),
                    "scaleY": round(contain_scale, 4),
                    "crossOrigin": "anonymous",
                    "src": patch_url,
                    "opacity": 1,
                    "selectable": False,
                    "evented": False,
                    "locked": True,
                    "isTextCoverPatch": True,
                    "layerName": f"Cover Patch: {reg.get('role') or 'Text'}",
                })
            except Exception as exc:
                patch_id = ""
                reconstruction_errors.append(f"Text cover patch for region {reg_id} failed: {exc}")

        nat_font_sz = float(reg.get("font_size") or 18.0) / max(1e-6, ocr_sy)
        font_sz = max(10.0, round(nat_font_sz * contain_scale, 1))
        role = reg.get("role") or "Text Region"
        font_fam = reg.get("font_family") or _choose_font_for_role(role, cat_slug, font_sz)
        disp_x = ix * contain_scale + off_x
        disp_y = iy * contain_scale + off_y
        disp_reg_w = iw * contain_scale
        disp_reg_h = ih * contain_scale
        text_align = reg.get("text_align") or "center"
        box_w = max(64.0, disp_reg_w * 1.18)
        if text_align == "left":
            cx_box = disp_x + box_w / 2.0
        elif text_align == "right":
            cx_box = disp_x + disp_reg_w - box_w / 2.0
        else:
            cx_box = disp_x + disp_reg_w / 2.0
        cy_box = disp_y + disp_reg_h / 2.0
        needs_rev = bool(reg.get("needs_review"))

        existing_tb = _find_matching_existing_text(existing_objs, reg_id, cx_box, cy_box)
        tb_text = (existing_tb.get("text") if existing_tb and existing_tb.get("text") else reg["text"])
        tb_fill = (existing_tb.get("fill") if existing_tb and existing_tb.get("fill") else (reg.get("text_color") or "#3c2a1e"))
        tb_font = (existing_tb.get("fontFamily") if existing_tb and existing_tb.get("fontFamily") else font_fam)

        tb = _make_textbox(
            tb_text,
            role,
            cx_box,
            cy_box,
            box_w,
            tb_font,
            font_sz,
            tb_fill,
            obj_id=f"text_{reg_id}",
            ocrRegionId=reg_id,
            coverPatchId=patch_id or None,
            fontWeight=reg.get("font_weight") or ("700" if any(k in role.lower() for k in ("heading", "couple", "honoree", "date")) else "500"),
            textAlign=text_align,
            lineHeight=reg.get("line_height", 1.18),
            charSpacing=reg.get("char_spacing", 0),
            layerRole=role.lower().replace(" ", "_").replace("/", "_"),
            ocrConfidence=reg.get("confidence", 0.8),
            needsReview=needs_rev,
        )
        objects.append(tb)
        converted_texts.append(reg)
        if needs_rev:
            review_items.append({"id": reg_id, "text": tb_text, "role": role, "confidence": reg.get("confidence", 0.5)})

    objects = deduplicate_canvas_objects(objects)

    defaults = {
        "template_mode": "editable",
        "auto_converted_from_flattened": True,
        "original_flattened_url": img_url,
        "clean_background_url": bg_src_url,
        "clean_background_applied": clean_bg_created,
        "ocr_regions": ocr_regions,
        "visual_regions": extracted_visuals,
        "review_items": review_items,
        "paper_bg_color": paper_bg,
        "background_reconstruction_errors": reconstruction_errors,
        "visual_extraction_errors": visual_extraction_errors,
        "converted_text_count": len(converted_texts),
    }
    return {
        "version": "5.3.0",
        "width": int(canvas_w),
        "height": int(canvas_h),
        "background": "#ffffff",
        "objects": objects,
    }, defaults


def _has_clean_blank_center_for_text(raw_bytes):
    """
    Return True when the central writing area (22%-78% X, 20%-80% Y) is uniform background paper
    (e.g., blank floral border frames) rather than baked printed typography or busy illustrations.
    """
    if not raw_bytes:
        return False
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            w, h = im.size
            if w < 40 or h < 40:
                return False
            crop = im.crop((int(w * 0.22), int(h * 0.20), int(w * 0.78), int(h * 0.80)))
            crop.thumbnail((100, 140), Image.Resampling.BILINEAR)
            px = list(crop.getdata())
            if not px:
                return False
            med_r = statistics.median(p[0] for p in px)
            med_g = statistics.median(p[1] for p in px)
            med_b = statistics.median(p[2] for p in px)
            diffs = [abs(p[0] - med_r) + abs(p[1] - med_g) + abs(p[2] - med_b) for p in px]
            mad = statistics.median(diffs)
            high_ratio = sum(1 for d in diffs if d > 38) / max(1, len(diffs))
            return mad <= 16.0 and high_ratio <= 0.22
    except Exception:
        return False


def build_raster_template_design_json(
    tpl,
    raw_bytes,
    img_url,
    nat_w,
    nat_h,
    save_asset_cb,
    ocr_res=None,
    existing_canvas_json=None,
):
    """Create editable raster layers while preserving the original uploaded image."""
    canvas_w, canvas_h = _resolve_canvas_dims(tpl, nat_w or 500, nat_h or 700)
    category_slug = tpl.category.slug if tpl.category_id and tpl.category else "other"
    if ocr_res is None:
        ocr_res = detect_image_text_regions(
            raw_bytes,
            target_width=canvas_w,
            target_height=canvas_h,
            category_slug=category_slug,
        )

    ocr_regions = ocr_res.get("regions") or []
    ocr_available = bool(ocr_res.get("ocr_available"))
    visual_res = {"visual_regions": [], "canvas_width": canvas_w, "canvas_height": canvas_h}
    visual_error = ""
    try:
        visual_res = detect_visual_regions(
            raw_bytes,
            ocr_regions=ocr_regions,
            canvas_w=canvas_w,
            canvas_h=canvas_h,
        )
    except Exception as exc:
        visual_error = f"Visual segmentation failed: {exc}"

    detected_visual_count = len((visual_res or {}).get("visual_regions") or [])
    if ocr_regions or detected_visual_count:
        canvas_json, defaults = build_auto_converted_design_json(
            tpl,
            raw_bytes,
            img_url,
            nat_w,
            nat_h,
            ocr_res,
            visual_res,
            save_asset_cb,
            existing_canvas_json=existing_canvas_json,
        )
        converted_cnt = int(defaults.get("converted_text_count") or 0)
        if ocr_regions and converted_cnt > 0:
            processing_mode = "auto_ocr_reconstructed"
        elif detected_visual_count and not ocr_regions:
            processing_mode = "auto_visual_reconstructed"
            defaults["template_mode"] = "flattened"
        else:
            processing_mode = "preserved_flattened"
            defaults["template_mode"] = "flattened"
    elif ocr_available and _has_clean_blank_center_for_text(raw_bytes):
        # Confirmed textless blank frame artwork -> safe to layer category copy inside empty writing zone
        canvas_json, defaults = build_editable_design_json_for_template(
            tpl, include_photo_frame=False
        )
        processing_mode = "category_layered"
        text_cnt = len([
            o for o in (canvas_json.get("objects") or [])
            if isinstance(o, dict) and str(o.get("type") or "").lower() in {"textbox", "i-text", "text"}
        ])
        defaults["converted_text_count"] = text_cnt
    else:
        img_w = nat_w or canvas_w
        img_h = nat_h or canvas_h
        off_x, off_y, contain_scale, _, _, _ = compute_image_placement(
            img_w, img_h, canvas_w=canvas_w, canvas_h=canvas_h
        )
        paper_bg = (visual_res or {}).get("paper_bg_color") or sample_dominant_background_hex(raw_bytes)
        objects = []
        if img_url:
            objects.append({
                "type": "image",
                "version": "5.3.0",
                "id": f"bg_art_{tpl.id or tpl.slug}",
                "originX": "center",
                "originY": "center",
                "left": round(canvas_w / 2.0, 1),
                "top": round(canvas_h / 2.0, 1),
                "width": img_w,
                "height": img_h,
                "scaleX": round(contain_scale, 4),
                "scaleY": round(contain_scale, 4),
                "crossOrigin": "anonymous",
                "src": img_url,
                "opacity": 1,
                "selectable": False,
                "evented": False,
                "locked": True,
                "isBackgroundArt": True,
                "isFlattenedOriginal": True,
                "cleanBackgroundApplied": False,
                "layerName": "Original Invitation Image",
            })
        canvas_json = {
            "version": "5.3.0",
            "width": int(canvas_w),
            "height": int(canvas_h),
            "background": "#ffffff",
            "objects": objects,
        }
        defaults = {
            "template_mode": "flattened",
            "auto_converted_from_flattened": False,
            "original_flattened_url": img_url,
            "clean_background_url": img_url,
            "clean_background_applied": False,
            "ocr_regions": [],
            "visual_regions": [],
            "review_items": [],
            "paper_bg_color": paper_bg,
            "converted_text_count": 0,
        }
        processing_mode = "preserved_flattened"

    review_items = list(defaults.get("review_items") or [])
    reconstruction_errors = list(defaults.get("background_reconstruction_errors") or [])
    visual_errors = list(defaults.get("visual_extraction_errors") or [])
    if visual_error:
        visual_errors.append(visual_error)
    converted_text_count = int(defaults.get("converted_text_count") or 0)
    manual_review_required = bool(
        not ocr_available
        or (not ocr_regions and processing_mode != "category_layered")
        or converted_text_count == 0
        or review_items
        or reconstruction_errors
        or visual_errors
    )
    if not ocr_available:
        manual_review_reason = "OCR was unavailable; original artwork was preserved without placeholder text overlap. Use Convert -> Erase & Add Text manually."
    elif not ocr_regions and processing_mode == "category_layered":
        manual_review_reason = "Blank frame detected with no printed text; verify layered text placement in the Builder."
    elif not ocr_regions or converted_text_count == 0:
        manual_review_reason = "No confident printed text could be extracted; original artwork was preserved as flattened for manual conversion."
    elif review_items:
        manual_review_reason = "Review low-confidence OCR text before publishing."
    elif reconstruction_errors or visual_errors:
        manual_review_reason = "Some image regions could not be reconstructed automatically."
    else:
        manual_review_reason = ""
    effective_mode = "editable" if (processing_mode == "category_layered" or (ocr_regions and converted_text_count > 0)) else "flattened"
    defaults.update({
        "template_mode": effective_mode,
        "processing_mode": processing_mode,
        "ocr_available": ocr_available,
        "ocr_engine": ocr_res.get("engine", ""),
        "ocr_error": ocr_res.get("error", "") if not ocr_available else "",
        "detected_text_count": len(ocr_regions) if ocr_regions else 0,
        "raw_ocr_count": len(ocr_regions),
        "detected_visual_count": detected_visual_count,
        "manual_review_required": manual_review_required,
        "manual_review_reason": manual_review_reason,
        "background_reconstruction_errors": reconstruction_errors,
        "visual_extraction_errors": visual_errors,
        "original_flattened_url": img_url,
    })
    return canvas_json, defaults


def parse_svg_to_editable_design_json(svg_bytes, save_asset_cb, default_bg="#fbf6ee"):
    """
    Parse an uploaded SVG template into editable layers where feasible:
    extracts <text> elements into independent Fabric Textboxes while preserving vector paths/groups.
    """
    text_str = svg_bytes.decode("utf-8", errors="replace")
    root = ET.fromstring(text_str)

    vb = (root.attrib.get("viewBox") or "").strip().split()
    w, h = 500, 700
    if len(vb) == 4:
        try:
            w = max(120, min(4000, int(round(float(vb[2])))))
            h = max(120, min(4000, int(round(float(vb[3])))))
        except ValueError:
            pass
    else:
        try:
            raw_w = re.sub(r"[^0-9.]", "", root.attrib.get("width", ""))
            raw_h = re.sub(r"[^0-9.]", "", root.attrib.get("height", ""))
            if raw_w and raw_h:
                w = max(120, min(4000, int(round(float(raw_w)))))
                h = max(120, min(4000, int(round(float(raw_h)))))
        except ValueError:
            pass

    objects = []
    extracted_texts = []
    # Find and extract <text> nodes so they become independently editable in Studio
    for parent in root.iter():
        for child in list(parent):
            tag = child.tag.split("}")[-1].lower()
            if tag == "text":
                txt_val = "".join(child.itertext()).strip()
                if txt_val:
                    try:
                        tx = float(re.sub(r"[^0-9.-]", "", child.attrib.get("x", str(w / 2))) or (w / 2))
                        ty = float(re.sub(r"[^0-9.-]", "", child.attrib.get("y", str(h / 2))) or (h / 2))
                    except ValueError:
                        tx, ty = w / 2.0, h / 2.0
                    fs = 24.0
                    try:
                        fs_raw = child.attrib.get("font-size", "")
                        if fs_raw:
                            fs = max(10.0, float(re.sub(r"[^0-9.]", "", fs_raw)))
                    except ValueError:
                        pass
                    fill = child.attrib.get("fill") or "#3c2a1e"
                    if not str(fill).startswith("#"):
                        fill = "#3c2a1e"
                    ff = child.attrib.get("font-family") or "Playfair Display"
                    ff = ff.split(",")[0].strip().strip("'\"") or "Playfair Display"
                    extracted_texts.append((txt_val, tx, ty, fs, fill, ff))
                parent.remove(child)

    ET.register_namespace("", "http://www.w3.org/2000/svg")
    clean_vector_svg = ET.tostring(root, encoding="utf-8", xml_declaration=False)
    svg_url = save_asset_cb("vector_base.svg", clean_vector_svg)

    objects.append({
        "type": "image",
        "version": "5.3.0",
        "originX": "center",
        "originY": "center",
        "left": round(w / 2.0, 1),
        "top": round(h / 2.0, 1),
        "width": w,
        "height": h,
        "scaleX": 1.0,
        "scaleY": 1.0,
        "crossOrigin": "anonymous",
        "src": svg_url,
        "opacity": 1,
        "selectable": True,
        "evented": True,
        "isVector": True,
        "isBackgroundArt": True,
        "layerName": "Vector Artwork & Background",
    })

    for idx, (txt_val, tx, ty, fs, fill, ff) in enumerate(extracted_texts):
        objects.append(
            _make_textbox(
                txt_val,
                f"Text Layer {idx + 1}",
                tx,
                ty,
                max(120.0, w * 0.65),
                ff,
                fs,
                fill,
            )
        )

    return {
        "version": "5.3.0",
        "width": w,
        "height": h,
        "background": default_bg,
        "objects": objects,
    }, extracted_texts


def build_editable_design_json_for_template(tpl, include_photo_frame=False):
    """
    Construct a multi-layered, editable Fabric.js 5.3.0 Design JSON payload using
    category-specific fields (Wedding, Birthday, Engagement, Baby Shower, Business, etc.),
    never hardcoding Wedding-only fields onto non-wedding categories.
    """
    bg_field = tpl.preview_image or tpl.thumbnail_image
    sampled = _sample_center_brightness(bg_field) if bg_field else None
    img_url = bg_field.url if bg_field else ""

    raw_w = int(tpl.canvas_width or 500)
    raw_h = int(tpl.canvas_height or 700)
    img_w = raw_w
    img_h = raw_h

    if sampled:
        lum, (nat_w, nat_h) = sampled
        img_w, img_h = nat_w, nat_h
        canvas_w, canvas_h = _resolve_canvas_dims(tpl, nat_w, nat_h)
    else:
        lum = _hex_brightness(tpl.theme_color)
        canvas_w, canvas_h = raw_w, raw_h

    has_bg_art = bool(img_url)
    is_light_bg = lum >= 135
    # Clean WHITE workspace background whenever an uploaded invitation image sits on the canvas;
    # keep dark/colored ink contrast accurate to the image center brightness (never white text on light cream).
    bg_hex = "#ffffff" if has_bg_art else (tpl.theme_color or ("#faf3e6" if is_light_bg else "#4a0e17"))
    head_color = "#581c1c" if is_light_bg else "#fff8eb"
    accent_text_color = "#854d0e" if is_light_bg else (tpl.accent_color or "#f3d28f")
    if is_light_bg:
        body_color = (
            tpl.text_color
            if (tpl.text_color and _hex_brightness(tpl.text_color) < 120)
            else "#3c2a1e"
        )
    else:
        body_color = (
            tpl.text_color
            if (tpl.text_color and _hex_brightness(tpl.text_color) >= 145)
            else "#fdf2dc"
        )
    divider_color = "#b4832c" if is_light_bg else (tpl.accent_color or "#e5be73")

    head_font = tpl.heading_font or "Playfair Display"
    script_font = tpl.script_font or "Great Vibes"
    body_font = tpl.font_family or "DM Sans"

    cat_slug = tpl.category.slug if tpl.category_id and tpl.category else "wedding"
    copy = _category_copy_defaults(cat_slug, tpl.title, tpl.subtitle)
    defs = tpl.default_data if isinstance(tpl.default_data, dict) else {}

    heading = defs.get("heading") or copy["heading"]
    top_blessing = defs.get("top_blessing") or copy["top_blessing"]
    intro = defs.get("intro") or copy["intro"]
    raw_host = defs.get("host_names")
    host_names = copy["host_names"] if (not raw_host or raw_host.strip() == (tpl.title or "").strip()) else raw_host

    supports_split = bool(copy.get("supports_couple_split"))
    groom_name = defs.get("groom_name")
    bride_name = defs.get("bride_name")
    if supports_split and not (groom_name and bride_name):
        g_split, b_split = _split_couple_names(host_names)
        groom_name = groom_name or g_split
        bride_name = bride_name or b_split

    invite_line = defs.get("invite_line") or copy["invite_line"]
    event_date = defs.get("event_date") or copy["event_date"]
    event_time = defs.get("event_time") or copy.get("event_time", "7:00 PM Onwards")
    venue = defs.get("venue") or copy["venue"]
    rsvp_text = defs.get("rsvp_text") or copy["rsvp_text"]
    photo_label = copy.get("photo_label") or "Photo"

    cx = canvas_w / 2.0
    scale_base = min(canvas_w / 500.0, canvas_h / 700.0)
    safe_box_w = canvas_w * (0.56 if has_bg_art else 0.78)

    objects = []

    if has_bg_art:
        contain_scale = min(canvas_w / max(1, img_w), canvas_h / max(1, img_h))
        objects.append({
            "type": "image",
            "version": "5.3.0",
            "originX": "center",
            "originY": "center",
            "left": round(cx, 1),
            "top": round(canvas_h / 2.0, 1),
            "width": img_w,
            "height": img_h,
            "scaleX": round(contain_scale, 4),
            "scaleY": round(contain_scale, 4),
            "crossOrigin": "anonymous",
            "src": img_url,
            "opacity": 1,
            "selectable": False,
            "evented": False,
            "locked": True,
            "isBackgroundArt": True,
            "isFlattenedOriginal": True,
            "layerName": "Original Invitation Image",
        })
    else:
        objects.append({
            "type": "rect",
            "version": "5.3.0",
            "originX": "center",
            "originY": "center",
            "left": round(cx, 1),
            "top": round(canvas_h / 2.0, 1),
            "width": round(canvas_w - 36 * scale_base, 1),
            "height": round(canvas_h - 36 * scale_base, 1),
            "fill": "transparent",
            "stroke": divider_color,
            "strokeWidth": max(1.5, round(2 * scale_base, 1)),
            "selectable": True,
            "evented": True,
            "isBorderFrame": True,
            "layerName": "Outer Border Frame",
        })

    y_start = 0.255 if has_bg_art else 0.14
    y_span = 0.50 if has_bg_art else 0.72

    def _y(frac):
        return canvas_h * (y_start + frac * y_span)

    intro_label = "Age / Subtitle" if cat_slug == "birthday" else ("Milestone" if cat_slug == "anniversary" else "Family / Host Names")
    honoree_label = {
        "birthday": "Birthday Person Name",
        "business-invitation": "Event / Company Title",
        "housewarming": "Host / Family Name",
        "festival": "Celebration Title",
    }.get(cat_slug, "Honoree / Host Names")

    if not has_bg_art:
        objects.append({
            "type": "rect",
            "version": "5.3.0",
            "originX": "center",
            "originY": "center",
            "left": round(cx, 1),
            "top": round(_y(0.0), 1),
            "width": round(canvas_w * 0.20, 1),
            "height": max(1.5, round(2 * scale_base, 1)),
            "fill": divider_color,
            "selectable": True,
            "evented": True,
            "isDecorativeElement": True,
            "layerName": "Gold Divider Top",
        })

    objects.extend([
        _make_textbox(
            top_blessing,
            "Top Blessing",
            cx,
            _y(0.06),
            safe_box_w,
            body_font,
            max(10, 10.5 * scale_base),
            accent_text_color,
            fontWeight="700",
            charSpacing=160,
            layerRole="top_blessing",
        ),
        _make_textbox(
            heading,
            "Invitation Heading",
            cx,
            _y(0.13),
            safe_box_w,
            script_font if script_font else "Great Vibes",
            max(16, 22 * scale_base),
            accent_text_color,
            fontWeight="400",
            layerRole="invitation_heading",
        ),
        _make_textbox(
            intro,
            intro_label,
            cx,
            _y(0.20),
            safe_box_w,
            body_font,
            max(9.5, 9.5 * scale_base),
            body_color,
            fontWeight="600",
            charSpacing=140,
            opacity=0.9,
            layerRole="family_names",
        ),
    ])

    if supports_split and groom_name and bride_name:
        objects.extend([
            _make_textbox(
                groom_name,
                "Groom Name" if cat_slug == "wedding" else "Partner 1 Name",
                cx,
                _y(0.29),
                safe_box_w,
                head_font,
                max(22, 29 * scale_base),
                head_color,
                fontWeight="700",
                lineHeight=1.08,
                layerRole="groom_name",
            ),
            _make_textbox(
                "&",
                "Ampersand",
                cx,
                _y(0.365),
                safe_box_w * 0.3,
                script_font or "Great Vibes",
                max(16, 20 * scale_base),
                accent_text_color,
                fontWeight="400",
                layerRole="ampersand",
            ),
            _make_textbox(
                bride_name,
                "Bride Name" if cat_slug == "wedding" else "Partner 2 Name",
                cx,
                _y(0.44),
                safe_box_w,
                head_font,
                max(22, 29 * scale_base),
                head_color,
                fontWeight="700",
                lineHeight=1.08,
                layerRole="bride_name",
            ),
        ])
    else:
        objects.append(
            _make_textbox(
                host_names,
                honoree_label,
                cx,
                _y(0.36),
                safe_box_w,
                head_font,
                max(22, 30 * scale_base),
                head_color,
                fontWeight="700",
                lineHeight=1.12,
                layerRole="host_names",
            )
        )

    if not has_bg_art:
        objects.append({
            "type": "rect",
            "version": "5.3.0",
            "originX": "center",
            "originY": "center",
            "left": round(cx, 1),
            "top": round(_y(0.53), 1),
            "width": round(canvas_w * 0.16, 1),
            "height": max(1.5, round(2 * scale_base, 1)),
            "fill": divider_color,
            "selectable": True,
            "evented": True,
            "isDecorativeElement": True,
            "layerName": "Gold Divider Center",
        })
    objects.extend([
        _make_textbox(
            invite_line,
            "Invitation Message",
            cx,
            _y(0.62),
            safe_box_w,
            "Cormorant Garamond",
            max(13, 15 * scale_base),
            body_color,
            fontStyle="italic",
            fontWeight="600",
            lineHeight=1.25,
            layerRole="invitation_message",
        ),
        _make_textbox(
            event_date,
            "Event Date" if cat_slug != "wedding" else "Wedding Date",
            cx,
            _y(0.73),
            safe_box_w,
            body_font,
            max(11, 12 * scale_base),
            accent_text_color,
            fontWeight="700",
            charSpacing=80,
            layerRole="wedding_date",
        ),
        _make_textbox(
            event_time,
            "Event Time" if cat_slug != "wedding" else "Wedding Time",
            cx,
            _y(0.80),
            safe_box_w,
            body_font,
            max(10.5, 11 * scale_base),
            body_color,
            fontWeight="600",
            layerRole="wedding_time",
        ),
        _make_textbox(
            venue,
            "Venue",
            cx,
            _y(0.88),
            safe_box_w,
            body_font,
            max(10, 10.5 * scale_base),
            body_color,
            fontWeight="500",
            lineHeight=1.28,
            layerRole="venue",
        ),
        _make_textbox(
            rsvp_text,
            "RSVP / Contact",
            cx,
            _y(0.97),
            safe_box_w,
            body_font,
            max(9.5, 9.5 * scale_base),
            accent_text_color,
            fontWeight="600",
            charSpacing=110,
            opacity=0.92,
            layerRole="rsvp_footer",
        ),
    ])

    if include_photo_frame and not has_bg_art:
        frame_sz = max(72, round(min(canvas_w, canvas_h) * 0.16))
        objects.append(
            _make_photo_frame_placeholder(
                cx,
                canvas_h * 0.16,
                frame_sz,
                divider_color,
                label_text=photo_label,
                shape="circle",
            )
        )

    copy_out = dict(copy)
    copy_out["template_mode"] = "editable"
    if has_bg_art:
        copy_out["original_flattened_url"] = img_url
    return {
        "version": "5.3.0",
        "width": int(canvas_w),
        "height": int(canvas_h),
        "background": bg_hex,
        "objects": objects,
    }, copy_out


def validate_template_composition(tpl):
    """
    Validate an uploaded/generated template before publishing.
    Returns {passed: bool, errors: list[str], warnings: list[str], metrics: dict}.
    """
    errors = []
    warnings = []
    cw = int(tpl.canvas_width or 0)
    ch = int(tpl.canvas_height or 0)
    if cw < 120 or cw > 4000 or ch < 120 or ch > 4000:
        errors.append(f"Invalid canvas dimensions: {cw}x{ch}.")

    missing_assets = tpl.missing_asset_paths()
    if missing_assets:
        errors.append(f"Missing {len(missing_assets)} referenced asset file(s): {', '.join(missing_assets[:3])}")

    if not tpl.has_valid_design_json():
        errors.append("Template has no valid editable Design JSON or defaults.")

    cjson = tpl.canvas_json if isinstance(tpl.canvas_json, dict) else {}
    objs = cjson.get("objects") if isinstance(cjson.get("objects"), list) else []
    if not objs and isinstance(cjson.get("pages"), list) and cjson["pages"]:
        first = cjson["pages"][0]
        if isinstance(first, dict):
            objs = first.get("objects") or (first.get("canvas_json") or {}).get("objects") or []

    text_objs = [o for o in objs if isinstance(o, dict) and str(o.get("type", "")).lower() in {"textbox", "i-text", "text"}]
    img_objs = [o for o in objs if isinstance(o, dict) and (o.get("type") == "image" or o.get("isFrame"))]

    bg = cjson.get("background") or tpl.theme_color
    if not bg:
        warnings.append("No explicit background color set; using safe ivory default.")

    if tpl.get_template_mode() != "flattened" and len(text_objs) == 0 and tpl.has_editable_design_json():
        warnings.append("No text layers detected in this composition. Add or verify text layers in Builder.")

    # Check for duplicate overlapping identical text layers or duplicate OCR region IDs
    seen_texts = set()
    seen_ocr_ids = set()
    for t in text_objs:
        ocr_rid = t.get("ocrRegionId")
        if ocr_rid:
            if ocr_rid in seen_ocr_ids:
                warnings.append(f"Duplicate OCR text layer detected for region '{ocr_rid}'.")
            seen_ocr_ids.add(ocr_rid)
        sig = (str(t.get("text") or "").strip(), round(float(t.get("left", 0) or 0), 0), round(float(t.get("top", 0) or 0), 0))
        if sig in seen_texts and sig[0]:
            warnings.append(f"Duplicate overlapping text layer detected: '{sig[0][:28]}'.")
        seen_texts.add(sig)

    if errors:
        editability_status = "Failed Processing"
    elif len(text_objs) == 0 or any("Duplicate" in w for w in warnings):
        editability_status = "Requires Manual Review"
    elif warnings:
        editability_status = "Partially Editable"
    else:
        editability_status = "Fully Editable"

    return {
        "passed": len(errors) == 0,
        "editability_status": editability_status,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "total_layers": len(objs),
            "text_layers": len(text_objs),
            "image_or_frame_layers": len(img_objs),
            "canvas_width": cw,
            "canvas_height": ch,
        },
    }


def reprocess_template_design_json(tpl, save_asset_cb=None, force_reocr=False):
    """
    Idempotently convert or repair an InvitationTemplate's canvas_json without creating duplicate layers
    or altering the original uploaded preview_image.
    """
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    if save_asset_cb is None:
        def save_asset_cb(fname, rb):
            rel = f"templates/assets/{tpl.slug}/{fname}"
            if default_storage.exists(rel):
                default_storage.delete(rel)
            return default_storage.url(default_storage.save(rel, ContentFile(rb)))

    defs = dict(tpl.default_data) if isinstance(tpl.default_data, dict) else {}
    existing_cjson = tpl.canvas_json if isinstance(tpl.canvas_json, dict) else {}
    existing_objects = existing_cjson.get("objects") if isinstance(existing_cjson.get("objects"), list) else []
    single_image = is_single_image_canvas(existing_cjson)

    if not force_reocr and tpl.has_editable_design_json() and not single_image:
        cjson_copy = dict(existing_cjson)
        if isinstance(cjson_copy.get("objects"), list):
            cjson_copy["objects"] = deduplicate_canvas_objects(existing_objects)
        tpl.canvas_json = cjson_copy
        return "deduplicated"

    if tpl.preview_image:
        raw_prev, nat_w, nat_h = _read_image_bytes_and_dims(tpl.preview_image)
        if raw_prev and nat_w and nat_h:
            cw_t, ch_t = _resolve_canvas_dims(tpl, nat_w, nat_h)
            cat_s = tpl.category.slug if tpl.category_id and tpl.category else "other"

            cached_ocr = defs.get("ocr_regions") if (not force_reocr and isinstance(defs.get("ocr_regions"), list) and defs.get("ocr_regions")) else None
            if cached_ocr:
                ocr_res = {
                    "ocr_available": True,
                    "image_width": nat_w,
                    "image_height": nat_h,
                    "canvas_width": cw_t,
                    "canvas_height": ch_t,
                    "regions": cached_ocr,
                }
            else:
                ocr_res = detect_image_text_regions(raw_prev, target_width=cw_t, target_height=ch_t, category_slug=cat_s)

            conv_json, copy_defs = build_raster_template_design_json(
                tpl,
                raw_prev,
                tpl.preview_image.url,
                nat_w,
                nat_h,
                save_asset_cb,
                ocr_res=ocr_res,
                existing_canvas_json=existing_cjson,
            )
            tpl.canvas_json = conv_json
            tpl.canvas_width = conv_json.get("width", cw_t)
            tpl.canvas_height = conv_json.get("height", ch_t)
            defs.update(copy_defs)
            validation = validate_template_composition(tpl)
            processing_status = (
                "Processing Failed" if not validation["passed"]
                else ("Manual Review Required" if copy_defs.get("manual_review_required") else "Ready to Edit")
            )
            stages = ["Uploaded", "OCR Processing"]
            if copy_defs.get("detected_text_count"):
                stages.append("Background Reconstruction")
            stages.extend(["Editable Layers Generated", processing_status])
            defs["processing_report"] = {
                "file_type": os.path.splitext(tpl.preview_image.name)[1].lstrip(".").lower(),
                "processing_mode": copy_defs.get("processing_mode", "category_layered"),
                "processing_status": processing_status,
                "manual_review_required": bool(copy_defs.get("manual_review_required")),
                "manual_review_reason": copy_defs.get("manual_review_reason", ""),
                "ocr_available": bool(copy_defs.get("ocr_available")),
                "ocr_error": copy_defs.get("ocr_error", ""),
                "detected_text_count": int(copy_defs.get("detected_text_count") or 0),
                "detected_visual_count": int(copy_defs.get("detected_visual_count") or 0),
                "editable_text_layer_count": validation["metrics"].get("text_layers", 0),
                "needs_review_count": max(
                    len(copy_defs.get("review_items") or []),
                    int(bool(copy_defs.get("manual_review_required"))),
                ),
                "review_items": copy_defs.get("review_items") or [],
                "validation": validation,
                "stages": stages,
            }
            tpl.default_data = defs
            return copy_defs.get("processing_mode", "category_layered")

    if tpl.has_editable_design_json() and not tpl.preview_image:
        cjson_copy = dict(existing_cjson)
        if isinstance(cjson_copy.get("objects"), list):
            cjson_copy["objects"] = deduplicate_canvas_objects(existing_objects)
        tpl.canvas_json = cjson_copy
        return "deduplicated"

    reconstructed_json, copy_defaults = build_editable_design_json_for_template(tpl)
    tpl.canvas_json = reconstructed_json
    tpl.canvas_width = reconstructed_json.get("width", tpl.canvas_width)
    tpl.canvas_height = reconstructed_json.get("height", tpl.canvas_height)
    if not defs:
        tpl.default_data = copy_defaults
    else:
        for k, v in copy_defaults.items():
            if k in {"template_mode", "original_flattened_url", "ocr_regions"}:
                defs[k] = v
            else:
                defs.setdefault(k, v)
        tpl.default_data = defs
    return "category_layered"
