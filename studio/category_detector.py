from dataclasses import dataclass
import os
import re
from typing import Iterable, Optional

from django.utils.text import slugify

from .models import Category

# Ensure the 11 core categories requested for automatic classification are always available,
# while preserving all existing Inviteora categories.
CORE_SUPPORTED_CATEGORIES = [
    ("Wedding", "wedding", "Royal, floral, palace & couple-illustrated wedding invitations.", "♡", "#b58a55", 1),
    ("Engagement", "engagement", "Ring ceremony & luxury engagement announcements.", "💍", "#c97b84", 2),
    ("Birthday", "birthday", "Milestone birthdays & joyful celebration invites.", "✦", "#9b5de5", 11),
    ("Baby Shower", "baby-shower", "Floral baby showers, pastel clouds & cute animal art.", "✿", "#d9778b", 10),
    ("Anniversary", "anniversary", "Celebrate golden years & romantic milestones.", "♥", "#9e2a3b", 12),
    ("Save The Date", "save-the-date", "Announcement cards so guests reserve your special date.", "✉", "#8c6d46", 16),
    ("Invitation", "invitation", "General celebration, dinner, party & special occasion invitations.", "💌", "#8c6d46", 19),
    ("Housewarming", "housewarming", "Griha Pravesh & warm home welcome invitations.", "⌂", "#1b6b4f", 14),
    ("Festival", "festival", "Diwali, Holi, Navratri, Eid, Christmas & festive celebration invites.", "🪔", "#d97706", 20),
    ("Business Invitation", "business-invitation", "Corporate events, grand openings, launches & conferences.", "💼", "#334155", 21),
    ("Other", "other", "Custom, abstract & multi-purpose invitation templates.", "✦", "#6b7280", 99),
]


