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

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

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


def _sample_region_colors(rgb_img, x, y, w, h, exclude_boxes=None, return_bg_mad=False):
    """Sample surrounding background color (excluding neighboring text) and dominant ink color."""
    img_w, img_h = rgb_img.size
    x0 = max(0, int(round(x)))
    y0 = max(0, int(round(y)))
    x1 = min(img_w, max(x0 + 1, int(round(x + w))))
    y1 = min(img_h, max(y0 + 1, int(round(y + h))))
    other_boxes = [
        b for b in (exclude_boxes or [])
        if not (b[0] <= x0 + 1 and b[2] >= x1 - 1 and b[1] <= y0 + 1 and b[3] >= y1 - 1)
    ]

    pad = max(4, min(14, int(round(h * 0.28))))
    px0 = max(0, x0 - pad)
    py0 = max(0, y0 - pad)
    px1 = min(img_w, x1 + pad)
    py1 = min(img_h, y1 + pad)

    pix = rgb_img.load()
    border_pixels = []
    # Top & bottom strips outside text bbox (searching slightly outward if blocked by neighbor box)
    for yy in list(range(py0, y0)) + list(range(y1, py1)):
        step_x = max(1, (px1 - px0) // 24)
        for xx in range(px0, px1, step_x):
            if not _in_any_box(xx, yy, other_boxes):
                border_pixels.append(pix[xx, yy])
            else:
                dy = -1 if yy < y0 else 1
                for extra in (4, 8, 12, 16):
                    ny = max(0, min(img_h - 1, yy + dy * extra))
                    if not _in_any_box(xx, ny, other_boxes):
                        border_pixels.append(pix[xx, ny])
                        break
    # Left & right strips outside text bbox
    for xx in list(range(px0, x0)) + list(range(x1, px1)):
        step_y = max(1, (y1 - y0) // 12)
        for yy in range(y0, y1, step_y):
            if not _in_any_box(xx, yy, other_boxes):
                border_pixels.append(pix[xx, yy])

    if border_pixels:
        bg_r = statistics.median(p[0] for p in border_pixels)
        bg_g = statistics.median(p[1] for p in border_pixels)
        bg_b = statistics.median(p[2] for p in border_pixels)
        bg_rgb = (bg_r, bg_g, bg_b)
        diffs = [abs(p[0] - bg_r) + abs(p[1] - bg_g) + abs(p[2] - bg_b) for p in border_pixels]
        bg_mad = statistics.median(diffs) if diffs else 4.0
    else:
        bg_rgb = pix[max(0, x0 - 1), max(0, y0 - 1)]
        bg_mad = 4.0

    # Sample interior ink pixels (median of top contrasting band preserves true hue over JPEG ringing)
    inner = rgb_img.crop((x0, y0, x1, y1))
    if inner.width * inner.height > 12000:
        inner.thumbnail((120, 48), Image.Resampling.NEAREST)
    best_pixels = []
    for px in inner.getdata():
        dist = abs(px[0] - bg_rgb[0]) + abs(px[1] - bg_rgb[1]) + abs(px[2] - bg_rgb[2])
        if dist > max(28, int(bg_mad * 2.0)):
            best_pixels.append((dist, px))

    if best_pixels:
        best_pixels.sort(key=lambda item: item[0], reverse=True)
        # Keep only top stroke-core pixels so thin/anti-aliased text doesn't dilute into edge halos.
        top_count = min(len(best_pixels), max(6, len(best_pixels) // 8))
        top_n = [p for _, p in best_pixels[:top_count]]
        fg_rgb = (
            statistics.median(p[0] for p in top_n),
            statistics.median(p[1] for p in top_n),
            statistics.median(p[2] for p in top_n),
        )
    else:
        lum = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
        fg_rgb = (44, 34, 27) if lum > 130 else (255, 248, 235)

    if return_bg_mad:
        return _rgb_to_hex(bg_rgb), _rgb_to_hex(fg_rgb), float(bg_mad)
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
    """Return (confidence: float, needs_review: bool, text_align: str, font_hint: str, skip_auto: bool)."""
    clean = (text or "").strip()
    alnum = sum(1 for c in clean if c.isalnum())
    ratio = alnum / max(1, len(clean))
    is_clean_upper_word = clean.isalpha() and clean.isupper() and len(clean) >= 3

    conf = 0.88
    if len(clean) <= 2:
        conf -= 0.28
    elif len(clean) <= 4 and not clean.isdigit() and not is_clean_upper_word:
        conf -= 0.14
    if ratio < 0.65:
        conf -= 0.22
    if rh < 9:
        conf -= 0.16
    elif rh < 11 and not is_clean_upper_word:
        conf -= 0.10
    if re.search(r"[^a-zA-Z0-9\s.,:&'\"()\-/+|]", clean):
        conf -= 0.08

    # Detect partial/garbled calligraphy or filigree-corrupted OCR fragments
    # (e.g., "yee,", "uece,", "/Jha'J", "ee?un.onq", "Öe#räfööüFTöWdiifd.", "•ted to Join us")
    tokens = clean.split()
    looks_garbled_fragment = False
    has_bullet_noise = False
    is_url_or_email = bool(re.search(r"(@|https?://|www\.|\.(com|org|net|in|co|io)\b)", clean, re.IGNORECASE))
    if not is_url_or_email:
        for tok in tokens:
            has_ascii_alpha = any("a" <= c <= "z" or "A" <= c <= "Z" for c in tok)
            weird_diacritics = sum(1 for c in tok if ord(c) > 127)
            if has_ascii_alpha and weird_diacritics >= 2:
                looks_garbled_fragment = True
                break
            if re.search(r"[A-Za-z][?!#*~^|\\][A-Za-z]", tok):
                looks_garbled_fragment = True
                break
            if re.match(r"^[/\\|?#*~]+[A-Za-z]", tok):
                looks_garbled_fragment = True
                break
            if re.search(r"[a-z]'[A-Z](?:[^a-z]|$)", tok):
                looks_garbled_fragment = True
                break
            if re.search(r"[a-z]{2,}\.[a-z]{2,}", tok) and not re.match(r"^(a\.m\.|p\.m\.)$", tok, re.IGNORECASE):
                looks_garbled_fragment = True
                break
            if re.search(r"[A-Za-z0-9][(\[][A-Za-z]|[(\[][A-Za-z]{2,}$", tok) and tok.count("(") != tok.count(")"):
                looks_garbled_fragment = True
                break
            if tok.count("[") != tok.count("]"):
                looks_garbled_fragment = True
                break
            if re.match(r"^[•·◦▪▫■□●○]+[A-Za-z]+$", tok):
                has_bullet_noise = True

    if not looks_garbled_fragment and len(tokens) == 1 and len(clean) <= 6 and not clean.isdigit():
        if re.search(r"[a-z][.,][a-z]|[A-Z]\.[a-z]", clean):
            looks_garbled_fragment = True
        elif clean.endswith((",", ".", ";")) and len(clean) <= 5 and not is_clean_upper_word:
            # Isolated single short lowercase/mixed token ending with trailing comma/period (e.g. "yee,", "uece,")
            if not re.match(r"^(Mr|Mrs|Ms|Dr|St|No)\.$", clean, re.IGNORECASE):
                looks_garbled_fragment = True

    if looks_garbled_fragment:
        conf -= 0.36
    elif has_bullet_noise:
        conf -= 0.18

    conf = round(max(0.20, min(0.98, conf)), 2)
    needs_review = conf < 0.72
    skip_auto = conf < 0.60

    cx_norm = (rx + rw / 2.0) / max(1.0, float(img_w))
    if rx < img_w * 0.12 and cx_norm < 0.28:
        align = "left"
    elif (rx + rw) > img_w * 0.88 and cx_norm > 0.72:
        align = "right"
    else:
        align = "center"

    if rh >= 28:
        font_hint = "Playfair Display"
    elif clean.isupper():
        font_hint = "DM Sans"
    elif len(clean.split()) >= 3 and not clean.isupper():
        font_hint = "Cormorant Garamond"
    else:
        font_hint = "DM Sans"
    return conf, needs_review, align, font_hint, skip_auto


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
            timeout=28,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ocr_available": False, "regions": [], "error": "Windows OCR timed out after 28 seconds."}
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
    cmd = os.environ.get("INVITEORA_TESSERACT_CMD", "tesseract")
    executable = shutil.which(cmd)
    if not executable:
        for candidate in (
            "/usr/bin/tesseract",
            "/usr/local/bin/tesseract",
            "/opt/homebrew/bin/tesseract",
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        ):
            if os.path.isfile(candidate):
                executable = candidate
                break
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


def compute_image_placement(nat_w, nat_h, canvas_w=None, canvas_h=None, image_rect=None):
    """
    Compute (off_x, off_y, scale_x, scale_y, disp_w, disp_h) mapping natural image pixels
    onto a target canvas using either explicit image_rect or aspect-preserving contain fit.
    """
    nw = max(1.0, float(nat_w or 1))
    nh = max(1.0, float(nat_h or 1))
    if isinstance(image_rect, dict):
        rw = float(image_rect.get("width") or 0)
        rh = float(image_rect.get("height") or 0)
        if rw > 1 and rh > 1:
            ox = float(image_rect.get("x") or 0)
            oy = float(image_rect.get("y") or 0)
            return ox, oy, rw / nw, rh / nh, rw, rh

    cw = float(canvas_w or nw)
    ch = float(canvas_h or nh)
    scale = min(cw / nw, ch / nh)
    disp_w = nw * scale
    disp_h = nh * scale
    off_x = (cw - disp_w) / 2.0
    off_y = (ch - disp_h) / 2.0
    return off_x, off_y, scale, scale, disp_w, disp_h


def image_box_to_canvas_box(rx, ry, rw, rh, nat_w, nat_h, canvas_w=None, canvas_h=None, image_rect=None):
    """Map a box from natural image pixels to canvas coordinates."""
    off_x, off_y, sx, sy, _, _ = compute_image_placement(
        nat_w, nat_h, canvas_w=canvas_w, canvas_h=canvas_h, image_rect=image_rect
    )
    return (
        off_x + float(rx) * sx,
        off_y + float(ry) * sy,
        float(rw) * sx,
        float(rh) * sy,
        sx,
        sy,
    )


def detect_image_text_regions(
    image_source,
    target_width=None,
    target_height=None,
    category_slug="",
    image_rect=None,
):
    """
    Detect text regions on a flattened JPG/PNG image using native Windows OCR or Tesseract,
    sampling local background & foreground colors and scaling coordinates accurately to target canvas size.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size

    tmp_path = None
    try:
        can_reuse_path = False
        if isinstance(image_source, str) and os.path.isfile(image_source):
            with Image.open(image_source) as raw_im:
                raw_size = raw_im.size
                exif_orient = raw_im.getexif().get(274, 1) if hasattr(raw_im, "getexif") else 1
                can_reuse_path = (raw_size == (nat_w, nat_h)) and (exif_orient in (None, 1))
        if can_reuse_path:
            ocr_path = image_source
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
    off_x, off_y, sx, sy, _, _ = compute_image_placement(
        nat_w, nat_h, canvas_w=out_w, canvas_h=out_h, image_rect=image_rect
    )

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
        is_all_upper = text.isupper() and any(c.isalpha() for c in text)
        est_font_size = max(9.0, round(scaled_h * (1.04 if is_all_upper else 0.90), 1))
        role = _infer_universal_region_role(text, (ry + rh / 2.0) / max(1.0, nat_h), category_slug=category_slug)
        conf, needs_review, align, font_hint, skip_auto = _score_ocr_region(text, rx, rw, rh, nat_w)
        sig = f"{round(rx / max(1.0, nat_w), 3)}:{round(ry / max(1.0, nat_h), 3)}:{text.lower()}"
        reg_id = "ocr_" + hashlib.sha1(sig.encode("utf-8")).hexdigest()[:10]
        if reg_id in seen_ids:
            reg_id = f"{reg_id}_{idx + 1}"
        seen_ids.add(reg_id)
        cx_out, cy_out, cw_out, ch_out, _, _ = image_box_to_canvas_box(
            rx, ry, rw, rh, nat_w, nat_h, canvas_w=out_w, canvas_h=out_h, image_rect=image_rect
        )
        regions.append(
            {
                "id": reg_id,
                "text": text,
                "x": round(cx_out, 1),
                "y": round(cy_out, 1),
                "width": round(cw_out, 1),
                "height": round(ch_out, 1),
                "nat_x": round(rx, 1),
                "nat_y": round(ry, 1),
                "nat_width": round(rw, 1),
                "nat_height": round(rh, 1),
                "font_size": est_font_size,
                "bg_color": bg_hex,
                "text_color": fg_hex,
                "role": role,
                "confidence": conf,
                "needs_review": needs_review,
                "skip_auto_convert": skip_auto,
                "text_align": align,
                "font_family": font_hint,
                "font_weight": "700" if (is_all_upper or any(k in role.lower() for k in ("heading", "couple", "honoree", "date"))) else "500",
                "line_height": 1.18,
                "char_spacing": 40 if is_all_upper and len(text) <= 24 else 0,
                "angle": 0.0,
            }
        )

    return {
        "ocr_available": bool(raw_ocr.get("ocr_available")),
        "image_width": nat_w,
        "image_height": nat_h,
        "canvas_width": out_w,
        "canvas_height": out_h,
        "image_offset_x": round(off_x, 2),
        "image_offset_y": round(off_y, 2),
        "image_scale_x": round(sx, 6),
        "image_scale_y": round(sy, 6),
        "regions": regions,
        "disclaimer": OCR_DISCLAIMER,
        "error": raw_ocr.get("error", "") if not raw_ocr.get("ocr_available") else "",
        "engine": raw_ocr.get("engine", "winrt" if os.name == "nt" else ""),
    }


def _to_image_coords(x, y, w, h, nat_w, nat_h, canvas_w=None, canvas_h=None, image_rect=None):
    off_x, off_y, sx, sy, _, _ = compute_image_placement(
        nat_w, nat_h, canvas_w=canvas_w, canvas_h=canvas_h, image_rect=image_rect
    )
    x0 = max(0, int(round((float(x) - off_x) / max(1e-6, sx))))
    y0 = max(0, int(round((float(y) - off_y) / max(1e-6, sy))))
    rw = max(4, int(round(float(w) / max(1e-6, sx))))
    rh = max(4, int(round(float(h) / max(1e-6, sy))))
    x1 = min(nat_w, x0 + rw)
    y1 = min(nat_h, y0 + rh)
    return x0, y0, max(x0 + 4, min(nat_w, x1)), max(y0 + 4, min(nat_h, y1))


def _build_text_stroke_mask(rgb_img, boxes, pad_px=None, mode="strokes"):
    """
    Build an L-mode binary mask (255 = pixels to inpaint, 0 = untouched background/artwork).
    In 'strokes' mode, isolates only text glyph strokes & anti-aliased fringes inside each box
    while preserving nearby borders, lines, flowers, and textures.
    In 'area' mode, masks the full interior of each box for object/photo removal.
    """
    nat_w, nat_h = rgb_img.size
    mask = Image.new("L", (nat_w, nat_h), 0)
    if not boxes:
        return mask

    m_pix = mask.load()
    r_pix = rgb_img.load()

    if mode == "area":
        draw = ImageDraw.Draw(mask)
        for x0, y0, x1, y1 in boxes:
            draw.rectangle((max(0, x0), max(0, y0), min(nat_w - 1, x1), min(nat_h - 1, y1)), fill=255)
        return mask

    for x0, y0, x1, y1 in boxes:
        bh = max(4, y1 - y0)
        if pad_px is None:
            pad_x = max(3, min(10, int(round(bh * 0.22))))
            pad_y = max(3, min(8, int(round(bh * 0.18))))
        else:
            pad_x = int(pad_px)
            pad_y = int(pad_px)
        px0 = max(0, x0 - pad_x)
        py0 = max(0, y0 - pad_y)
        px1 = min(nat_w, x1 + pad_x)
        py1 = min(nat_h, y1 + pad_y)

        bg_hex, fg_hex, bg_mad = _sample_region_colors(
            rgb_img, x0, y0, x1 - x0, y1 - y0, exclude_boxes=boxes, return_bg_mad=True
        )
        bg_rgb = _hex_to_rgb_tuple(bg_hex)
        fg_rgb = _hex_to_rgb_tuple(fg_hex)
        contrast = abs(fg_rgb[0] - bg_rgb[0]) + abs(fg_rgb[1] - bg_rgb[1]) + abs(fg_rgb[2] - bg_rgb[2])
        thresh = max(18, min(58, int(contrast * 0.16) + int(bg_mad * 1.35)))
        fg_tol = max(thresh, int(contrast * 0.65))

        for yy in range(py0, py1):
            in_core_y = (y0 - 1) <= yy <= (y1 + 1)
            for xx in range(px0, px1):
                in_core_x = (x0 - 1) <= xx <= (x1 + 1)
                pr, pg, pb = r_pix[xx, yy]
                d_bg = abs(pr - bg_rgb[0]) + abs(pg - bg_rgb[1]) + abs(pb - bg_rgb[2])
                if d_bg >= thresh:
                    if in_core_x and in_core_y:
                        m_pix[xx, yy] = 255
                    else:
                        d_fg = abs(pr - fg_rgb[0]) + abs(pg - fg_rgb[1]) + abs(pb - fg_rgb[2])
                        if d_fg <= fg_tol:
                            m_pix[xx, yy] = 255

    # Dilate 2px to cleanly cover anti-aliased letter fringes and JPEG ringing
    return mask.filter(ImageFilter.MaxFilter(5))


def _pyramid_inpaint_rgb(rgb_img, stroke_mask):
    """
    Reconstruct masked pixels seamlessly using multi-scale pull-push pyramid inpainting in pure Pillow,
    preserving 100% of unmasked background, paper texture, borders, and artwork pixels.
    """
    nat_w, nat_h = rgb_img.size
    known_mask = ImageChops.invert(stroke_mask)
    clean_rgb = Image.composite(rgb_img, Image.new("RGB", (nat_w, nat_h), (0, 0, 0)), known_mask)
    r, g, b = clean_rgb.split()
    cur = Image.merge("RGBA", (r, g, b, known_mask))

    pyramid = [cur]
    cw, ch = nat_w, nat_h
    while cw > 4 and ch > 4:
        cw = max(1, cw // 2)
        ch = max(1, ch // 2)
        nxt = cur.resize((cw, ch), Image.Resampling.BILINEAR)
        pyramid.append(nxt)
        cur = nxt

    top_im = pyramid[-1]
    tr, tg, tb, _ta = top_im.split()
    top_im = Image.merge("RGBA", (tr, tg, tb, Image.new("L", top_im.size, 255)))
    for lvl in reversed(pyramid[:-1]):
        up = top_im.resize(lvl.size, Image.Resampling.BILINEAR)
        top_im = Image.alpha_composite(up, lvl)

    filled_rgb = top_im.convert("RGB")
    smoothed_fill = filled_rgb.filter(ImageFilter.GaussianBlur(radius=0.8))
    soft_known = known_mask.filter(ImageFilter.GaussianBlur(radius=0.6))
    return Image.composite(rgb_img, smoothed_fill, soft_known)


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
    image_rect=None,
    patch_kind="text",
):
    nat_w, nat_h = rgb_img.size
    x0, y0, x1, y1 = _to_image_coords(
        x, y, width, height, nat_w, nat_h, canvas_w, canvas_h, image_rect=image_rect
    )
    box_h = max(4, y1 - y0)

    if pad_px is None:
        pad_x = max(4, min(12, int(round(box_h * 0.22))))
        pad_y = max(3, min(10, int(round(box_h * 0.18))))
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
        # Crop a local context window around the region so multi-scale pyramid inpainting runs cleanly and fast
        ctx_pad = max(28, box_h * 2)
        cx0 = max(0, px0 - ctx_pad)
        cy0 = max(0, py0 - ctx_pad)
        cx1 = min(nat_w, px1 + ctx_pad)
        cy1 = min(nat_h, py1 + ctx_pad)
        ctx_img = rgb_img.crop((cx0, cy0, cx1, cy1))

        local_boxes = [(x0 - cx0, y0 - cy0, x1 - cx0, y1 - cy0)]
        mask_mode = "area" if patch_kind == "area" else "strokes"
        ctx_mask = _build_text_stroke_mask(ctx_img, local_boxes, pad_px=pad_px, mode=mask_mode)

        # Zero out neighbor text boxes inside context mask so neighbor glyphs don't bleed into the fill
        if exclude_boxes:
            c_pix = ctx_mask.load()
            for bx0, by0, bx1, by1 in exclude_boxes:
                if bx0 <= x0 + 2 and bx1 >= x1 - 2 and by0 <= y0 + 2 and by1 >= y1 - 2:
                    continue
                lx0 = max(0, bx0 - cx0)
                ly0 = max(0, by0 - cy0)
                lx1 = min(ctx_img.width, bx1 - cx0)
                ly1 = min(ctx_img.height, by1 - cy0)
                for yy in range(ly0, ly1):
                    for xx in range(lx0, lx1):
                        if not ((px0 - cx0) <= xx < (px1 - cx0) and (py0 - cy0) <= yy < (py1 - cy0)):
                            c_pix[xx, yy] = 0

        inpainted_ctx = _pyramid_inpaint_rgb(ctx_img, ctx_mask)
        rel_box = (px0 - cx0, py0 - cy0, px1 - cx0, py1 - cy0)
        patch_rgb = inpainted_ctx.crop(rel_box)
        if mask_mode == "strokes":
            # Only cover the actual ink strokes (transparent elsewhere so borders/texture stay untouched)
            alpha = ctx_mask.crop(rel_box).filter(ImageFilter.GaussianBlur(radius=0.6))
        else:
            alpha = Image.new("L", (pw, ph), 255)
            if pw > 10 and ph > 10:
                adraw = ImageDraw.Draw(alpha)
                adraw.rectangle((0, 0, pw - 1, ph - 1), outline=185)
        patch = patch_rgb.convert("RGBA")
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
    image_rect=None,
    patch_kind="text",
):
    """
    Create a non-destructive cover patch PNG data URL to cleanly hide baked-in text or objects
    using stroke-aware pyramid inpainting (or solid fill), without altering the original image file.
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
        image_rect=image_rect,
        patch_kind=patch_kind,
    )

    buf = io.BytesIO()
    patch.save(buf, format="PNG")
    png_bytes = buf.getvalue()
    data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    cx_out, cy_out, cw_out, ch_out, _, _ = image_box_to_canvas_box(
        px0, py0, pw, ph, nat_w, nat_h, canvas_w=canvas_w, canvas_h=canvas_h, image_rect=image_rect
    )
    out = {
        "data_url": data_url,
        "x": round(cx_out, 1),
        "y": round(cy_out, 1),
        "width": round(cw_out, 1),
        "height": round(ch_out, 1),
        "nat_x": px0,
        "nat_y": py0,
        "nat_width": pw,
        "nat_height": ph,
    }
    if return_bytes:
        out["png_bytes"] = png_bytes
    return out


def create_clean_background_image(
    image_source,
    regions,
    canvas_w=None,
    canvas_h=None,
    pad_px=None,
    image_rect=None,
    extra_erase_boxes=None,
):
    """
    Create a non-destructive PNG copy of image_source with all detected text regions visually removed
    via stroke-aware multi-scale pyramid inpainting, while preserving all artwork, borders, florals,
    and illustrations without white rectangular patches.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size

    nat_boxes = []
    for reg in (regions or []):
        if not isinstance(reg, dict) or reg.get("skip_auto_convert"):
            continue
        if reg.get("nat_x") is not None and reg.get("nat_width") is not None:
            x0 = max(0, int(round(float(reg["nat_x"]))))
            y0 = max(0, int(round(float(reg["nat_y"]))))
            x1 = min(nat_w, max(x0 + 4, int(round(float(reg["nat_x"]) + float(reg["nat_width"])))))
            y1 = min(nat_h, max(y0 + 4, int(round(float(reg["nat_y"]) + float(reg["nat_height"])))))
        else:
            x0, y0, x1, y1 = _to_image_coords(
                reg.get("x", 0),
                reg.get("y", 0),
                reg.get("width", 10),
                reg.get("height", 10),
                nat_w,
                nat_h,
                canvas_w,
                canvas_h,
                image_rect=image_rect,
            )
        nat_boxes.append((x0, y0, x1, y1))

    stroke_mask = _build_text_stroke_mask(rgb_img, nat_boxes, pad_px=pad_px, mode="strokes")
    if extra_erase_boxes:
        area_boxes = []
        for eb in extra_erase_boxes:
            if isinstance(eb, dict):
                area_boxes.append(_to_image_coords(
                    eb.get("x", 0), eb.get("y", 0), eb.get("width", 10), eb.get("height", 10),
                    nat_w, nat_h, canvas_w, canvas_h, image_rect=image_rect
                ))
            elif isinstance(eb, (tuple, list)) and len(eb) == 4:
                area_boxes.append(tuple(int(v) for v in eb))
        if area_boxes:
            area_mask = _build_text_stroke_mask(rgb_img, area_boxes, pad_px=2, mode="area")
            stroke_mask = ImageChops.lighter(stroke_mask, area_mask)

    if stroke_mask.getbbox() is not None:
        clean_rgb = _pyramid_inpaint_rgb(rgb_img, stroke_mask)
    else:
        clean_rgb = rgb_img

    buf = io.BytesIO()
    clean_rgb.save(buf, format="PNG")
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
    image_rect=None,
):
    """
    Crop a photo or decorative region from a flattened image into an independent RGBA PNG
    (with optional shape mask), and optionally generate a clean cover patch for its original location.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size
    x0, y0, x1, y1 = _to_image_coords(
        x, y, width, height, nat_w, nat_h, canvas_w, canvas_h, image_rect=image_rect
    )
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

    cx_out, cy_out, cw_out, ch_out, _, _ = image_box_to_canvas_box(
        x0, y0, cw, ch, nat_w, nat_h, canvas_w=canvas_w, canvas_h=canvas_h, image_rect=image_rect
    )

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
            image_rect=image_rect,
            patch_kind="area",
        )

    return {
        "extracted_data_url": extracted_url,
        "x": round(cx_out, 1),
        "y": round(cy_out, 1),
        "width": round(cw_out, 1),
        "height": round(ch_out, 1),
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
    gx_from_nat = gw / max(1.0, float(nat_w))
    gy_from_nat = gh / max(1.0, float(nat_h))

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
        ix0, iy0, ix1, iy1 = _to_image_coords(
            reg.get("x", 0),
            reg.get("y", 0),
            reg.get("width", 10),
            reg.get("height", 10),
            nat_w,
            nat_h,
            out_w,
            out_h,
        )
        rx0 = max(0, int((ix0 - 6) * gx_from_nat))
        ry0 = max(0, int((iy0 - 4) * gy_from_nat))
        rx1 = min(gw, int((ix1 + 6) * gx_from_nat) + 1)
        ry1 = min(gh, int((iy1 + 4) * gy_from_nat) + 1)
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

    # Map back to natural image pixels, then contain-fit canvas coords
    nat_per_gx = nat_w / max(1.0, float(gw))
    nat_per_gy = nat_h / max(1.0, float(gh))
    visual_regions = []
    for idx, (bx0, by0, bx1, by1, px_count) in enumerate(sorted(raw_boxes, key=lambda b: b[4], reverse=True)[:10]):
        nx = bx0 * nat_per_gx
        ny = by0 * nat_per_gy
        nw = (bx1 - bx0) * nat_per_gx
        nh = (by1 - by0) * nat_per_gy
        vx, vy, vw, vh, _, _ = image_box_to_canvas_box(
            nx, ny, nw, nh, nat_w, nat_h, canvas_w=out_w, canvas_h=out_h
        )
        vx, vy, vw, vh = round(vx, 1), round(vy, 1), round(vw, 1), round(vh, 1)
        area_frac = (nw * nh) / max(1.0, float(nat_w * nat_h))
        cx_n = (nx + nw / 2.0) / max(1.0, float(nat_w))
        cy_n = (ny + nh / 2.0) / max(1.0, float(nat_h))

        near_edge = cx_n < 0.28 or cx_n > 0.72 or cy_n < 0.22 or cy_n > 0.78
        if area_frac >= 0.075 and not (cy_n < 0.18 and nw > nat_w * 0.6):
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
        "canvas_width": out_w,
        "canvas_height": out_h,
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
    include_cover_patch=True,
    image_rect=None,
):
    """
    Extract a detected decorative or photo visual region as a transparent-edge RGBA PNG
    (knocking out near-paper background pixels smoothly) plus an optional clean cover patch.
    """
    rgb_img = _open_rgb_image(image_source)
    nat_w, nat_h = rgb_img.size
    x0, y0, x1, y1 = _to_image_coords(
        x, y, width, height, nat_w, nat_h, canvas_w, canvas_h, image_rect=image_rect
    )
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
            return_bytes=True,
            image_rect=image_rect,
            patch_kind="area",
        )

    cx_out, cy_out, cw_out, ch_out, _, _ = image_box_to_canvas_box(
        x0, y0, cw, ch, nat_w, nat_h, canvas_w=canvas_w, canvas_h=canvas_h, image_rect=image_rect
    )
    return {
        "png_bytes": png_bytes,
        "data_url": data_url,
        "x": round(cx_out, 1),
        "y": round(cy_out, 1),
        "width": round(cw_out, 1),
        "height": round(ch_out, 1),
        "nat_x": x0,
        "nat_y": y0,
        "nat_width": cw,
        "nat_height": ch,
        "cover_patch": cover,
    }
