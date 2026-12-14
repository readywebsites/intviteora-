import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFilter, ImageOps

OCR_DISCLAIMER = (
    "OCR detects printed text regions automatically as a starting point. "
    "Decorative calligraphy, overlapping graphics, and photos may need manual selection or adjustment."
)

_WINRT_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]

$imgPath = $env:INVITEORA_OCR_PATH
if (-not $imgPath -or -not (Test-Path -LiteralPath $imgPath)) {
    Write-Output '{"ocr_available":false,"regions":[],"error":"Image file not found"}'
    exit 0
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    Write-Output '{"ocr_available":false,"regions":[],"error":"Windows OCR language pack not available"}'
    exit 0
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $lines = @()
    foreach ($l in $res.Lines) {
        if (-not $l.Words -or $l.Words.Count -eq 0) { continue }
        $minX = ($l.Words | ForEach-Object { $_.BoundingRect.X } | Measure-Object -Minimum).Minimum
        $minY = ($l.Words | ForEach-Object { $_.BoundingRect.Y } | Measure-Object -Minimum).Minimum
        $maxX = ($l.Words | ForEach-Object { $_.BoundingRect.X + $_.BoundingRect.Width } | Measure-Object -Maximum).Maximum
        $maxY = ($l.Words | ForEach-Object { $_.BoundingRect.Y + $_.BoundingRect.Height } | Measure-Object -Maximum).Maximum
        $lines += [PSCustomObject]@{
            text = $l.Text
            x = [math]::Round($minX, 1)
            y = [math]::Round($minY, 1)
            width = [math]::Round([math]::Max(4, $maxX - $minX), 1)
            height = [math]::Round([math]::Max(4, $maxY - $minY), 1)
        }
    }
    $out = [PSCustomObject]@{
        ocr_available = $true
        image_width = [int]$decoder.PixelWidth
        image_height = [int]$decoder.PixelHeight
        regions = $lines
    }
    $out | ConvertTo-Json -Depth 4 -Compress
} finally {
    if ($stream) { $stream.Dispose() }
}
"""


def _open_rgb_image(image_source):
    """Open an image from filesystem path, bytes, or PIL.Image as an EXIF-corrected RGB Image."""
    if isinstance(image_source, Image.Image):
        return ImageOps.exif_transpose(image_source).convert("RGB")
    if isinstance(image_source, (bytes, bytearray)):
        im = Image.open(io.BytesIO(image_source))
        return ImageOps.exif_transpose(im).convert("RGB")
    with Image.open(image_source) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def _rgb_to_hex(rgb):
    r, g, b = [max(0, min(255, int(round(c)))) for c in rgb[:3]]
    return f"#{r:02x}{g:02x}{b:02x}"


def _in_any_box(x, y, boxes):
    for bx0, by0, bx1, by1 in boxes:
        if bx0 <= x < bx1 and by0 <= y < by1:
            return True
    return False


def _sample_region_colors(rgb_img, x, y, w, h, exclude_boxes=None):
    """Sample surrounding background color and dominant contrasting foreground text color."""
    img_w, img_h = rgb_img.size
    x0 = max(0, int(round(x)))
    y0 = max(0, int(round(y)))
    x1 = min(img_w, max(x0 + 1, int(round(x + w))))
    y1 = min(img_h, max(y0 + 1, int(round(y + h))))
    other_boxes = [
        b for b in (exclude_boxes or [])
        if not (b[0] == x0 and b[1] == y0 and b[2] == x1 and b[3] == y1)
    ]

    pad = max(4, min(12, int(round(h * 0.28))))
    px0 = max(0, x0 - pad)
    py0 = max(0, y0 - pad)
    px1 = min(img_w, x1 + pad)
    py1 = min(img_h, y1 + pad)

    border_pixels = []
    # Top & bottom strips outside text bbox (excluding neighbor text boxes)
    for yy in list(range(py0, y0)) + list(range(y1, py1)):
        for xx in range(px0, px1, max(1, (px1 - px0) // 24)):
            if not _in_any_box(xx, yy, other_boxes):
                border_pixels.append(rgb_img.getpixel((xx, yy)))
    # Left & right strips outside text bbox
    for xx in list(range(px0, x0)) + list(range(x1, px1)):
        for yy in range(y0, y1, max(1, (y1 - y0) // 12)):
            if not _in_any_box(xx, yy, other_boxes):
                border_pixels.append(rgb_img.getpixel((xx, yy)))

    if border_pixels:
        bg_rgb = (
            statistics.median(p[0] for p in border_pixels),
            statistics.median(p[1] for p in border_pixels),
            statistics.median(p[2] for p in border_pixels),
        )
    else:
        bg_rgb = rgb_img.getpixel((max(0, x0 - 1), max(0, y0 - 1)))

    # Sample interior ink pixels (median of top contrasting band preserves true hue over JPEG ringing)
    inner = rgb_img.crop((x0, y0, x1, y1))
    if inner.width * inner.height > 12000:
        inner.thumbnail((120, 48), Image.Resampling.NEAREST)
    best_pixels = []
    for px in inner.getdata():
        dist = abs(px[0] - bg_rgb[0]) + abs(px[1] - bg_rgb[1]) + abs(px[2] - bg_rgb[2])
        if dist > 40:
            best_pixels.append((dist, px))

    if best_pixels:
        best_pixels.sort(key=lambda item: item[0], reverse=True)
        top_n = [p for _, p in best_pixels[: max(1, min(len(best_pixels), max(24, len(best_pixels) // 3)))]]
        fg_rgb = (
            statistics.median(p[0] for p in top_n),
            statistics.median(p[1] for p in top_n),
            statistics.median(p[2] for p in top_n),
        )
    else:
        lum = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
        fg_rgb = (44, 34, 27) if lum > 130 else (255, 248, 235)

    return _rgb_to_hex(bg_rgb), _rgb_to_hex(fg_rgb)


def _infer_universal_region_role(text, y_norm, category_slug=""):
    low = (text or "").strip().lower()
    if not low:
        return "Text Region"
    if (
        any(k in low for k in ("ganesh", "ganesha", "bismillah", "ik onkar", "||"))
        or (
            any(k in low for k in ("shri", "shree"))
            and not any(
                v in low
                for v in (
                    "vatika", "lawn", "palace", "nagar", "garden", "hall",
                    "hotel", "residency", "marg", "road", "banquet", "farmhouse",
                    "resort", "courtyard", "mandapam", "enclave", "colony",
                    "sector", "plaza", "tower", "avenue", "street",
                )
            )
        )
    ):
        return "Top Blessing"
    if any(k in low for k in ("@", "http", "www.", "rsvp", "phone", "tel", "contact", "+91")) or re.search(r"\b\d{10}\b", low):
        return "Contact / RSVP"
    if category_slug == "birthday" and re.search(r"\b(\d{1,2}(st|nd|rd|th)?|turning\s+\d+|age\s*\d+)\b", low):
        return "Age Milestone"
    if any(k in low for k in (
        "invitation", "wedding", "birthday", "happy birthday", "baby shower",
        "engagement", "anniversary", "save the date", "griha pravesh",
        "housewarming", "grand opening", "haldi", "mehndi", "sangeet", "reception", "nikah",
        "diwali", "holi", "eid", "christmas",
    )):
        return "Invitation Heading"
    if any(k in low for k in ("son of", "daughter of", "mr.", "mrs.", "families", "family", "parents", "hosted by", "cordially hosted")):
        return "Family / Host Names"
    if re.search(r"\b(\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|monday|tuesday|wednesday|thursday|friday|saturday|sunday|202\d)\b", low):
        return "Event Date"
    if re.search(r"\b(\d{1,2}[:.]\d{2}\s*(am|pm)?|onwards|muhurat)\b", low) or low == "time":
        return "Event Time"
    if any(k in low for k in ("lawn", "palace", "hotel", "garden", "resort", "mandapam", "courtyard", "nagar", "road", "venue", "pradesh", "jaipur", "varanasi", "mumbai", "delhi", "street", "avenue", "hall", "ballroom")):
        return "Venue"
    if any(k in low for k in ("cordially", "blessings", "presence", "celebration", "invite", "special day", "join us", "honour", "pleasure")):
        return "Invitation Message"
    if y_norm < 0.22:
        return "Invitation Heading"
    if 0.30 <= y_norm <= 0.56 and len(low.split()) <= 3:
        return "Honoree / Couple Name"
    return "Text Region"


def _score_ocr_region(text, rx, rw, rh, img_w):
    """Return (confidence: float, needs_review: bool, text_align: str, font_hint: str)."""
    clean = (text or "").strip()
    alnum = sum(1 for c in clean if c.isalnum())
    ratio = alnum / max(1, len(clean))
    conf = 0.88
    if len(clean) <= 2:
        conf -= 0.28
    elif len(clean) <= 4 and not clean.isdigit():
        conf -= 0.12
    if ratio < 0.65:
        conf -= 0.22
    if rh < 11:
        conf -= 0.15
    if re.search(r"[^a-zA-Z0-9\s.,:&'\"()\-/+|]", clean):
        conf -= 0.08
    conf = round(max(0.25, min(0.98, conf)), 2)
    needs_review = conf < 0.72

    cx_norm = (rx + rw / 2.0) / max(1.0, float(img_w))
    if rx < img_w * 0.14 and cx_norm < 0.30:
        align = "left"
    elif (rx + rw) > img_w * 0.86 and cx_norm > 0.70:
        align = "right"
    else:
        align = "center"

    if rh >= 32:
        font_hint = "Playfair Display"
    elif clean.isupper() and rh <= 18:
        font_hint = "DM Sans"
    else:
        font_hint = "DM Sans"
    return conf, needs_review, align, font_hint


def _run_winrt_ocr_on_path(image_path):
    if os.name != "nt":
        return {"ocr_available": False, "regions": [], "error": "Windows OCR is only available on Windows."}
    env = os.environ.copy()
    env["INVITEORA_OCR_PATH"] = os.path.abspath(image_path)
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _WINRT_OCR_SCRIPT],
            env=env,
            capture_output=True,
            text=True,
            timeout=18,
            check=False,
        )
    except Exception as exc:
        return {"ocr_available": False, "regions": [], "error": str(exc)}

    stdout = (proc.stdout or "").strip()
    if not stdout:
        return {
            "ocr_available": False,
            "regions": [],
            "error": (proc.stderr or "OCR returned no output.").strip()[:300],
        }
    try:
        last_line = stdout.splitlines()[-1].strip()
        data = json.loads(last_line)
        if not isinstance(data, dict):
            return {"ocr_available": False, "regions": [], "error": "Unexpected OCR output."}
        return data
    except Exception as exc:
        return {"ocr_available": False, "regions": [], "error": f"OCR parse failed: {exc}"}


def _run_tesseract_ocr_on_path(image_path):
    executable = shutil.which(os.environ.get("INVITEORA_TESSERACT_CMD", "tesseract"))
    if not executable:
        return {"ocr_available": False, "regions": [], "error": "Tesseract OCR is not installed or not on PATH."}

    try:
        proc = subprocess.run(
            [
                executable,
                image_path,
                "stdout",
                "-l",
                os.environ.get("INVITEORA_TESSERACT_LANG", "eng"),
                "tsv",
            ],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
    except Exception as exc:
        return {"ocr_available": False, "regions": [], "error": f"Tesseract OCR failed: {exc}"}

    if proc.returncode != 0:
        return {
            "ocr_available": False,
            "regions": [],
            "error": (proc.stderr or "Tesseract OCR returned an error.").strip()[:300],
        }

    lines = {}
    try:
        for row in csv.DictReader((proc.stdout or "").splitlines(), delimiter="\t"):
            text = str(row.get("text") or "").strip()
            confidence = float(row.get("conf") or -1)
            if not text or confidence < 0:
                continue
            key = tuple(row.get(name, "") for name in ("page_num", "block_num", "par_num", "line_num"))
            left = int(row.get("left") or 0)
            top = int(row.get("top") or 0)
            right = left + int(row.get("width") or 0)
            bottom = top + int(row.get("height") or 0)
            line = lines.setdefault(key, {"words": [], "left": left, "top": top, "right": right, "bottom": bottom})
            line["words"].append(text)
            line["left"] = min(line["left"], left)
            line["top"] = min(line["top"], top)
            line["right"] = max(line["right"], right)
            line["bottom"] = max(line["bottom"], bottom)
    except (TypeError, ValueError, csv.Error) as exc:
        return {"ocr_available": False, "regions": [], "error": f"Tesseract OCR output could not be parsed: {exc}"}

    regions = [
        {
            "text": " ".join(line["words"]),
            "x": line["left"],
            "y": line["top"],
            "width": max(1, line["right"] - line["left"]),
            "height": max(1, line["bottom"] - line["top"]),
        }
        for line in lines.values()
        if line["words"]
    ]
    return {"ocr_available": True, "regions": regions, "engine": "tesseract"}


def detect_image_text_regions(image_source, target_width=None, target_height=None, category_slug=""):
    """
    Detect text regions on a flattened JPG/PNG image using native Windows OCR or Tesseract,
    sampling local background & foreground colors and scaling coordinates to target canvas size.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size

    tmp_path = None
    try:
        if isinstance(image_source, str) and os.path.isfile(image_source):
            # Save EXIF-normalized RGB PNG if needed, or pass path when dimensions match
            with Image.open(image_source) as raw_im:
                raw_size = raw_im.size
            if raw_size == (nat_w, nat_h):
                ocr_path = image_source
            else:
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tmp_path = tf.name
                rgb_img.save(tmp_path, format="PNG")
                ocr_path = tmp_path
        else:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                tmp_path = tf.name
            rgb_img.save(tmp_path, format="PNG")
            ocr_path = tmp_path

        if os.name == "nt":
            raw_ocr = _run_winrt_ocr_on_path(ocr_path)
            if not raw_ocr.get("ocr_available") or not raw_ocr.get("regions"):
                fallback_ocr = _run_tesseract_ocr_on_path(ocr_path)
                if fallback_ocr.get("ocr_available") and fallback_ocr.get("regions"):
                    raw_ocr = fallback_ocr
                elif not raw_ocr.get("ocr_available"):
                    winrt_error = str(raw_ocr.get("error") or "").strip()
                    tesseract_error = str(fallback_ocr.get("error") or "").strip()
                    raw_ocr["error"] = "; ".join(filter(None, (winrt_error, tesseract_error)))
        else:
            raw_ocr = _run_tesseract_ocr_on_path(ocr_path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    out_w = int(target_width or nat_w or 500)
    out_h = int(target_height or nat_h or 700)
    sx = out_w / max(1.0, float(nat_w))
    sy = out_h / max(1.0, float(nat_h))

    raw_items = []
    raw_boxes = []
    for item in raw_ocr.get("regions") or []:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        alnum_count = sum(1 for c in text if c.isalnum())
        if alnum_count < 2 and text not in {"&", "+"} and not text.isdigit():
            continue
        if len(text) >= 4 and (alnum_count / len(text)) < 0.35:
            continue
        rx = float(item.get("x") or 0)
        ry = float(item.get("y") or 0)
        rw = max(8.0, float(item.get("width") or 20))
        rh = max(8.0, float(item.get("height") or 12))
        raw_items.append((text, rx, ry, rw, rh))
        raw_boxes.append((
            max(0, int(round(rx)) - 2),
            max(0, int(round(ry)) - 2),
            min(nat_w, int(round(rx + rw)) + 2),
            min(nat_h, int(round(ry + rh)) + 2),
        ))

    regions = []
    seen_ids = set()
    for idx, (text, rx, ry, rw, rh) in enumerate(raw_items):
        bg_hex, fg_hex = _sample_region_colors(rgb_img, rx, ry, rw, rh, exclude_boxes=raw_boxes)
        scaled_h = rh * sy
        est_font_size = max(9.0, round(scaled_h * 0.84, 1))
        role = _infer_universal_region_role(text, (ry + rh / 2.0) / max(1.0, nat_h), category_slug=category_slug)
        conf, needs_review, align, font_hint = _score_ocr_region(text, rx, rw, rh, nat_w)
        sig = f"{round(rx / max(1.0, nat_w), 3)}:{round(ry / max(1.0, nat_h), 3)}:{text.lower()}"
        reg_id = "ocr_" + hashlib.sha1(sig.encode("utf-8")).hexdigest()[:10]
        if reg_id in seen_ids:
            reg_id = f"{reg_id}_{idx + 1}"
        seen_ids.add(reg_id)
        regions.append(
            {
                "id": reg_id,
                "text": text,
                "x": round(rx * sx, 1),
                "y": round(ry * sy, 1),
                "width": round(rw * sx, 1),
                "height": round(scaled_h, 1),
                "font_size": est_font_size,
                "bg_color": bg_hex,
                "text_color": fg_hex,
                "role": role,
                "confidence": conf,
                "needs_review": needs_review,
                "text_align": align,
                "font_family": font_hint,
            }
        )

    return {
        "ocr_available": bool(raw_ocr.get("ocr_available")),
        "image_width": nat_w,
        "image_height": nat_h,
        "canvas_width": out_w,
        "canvas_height": out_h,
        "regions": regions,
        "disclaimer": OCR_DISCLAIMER,
        "error": raw_ocr.get("error", "") if not raw_ocr.get("ocr_available") else "",
        "engine": raw_ocr.get("engine", "winrt" if os.name == "nt" else ""),
    }


def _to_image_coords(x, y, w, h, nat_w, nat_h, canvas_w=None, canvas_h=None):
    sx = nat_w / max(1.0, float(canvas_w or nat_w))
    sy = nat_h / max(1.0, float(canvas_h or nat_h))
    x0 = max(0, int(round(float(x) * sx)))
    y0 = max(0, int(round(float(y) * sy)))
    rw = max(4, int(round(float(w) * sx)))
    rh = max(4, int(round(float(h) * sy)))
    x1 = min(nat_w, x0 + rw)
    y1 = min(nat_h, y0 + rh)
    return x0, y0, max(x0 + 4, x1), max(y0 + 4, y1)


def _render_clean_cover_patch_pil(
    rgb_img,
    x,
    y,
    width,
    height,
    mode="inpaint",
    color=None,
    canvas_w=None,
    canvas_h=None,
    pad_px=None,
    exclude_boxes=None,
):
    nat_w, nat_h = rgb_img.size
    x0, y0, x1, y1 = _to_image_coords(x, y, width, height, nat_w, nat_h, canvas_w, canvas_h)
    box_h = max(4, y1 - y0)

    if pad_px is None:
        pad_x = max(5, min(16, int(round(box_h * 0.22))))
        pad_y = max(4, min(14, int(round(box_h * 0.18))))
    else:
        pad_x = int(pad_px)
        pad_y = int(pad_px)

    px0 = max(0, x0 - pad_x)
    py0 = max(0, y0 - pad_y)
    px1 = min(nat_w, x1 + pad_x)
    py1 = min(nat_h, y1 + pad_y)
    pw = max(4, px1 - px0)
    ph = max(4, py1 - py0)

    if mode == "solid":
        fill_hex = color
        if not fill_hex:
            fill_hex, _ = _sample_region_colors(rgb_img, x0, y0, x1 - x0, y1 - y0, exclude_boxes=exclude_boxes)
        patch = Image.new("RGBA", (pw, ph), fill_hex)
    else:
        # Edge-interpolated clean paper/gradient patch from perimeter pixels outside text,
        # excluding any neighbor OCR boxes and dark ink/ornament outliers so strokes never bleed across.
        patch = Image.new("RGBA", (pw, ph))
        pix = patch.load()
        other_boxes = [
            b for b in (exclude_boxes or [])
            if not (b[0] <= x0 + 2 and b[2] >= x1 - 2 and b[1] <= y0 + 2 and b[3] >= y1 - 2)
        ]

        def _sample_ring_pixel(sx, sy, fallback):
            for offset in (0, 2, 4):
                cx = max(0, min(nat_w - 1, sx))
                cy = max(0, min(nat_h - 1, sy))
                if not _in_any_box(cx, cy, other_boxes):
                    return rgb_img.getpixel((cx, cy))
                sy = sy - offset if sy < py0 else sy + offset
            return fallback

        raw_top = [rgb_img.getpixel((px0 + ix, max(0, py0 - 2))) for ix in range(pw)]
        raw_bot = [rgb_img.getpixel((px0 + ix, min(nat_h - 1, py1 + 1))) for ix in range(pw)]
        raw_left = [rgb_img.getpixel((max(0, px0 - 2), py0 + iy)) for iy in range(ph)]
        raw_right = [rgb_img.getpixel((min(nat_w - 1, px1 + 1), py0 + iy)) for iy in range(ph)]

        all_edge = [
            p for p in (raw_top + raw_bot + raw_left + raw_right)
        ]
        med_bg = (
            int(statistics.median(p[0] for p in all_edge)),
            int(statistics.median(p[1] for p in all_edge)),
            int(statistics.median(p[2] for p in all_edge)),
        )

        # Refine perimeter samples by skipping neighbor boxes
        if other_boxes:
            raw_top = [_sample_ring_pixel(px0 + ix, py0 - 2, med_bg) for ix in range(pw)]
            raw_bot = [_sample_ring_pixel(px0 + ix, py1 + 1, med_bg) for ix in range(pw)]
            raw_left = [_sample_ring_pixel(px0 - 2, py0 + iy, med_bg) for iy in range(ph)]
            raw_right = [_sample_ring_pixel(px1 + 1, py0 + iy, med_bg) for iy in range(ph)]

        def _clean_edge(seq):
            cleaned = []
            for p in seq:
                dist = abs(p[0] - med_bg[0]) + abs(p[1] - med_bg[1]) + abs(p[2] - med_bg[2])
                cleaned.append(med_bg if dist > 24 else p)
            return cleaned

        top_row = _clean_edge(raw_top)
        bot_row = _clean_edge(raw_bot)
        left_col = _clean_edge(raw_left)
        right_col = _clean_edge(raw_right)

        for iy in range(ph):
            ty = iy / max(1, ph - 1)
            lr = left_col[iy]
            rr = right_col[iy]
            for ix in range(pw):
                tx = ix / max(1, pw - 1)
                tb_r = top_row[ix][0] * (1.0 - ty) + bot_row[ix][0] * ty
                tb_g = top_row[ix][1] * (1.0 - ty) + bot_row[ix][1] * ty
                tb_b = top_row[ix][2] * (1.0 - ty) + bot_row[ix][2] * ty

                lr_r = lr[0] * (1.0 - tx) + rr[0] * tx
                lr_g = lr[1] * (1.0 - tx) + rr[1] * tx
                lr_b = lr[2] * (1.0 - tx) + rr[2] * tx

                r = int(round((tb_r + lr_r) * 0.5))
                g = int(round((tb_g + lr_g) * 0.5))
                b = int(round((tb_b + lr_b) * 0.5))
                pix[ix, iy] = (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)), 255)

        patch = patch.filter(ImageFilter.GaussianBlur(radius=1.0))
        # Feather only the outermost 1px rim so inner text pixels remain 100% opaque
        if pw > 10 and ph > 10:
            alpha = Image.new("L", (pw, ph), 255)
            adraw = ImageDraw.Draw(alpha)
            adraw.rectangle((0, 0, pw - 1, ph - 1), outline=185)
            patch.putalpha(alpha)

    return patch, px0, py0, pw, ph, nat_w, nat_h


