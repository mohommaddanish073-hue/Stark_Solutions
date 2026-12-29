"""Generate a lightweight visual web-style preview from a brief's requirements."""
import re


_DOMAIN_PRESETS = [
    {
        "key": "fashion",
        "keywords": ("clothing", "fashion", "apparel", "wear", "boutique", "dress", "shirt", "shoe", "sneaker", "store", "garment", "streetwear"),
        "nav": ["Home", "Shop", "Collections", "Cart"],
        "headline": "New Season Essentials",
        "subhead": "Curated apparel designed for everyday style and comfort.",
        "cta": "Shop Collection",
        "cards": [
            {"title": "Linen Jacket", "meta": "New arrival", "tag": "Top pick"},
            {"title": "Relaxed Denim", "meta": "Bestseller", "tag": "Popular"},
            {"title": "Cotton Tee", "meta": "Everyday basic", "tag": "Classic"},
        ],
        "palette": ["#18181B", "#DC2626", "#F4F4F5", "#D4A373"],
        "style_label": "Editorial Storefront",
        "theme": "fashion",
    },
    {
        "key": "food",
        "keywords": ("restaurant", "cafe", "coffee", "bakery", "food", "menu", "delivery", "kitchen", "catering", "pizza", "burger"),
        "nav": ["Home", "Menu", "Reserve", "Order"],
        "headline": "Fresh Flavors Daily",
        "subhead": "Handcrafted dishes made with seasonal local ingredients.",
        "cta": "View Menu",
        "cards": [
            {"title": "Chef's Special", "meta": "House favorite", "tag": "Hot"},
            {"title": "Artisan Bowl", "meta": "Freshly prepared", "tag": "Vegan"},
            {"title": "Signature Brew", "meta": "Roasted daily", "tag": "Drink"},
        ],
        "palette": ["#292524", "#C2410C", "#FEF3C7", "#78350F"],
        "style_label": "Warm Hospitality",
        "theme": "food",
    },
    {
        "key": "portfolio",
        "keywords": ("portfolio", "photographer", "photography", "freelancer", "designer", "architect", "artist", "creative", "studio", "agency"),
        "nav": ["Work", "About", "Services", "Contact"],
        "headline": "Selected Works & Case Studies",
        "subhead": "Helping brands tell clear visual stories through design.",
        "cta": "See Projects",
        "cards": [
            {"title": "Brand Identity", "meta": "2026 project", "tag": "Case study"},
            {"title": "Editorial Web", "meta": "UI / UX design", "tag": "Featured"},
            {"title": "Campaign Art", "meta": "Visual direction", "tag": "Creative"},
        ],
        "palette": ["#0F172A", "#2563EB", "#F1F5F9", "#64748B"],
        "style_label": "Clean Portfolio Grid",
        "theme": "portfolio",
    },
    {
        "key": "fitness",
        "keywords": ("gym", "fitness", "yoga", "workout", "coach", "trainer", "health", "wellness", "clinic", "spa"),
        "nav": ["Home", "Programs", "Trainers", "Join"],
        "headline": "Build Strength With Purpose",
        "subhead": "Guided sessions and flexible plans tailored to your goals.",
        "cta": "Start Trial",
        "cards": [
            {"title": "Strength Lab", "meta": "Guided classes", "tag": "Popular"},
            {"title": "Mobility Flow", "meta": "All levels", "tag": "Wellness"},
            {"title": "1-on-1 Coaching", "meta": "Custom plan", "tag": "Pro"},
        ],
        "palette": ["#064E3B", "#10B981", "#ECFDF5", "#1F2937"],
        "style_label": "Energetic Wellness",
        "theme": "fitness",
    },
    {
        "key": "ecommerce",
        "keywords": ("e-commerce", "ecommerce", "online store", "shop", "marketplace", "product", "checkout", "cart", "sell"),
        "nav": ["Home", "Shop", "Deals", "Cart"],
        "headline": "Modern Online Storefront",
        "subhead": "Fast browsing, clear product details, and smooth checkout.",
        "cta": "Browse Products",
        "cards": [
            {"title": "Featured Item", "meta": "Ready to ship", "tag": "New"},
            {"title": "Top Rated", "meta": "Customer pick", "tag": "Trending"},
            {"title": "Value Bundle", "meta": "Limited offer", "tag": "Bundle"},
        ],
        "palette": ["#111827", "#DC2626", "#F9FAFB", "#4B5563"],
        "style_label": "Conversion E-commerce",
        "theme": "ecommerce",
    },
    {
        "key": "saas",
        "keywords": ("saas", "app", "software", "dashboard", "platform", "startup", "analytics", "ai", "tool", "tech", "booking"),
        "nav": ["Product", "Features", "Pricing", "Login"],
        "headline": "Work Smarter in One Place",
        "subhead": "Clear workflows, live insights, and effortless collaboration.",
        "cta": "Get Started",
        "cards": [
            {"title": "Live Overview", "meta": "Real-time metrics", "tag": "Core"},
            {"title": "Automation", "meta": "Save hours weekly", "tag": "Smart"},
            {"title": "Team Access", "meta": "Role-based control", "tag": "Secure"},
        ],
        "palette": ["#1E1B4B", "#4F46E5", "#EEF2FF", "#0EA5E9"],
        "style_label": "Product SaaS Layout",
        "theme": "saas",
    },
]

