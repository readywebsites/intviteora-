from django.utils.text import slugify

from .models import AssetTag, DesignAsset, DesignCategory, DesignFont, DesignSubcategory
from .seed_library_data import (
    CATEGORY_SUBCATEGORIES,
    PRIMARY_ELEMENT_CATEGORIES,
    STARTER_LIBRARY_ITEMS,
)

DESIGN_CATEGORIES = [
    ("Floral Decorations", "floral-decorations", "🌸", "Floral garlands, rose clusters, peonies & bridal bouquets", 1),
    ("Wedding Decorations", "wedding-decorations", "💒", "Mandap canopies, torans, baraat cars & wedding bells", 2),
    ("Indian Traditional Motifs", "indian-traditional-motifs", "🪔", "Sacred auspicious symbols, swastika, conch & temple motifs", 3),
    ("Mandala", "mandala", "☸️", "Golden lotus mandalas, henna circles & sacred geometry", 4),
    ("Borders", "borders", "🖼️", "Mughal arches, double gold foil borders & scalloped edges", 5),
    ("Frames", "frames", "🔲", "Decorative ornamental frames & photo clip frames", 6),
    ("Corners", "corners", "📐", "Ornate floral, art-deco & filigree corner flourishes", 7),
    ("Dividers", "dividers", "〰️", "Ornamental script dividers, lotus lines & royal flourishes", 8),
    ("Background Decorations", "background-decorations", "✨", "Bokeh sparkles, watercolor splashes & palace skylines", 9),
    ("Hearts", "hearts", "❤️", "Gold foil hearts, twin hearts & romantic crests", 10),
    ("Rings", "rings", "💍", "Intertwined engagement rings & diamond crests", 11),
    ("Flowers", "flowers", "🌺", "Marigolds, roses, lotus & jasmine blossoms", 12),
    ("Leaves", "leaves", "🌿", "Eucalyptus branches, mango leaves & palm fronds", 13),
    ("Wedding Couple Illustrations", "wedding-couple-illustrations", "👫", "Royal bride & groom, Haldi, Mehndi & Sangeet couples", 14),
    ("Ganesh Illustrations", "ganesh-illustrations", "🙏", "Auspicious Shri Ganesh emblems & calligraphic blessings", 15),
    ("Kalash", "kalash", "🏺", "Sacred brass Kalash with coconut & mango leaves", 16),
    ("Diyas", "diyas", "🕯️", "Glowing earthen diyas & brass oil lamps", 17),
    ("Peacock", "peacock", "🦚", "Royal Indian peacocks & vibrant feather crests", 18),
    ("Paisley", "paisley", "💧", "Traditional Kairi / Paisley henna & bandhani motifs", 19),
    ("Abstract Shapes", "abstract-shapes", "🔶", "Organic arches, blobs, terrazzo & geometric badges", 20),
    ("Stickers", "stickers", "⭐", "Celebration badges, confetti, balloons & festive seals", 21),
    ("Icons", "icons", "📍", "Calendar, clock, map pin, dress code & RSVP icons", 22),
    # Existing studio categories preserved for compatibility
    ("Flowers & Foliage", "flowers-foliage", "🌸", "Roses, marigolds, lotus, peonies & botanical leaves", 23),
    ("Indian Wedding", "indian-wedding", "🪔", "Bride, groom, kalash, ganesh, mandala & wedding rings", 24),
    ("Haldi & Mehndi", "haldi-mehndi", "🌼", "Marigold garlands, urli, henna & dholak", 25),
    ("Sangeet & Party", "sangeet-party", "🎶", "Dancing couple, sitar, DJ turntable & confetti", 26),
    ("Baby & Cute", "baby-cute", "🍼", "Cradle, baby elephant, bunny, footprints & clouds", 27),
    ("Borders & Arches", "borders-arches", "🏛️", "Mughal arches, palace skylines & gold foil frames", 28),
    ("Stickers & Badges", "stickers-badges", "✨", "Hearts, stars, crowns, ribbons & celebration seals", 29),
    ("Backgrounds", "backgrounds", "🎨", "Watercolor, royal velvet, marble, paper & pastel backdrops", 30),
    ("Photo Frames", "photo-frames", "🖼️", "Circle, arch, heart, oval & floral clip frames", 31),
]

FONTS = [
    ("Playfair Display", "Playfair Display", "elegant-serif", "Aarav & Ananya", 1),
    ("Cormorant Garamond", "Cormorant Garamond", "elegant-serif", "Together Forever", 2),
    ("Cinzel", "Cinzel", "elegant-serif", "ROYAL WEDDING", 3),
    ("DM Sans", "DM Sans", "modern-sans", "Save The Date", 4),
    ("Poppins", "Poppins", "modern-sans", "18 February 2027", 5),
    ("Montserrat", "Montserrat", "modern-sans", "THE GRAND PALACE", 6),
    ("Dancing Script", "Dancing Script", "handwritten", "With Love & Joy", 7),
    ("Caveat", "Caveat", "handwritten", "You are invited!", 8),
    ("Great Vibes", "Great Vibes", "calligraphy", "Warmly Invite You", 9),
    ("Alex Brush", "Alex Brush", "calligraphy", "Forever Begins", 10),
    ("Rozha One", "Rozha One", "traditional-indian", "Shubh Vivah", 11),
    ("Yatra One", "Yatra One", "traditional-indian", "Shubh Haldi", 12),
    ("Noto Sans Gujarati", "Noto Sans Gujarati", "gujarati", "શુભ લગ્ન કંકોત્રી", 13),
    ("Noto Serif Gujarati", "Noto Serif Gujarati", "gujarati", "|| શ્રી ગણેશાય નમઃ ||", 14),
    ("Hind Vadodara", "Hind Vadodara", "gujarati", "આપનું હાર્દિક સ્વાગત છે", 15),
    ("Noto Sans Devanagari", "Noto Sans Devanagari", "hindi", "शुभ विवाह निमंत्रण", 16),
    ("Noto Serif Devanagari", "Noto Serif Devanagari", "hindi", "|| श्री गणेशाय नमः ||", 17),
    ("Kalam", "Kalam", "hindi", "हल्दी एवं मेहँदी समारोह", 18),
]