def generate_clean_cover_patch(
    image_source,
    x,
    y,
    width,
    height,
    mode="inpaint",
    color=None,
    canvas_w=None,
    canvas_h=None,
    pad_px=None,
    return_bytes=False,
    exclude_boxes=None,
):
    """
    Create a non-destructive cover patch PNG data URL to cleanly hide baked-in text or objects
    by bilinearly interpolating surrounding background pixels (or solid fill), without altering
    the original template image file.
    """
    rgb_img = _open_rgb_image(image_source)
    patch, px0, py0, pw, ph, nat_w, nat_h = _render_clean_cover_patch_pil(
        rgb_img,
        x,
        y,
        width,
        height,
        mode=mode,
        color=color,
        canvas_w=canvas_w,
        canvas_h=canvas_h,
        pad_px=pad_px,
        exclude_boxes=exclude_boxes,
    )

    buf = io.BytesIO()
    patch.save(buf, format="PNG")
    png_bytes = buf.getvalue()
    data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    sx_out = float(canvas_w or nat_w) / max(1.0, float(nat_w))
    sy_out = float(canvas_h or nat_h) / max(1.0, float(nat_h))
    out = {
        "data_url": data_url,
        "x": round(px0 * sx_out, 1),
        "y": round(py0 * sy_out, 1),
        "width": round(pw * sx_out, 1),
        "height": round(ph * sy_out, 1),
        "nat_x": px0,
        "nat_y": py0,
        "nat_width": pw,
        "nat_height": ph,
    }
    if return_bytes:
        out["png_bytes"] = png_bytes
    return out