_DEFAULT_WEB = {
    "key": "general",
    "nav": ["Home", "About", "Services", "Contact"],
    "headline": "Built Around Your Brand",
    "subhead": "A clean, responsive layout focused on clarity and user trust.",
    "cta": "Explore More",
    "cards": [
        {"title": "Key Highlight", "meta": "Primary offering", "tag": "Focus"},
        {"title": "How It Works", "meta": "Simple steps", "tag": "Process"},
        {"title": "Get in Touch", "meta": "Direct inquiry", "tag": "Contact"},
    ],
    "palette": ["#171717", "#DC2626", "#F7F7F8", "#52525B"],
    "style_label": "Clean Responsive Web",
    "theme": "general",
}

_NON_WEB_TYPES = {
    "Logo": {
        "kind": "brand",
        "style_label": "Brand Identity Concept",
        "palette": ["#171717", "#DC2626", "#F4F4F5", "#A1A1AA"],
    },
    "Graphic Design": {
        "kind": "poster",
        "style_label": "Visual Composition Concept",
        "palette": ["#18181B", "#DC2626", "#FEF2F2", "#52525B"],
    },
    "Thumbnail": {
        "kind": "thumbnail",
        "style_label": "High-Contrast Thumbnail Frame",
        "palette": ["#0F172A", "#EF4444", "#FACC15", "#FFFFFF"],
    },
    "Video Editing": {
        "kind": "video",
        "style_label": "Video Storyboard Style",
        "palette": ["#111827", "#DC2626", "#E5E7EB", "#38BDF8"],
    },
    "Writing": {
        "kind": "article",
        "style_label": "Editorial Article Layout",
        "palette": ["#171717", "#B91C1C", "#FAFAFA", "#71717A"],
    },
}

_STYLE_KEYWORDS = [
    ("minimal", "Minimalist"),
    ("minimalist", "Minimalist"),
    ("clean", "Clean"),
    ("modern", "Modern"),
    ("luxury", "Luxury"),
    ("bold", "Bold"),
    ("dark", "Dark theme"),
    ("futuristic", "Futuristic"),
    ("vintage", "Vintage"),
    ("retro", "Retro"),
    ("playful", "Playful"),
    ("corporate", "Corporate"),
    ("professional", "Professional"),
    ("pastel", "Pastel"),
    ("simple", "Simple"),
]


def _pick_preset(text: str) -> dict:
    lower = text.lower()
    for preset in _DOMAIN_PRESETS:
        if any(re.search(r"\b" + re.escape(kw) + r"\b", lower) for kw in preset["keywords"]):
            return preset
    return _DEFAULT_WEB