# Ordered rule table: (slug, display_name, strong_phrases, standard_keywords, base_boost)
CATEGORY_DETECTION_RULES = [
    (
        "baby-shower",
        "Baby Shower",
        [
            "baby shower", "babyshower", "godh bharai", "seemant", "dohale jevan",
            "valakappu", "baby welcome", "its a boy", "its a girl", "it's a boy",
            "it's a girl", "baby boy", "baby girl", "little prince", "little princess",
            "oh baby", "mother to be", "mom to be",
        ],
        ["shower", "newborn", "stork", "cradle", "jhula", "diaper", "maternity", "baby"],
        1.0,
    ),
    (
        "bridal-shower",
        "Bridal Shower",
        ["bridal shower", "bachelorette", "bride to be", "hen party"],
        ["bachelorette", "bridesmaid"],
        1.0,
    ),
    (
        "save-the-date",
        "Save The Date",
        [
            "save the date", "savethedate", "reserve the date", "mark your calendar",
            "date announcement", "block the date",
        ],
        ["countdown", "savethedate"],
        1.0,
    ),
    (
        "business-invitation",
        "Business Invitation",
        [
            "business invitation", "business invite", "corporate event", "grand opening",
            "product launch", "annual meet", "award night", "ribbon cutting",
            "company gala", "store opening", "office inauguration",
        ],
        [
            "business", "corporate", "company", "conference", "seminar", "webinar",
            "summit", "launch", "inauguration", "networking", "expo", "workshop",
            "executive", "enterprise", "b2b", "opening", "symposium", "keynote",
        ],
        1.0,
    ),
    (
        "housewarming",
        "Housewarming",
        [
            "housewarming", "house warming", "griha pravesh", "gruh pravesh",
            "home blessing", "new home", "newhome", "vastu puja", "vastu pujan",
        ],
        ["housewarming", "pravesh", "vastu", "homecoming"],
        1.0,
    ),
    (
        "engagement",
        "Engagement",
        [
            "engagement", "ring ceremony", "sagai", "roka ceremony", "engagement ceremony",
            "getting engaged", "we are engaged", "betrothal",
        ],
        ["engagement", "engaged", "sagai", "roka", "tilak", "rings", "betrothal"],
        1.0,
    ),
    (
        "anniversary",
        "Anniversary",
        [
            "anniversary", "wedding anniversary", "silver jubilee", "golden jubilee",
            "diamond jubilee", "25th anniversary", "50th anniversary", "1st anniversary",
            "years together", "happy anniversary",
        ],
        ["anniversary", "jubilee", "salgirah", "25th", "50th"],
        1.0,
    ),
    (
        "birthday",
        "Birthday",
        [
            "birthday", "happy birthday", "1st birthday", "sweet 16", "kids party",
            "milestone birthday", "birthday bash", "birthday party", "bday",
        ],
        ["birthday", "bday", "janamdin", "cake", "balloons", "candles", "turns"],
        1.0,
    ),
    (
        "haldi",
        "Haldi",
        ["haldi", "shubh haldi", "pithi ceremony", "haldi rasam"],
        ["haldi", "turmeric", "pithi"],
        1.0,
    ),
    (
        "mehndi",
        "Mehndi",
        ["mehndi", "mehendi", "henna night", "mehndi dholki"],
        ["mehndi", "mehendi", "henna", "dholki"],
        1.0,
    ),
    (
        "sangeet",
        "Sangeet",
        ["sangeet", "sangeet night", "sangeet sandhya"],
        ["sangeet", "choreography"],
        1.0,
    ),
    (
        "reception",
        "Reception",
        ["wedding reception", "grand reception", "reception gala", "walima"],
        ["reception", "walima"],
        0.95,
    ),
    (
        "chhathi",
        "Chhathi",
        ["chhathi", "chhathi ceremony", "chhathi pujan"],
        ["chhathi"],
        1.0,
    ),
    (
        "naming-ceremony",
        "Naming Ceremony",
        ["naming ceremony", "naamkaran", "namkaran"],
        ["naamkaran", "namkaran"],
        1.0,
    ),
    (
        "dj-night",
        "DJ Night",
        ["dj night", "after party", "cocktail night"],
        ["turntable", "club", "neon"],
        0.95,
    ),
    (
        "pujan",
        "Pujan",
        ["satyanarayan", "ganesh pujan", "griha pujan", "puja invitation"],
        ["pujan", "havan", "katha"],
        0.95,
    ),
    (
        "festival",
        "Festival",
        [
            "diwali", "deepavali", "happy diwali", "holi", "navratri", "garba",
            "dandiya", "ganesh chaturthi", "eid mubarak", "merry christmas",
            "happy new year", "makar sankranti", "raksha bandhan", "durga puja",
            "janmashtami", "pongal", "onam", "lohri", "baisakhi", "dussehra",
        ],
        [
            "festival", "festive", "diwali", "deepavali", "holi", "navratri",
            "garba", "dandiya", "ganpati", "chaturthi", "eid", "christmas",
            "xmas", "pongal", "onam", "uttarayan", "rakhi", "dussehra",
            "janmashtami", "lohri", "baisakhi", "diya", "rangoli",
        ],
        1.0,
    ),
    (
        "wedding",
        "Wedding",
        [
            "wedding", "royal wedding", "indian wedding", "shubh vivah", "shubh lagna",
            "save wedding", "wedding invitation", "wedding card", "shaadi", "kankotri",
            "marriage invitation", "nikah", "anand karaj",
        ],
        [
            "wedding", "shaadi", "vivah", "lagna", "kankotri", "nikah", "baraat",
            "pheras", "dulha", "dulhan", "bride", "groom", "matrimony", "mandap",
            "matrimonial", "walima", "mughal", "royal",
        ],
        0.95,
    ),
    (
        "invitation",
        "Invitation",
        [
            "general invitation", "party invitation", "dinner invitation",
            "celebration invitation", "you are invited", "cordially invited",
        ],
        ["invitation", "invite", "invited", "rsvp", "celebration", "dinner", "brunch", "party"],
        0.35,  # Intentionally lower than specific occasions so "wedding_invitation" -> Wedding
    ),
]


@dataclass
class CategoryDetectionResult:
    category: Category
    category_slug: str
    category_name: str
    confidence: float
    matched_terms: list
    reason: str
    is_fallback: bool


def ensure_supported_categories():
    """Ensure all 11 core categories exist in DB without modifying existing categories."""
    created = 0
    for name, slug, desc, icon, accent, sort_order in CORE_SUPPORTED_CATEGORIES:
        obj, was_created = Category.objects.get_or_create(
            slug=slug,
            defaults={
                "name": name,
                "description": desc,
                "icon": icon,
                "accent_color": accent,
                "is_active": True,
                "sort_order": sort_order,
            },
        )
        if not obj.is_active:
            obj.is_active = True
            obj.save(update_fields=["is_active"])
        if was_created:
            created += 1
    return created