def _svg(viewbox, body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{viewbox}">{body}</svg>'


ASSETS = [
    # --- FLOWERS & BOTANICAL ---
    {
        "name": "Blush Rose Bouquet",
        "asset_type": "element",
        "category": "flowers-foliage",
        "tags": ["flower", "flowers", "rose", "roses", "floral", "wedding", "bouquet", "pink"],
        "color": "#e17a96",
        "svg": _svg("0 0 160 160", """
            <ellipse cx="48" cy="112" rx="28" ry="11" transform="rotate(-30 48 112)" fill="#558b5c"/>
            <ellipse cx="112" cy="112" rx="28" ry="11" transform="rotate(30 112 112)" fill="#558b5c"/>
            <ellipse cx="80" cy="40" rx="14" ry="26" fill="#6ca474"/>
            <circle cx="80" cy="78" r="32" fill="#f4a6bc"/>
            <circle cx="80" cy="78" r="22" fill="#e17a96"/>
            <circle cx="80" cy="78" r="12" fill="#c75274"/>
            <circle cx="48" cy="92" r="20" fill="#f8bfd0"/>
            <circle cx="48" cy="92" r="11" fill="#e17a96"/>
            <circle cx="112" cy="92" r="20" fill="#f8bfd0"/>
            <circle cx="112" cy="92" r="11" fill="#e17a96"/>
        """),
    },
    {
        "name": "Golden Marigold Blossom",
        "asset_type": "element",
        "category": "flowers-foliage",
        "tags": ["flower", "flowers", "marigold", "haldi", "mehndi", "orange", "yellow", "genda"],
        "color": "#f97316",
        "svg": _svg("0 0 140 140", """
            <circle cx="70" cy="34" r="22" fill="#f97316"/><circle cx="96" cy="44" r="22" fill="#fb923c"/>
            <circle cx="106" cy="70" r="22" fill="#f97316"/><circle cx="96" cy="96" r="22" fill="#fb923c"/>
            <circle cx="70" cy="106" r="22" fill="#f97316"/><circle cx="44" cy="96" r="22" fill="#fb923c"/>
            <circle cx="34" cy="70" r="22" fill="#f97316"/><circle cx="44" cy="44" r="22" fill="#fb923c"/>
            <circle cx="70" cy="70" r="26" fill="#f59e0b"/><circle cx="70" cy="70" r="14" fill="#fde047"/>
            <circle cx="70" cy="70" r="6" fill="#b45309"/>
        """),
    },
    {
        "name": "Marigold Garland String",
        "asset_type": "element",
        "category": "haldi-mehndi",
        "tags": ["flower", "flowers", "marigold", "haldi", "garland", "toran", "decoration", "orange", "yellow"],
        "color": "#f59e0b",
        "svg": _svg("0 0 300 100", """
            <path d="M10 18 Q150 85 290 18" fill="none" stroke="#15803d" stroke-width="5"/>
            <circle cx="30" cy="28" r="15" fill="#f97316"/><circle cx="30" cy="28" r="8" fill="#fde047"/>
            <circle cx="70" cy="44" r="16" fill="#f59e0b"/><circle cx="70" cy="44" r="8" fill="#fef08a"/>
            <circle cx="110" cy="54" r="16" fill="#f97316"/><circle cx="110" cy="54" r="8" fill="#fde047"/>
            <circle cx="150" cy="58" r="18" fill="#f59e0b"/><circle cx="150" cy="58" r="9" fill="#fef08a"/>
            <circle cx="190" cy="54" r="16" fill="#f97316"/><circle cx="190" cy="54" r="8" fill="#fde047"/>
            <circle cx="230" cy="44" r="16" fill="#f59e0b"/><circle cx="230" cy="44" r="8" fill="#fef08a"/>
            <circle cx="270" cy="28" r="15" fill="#f97316"/><circle cx="270" cy="28" r="8" fill="#fde047"/>
        """),
    },
    {
        "name": "Sacred Pink Lotus",
        "asset_type": "element",
        "category": "flowers-foliage",
        "tags": ["flower", "flowers", "lotus", "indian", "wedding", "pujan", "pink", "floral"],
        "color": "#ec4899",
        "svg": _svg("0 0 160 140", """
            <ellipse cx="80" cy="68" rx="18" ry="44" fill="#f9a8d4" stroke="#be185d" stroke-width="2"/>
            <ellipse cx="56" cy="76" rx="16" ry="38" transform="rotate(-28 56 76)" fill="#f472b6" stroke="#be185d" stroke-width="2"/>
            <ellipse cx="104" cy="76" rx="16" ry="38" transform="rotate(28 104 76)" fill="#f472b6" stroke="#be185d" stroke-width="2"/>
            <ellipse cx="38" cy="88" rx="14" ry="30" transform="rotate(-52 38 88)" fill="#ec4899" stroke="#be185d" stroke-width="2"/>
            <ellipse cx="122" cy="88" rx="14" ry="30" transform="rotate(52 122 88)" fill="#ec4899" stroke="#be185d" stroke-width="2"/>
            <path d="M24 114 Q80 128 136 114" fill="none" stroke="#d97706" stroke-width="4" stroke-linecap="round"/>
        """),
    },
    {
        "name": "Eucalyptus Leaf Branch",
        "asset_type": "element",
        "category": "flowers-foliage",
        "tags": ["leaves", "leaf", "botanical", "foliage", "floral", "flower", "greenery", "minimal"],
        "color": "#4d7c59",
        "svg": _svg("0 0 180 160", """
            <path d="M25 140 Q85 80 155 20" fill="none" stroke="#3f6249" stroke-width="3.5" stroke-linecap="round"/>
            <ellipse cx="55" cy="95" rx="18" ry="11" transform="rotate(-65 55 95)" fill="#6b9e78"/>
            <ellipse cx="78" cy="110" rx="18" ry="11" transform="rotate(15 78 110)" fill="#538460"/>
            <ellipse cx="86" cy="64" rx="17" ry="10" transform="rotate(-60 86 64)" fill="#7fb08b"/>
            <ellipse cx="110" cy="78" rx="17" ry="10" transform="rotate(15 110 78)" fill="#538460"/>
            <ellipse cx="120" cy="36" rx="15" ry="9" transform="rotate(-55 120 36)" fill="#7fb08b"/>
            <ellipse cx="144" cy="48" rx="14" ry="8" transform="rotate(10 144 48)" fill="#6b9e78"/>
        """),
    },
    {
        "name": "Watercolor Peony Corner",
        "asset_type": "element",
        "category": "flowers-foliage",
        "tags": ["flower", "flowers", "peony", "rose", "watercolor", "corner", "floral", "peach"],
        "color": "#e08e79",
        "svg": _svg("0 0 180 180", """
            <ellipse cx="95" cy="36" rx="30" ry="12" transform="rotate(-15 95 36)" fill="#65916b"/>
            <ellipse cx="36" cy="95" rx="12" ry="30" transform="rotate(-15 36 95)" fill="#65916b"/>
            <circle cx="52" cy="52" r="34" fill="#fbcfe8"/><circle cx="52" cy="52" r="22" fill="#f472b6"/>
            <circle cx="102" cy="56" r="22" fill="#fed7aa"/><circle cx="102" cy="56" r="12" fill="#fb923c"/>
            <circle cx="56" cy="104" r="22" fill="#fecdd3"/><circle cx="56" cy="104" r="12" fill="#fb7185"/>
        """),
    },

    # --- INDIAN WEDDING & RELIGIOUS ---
    {
        "name": "Royal Indian Bride & Groom",
        "asset_type": "element",
        "category": "indian-wedding",
        "tags": ["wedding", "couple", "wedding couple", "bride", "groom", "indian", "illustration"],
        "color": "#b91c1c",
        "svg": _svg("0 0 180 180", """
            <circle cx="90" cy="90" r="80" fill="#fef3c7" stroke="#d97706" stroke-width="3"/>
            <!-- Groom -->
            <path d="M44 152 L50 92 Q62 80 74 92 L78 152 Z" fill="#fffbeb" stroke="#d97706" stroke-width="2"/>
            <circle cx="62" cy="68" r="13" fill="#e6b89c"/>
            <path d="M46 62 Q62 42 78 62 Z" fill="#b91c1c"/>
            <line x1="62" y1="48" x2="62" y2="36" stroke="#d97706" stroke-width="3"/>
            <!-- Bride -->
            <path d="M90 152 L98 94 Q112 82 126 94 L138 152 Z" fill="#b91c1c" stroke="#d97706" stroke-width="2"/>
            <circle cx="112" cy="70" r="12" fill="#e6b89c"/>
            <path d="M96 64 Q112 48 130 68 L140 120" fill="none" stroke="#f59e0b" stroke-width="3"/>
            <path d="M50 100 Q62 116 74 100" fill="none" stroke="#f97316" stroke-width="4"/>
            <path d="M100 100 Q112 116 124 100" fill="none" stroke="#f97316" stroke-width="4"/>
        """),
    },
    {
        "name": "Sacred Ganesh Emblem",
        "asset_type": "element",
        "category": "indian-wedding",
        "tags": ["ganesh", "ganesha", "pujan", "wedding", "indian", "traditional", "gold", "ornament"],
        "color": "#c89d54",
        "svg": _svg("0 0 160 160", """
            <circle cx="80" cy="80" r="70" fill="none" stroke="#c89d54" stroke-width="3" stroke-dasharray="6 4"/>
            <path d="M55 44 Q80 28 105 44" fill="none" stroke="#c89d54" stroke-width="5" stroke-linecap="round"/>
            <circle cx="80" cy="68" r="24" fill="#c89d54"/>
            <path d="M80 76 Q82 110 62 116 Q50 116 54 104" fill="none" stroke="#c89d54" stroke-width="10" stroke-linecap="round"/>
            <ellipse cx="48" cy="72" rx="12" ry="18" fill="#d97706"/>
            <ellipse cx="112" cy="72" rx="12" ry="18" fill="#d97706"/>
            <circle cx="80" cy="56" r="4" fill="#dc2626"/>
        """),
    },
    {
        "name": "Auspicious Brass Kalash",
        "asset_type": "element",
        "category": "indian-wedding",
        "tags": ["kalash", "pujan", "housewarming", "wedding", "indian", "coconut", "traditional"],
        "color": "#d97706",
        "svg": _svg("0 0 160 160", """
            <ellipse cx="62" cy="52" rx="10" ry="22" transform="rotate(-32 62 52)" fill="#15803d"/>
            <ellipse cx="98" cy="52" rx="10" ry="22" transform="rotate(32 98 52)" fill="#15803d"/>
            <ellipse cx="80" cy="44" rx="10" ry="24" fill="#16a34a"/>
            <circle cx="80" cy="54" r="18" fill="#92400e"/>
            <path d="M58 68 L102 68 L114 96 Q114 134 80 138 Q46 134 46 96 Z" fill="#f59e0b" stroke="#92400e" stroke-width="3"/>
            <circle cx="80" cy="102" r="8" fill="#dc2626"/>
            <rect x="52" y="64" width="56" height="8" rx="4" fill="#fbbf24"/>
        """),
    },
    {
        "name": "Glowing Earthen Diya",
        "asset_type": "element",
        "category": "indian-wedding",
        "tags": ["diya", "lamp", "light", "pujan", "wedding", "chhathi", "festive", "gold"],
        "color": "#f59e0b",
        "svg": _svg("0 0 160 140", """
            <ellipse cx="80" cy="48" rx="18" ry="30" fill="#fde047" opacity="0.45"/>
            <path d="M80 24 Q94 46 80 62 Q66 46 80 24 Z" fill="#f97316"/>
            <path d="M80 34 Q88 48 80 58 Q72 48 80 34 Z" fill="#fef08a"/>
            <path d="M30 74 Q80 122 130 74 Q106 66 80 72 Q54 66 30 74 Z" fill="#b45309" stroke="#78350f" stroke-width="2.5"/>
            <path d="M44 86 Q80 100 116 86" fill="none" stroke="#fbbf24" stroke-width="3"/>
        """),
    },
    {
        "name": "Golden Lotus Mandala",
        "asset_type": "element",
        "category": "indian-wedding",
        "tags": ["mandala", "ornament", "gold", "wedding", "mehndi", "traditional", "background ornaments"],
        "color": "#c89d54",
        "svg": _svg("0 0 180 180", """
            <circle cx="90" cy="90" r="76" fill="none" stroke="#c89d54" stroke-width="2.5" stroke-dasharray="6 4"/>
            <circle cx="90" cy="90" r="56" fill="none" stroke="#c89d54" stroke-width="2"/>
            <ellipse cx="90" cy="40" rx="12" ry="26" fill="none" stroke="#c89d54" stroke-width="2.5"/>
            <ellipse cx="90" cy="140" rx="12" ry="26" fill="none" stroke="#c89d54" stroke-width="2.5"/>
            <ellipse cx="40" cy="90" rx="26" ry="12" fill="none" stroke="#c89d54" stroke-width="2.5"/>
            <ellipse cx="140" cy="90" rx="26" ry="12" fill="none" stroke="#c89d54" stroke-width="2.5"/>
            <circle cx="90" cy="90" r="18" fill="#c89d54"/>
            <circle cx="90" cy="90" r="8" fill="#fef3c7"/>
        """),
    },
    {
        "name": "Intertwined Wedding Rings",
        "asset_type": "element",
        "category": "indian-wedding",
        "tags": ["wedding rings", "rings", "engagement", "wedding", "gold", "diamond"],
        "color": "#d4af37",
        "svg": _svg("0 0 180 140", """
            <circle cx="70" cy="76" r="36" fill="none" stroke="#d4af37" stroke-width="8"/>
            <circle cx="110" cy="76" r="36" fill="none" stroke="#f3d57a" stroke-width="8"/>
            <polygon points="70,18 84,36 70,44 56,36" fill="#bae6fd" stroke="#0284c7" stroke-width="2"/>
        """),
    },
    {
        "name": "Royal Wedding Car",
        "asset_type": "element",
        "category": "indian-wedding",
        "tags": ["wedding car", "wedding cars", "car", "baraat", "wedding", "marigold"],
        "color": "#b91c1c",
        "svg": _svg("0 0 220 140", """
            <path d="M26 92 L40 56 L72 34 L144 34 L176 56 L196 92 Z" fill="#b91c1c" stroke="#d97706" stroke-width="3"/>
            <rect x="74" y="42" width="66" height="22" rx="4" fill="#fef3c7"/>
            <circle cx="64" cy="96" r="18" fill="#1f2937" stroke="#f59e0b" stroke-width="4"/>
            <circle cx="158" cy="96" r="18" fill="#1f2937" stroke="#f59e0b" stroke-width="4"/>
            <circle cx="88" cy="74" r="8" fill="#f97316"/><circle cx="110" cy="74" r="8" fill="#fde047"/>
            <circle cx="132" cy="74" r="8" fill="#f97316"/>
        """),
    },

    # --- HALDI, MEHNDI & SANGEET ---
    {
        "name": "Haldi Couple Illustration",
        "asset_type": "element",
        "category": "haldi-mehndi",
        "tags": ["haldi", "haldi decorations", "couple", "wedding couple", "marigold", "yellow"],
        "color": "#eab308",
        "svg": _svg("0 0 180 160", """
            <circle cx="90" cy="80" r="72" fill="#fef9c3" stroke="#eab308" stroke-width="3"/>
            <path d="M48 134 L54 88 Q64 78 74 88 L78 134 Z" fill="#facc15" stroke="#a16207" stroke-width="2"/>
            <circle cx="64" cy="68" r="11" fill="#e0ab8b"/>
            <path d="M100 134 L104 88 Q116 78 126 88 L132 134 Z" fill="#fb923c" stroke="#a16207" stroke-width="2"/>
            <circle cx="116" cy="68" r="11" fill="#e0ab8b"/>
            <circle cx="42" cy="116" r="10" fill="#f97316"/><circle cx="138" cy="116" r="10" fill="#f97316"/>
        """),
    },
    {
        "name": "Mehndi Bride & Henna",
        "asset_type": "element",
        "category": "haldi-mehndi",
        "tags": ["mehndi", "mehndi decorations", "bride", "henna", "wedding", "green"],
        "color": "#15803d",
        "svg": _svg("0 0 160 160", """
            <circle cx="80" cy="80" r="70" fill="#dcfce7" stroke="#15803d" stroke-width="3"/>
            <path d="M46 138 L62 84 Q80 72 98 84 L114 138 Z" fill="#15803d"/>
            <circle cx="80" cy="60" r="14" fill="#e6b89c"/>
            <path d="M64 56 Q80 38 96 56" fill="#292524"/>
            <circle cx="80" cy="48" r="4" fill="#fbbf24"/>
            <circle cx="63" cy="64" r="5" fill="none" stroke="#fbbf24" stroke-width="2"/>
            <circle cx="97" cy="64" r="5" fill="none" stroke="#fbbf24" stroke-width="2"/>
        """),
    },
    {
        "name": "Sangeet Dancing Couple",
        "asset_type": "element",
        "category": "sangeet-party",
        "tags": ["sangeet", "sangeet decorations", "dancing couple", "dancing couples", "couple", "wedding"],
        "color": "#9333ea",
        "svg": _svg("0 0 180 170", """
            <circle cx="90" cy="85" r="74" fill="#3b0764" stroke="#f0c869" stroke-width="3"/>
            <path d="M46 132 L64 84 L80 110 L70 140 Z" fill="#fef3c7"/>
            <circle cx="64" cy="64" r="11" fill="#e0ab8b"/>
            <path d="M90 92 Q112 76 138 128 L94 136 Z" fill="#e11d48" stroke="#f0c869" stroke-width="2"/>
            <circle cx="110" cy="68" r="11" fill="#e0ab8b"/>
            <path d="M76 86 Q90 68 104 84" fill="none" stroke="#f0c869" stroke-width="3"/>
        """),
    },
    {
        "name": "Festive Dholak & Music",
        "asset_type": "element",
        "category": "sangeet-party",
        "tags": ["sangeet", "mehndi", "dholak", "music", "dj", "indian"],
        "color": "#d97706",
        "svg": _svg("0 0 180 140", """
            <ellipse cx="90" cy="74" rx="54" ry="28" fill="#b45309" stroke="#78350f" stroke-width="3"/>
            <ellipse cx="36" cy="74" rx="10" ry="28" fill="#fef3c7" stroke="#78350f" stroke-width="2.5"/>
            <ellipse cx="144" cy="74" rx="10" ry="28" fill="#fef3c7" stroke="#78350f" stroke-width="2.5"/>
            <path d="M50 52 L74 96 L102 48 L128 96" fill="none" stroke="#fde68a" stroke-width="3"/>
        """),
    },

    # --- BABY & CELEBRATIONS ---
    {
        "name": "Ornate Baby Cradle (Jhula)",
        "asset_type": "element",
        "category": "baby-cute",
        "tags": ["baby", "baby cradle", "cradle", "naming ceremony", "chhathi", "baby shower"],
        "color": "#d97706",
        "svg": _svg("0 0 180 170", """
            <line x1="40" y1="30" x2="140" y2="30" stroke="#b45309" stroke-width="6" stroke-linecap="round"/>
            <line x1="46" y1="30" x2="32" y2="144" stroke="#b45309" stroke-width="5"/>
            <line x1="134" y1="30" x2="148" y2="144" stroke="#b45309" stroke-width="5"/>
            <line x1="64" y1="30" x2="60" y2="86" stroke="#d97706" stroke-width="2.5"/>
            <line x1="116" y1="30" x2="120" y2="86" stroke="#d97706" stroke-width="2.5"/>
            <path d="M50 86 Q90 138 130 86 Z" fill="#fde68a" stroke="#b45309" stroke-width="3"/>
            <circle cx="90" cy="52" r="8" fill="#f472b6"/>
        """),
    },
    {
        "name": "Cute Baby Elephant & Balloon",
        "asset_type": "element",
        "category": "baby-cute",
        "tags": ["baby", "baby shower", "animal", "elephant", "balloon", "balloons", "cute"],
        "color": "#94a3b8",
        "svg": _svg("0 0 180 170", """
            <ellipse cx="86" cy="112" rx="40" ry="30" fill="#cbd5e1" stroke="#64748b" stroke-width="2.5"/>
            <circle cx="60" cy="76" r="26" fill="#cbd5e1" stroke="#64748b" stroke-width="2.5"/>
            <ellipse cx="82" cy="78" rx="18" ry="22" fill="#f1f5f9" stroke="#64748b" stroke-width="2"/>
            <path d="M38 82 Q22 106 38 118" fill="none" stroke="#64748b" stroke-width="6" stroke-linecap="round"/>
            <circle cx="52" cy="72" r="3.5" fill="#1e293b"/>
            <line x1="124" y1="92" x2="136" y2="48" stroke="#94a3b8" stroke-width="2"/>
            <circle cx="138" cy="36" r="18" fill="#f9a8d4" stroke="#db2777" stroke-width="2"/>
        """),
    },
    {
        "name": "Golden Baby Footprints",
        "asset_type": "element",
        "category": "baby-cute",
        "tags": ["baby", "chhathi", "baby welcome", "naming ceremony", "footprints", "gold"],
        "color": "#c89d54",
        "svg": _svg("0 0 150 150", """
            <ellipse cx="52" cy="86" rx="15" ry="26" transform="rotate(-14 52 86)" fill="#c89d54"/>
            <circle cx="38" cy="50" r="5" fill="#c89d54"/><circle cx="50" cy="46" r="4.5" fill="#c89d54"/>
            <circle cx="62" cy="50" r="4" fill="#c89d54"/>
            <ellipse cx="98" cy="78" rx="15" ry="26" transform="rotate(14 98 78)" fill="#c89d54"/>
            <circle cx="88" cy="42" r="4" fill="#c89d54"/><circle cx="100" cy="38" r="4.5" fill="#c89d54"/>
            <circle cx="112" cy="42" r="5" fill="#c89d54"/>
        """),
    },

    # --- STICKERS ---
    {
        "name": "Gold Foil Heart",
        "asset_type": "sticker",
        "category": "stickers-badges",
        "tags": ["heart", "hearts", "love", "wedding", "anniversary", "gold", "sticker"],
        "color": "#e11d48",
        "svg": _svg("0 0 120 120", """
            <path d="M60 100 C60 100 16 70 16 40 C16 24 30 14 44 18 C52 20 57 26 60 32 C63 26 68 20 76 18 C90 14 104 24 104 40 C104 70 60 100 60 100 Z" fill="#e11d48" stroke="#f4d38a" stroke-width="3"/>
        """),
    },
    {
        "name": "Twinkling Gold Stars",
        "asset_type": "sticker",
        "category": "stickers-badges",
        "tags": ["star", "stars", "sparkle", "gold", "sangeet", "birthday", "sticker"],
        "color": "#eab308",
        "svg": _svg("0 0 140 140", """
            <polygon points="70,12 82,50 120,62 82,74 70,112 58,74 20,62 58,50" fill="#facc15" stroke="#ca8a04" stroke-width="2"/>
            <polygon points="110,16 114,28 126,32 114,36 110,48 106,36 94,32 106,28" fill="#fde047"/>
            <polygon points="30,96 34,106 44,110 34,114 30,124 26,114 16,110 26,106" fill="#fde047"/>
        """),
    },
    {
        "name": "Party Confetti Burst",
        "asset_type": "sticker",
        "category": "stickers-badges",
        "tags": ["confetti", "birthday", "sangeet", "dj", "party", "celebration", "sticker"],
        "color": "#8b5cf6",
        "svg": _svg("0 0 160 160", """
            <circle cx="34" cy="40" r="8" fill="#f43f5e"/><circle cx="128" cy="46" r="9" fill="#eab308"/>
            <circle cx="84" cy="24" r="6" fill="#06b6d4"/><rect x="44" y="88" width="16" height="8" rx="3" transform="rotate(35 44 88)" fill="#8b5cf6"/>
            <rect x="104" y="96" width="18" height="8" rx="3" transform="rotate(-25 104 96)" fill="#10b981"/>
            <polygon points="80,62 96,134 64,134" fill="#f59e0b"/>
        """),
    },
    {
        "name": "Pastel Balloons Cluster",
        "asset_type": "sticker",
        "category": "stickers-badges",
        "tags": ["balloons", "balloon", "baby", "baby shower", "birthday", "pastel", "sticker"],
        "color": "#f472b6",
        "svg": _svg("0 0 160 180", """
            <line x1="56" y1="88" x2="80" y2="162" stroke="#94a3b8" stroke-width="2"/>
            <line x1="106" y1="92" x2="80" y2="162" stroke="#94a3b8" stroke-width="2"/>
            <line x1="80" y1="74" x2="80" y2="162" stroke="#94a3b8" stroke-width="2"/>
            <ellipse cx="52" cy="58" rx="24" ry="30" fill="#fbcfe8" stroke="#ec4899" stroke-width="2"/>
            <ellipse cx="108" cy="64" rx="24" ry="30" fill="#bae6fd" stroke="#38bdf8" stroke-width="2"/>
            <ellipse cx="80" cy="44" rx="26" ry="32" fill="#fde68a" stroke="#eab308" stroke-width="2"/>
        """),
    },

    # --- GRAPHICS: DECORATIVE BORDERS & ROYAL ARCHES ---
    {
        "name": "Mughal Cusped Gold Arch",
        "asset_type": "graphic",
        "category": "borders-arches",
        "tags": ["royal arch", "royal arches", "decorative border", "decorative borders", "mughal", "wedding", "gold"],
        "color": "#c89d54",
        "svg": _svg("0 0 400 560", """
            <rect x="16" y="16" width="368" height="528" rx="8" fill="none" stroke="#c89d54" stroke-width="4"/>
            <path d="M40 520 L40 165 Q40 115 80 105 Q98 78 134 72 Q165 44 200 34 Q235 44 266 72 Q302 78 320 105 Q360 115 360 165 L360 520 Z" fill="none" stroke="#c89d54" stroke-width="3.5"/>
        """),
    },
    {
        "name": "Double Gold Foil Border",
        "asset_type": "graphic",
        "category": "borders-arches",
        "tags": ["decorative border", "decorative borders", "border", "gold", "minimal", "wedding"],
        "color": "#c89d54",
        "svg": _svg("0 0 400 560", """
            <rect x="18" y="18" width="364" height="524" fill="none" stroke="#c89d54" stroke-width="4"/>
            <rect x="30" y="30" width="340" height="500" fill="none" stroke="#c89d54" stroke-width="1.5"/>
            <circle cx="30" cy="30" r="8" fill="#c89d54"/><circle cx="370" cy="30" r="8" fill="#c89d54"/>
            <circle cx="30" cy="530" r="8" fill="#c89d54"/><circle cx="370" cy="530" r="8" fill="#c89d54"/>
        """),
    },
    {
        "name": "Royal Palace Skyline Ornament",
        "asset_type": "graphic",
        "category": "borders-arches",
        "tags": ["palace", "royal arches", "background ornaments", "wedding", "indian", "gold"],
        "color": "#c89d54",
        "svg": _svg("0 0 360 160", """
            <path d="M10 140 L50 140 L50 105 Q70 78 90 105 L90 140 L135 140 L135 95 Q180 32 225 95 L225 140 L270 140 L270 105 Q290 78 310 105 L310 140 L350 140" fill="none" stroke="#c89d54" stroke-width="4"/>
            <line x1="180" y1="22" x2="180" y2="54" stroke="#c89d54" stroke-width="3"/>
        """),
    },

    # --- BACKGROUNDS (11 collections from Section 9) ---
    {
        "name": "Floral Ivory Silk Backdrop",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["floral backgrounds", "floral", "ivory", "silk", "wedding"],
        "color": "#fbf6ee",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#fbf6ee"/>
            <circle cx="70" cy="70" r="90" fill="#f7d6e0" opacity="0.45"/>
            <circle cx="430" cy="630" r="95" fill="#f7d6e0" opacity="0.45"/>
            <rect x="24" y="24" width="452" height="652" fill="none" stroke="#c89d54" stroke-width="2"/>
        """),
    },
    {
        "name": "Blush Watercolor Wash",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["watercolor backgrounds", "watercolor", "pink", "pastel", "floral", "texture"],
        "color": "#fdf0f3",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#fdf0f3"/>
            <ellipse cx="120" cy="140" rx="180" ry="140" fill="#f9cbd8" opacity="0.55"/>
            <ellipse cx="380" cy="550" rx="190" ry="150" fill="#f5b8ca" opacity="0.45"/>
        """),
    },
    {
        "name": "Royal Crimson Wedding Backdrop",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["royal wedding backgrounds", "royal", "wedding", "red", "gold", "crimson"],
        "color": "#5c0a14",
        "svg": _svg("0 0 500 700", """
            <defs><radialGradient id="rc" cx="50%" cy="45%" r="65%"><stop offset="0%" stop-color="#881322"/><stop offset="100%" stop-color="#3f050c"/></radialGradient></defs>
            <rect width="500" height="700" fill="url(#rc)"/>
            <rect x="20" y="20" width="460" height="660" fill="none" stroke="#e5be73" stroke-width="3"/>
        """),
    },
    {
        "name": "Udaipur Palace Night Backdrop",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["palace backgrounds", "palace", "royal", "purple", "gold", "sangeet"],
        "color": "#261036",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#261036"/>
            <circle cx="90" cy="90" r="3" fill="#f0c869"/><circle cx="400" cy="120" r="3" fill="#f0c869"/>
            <circle cx="250" cy="60" r="4" fill="#f0c869"/>
            <path d="M0 640 L80 640 L80 580 Q130 530 180 580 L180 640 L210 640 L210 560 Q250 500 290 560 L290 640 L320 640 L320 580 Q370 530 420 580 L420 640 L500 640 L500 700 L0 700 Z" fill="#160722"/>
        """),
    },
    {
        "name": "Carrara White Marble",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["marble backgrounds", "marble", "luxury", "minimal", "white", "gold", "texture"],
        "color": "#f8fafc",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#f8fafc"/>
            <path d="M0 160 Q140 120 260 220 T500 260" fill="none" stroke="#cbd5e1" stroke-width="4" opacity="0.6"/>
            <path d="M0 480 Q180 420 320 510 T500 540" fill="none" stroke="#d4af37" stroke-width="2" opacity="0.45"/>
        """),
    },
    {
        "name": "Warm Handmade Paper Texture",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["paper textures", "paper", "texture", "minimal", "cream"],
        "color": "#f5efe6",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#f5efe6"/>
            <rect x="26" y="26" width="448" height="648" fill="none" stroke="#b58a55" stroke-width="1.2" opacity="0.6"/>
        """),
    },
    {
        "name": "Champagne Gold Foil Texture",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["gold textures", "gold", "foil", "luxury", "reception"],
        "color": "#e8d29d",
        "svg": _svg("0 0 500 700", """
            <defs><linearGradient id="gf" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f7e7ba"/><stop offset="50%" stop-color="#d4af5a"/><stop offset="100%" stop-color="#f2dc9b"/></linearGradient></defs>
            <rect width="500" height="700" fill="url(#gf)"/>
        """),
    },
    {
        "name": "Soft Peach Pastel Backdrop",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["pastel backgrounds", "pastel", "peach", "soft", "wedding", "baby"],
        "color": "#fdeee7",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#fdeee7"/>
            <circle cx="250" cy="300" r="240" fill="#fff7f3" opacity="0.65"/>
        """),
    },
    {
        "name": "Traditional Gujarati Bandhani",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["traditional indian backgrounds", "traditional", "indian", "gujarati", "bandhani"],
        "color": "#7d141d",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#7d141d"/>
            <rect x="22" y="22" width="456" height="656" fill="none" stroke="#f2b84b" stroke-width="3" stroke-dasharray="10 8"/>
        """),
    },
    {
        "name": "Baby Clouds Pastel Sky",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["baby-themed backgrounds", "baby", "pastel", "clouds", "blue", "shower"],
        "color": "#eef5fc",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#eef5fc"/>
            <circle cx="90" cy="640" r="65" fill="#ffffff" opacity="0.85"/>
            <circle cx="170" cy="655" r="55" fill="#ffffff" opacity="0.85"/>
            <circle cx="340" cy="650" r="60" fill="#ffffff" opacity="0.85"/>
            <circle cx="420" cy="640" r="65" fill="#ffffff" opacity="0.85"/>
        """),
    },
    {
        "name": "Minimal Ivory Linen",
        "asset_type": "background",
        "category": "backgrounds",
        "tags": ["minimal backgrounds", "minimal", "ivory", "clean", "modern", "texture"],
        "color": "#faf7f2",
        "svg": _svg("0 0 500 700", """
            <rect width="500" height="700" fill="#faf7f2"/>
            <rect x="30" y="30" width="440" height="640" fill="none" stroke="#d5c7b5" stroke-width="1.5"/>
        """),
    },

    # --- PHOTO FRAMES (all 7 from Section 9) ---
    {
        "name": "Circle Photo Frame",
        "asset_type": "frame",
        "category": "photo-frames",
        "frame_shape": "circle",
        "tags": ["frame", "frames", "circle", "photo frame"],
        "color": "#c89d54",
        "svg": _svg("0 0 180 180", """
            <circle cx="90" cy="90" r="78" fill="#e2e8f0" stroke="#c89d54" stroke-width="5"/>
            <path d="M40 130 L72 95 L98 118 L120 96 L142 130 Z" fill="#94a3b8"/>
            <circle cx="65" cy="65" r="12" fill="#cbd5e1"/>
        """),
    },
    {
        "name": "Square Photo Frame",
        "asset_type": "frame",
        "category": "photo-frames",
        "frame_shape": "square",
        "tags": ["frame", "frames", "square", "photo frame"],
        "color": "#c89d54",
        "svg": _svg("0 0 180 180", """
            <rect x="16" y="16" width="148" height="148" fill="#e2e8f0" stroke="#c89d54" stroke-width="5"/>
            <path d="M36 142 L72 98 L98 122 L124 94 L148 142 Z" fill="#94a3b8"/>
            <circle cx="60" cy="60" r="12" fill="#cbd5e1"/>
        """),
    },
    {
        "name": "Rounded Photo Frame",
        "asset_type": "frame",
        "category": "photo-frames",
        "frame_shape": "rounded",
        "tags": ["frame", "frames", "rounded", "photo frame"],
        "color": "#c89d54",
        "svg": _svg("0 0 180 180", """
            <rect x="16" y="16" width="148" height="148" rx="28" fill="#e2e8f0" stroke="#c89d54" stroke-width="5"/>
            <path d="M36 142 L72 98 L98 122 L124 94 L148 142 Z" fill="#94a3b8"/>
        """),
    },
    {
        "name": "Oval Photo Frame",
        "asset_type": "frame",
        "category": "photo-frames",
        "frame_shape": "oval",
        "tags": ["frame", "frames", "oval", "photo frame"],
        "color": "#c89d54",
        "svg": _svg("0 0 180 220", """
            <ellipse cx="90" cy="110" rx="70" ry="92" fill="#e2e8f0" stroke="#c89d54" stroke-width="5"/>
            <path d="M40 160 L72 118 L98 140 L122 114 L144 160 Z" fill="#94a3b8"/>
        """),
    },
    {
        "name": "Royal Arch Frame",
        "asset_type": "frame",
        "category": "photo-frames",
        "frame_shape": "royal-arch",
        "tags": ["frame", "frames", "royal arch", "arch", "wedding"],
        "color": "#c89d54",
        "svg": _svg("0 0 180 220", """
            <path d="M22 200 L22 92 Q22 22 90 22 Q158 22 158 92 L158 200 Z" fill="#e2e8f0" stroke="#c89d54" stroke-width="5"/>
            <path d="M40 184 L74 132 L100 154 L124 126 L144 184 Z" fill="#94a3b8"/>
        """),
    },
    {
        "name": "Floral Wreath Frame",
        "asset_type": "frame",
        "category": "photo-frames",
        "frame_shape": "floral-frame",
        "tags": ["frame", "frames", "floral frame", "flower", "wedding"],
        "color": "#e17a96",
        "svg": _svg("0 0 200 200", """
            <circle cx="100" cy="100" r="72" fill="#e2e8f0" stroke="#c89d54" stroke-width="4"/>
            <circle cx="48" cy="48" r="18" fill="#f4a6bc"/><circle cx="152" cy="48" r="18" fill="#f4a6bc"/>
            <circle cx="48" cy="152" r="18" fill="#f4a6bc"/><circle cx="152" cy="152" r="18" fill="#f4a6bc"/>
        """),
    },
    {
        "name": "Heart Photo Frame",
        "asset_type": "frame",
        "category": "photo-frames",
        "frame_shape": "heart-frame",
        "tags": ["frame", "frames", "heart", "heart frame", "love"],
        "color": "#e11d48",
        "svg": _svg("0 0 180 180", """
            <path d="M90 156 C90 156 20 112 20 62 C20 36 42 20 66 28 C78 32 85 40 90 50 C95 40 102 32 114 28 C138 20 160 36 160 62 C160 112 90 156 90 156 Z" fill="#e2e8f0" stroke="#e11d48" stroke-width="5"/>
        """),
    },

    # --- EXPANDED 22-CATEGORY ELEMENTS LIBRARY ---
    {
        "name": "Royal Peacock Feather Crest",
        "asset_type": "element",
        "category": "peacock",
        "tags": ["peacock", "bird", "royal", "indian", "feather", "wedding"],
        "color": "#0f766e",
        "svg": _svg("0 0 180 180", """
            <path d="M90 155 Q42 120 42 74 Q42 32 90 22 Q138 32 138 74 Q138 120 90 155 Z" fill="#0d9488" opacity="0.22" stroke="#0f766e" stroke-width="2.5"/>
            <ellipse cx="90" cy="64" rx="28" ry="34" fill="#14b8a6"/>
            <ellipse cx="90" cy="64" rx="18" ry="22" fill="#1d4ed8"/>
            <ellipse cx="90" cy="62" rx="9" ry="12" fill="#1e1b4b"/>
            <circle cx="90" cy="58" r="4" fill="#facc15"/>
            <path d="M90 98 L90 162" stroke="#c89d54" stroke-width="4" stroke-linecap="round"/>
            <path d="M56 122 Q90 102 124 122" fill="none" stroke="#c89d54" stroke-width="2.5"/>
        """),
    },
    {
        "name": "Golden Kairi Paisley Motif",
        "asset_type": "element",
        "category": "paisley",
        "tags": ["paisley", "kairi", "henna", "mehndi", "indian", "traditional", "gold"],
        "color": "#c89d54",
        "svg": _svg("0 0 160 180", """
            <path d="M92 24 C132 34 140 94 114 134 C94 162 46 156 36 124 C26 92 54 70 76 64 C96 58 98 38 76 28 C82 22 86 22 92 24 Z" fill="#fef3c7" stroke="#c89d54" stroke-width="4"/>
            <circle cx="78" cy="112" r="20" fill="none" stroke="#c89d54" stroke-width="2.5" stroke-dasharray="4 3"/>
            <circle cx="78" cy="112" r="9" fill="#d97706"/>
            <circle cx="104" cy="76" r="4" fill="#c89d54"/><circle cx="116" cy="96" r="4" fill="#c89d54"/>
        """),
    },
    {
        "name": "Filigree Gold Corner Flourish",
        "asset_type": "element",
        "category": "corners",
        "tags": ["corner", "corners", "border", "gold", "filigree", "flourish", "wedding"],
        "color": "#c89d54",
        "svg": _svg("0 0 160 160", """
            <path d="M20 140 L20 28 Q20 20 28 20 L140 20" fill="none" stroke="#c89d54" stroke-width="5" stroke-linecap="round"/>
            <path d="M36 120 L36 42 Q36 36 42 36 L120 36" fill="none" stroke="#c89d54" stroke-width="2"/>
            <path d="M20 74 Q58 74 74 20" fill="none" stroke="#c89d54" stroke-width="2.5"/>
            <circle cx="38" cy="38" r="7" fill="#c89d54"/>
            <circle cx="96" cy="20" r="4" fill="#c89d54"/><circle cx="20" cy="96" r="4" fill="#c89d54"/>
        """),
    },
    {
        "name": "Ornamental Royal Divider",
        "asset_type": "element",
        "category": "dividers",
        "tags": ["divider", "dividers", "line", "flourish", "ornament", "gold"],
        "color": "#c89d54",
        "svg": _svg("0 0 320 70", """
            <line x1="16" y1="35" x2="124" y2="35" stroke="#c89d54" stroke-width="2.5"/>
            <line x1="196" y1="35" x2="304" y2="35" stroke="#c89d54" stroke-width="2.5"/>
            <path d="M160 14 L176 35 L160 56 L144 35 Z" fill="#c89d54"/>
            <circle cx="132" cy="35" r="5" fill="#c89d54"/><circle cx="188" cy="35" r="5" fill="#c89d54"/>
            <circle cx="160" cy="35" r="5" fill="#fffbeb"/>
        """),
    },
    {
        "name": "Mandap Wedding Canopy",
        "asset_type": "element",
        "category": "wedding-decorations",
        "tags": ["wedding", "mandap", "decoration", "toran", "indian", "marigold"],
        "color": "#b91c1c",
        "svg": _svg("0 0 200 180", """
            <path d="M20 62 Q100 18 180 62 Z" fill="#b91c1c" stroke="#d97706" stroke-width="3"/>
            <line x1="36" y1="62" x2="36" y2="162" stroke="#d97706" stroke-width="6"/>
            <line x1="164" y1="62" x2="164" y2="162" stroke="#d97706" stroke-width="6"/>
            <path d="M36 66 Q100 102 164 66" fill="none" stroke="#f59e0b" stroke-width="6"/>
            <circle cx="68" cy="80" r="8" fill="#f97316"/><circle cx="100" cy="86" r="9" fill="#fde047"/>
            <circle cx="132" cy="80" r="8" fill="#f97316"/>
            <rect x="24" y="156" width="152" height="10" rx="4" fill="#d97706"/>
        """),
    },
    {
        "name": "Auspicious Swastik & Lotus Seal",
        "asset_type": "element",
        "category": "indian-traditional-motifs",
        "tags": ["traditional", "indian", "motif", "auspicious", "pujan", "wedding", "red", "gold"],
        "color": "#dc2626",
        "svg": _svg("0 0 160 160", """
            <circle cx="80" cy="80" r="68" fill="#fef2f2" stroke="#c89d54" stroke-width="4"/>
            <circle cx="80" cy="80" r="54" fill="none" stroke="#dc2626" stroke-width="2" stroke-dasharray="5 4"/>
            <path d="M80 42 L80 118 M42 80 L118 80 M80 42 L112 42 M118 80 L118 112 M80 118 L48 118 M42 80 L42 48" fill="none" stroke="#dc2626" stroke-width="7" stroke-linecap="round"/>
            <circle cx="62" cy="62" r="4" fill="#d97706"/><circle cx="98" cy="62" r="4" fill="#d97706"/>
            <circle cx="62" cy="98" r="4" fill="#d97706"/><circle cx="98" cy="98" r="4" fill="#d97706"/>
        """),
    },
    {
        "name": "Sparkling Gold Bokeh Cluster",
        "asset_type": "element",
        "category": "background-decorations",
        "tags": ["background", "decorations", "bokeh", "sparkle", "glow", "gold"],
        "color": "#eab308",
        "svg": _svg("0 0 180 180", """
            <circle cx="58" cy="62" r="34" fill="#fde047" opacity="0.35"/>
            <circle cx="116" cy="96" r="42" fill="#facc15" opacity="0.28"/>
            <circle cx="72" cy="126" r="24" fill="#fef08a" opacity="0.45"/>
            <polygon points="122,26 126,38 138,42 126,46 122,58 118,46 106,42 118,38" fill="#eab308"/>
            <polygon points="40,104 43,112 51,115 43,118 40,126 37,118 29,115 37,112" fill="#eab308"/>
        """),
    },
    {
        "name": "Twin Romantic Hearts",
        "asset_type": "element",
        "category": "hearts",
        "tags": ["heart", "hearts", "love", "engagement", "wedding", "anniversary"],
        "color": "#e11d48",
        "svg": _svg("0 0 180 150", """
            <path d="M68 118 C68 118 22 86 22 54 C22 36 36 26 50 30 C58 32 64 38 68 45 C72 38 78 32 86 30 C100 26 114 36 114 54 C114 86 68 118 68 118 Z" fill="#fb7185" stroke="#be123c" stroke-width="3"/>
            <path d="M116 126 C116 126 78 98 78 72 C78 58 90 50 102 53 C108 55 113 60 116 65 C119 60 124 55 130 53 C142 50 154 58 154 72 C154 98 116 126 116 126 Z" fill="#e11d48" stroke="#fde68a" stroke-width="2.5"/>
        """),
    },
    {
        "name": "Organic Terracotta Arch Blob",
        "asset_type": "element",
        "category": "abstract-shapes",
        "tags": ["abstract", "shape", "arch", "blob", "modern", "minimal"],
        "color": "#d97757",
        "svg": _svg("0 0 160 180", """
            <path d="M28 156 L28 76 Q28 22 80 22 Q132 22 132 76 L132 156 Z" fill="#f3d5c8" stroke="#d97757" stroke-width="3"/>
            <circle cx="116" cy="52" r="24" fill="#d97757" opacity="0.35"/>
        """),
    },
    {
        "name": "Venue Pin & Calendar Icons",
        "asset_type": "element",
        "category": "icons",
        "tags": ["icon", "icons", "venue", "location", "map", "pin", "rsvp"],
        "color": "#8e6736",
        "svg": _svg("0 0 140 140", """
            <path d="M70 18 C46 18 28 36 28 60 C28 92 70 126 70 126 C70 126 112 92 112 60 C112 36 94 18 70 18 Z" fill="#fef3c7" stroke="#8e6736" stroke-width="5"/>
            <circle cx="70" cy="58" r="16" fill="#8e6736"/>
        """),
    },
    {
        "name": "Calendar Date Icon",
        "asset_type": "element",
        "category": "icons",
        "tags": ["icon", "icons", "calendar", "date", "save the date", "time"],
        "color": "#8e6736",
        "svg": _svg("0 0 140 140", """
            <rect x="20" y="28" width="100" height="92" rx="12" fill="#fffbeb" stroke="#8e6736" stroke-width="5"/>
            <path d="M20 52 L120 52" stroke="#8e6736" stroke-width="5"/>
            <line x1="46" y1="16" x2="46" y2="38" stroke="#8e6736" stroke-width="6" stroke-linecap="round"/>
            <line x1="94" y1="16" x2="94" y2="38" stroke="#8e6736" stroke-width="6" stroke-linecap="round"/>
            <path d="M70 98 C70 98 50 84 50 72 C50 65 56 60 62 62 C66 63 68 66 70 69 C72 66 74 63 78 62 C84 60 90 65 90 72 C90 84 70 98 70 98 Z" fill="#c89d54"/>
        """),
    },
    {
        "name": "Gold Scalloped Frame Border",
        "asset_type": "element",
        "category": "frames",
        "tags": ["frame", "frames", "border", "gold", "scallop", "ornament"],
        "color": "#c89d54",
        "svg": _svg("0 0 200 260", """
            <rect x="14" y="14" width="172" height="232" rx="18" fill="none" stroke="#c89d54" stroke-width="4"/>
            <path d="M28 232 L28 96 C28 48 64 28 100 28 C136 28 172 48 172 96 L172 232 Z" fill="none" stroke="#c89d54" stroke-width="2.5" stroke-dasharray="6 4"/>
        """),
    },
]