def _extract_palette(text: str, default_palette: list[str]) -> list[str]:
    lower = text.lower()
    if "blue" in lower:
        return ["#0F172A", "#2563EB", "#EFF6FF", "#64748B"]
    if "green" in lower or "eco" in lower or "organic" in lower:
        return ["#064E3B", "#16A34A", "#F0FDF4", "#374151"]
    if "purple" in lower or "violet" in lower:
        return ["#1E1B4B", "#7C3AED", "#F5F3FF", "#6366F1"]
    if "gold" in lower or "luxury" in lower:
        return ["#18181B", "#B45309", "#FFFBEB", "#78716C"]
    if "pink" in lower or "rose" in lower:
        return ["#1F2937", "#DB2777", "#FDF2F8", "#9CA3AF"]
    if "dark" in lower:
        return ["#09090B", "#DC2626", "#27272A", "#A1A1AA"]
    return default_palette


def _extract_style_tags(text: str, project_type: str) -> list[str]:
    lower = text.lower()
    tags = []
    for kw, label in _STYLE_KEYWORDS:
        if kw in lower and label not in tags:
            tags.append(label)
        if len(tags) >= 3:
            break
    if not tags and project_type:
        tags.append(project_type)
    return tags


def _extract_brand_name(title: str) -> str:
    cleaned = re.sub(
        r"\b(website|web|site|app|store|logo|design|project|for|my|a|an|the|new|redesign|brief|landing page|e-commerce|ecommerce)\b",
        "",
        title or "",
        flags=re.IGNORECASE,
    )
    cleaned = " ".join(cleaned.split()).strip(" -·,.")
    if 2 <= len(cleaned) <= 28:
        return cleaned
    return (title or "Client Project").strip()[:28]


def _extract_nav(points, default_nav: list[str]) -> list[str]:
    """Use clarified Deliverables / Pages point values as nav items when available."""
    for point in points:
        cat = (point.category or "").lower()
        if cat in ("deliverables", "pages") and point.confirmed_value:
            raw = re.split(r"[,;/\n]+|\band\b", point.confirmed_value)
            items = []
            for part in raw:
                item = re.sub(r"\bpages?\b", "", part, flags=re.IGNORECASE).strip(" .:-")
                if 2 <= len(item) <= 16 and item.lower() not in {i.lower() for i in items}:
                    items.append(item.title() if item.islower() else item)
                if len(items) >= 4:
                    break
            if len(items) >= 2:
                return items
    return default_nav


def build_preview(brief, points) -> dict:
    """Build a visual style mockup specification tailored to the client brief."""
    point_text = " ".join(
        part
        for p in points
        for part in (p.category, p.confirmed_value or "", p.value or "")
        if part
    )
    combined = f"{brief.title} {brief.original_request} {point_text}"
    brand = _extract_brand_name(brief.title)
    style_tags = _extract_style_tags(combined, brief.project_type)

    if brief.project_type in _NON_WEB_TYPES:
        spec = _NON_WEB_TYPES[brief.project_type]
        palette = _extract_palette(combined, spec["palette"])
        return {
            "kind": spec["kind"],
            "brand": brand,
            "initials": "".join(w[0] for w in brand.split()[:2]).upper() or "BR",
            "title": brief.title,
            "project_type": brief.project_type or "Project",
            "style_label": spec["style_label"],
            "style_tags": style_tags,
            "palette": palette,
            "primary": palette[1],
            "ink": palette[0],
            "surface": palette[2],
            "accent": palette[3],
            "is_dark": "dark" in combined.lower(),
            "nav": [],
            "headline": brief.title,
            "subhead": f"Suggested visual direction for this {brief.project_type.lower()} request.",
            "cta": "",
            "cards": [],
            "domain": spec["kind"],
        }

    preset = _pick_preset(combined)
    palette = _extract_palette(combined, preset["palette"])
    nav = _extract_nav(points, preset["nav"])
    is_dark = "dark" in combined.lower()

    return {
        "kind": "web",
        "brand": brand,
        "initials": "".join(w[0] for w in brand.split()[:2]).upper() or "BR",
        "title": brief.title,
        "project_type": brief.project_type or "Website",
        "style_label": preset["style_label"],
        "style_tags": style_tags,
        "palette": palette,
        "primary": palette[1],
        "ink": palette[0],
        "surface": palette[2],
        "accent": palette[3],
        "is_dark": is_dark,
        "nav": nav,
        "headline": preset["headline"],
        "subhead": preset["subhead"],
        "cta": preset["cta"],
        "cards": preset["cards"],
        "domain": preset["key"],
    }