def create_clean_background_image(image_source, regions, canvas_w=None, canvas_h=None, pad_px=None):
    """
    Create a non-destructive PNG copy of image_source with all detected text regions visually removed
    via surrounding-pixel inpainting, while preserving all artwork, borders, florals, and illustrations.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size
    clean_img = rgb_img.copy().convert("RGBA")

    exclude_boxes = []
    for reg in (regions or []):
        if not isinstance(reg, dict):
            continue
        x0, y0, x1, y1 = _to_image_coords(
            reg.get("x", 0),
            reg.get("y", 0),
            reg.get("width", 10),
            reg.get("height", 10),
            nat_w,
            nat_h,
            canvas_w,
            canvas_h,
        )
        exclude_boxes.append((max(0, x0 - 2), max(0, y0 - 2), min(nat_w, x1 + 2), min(nat_h, y1 + 2)))

    for reg in (regions or []):
        if not isinstance(reg, dict):
            continue
        patch, px0, py0, _pw, _ph, _, _ = _render_clean_cover_patch_pil(
            rgb_img,
            reg.get("x", 0),
            reg.get("y", 0),
            reg.get("width", 10),
            reg.get("height", 10),
            mode="inpaint",
            canvas_w=canvas_w,
            canvas_h=canvas_h,
            pad_px=pad_px,
            exclude_boxes=exclude_boxes,
        )
        clean_img.paste(patch, (px0, py0), patch)

    buf = io.BytesIO()
    clean_img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def extract_image_region(
    image_source,
    x,
    y,
    width,
    height,
    shape="rect",
    canvas_w=None,
    canvas_h=None,
    include_cover_patch=True,
):
    """
    Crop a photo or decorative region from a flattened image into an independent RGBA PNG
    (with optional shape mask), and optionally generate a clean cover patch for its original location.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size
    x0, y0, x1, y1 = _to_image_coords(x, y, width, height, nat_w, nat_h, canvas_w, canvas_h)
    cw, ch = max(4, x1 - x0), max(4, y1 - y0)
    cropped = rgb_img.crop((x0, y0, x1, y1)).convert("RGBA")

    if shape in {"circle", "oval", "rounded", "arch"}:
        mask = Image.new("L", (cw, ch), 0)
        draw = ImageDraw.Draw(mask)
        if shape == "circle":
            side = min(cw, ch)
            ox = (cw - side) // 2
            oy = (ch - side) // 2
            draw.ellipse((ox, oy, ox + side - 1, oy + side - 1), fill=255)
        elif shape == "oval":
            draw.ellipse((0, 0, cw - 1, ch - 1), fill=255)
        elif shape == "rounded":
            rad = max(8, min(cw, ch) // 6)
            draw.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=rad, fill=255)
        elif shape == "arch":
            arch_h = int(ch * 0.5)
            draw.pieslice((0, 0, cw - 1, arch_h * 2), start=180, end=360, fill=255)
            draw.rectangle((0, arch_h, cw - 1, ch - 1), fill=255)
        cropped.putalpha(mask)

    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    extracted_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    sx_out = float(canvas_w or nat_w) / max(1.0, float(nat_w))
    sy_out = float(canvas_h or nat_h) / max(1.0, float(nat_h))

    cover = None
    if include_cover_patch:
        cover = generate_clean_cover_patch(
            rgb_img,
            x,
            y,
            width,
            height,
            mode="inpaint",
            canvas_w=canvas_w,
            canvas_h=canvas_h,
            pad_px=2,
        )

    return {
        "extracted_data_url": extracted_url,
        "x": round(x0 * sx_out, 1),
        "y": round(y0 * sy_out, 1),
        "width": round(cw * sx_out, 1),
        "height": round(ch * sy_out, 1),
        "cover_patch": cover,
    }