def sync_assets_and_fonts(force=False):
    if (
        not force
        and DesignCategory.objects.filter(slug="floral", is_primary=True).exists()
        and DesignSubcategory.objects.filter(slug="floral-hibiscus").exists()
        and DesignAsset.objects.filter(name="Hibiscus Blossom").exists()
    ):
        return

    cat_map = {}
    for name, slug, icon, desc, order in DESIGN_CATEGORIES:
        c, _ = DesignCategory.objects.update_or_create(
            slug=slug,
            defaults={
                "name": name,
                "icon": icon,
                "description": desc,
                "sort_order": order + 100,
                "is_primary": slug == "haldi-mehndi",
                "is_active": True,
            },
        )
        cat_map[slug] = c

    for name, slug, icon, desc, order in PRIMARY_ELEMENT_CATEGORIES:
        c, _ = DesignCategory.objects.update_or_create(
            slug=slug,
            defaults={
                "name": name,
                "icon": icon,
                "description": desc,
                "sort_order": order,
                "is_primary": True,
                "is_active": True,
            },
        )
        cat_map[slug] = c

    subcat_map = {}
    for cat_slug, sub_names in CATEGORY_SUBCATEGORIES.items():
        cat_obj = cat_map[cat_slug]
        for s_idx, sub_name in enumerate(sub_names, start=1):
            sub_slug = f"{cat_slug}-{slugify(sub_name)}"
            sub_obj, _ = DesignSubcategory.objects.update_or_create(
                slug=sub_slug,
                defaults={
                    "category": cat_obj,
                    "name": sub_name,
                    "sort_order": s_idx,
                    "is_active": True,
                },
            )
            subcat_map[(cat_slug, sub_name)] = sub_obj

    # Ensure every one of the 22 requested library categories has primary assets linked cleanly
    CATEGORY_ALIASES = {
        "Blush Rose Bouquet": "floral-decorations",
        "Golden Marigold Blossom": "flowers",
        "Marigold Garland String": "floral-decorations",
        "Sacred Pink Lotus": "flowers",
        "Eucalyptus Leaf Branch": "leaves",
        "Watercolor Peony Corner": "floral-decorations",
        "Royal Indian Bride & Groom": "wedding-couple-illustrations",
        "Sacred Ganesh Emblem": "ganesh-illustrations",
        "Auspicious Brass Kalash": "kalash",
        "Glowing Earthen Diya": "diyas",
        "Golden Lotus Mandala": "mandala",
        "Intertwined Wedding Rings": "rings",
        "Royal Wedding Car": "wedding-decorations",
        "Haldi Couple Illustration": "wedding-couple-illustrations",
        "Mehndi Bride & Henna": "wedding-couple-illustrations",
        "Sangeet Dancing Couple": "wedding-couple-illustrations",
        "Gold Foil Heart": "stickers",
        "Twinkling Gold Stars": "stickers",
        "Party Confetti Burst": "stickers",
        "Pastel Balloons Cluster": "stickers",
        "Mughal Cusped Gold Arch": "borders",
        "Double Gold Foil Border": "borders",
        "Royal Palace Skyline Ornament": "background-decorations",
    }

    all_tags = {t for item in ASSETS for t in item["tags"]} | {
        t for row in STARTER_LIBRARY_ITEMS for t in row[10]
    }
    tag_cache = {}
    for tag_name in all_tags:
        tag_obj, _ = AssetTag.objects.get_or_create(name=tag_name)
        tag_cache[tag_name] = tag_obj

    for idx, item in enumerate(ASSETS):
        cat_slug = CATEGORY_ALIASES.get(item["name"], item["category"])
        asset, _ = DesignAsset.objects.update_or_create(
            name=item["name"],
            asset_type=item["asset_type"],
            defaults={
                "category": cat_map.get(cat_slug) or cat_map.get(item["category"]),
                "tags_text": ", ".join(item["tags"]),
                "svg_content": item["svg"],
                "frame_shape": item.get("frame_shape", ""),
                "default_color": item.get("color", "#c89d54"),
                "is_vector": True,
                "is_premium": item.get("is_premium", False),
                "is_active": True,
                "sort_order": idx + 200,
            },
        )
        asset.tags.set([tag_cache[t] for t in item["tags"]])

    for idx, row in enumerate(STARTER_LIBRARY_ITEMS):
        (
            cat_slug,
            sub_name,
            asset_name,
            asset_type,
            color,
            is_featured,
            alt_names,
            search_kw,
            hindi_kw,
            gujarati_kw,
            tags,
            desc,
            svg_markup,
        ) = row
        cat_obj = cat_map.get(cat_slug)
        sub_obj = subcat_map.get((cat_slug, sub_name))
        asset, _ = DesignAsset.objects.update_or_create(
            name=asset_name,
            asset_type=asset_type,
            defaults={
                "category": cat_obj,
                "subcategory": sub_obj,
                "alt_names": alt_names,
                "search_keywords": search_kw,
                "hindi_keywords": hindi_kw,
                "gujarati_keywords": gujarati_kw,
                "description": desc,
                "tags_text": ", ".join(tags),
                "svg_content": svg_markup,
                "default_color": color,
                "is_vector": True,
                "is_featured": is_featured,
                "is_active": True,
                "sort_order": idx,
            },
        )
        asset.tags.set([tag_cache[t] for t in tags])

    for name, family, fcat, sample, order in FONTS:
        DesignFont.objects.update_or_create(
            family=family,
            defaults={
                "name": name,
                "category": fcat,
                "sample_text": sample,
                "sort_order": order,
                "is_active": True,
            },
        )