def _normalize_text(raw: str) -> str:
    if not raw:
        return ""
    # Split camelCase before lowercasing
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(raw))
    s = re.sub(r"[_\-./\\|]+", " ", s)
    s = re.sub(r"[^a-zA-Z0-9'\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _extract_metadata_text(metadata) -> str:
    if not metadata:
        return ""
    if isinstance(metadata, str):
        return metadata
    parts = []

    def walk(val):
        if isinstance(val, dict):
            for k, v in val.items():
                if k in {"id", "version", "originX", "originY", "fontFamily", "type", "src", "url"}:
                    continue
                if isinstance(v, str) and len(v) < 300:
                    parts.append(v)
                else:
                    walk(v)
        elif isinstance(val, list):
            for item in val[:80]:
                walk(item)
        elif isinstance(val, str) and len(val) < 300:
            parts.append(val)

    walk(metadata)
    return " ".join(parts)


def _contains_phrase(normalized_text: str, tokens: set, phrase: str) -> bool:
    p = _normalize_text(phrase)
    if not p:
        return False
    if " " in p:
        return f" {p} " in f" {normalized_text} "
    return p in tokens


def humanize_template_title(filename: str) -> str:
    """Turn a filename like 'wedding_royal_gold.mp4' into 'Wedding Royal Gold'."""
    stem = os.path.splitext(os.path.basename(filename or ""))[0]
    cleaned = _normalize_text(stem)
    if not cleaned:
        return "Untitled Template"
    words = cleaned.split()
    minor = {"the", "and", "of", "for", "in", "on", "to"}
    out = []
    for idx, w in enumerate(words):
        if idx > 0 and w in minor:
            out.append(w)
        else:
            out.append(w.capitalize())
    return " ".join(out)[:120]


def detect_template_category(
    filename: str = "",
    title: str = "",
    description: str = "",
    metadata=None,
    extra_filenames: Optional[Iterable[str]] = None,
) -> CategoryDetectionResult:
    """
    Deterministic, rule-based category detection using filename, title, description,
    metadata, and active database categories. Falls back to 'Other' when unsure.
    """
    ensure_supported_categories()
    active_cats = {c.slug: c for c in Category.objects.filter(is_active=True)}

    fname_parts = [os.path.splitext(os.path.basename(filename or ""))[0]]
    if extra_filenames:
        for fn in extra_filenames:
            fname_parts.append(os.path.splitext(os.path.basename(fn or ""))[0])

    sources = [
        ("filename", _normalize_text(" ".join(fname_parts)), 3.2),
        ("title", _normalize_text(title), 2.8),
        ("description", _normalize_text(description), 1.4),
        ("metadata", _normalize_text(_extract_metadata_text(metadata)), 1.3),
    ]

    best_slug = "other"
    best_score = 0.0
    best_terms = []
    best_sources = []

    # Score against static rule table
    for slug, _name, phrases, keywords, base_boost in CATEGORY_DETECTION_RULES:
        if slug not in active_cats:
            continue
        score = 0.0
        matched = []
        hit_sources = []
        for src_name, src_text, src_weight in sources:
            if not src_text:
                continue
            tokens = set(src_text.split())
            for ph in phrases:
                if _contains_phrase(src_text, tokens, ph):
                    pts = src_weight * 2.2 * base_boost
                    score += pts
                    matched.append(ph)
                    if src_name not in hit_sources:
                        hit_sources.append(src_name)
            for kw in keywords:
                if _contains_phrase(src_text, tokens, kw):
                    pts = src_weight * 1.1 * base_boost
                    # Note: 'royal' alone shouldn't trigger Wedding if another explicit category matched strongly
                    if slug == "wedding" and kw == "royal":
                        pts = src_weight * 0.45
                    score += pts
                    matched.append(kw)
                    if src_name not in hit_sources:
                        hit_sources.append(src_name)

        if score > best_score:
            best_score = score
            best_slug = slug
            best_terms = list(dict.fromkeys(matched))
            best_sources = hit_sources

    # Also check any custom admin-created categories by exact name/slug match
    for slug, cat_obj in active_cats.items():
        if slug == "other":
            continue
        cat_norm = _normalize_text(cat_obj.name)
        if not cat_norm:
            continue
        score = 0.0
        matched = []
        hit_sources = []
        for src_name, src_text, src_weight in sources:
            if not src_text:
                continue
            tokens = set(src_text.split())
            if _contains_phrase(src_text, tokens, cat_norm):
                score += src_weight * 2.0
                matched.append(cat_obj.name.lower())
                hit_sources.append(src_name)
        if score > best_score:
            best_score = score
            best_slug = slug
            best_terms = matched
            best_sources = hit_sources

    # Confidence threshold: avoid weak single-keyword false positives like "royal" alone
    if best_score < 1.5 or best_slug == "other":
        other_cat = active_cats.get("other") or Category.objects.filter(slug="other").first()
        if not other_cat:
            other_cat = Category.objects.create(name="Other", slug="other", icon="✦", sort_order=99)
        return CategoryDetectionResult(
            category=other_cat,
            category_slug=other_cat.slug,
            category_name=other_cat.name,
            confidence=0.0,
            matched_terms=[],
            reason="No specific category keyword matched confidently; assigned to Other.",
            is_fallback=True,
        )

    chosen = active_cats[best_slug]
    confidence = round(min(0.99, 0.50 + best_score * 0.08), 2)
    reason = f"Matched {', '.join(best_terms[:3])} in {', '.join(best_sources)}"
    return CategoryDetectionResult(
        category=chosen,
        category_slug=chosen.slug,
        category_name=chosen.name,
        confidence=confidence,
        matched_terms=best_terms,
        reason=reason,
        is_fallback=False,
    )