def sample_dominant_background_hex(image_source):
    """Estimate dominant paper/canvas RGB color safely (never defaulting to unwanted black)."""
    rgb_img = _open_rgb_image(image_source)
    small = rgb_img.copy()
    small.thumbnail((96, 96), Image.Resampling.BILINEAR)
    sw, sh = small.size
    samples = []
    # Sample interior & mid-margin pixels likely to represent card paper
    for yy in range(max(1, sh // 8), max(2, (7 * sh) // 8), max(1, sh // 24)):
        for xx in range(max(1, sw // 8), max(2, (7 * sw) // 8), max(1, sw // 24)):
            samples.append(small.getpixel((xx, yy)))
    if not samples:
        return "#fbf6ee"
    r = statistics.median(p[0] for p in samples)
    g = statistics.median(p[1] for p in samples)
    b = statistics.median(p[2] for p in samples)
    return _rgb_to_hex((r, g, b))


def _hex_to_rgb_tuple(hex_color):
    clean = str(hex_color or "#fbf6ee").strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return (251, 246, 238)
    try:
        return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
    except ValueError:
        return (251, 246, 238)


def detect_visual_regions(image_source, ocr_regions=None, canvas_w=None, canvas_h=None):
    """
    Detect distinct non-text visual regions (corner flowers, garlands, photo/portrait areas, ornaments)
    on a raster design using fast downscaled background-distance connected components.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size
    out_w = int(canvas_w or nat_w or 500)
    out_h = int(canvas_h or nat_h or 700)

    paper_hex = sample_dominant_background_hex(rgb_img)
    bg_rgb = _hex_to_rgb_tuple(paper_hex)

    # Downscale to fast analysis grid (~200px max side)
    grid_img = rgb_img.copy()
    grid_img.thumbnail((200, 200), Image.Resampling.BILINEAR)
    gw, gh = grid_img.size
    gx_scale = gw / max(1.0, float(out_w))
    gy_scale = gh / max(1.0, float(out_h))

    # Build foreground mask (pixels significantly different from paper_hex, outside OCR boxes)
    pix = grid_img.load()
    fg = [[False] * gw for _ in range(gh)]
    thresh = 52
    for y in range(gh):
        for x in range(gw):
            pr, pg, pb = pix[x, y]
            if abs(pr - bg_rgb[0]) + abs(pg - bg_rgb[1]) + abs(pb - bg_rgb[2]) > thresh:
                fg[y][x] = True

    # Clear OCR text boxes (with small padding) so text isn't misclassified as decor/photo
    for reg in (ocr_regions or []):
        rx0 = max(0, int((float(reg.get("x", 0)) - 6) * gx_scale))
        ry0 = max(0, int((float(reg.get("y", 0)) - 4) * gy_scale))
        rx1 = min(gw, int((float(reg.get("x", 0)) + float(reg.get("width", 0)) + 6) * gx_scale) + 1)
        ry1 = min(gh, int((float(reg.get("y", 0)) + float(reg.get("height", 0)) + 4) * gy_scale) + 1)
        for yy in range(ry0, ry1):
            for xx in range(rx0, rx1):
                fg[yy][xx] = False

    # Connected components via BFS (8-connected)
    visited = [[False] * gw for _ in range(gh)]
    raw_boxes = []
    min_pixels = max(28, int(gw * gh * 0.002))

    for sy in range(gh):
        for sx in range(gw):
            if not fg[sy][sx] or visited[sy][sx]:
                continue
            stack = [(sx, sy)]
            visited[sy][sx] = True
            bx0, by0, bx1, by1 = sx, sy, sx, sy
            count = 0
            while stack:
                cx, cy = stack.pop()
                count += 1
                if cx < bx0:
                    bx0 = cx
                if cy < by0:
                    by0 = cy
                if cx > bx1:
                    bx1 = cx
                if cy > by1:
                    by1 = cy
                for dy in (-1, 0, 1):
                    ny = cy + dy
                    if ny < 0 or ny >= gh:
                        continue
                    for dx in (-1, 0, 1):
                        nx = cx + dx
                        if nx < 0 or nx >= gw or visited[ny][nx] or not fg[ny][nx]:
                            continue
                        visited[ny][nx] = True
                        stack.append((nx, ny))
            if count >= min_pixels:
                bw = bx1 - bx0 + 1
                bh = by1 - by0 + 1
                # Skip thin border lines spanning almost full canvas width/height
                if (bw > gw * 0.85 and bh < gh * 0.06) or (bh > gh * 0.85 and bw < gw * 0.06):
                    continue
                if bw > gw * 0.88 and bh > gh * 0.88:
                    continue
                raw_boxes.append((bx0, by0, bx1 + 1, by1 + 1, count))

    # Map back to canvas coords and classify as decor vs photo/illustration
    sx_out = out_w / max(1.0, float(gw))
    sy_out = out_h / max(1.0, float(gh))
    visual_regions = []
    for idx, (bx0, by0, bx1, by1, px_count) in enumerate(sorted(raw_boxes, key=lambda b: b[4], reverse=True)[:10]):
        vx = round(bx0 * sx_out, 1)
        vy = round(by0 * sy_out, 1)
        vw = round((bx1 - bx0) * sx_out, 1)
        vh = round((by1 - by0) * sy_out, 1)
        area_frac = (vw * vh) / max(1.0, float(out_w * out_h))
        cx_n = (vx + vw / 2.0) / max(1.0, float(out_w))
        cy_n = (vy + vh / 2.0) / max(1.0, float(out_h))

        near_edge = cx_n < 0.28 or cx_n > 0.72 or cy_n < 0.22 or cy_n > 0.78
        if area_frac >= 0.075 and not (cy_n < 0.18 and vw > out_w * 0.6):
            kind = "photo"
            label = "Couple / Portrait Photo" if area_frac >= 0.09 else "Illustration / Photo"
        elif near_edge:
            kind = "decor"
            if cy_n < 0.25 and cx_n < 0.38:
                label = "Top-Left Floral / Decor"
            elif cy_n < 0.25 and cx_n > 0.62:
                label = "Top-Right Decor"
            elif cy_n > 0.72 and cx_n < 0.38:
                label = "Bottom-Left Decor"
            elif cy_n > 0.72 and cx_n > 0.62:
                label = "Bottom-Right Floral / Decor"
            elif cy_n < 0.25:
                label = "Top Garland / Header Decor"
            else:
                label = "Decorative Element"
        else:
            kind = "decor"
            label = "Center Ornament / Emblem"

        visual_regions.append({
            "id": f"vis_{idx + 1}",
            "kind": kind,
            "label": label,
            "x": vx,
            "y": vy,
            "width": vw,
            "height": vh,
        })

    return {
        "paper_bg_color": paper_hex,
        "visual_regions": visual_regions,
    }


def extract_transparent_visual_element(
    image_source,
    x,
    y,
    width,
    height,
    paper_bg_color=None,
    canvas_w=None,
    canvas_h=None,
):
    """
    Extract a detected decorative or photo visual region as a transparent-edge RGBA PNG
    (knocking out near-paper background pixels smoothly) plus a clean cover patch.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size
    x0, y0, x1, y1 = _to_image_coords(x, y, width, height, nat_w, nat_h, canvas_w, canvas_h)
    cw, ch = max(4, x1 - x0), max(4, y1 - y0)
    cropped = rgb_img.crop((x0, y0, x1, y1)).convert("RGBA")

    bg_rgb = _hex_to_rgb_tuple(paper_bg_color or sample_dominant_background_hex(rgb_img))
    c_pix = cropped.load()
    for py in range(ch):
        for px in range(cw):
            r, g, b, _ = c_pix[px, py]
            dist = abs(r - bg_rgb[0]) + abs(g - bg_rgb[1]) + abs(b - bg_rgb[2])
            if dist < 28:
                c_pix[px, py] = (r, g, b, 0)
            elif dist < 56:
                alpha = int(round(((dist - 28) / 28.0) * 255))
                c_pix[px, py] = (r, g, b, max(0, min(255, alpha)))

    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    png_bytes = buf.getvalue()
    data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    cover = generate_clean_cover_patch(
        rgb_img,
        x,
        y,
        width,
        height,
        mode="inpaint",
        canvas_w=canvas_w,
        canvas_h=canvas_h,
        pad_px=2,
        return_bytes=True,
    )

    sx_out = float(canvas_w or nat_w) / max(1.0, float(nat_w))
    sy_out = float(canvas_h or nat_h) / max(1.0, float(nat_h))
    return {
        "png_bytes": png_bytes,
        "data_url": data_url,
        "x": round(x0 * sx_out, 1),
        "y": round(y0 * sy_out, 1),
        "width": round(cw * sx_out, 1),
        "height": round(ch * sy_out, 1),
        "cover_patch": cover,
    }
