"""Build context-aware, plain-language choices for ANY recognized vague word.

Reads five inputs:
1. The vague word
2. The suggested question
3. The client's original request
4. Business type / domain
5. Budget (when mentioned)

If the word matches no known topic, returns has_choices=False so only the
question, "My own answer", and "Not sure" are shown.
"""
from __future__ import annotations

import re

from django.conf import settings

from briefs.services import rules


def _local_image_for(kind: str) -> str:
    """Return a static URL for a locally stored preview image if it exists on disk."""
    for ext in ("webp", "jpg", "jpeg", "png"):
        rel = f"images/previews/{kind}.{ext}"
        full = settings.BASE_DIR / "static" / rel
        if full.exists():
            return f"{settings.STATIC_URL}{rel}"
    return ""


def detect_business(brief) -> dict:
    """Return business-specific brand, items, and prices used identically across all 3 previews."""
    combined = " ".join(filter(None, [brief.original_request, brief.title, brief.project_type])).lower()
    if any(k in combined for k in ("clothing", "apparel", "fashion", "shirt", "dress", "streetwear", "garment", "wear")):
        data = {
            "kind": "clothing",
            "name": "your clothing store",
            "brand": "Thread & Co",
            "hero_title": "New season clothing",
            "hero_sub": "Cotton shirts, jackets and denim ready to ship.",
            "action": "Add to cart",
            "nav": ["Shop", "Sizes", "Cart"],
            "items": [
                {"name": "Linen Jacket", "meta": "S · M · L", "price": "Rs 2,499", "tag": "NEW"},
                {"name": "Cotton Tee", "meta": "XS · S · M · L", "price": "Rs 899", "tag": "FIT"},
                {"name": "Wide Jeans", "meta": "28 · 30 · 32", "price": "Rs 1,799", "tag": "SET"},
            ],
        }
    elif any(k in combined for k in ("cafe", "coffee", "espresso", "roast", "tea house", "bistro")):
        data = {
            "kind": "cafe",
            "name": "your cafe",
            "brand": "Corner Roast",
            "hero_title": "Fresh coffee every morning",
            "hero_sub": "Hand-poured coffee and warm croissants.",
            "action": "Order now",
            "nav": ["Menu", "Hours", "Order"],
            "items": [
                {"name": "Flat White", "meta": "Hot · Iced", "price": "Rs 240", "tag": "CUP"},
                {"name": "Almond Croissant", "meta": "Baked fresh", "price": "Rs 210", "tag": "WARM"},
                {"name": "Cold Brew", "meta": "12-hr steeped", "price": "Rs 260", "tag": "COLD"},
            ],
        }
    elif any(k in combined for k in ("furniture", "sofa", "chair", "table", "interior", "decor", "homeware")):
        data = {
            "kind": "furniture",
            "name": "your furniture store",
            "brand": "Oak & Line",
            "hero_title": "Solid wood furniture",
            "hero_sub": "Crafted chairs, tables and storage for home.",
            "action": "Add to cart",
            "nav": ["Living", "Dining", "Cart"],
            "items": [
                {"name": "Oak Dining Chair", "meta": "Natural · Walnut", "price": "Rs 6,900", "tag": "WOOD"},
                {"name": "Linen Sofa", "meta": "3-Seater · Beige", "price": "Rs 34,500", "tag": "HOME"},
                {"name": "Coffee Table", "meta": "110 x 60 cm", "price": "Rs 11,200", "tag": "NEW"},
            ],
        }
    elif any(k in combined for k in ("bakery", "cake", "pastry", "bread", "cookie", "sweet")):
        data = {
            "kind": "bakery",
            "name": "your bakery",
            "brand": "Hearth Bakery",
            "hero_title": "Baked fresh every morning",
            "hero_sub": "Sourdough loaves and custom celebration cakes.",
            "action": "Add to box",
            "nav": ["Bread", "Cakes", "Order"],
            "items": [
                {"name": "Sourdough Loaf", "meta": "Whole · Sliced", "price": "Rs 320", "tag": "WARM"},
                {"name": "Berry Tart", "meta": "Fresh fruit", "price": "Rs 280", "tag": "FRESH"},
                {"name": "Chocolate Cake", "meta": "500g · 1kg", "price": "Rs 850", "tag": "CAKE"},
            ],
        }
    elif any(k in combined for k in ("gym", "fitness", "yoga", "workout", "trainer", "studio")):
        data = {
            "kind": "fitness",
            "name": "your fitness studio",
            "brand": "Pulse Studio",
            "hero_title": "Train on your schedule",
            "hero_sub": "Group classes and personal coaching plans.",
            "action": "Book class",
            "nav": ["Classes", "Plans", "Book"],
            "items": [
                {"name": "Morning HIIT", "meta": "45 min · Beginner", "price": "Rs 499", "tag": "CLASS"},
                {"name": "Yoga Flow", "meta": "60 min · All levels", "price": "Rs 450", "tag": "CALM"},
                {"name": "Personal Coaching", "meta": "1-on-1 session", "price": "Rs 1,200", "tag": "PLAN"},
            ],
        }
    else:
        raw_title = (brief.title or "Client Store").strip()
        brand = raw_title[:24]
        noun = (brief.project_type or "project").strip().lower()
        data = {
            "kind": "generic",
            "name": f"your {noun}",
            "brand": brand,
            "hero_title": f"{brand}",
            "hero_sub": "Clear choices built for your customers.",
            "action": "Order now",
            "nav": ["Home", "Catalog", "Contact"],
            "items": [
                {"name": f"{brand} Core", "meta": "Main offering", "price": "Rs 1,200", "tag": "CORE"},
                {"name": f"{brand} Plus", "meta": "Expanded option", "price": "Rs 2,400", "tag": "PLUS"},
                {"name": f"{brand} Custom", "meta": "Tailored option", "price": "Rs 3,800", "tag": "FULL"},
            ],
        }
    data["local_image"] = _local_image_for(data["kind"])
    return data


def extract_budget(brief) -> dict:
    """Detect budget amount and rough tier (low / mid / high / unknown)."""
    sources = [brief.original_request or ""]
    for pt in brief.points.all():
        if "budget" in (pt.category or "").lower():
            sources.insert(0, pt.answer or pt.value or pt.quote or "")
    for text in sources:
        amounts = rules.find_amounts(text)
        if amounts:
            raw = amounts[0]["text"]
            num_match = re.search(r"[\d,]+(?:\.\d+)?", raw)
            value = float(num_match.group(0).replace(",", "")) if num_match else 0.0
            is_usd = "$" in raw or "usd" in raw.lower()
            if is_usd:
                tier = "low" if value < 400 else ("mid" if value <= 1500 else "high")
            else:
                tier = "low" if value < 20000 else ("mid" if value <= 75000 else "high")
            return {"raw": raw, "tier": tier}
    return {"raw": "", "tier": "unknown"}


def detect_topic(vague_words: list[str], category: str, question_text: str) -> tuple[str | None, str]:
    """Return (topic, focus_word). Topic is one of:
    look, speed, ease, security, size, quality, time, cost — or None if unknown.
    """
    words = [w.strip().lower() for w in (vague_words or []) if w.strip()]
    joined = " ".join([" ".join(words), category or "", question_text or ""]).lower()
    primary_word = words[0] if words else (category or "").strip().lower()

    topic_map = [
        ("cost", ("affordable", "cheap", "budget-friendly", "low cost", "inexpensive", "reasonable price", "cost", "pricing", "price")),
        ("time", ("asap", "soon", "urgent", "rush", "quickly", "launch date", "timeline", "deadline", "delivery time")),
        ("speed", ("fast", "speed", "loading", "load time", "slow", "performance", "snappy", "instant", "quick load")),
        ("security", ("secure", "security", "safe", "safety", "login", "sign in", "sign up", "password", "auth", "trust", "protect", "privacy")),
        ("size", ("scalable", "scale", "growth", "grow", "traffic", "many users", "heavy load", "big", "large", "expand", "future-proof")),
        ("ease", ("easy", "user-friendly", "user friendly", "intuitive", "simple to use", "ease of use", "navigation", "usable")),
        ("quality", ("quality", "high quality", "premium", "polished", "best", "top-notch", "professional quality", "reliable")),
        ("look", ("clean", "modern", "sleek", "minimal", "minimalist", "bold", "elegant", "classy", "trendy", "beautiful", "nice", "good", "creative", "futuristic", "visual style", "style", "look", "feel", "aesthetic", "theme", "simple")),
    ]
    for topic, keywords in topic_map:
        for kw in keywords:
            if re.search(r"\b" + re.escape(kw) + r"\b", joined):
                return topic, primary_word or kw
    return None, primary_word


def _pick_recommended(options: list[dict], topic: str, budget: dict, business: dict) -> list[dict]:
    """Mark exactly one option Recommended with a one-line reason based on request + budget."""
    tier = budget["tier"]
    b_raw = budget["raw"]
    budget_note = f"your {b_raw} budget" if b_raw else "a typical starter budget"

    if topic == "look":
        rec_idx = 2 if tier == "high" else 0
        reason = (
            f"Matches {budget_note} and gives {business['name']} clean room for photos."
            if rec_idx == 0
            else f"Fits {budget_note} and gives {business['name']} extra custom polish."
        )
    elif topic == "speed":
        rec_idx = 2 if tier == "high" else 1
        reason = (
            f"Near-instant switching fits comfortably inside {budget_note}."
            if rec_idx == 2
            else f"Feels smooth on phones while staying practical for {budget_note}."
        )
    elif topic == "ease":
        rec_idx = 0
        reason = f"Cuts confusion for first-time visitors on {business['name']} within {budget_note}."
    elif topic == "security":
        rec_idx = 2 if tier == "high" else 1
        reason = (
            f"Strongest protection for high-value orders within {budget_note}."
            if rec_idx == 2
            else f"Strong everyday login safety without adding extra cost to {budget_note}."
        )
    elif topic == "size":
        rec_idx = 2 if tier == "high" else (1 if tier == "mid" else 0)
        reason = {
            0: f"Keeps launch costs low for {budget_note} and upgrades easily later.",
            1: f"Handles steady growth for {business['name']} within {budget_note}.",
            2: f"Handles big traffic spikes and fits {budget_note}.",
        }[rec_idx]
    elif topic == "cost":
        rec_idx = 0 if tier == "low" else 1
        reason = (
            f"Covers what {business['name']} needs first while protecting {budget_note}."
            if rec_idx == 0
            else f"Gives the strongest mix of value and features for {budget_note}."
        )
    elif topic == "time":
        rec_idx = 0 if tier in ("low", "mid", "unknown") else 1
        reason = f"Gets {business['name']} live sooner without blowing {budget_note}."
    else:  # quality
        rec_idx = 2 if tier == "high" else 1
        reason = f"Delivers dependable polish for {business['name']} within {budget_note}."

    for i, opt in enumerate(options):
        opt["index"] = i
        opt["recommended"] = i == rec_idx
        opt["recommended_reason"] = reason if i == rec_idx else ""
    return options


def _options_for_look(focus_word: str, business: dict) -> list[dict]:
    """Return 3 distinct meanings of the EXACT look word — never contradicting it."""
    bname = business["name"]
    fw = (focus_word or "modern").lower()

    if "clean" in fw:
        # None of these are busy or cluttered!
        return [
            {
                "label": "Spacious and airy",
                "see": f"Wide open margins and quiet cards where each item from {bname} breathes.",
                "best_if": f"you have great photos and want {bname} to feel calm and effortless.",
                "tradeoff": "Lower cost, though long lists need more scrolling.",
                "preview_variant": "style_minimal",
            },
            {
                "label": "Neat structured grid",
                "see": f"Even rows and aligned price tags so shoppers scan {bname} quickly.",
                "best_if": "you want tidy order with clear labels and zero clutter.",
                "tradeoff": "Balanced effort, needs consistent photo shapes.",
                "preview_variant": "style_clean_grid",
            },
            {
                "label": "Soft and calm",
                "see": f"Warm neutral tones, gentle dividers and frosted glass bar for {bname}.",
                "best_if": "you want a refined, tidy look that feels welcoming.",
                "tradeoff": "Slightly more styling time to keep tones balanced.",
                "preview_variant": "style_elegant",
            },
        ]
    if "bold" in fw or "vibrant" in fw:
        return [
            {
                "label": "High-contrast blocks",
                "see": f"Strong dark and bright panels highlighting {bname} items right away.",
                "best_if": "you want visitors to notice key picks immediately.",
                "tradeoff": "Takes extra care to keep text easy to read.",
                "preview_variant": "style_bold",
            },
            {
                "label": "Big type focus",
                "see": f"Oversized headings with crisp product frames for {bname}.",
                "best_if": "your brand voice is confident and headline-driven.",
                "tradeoff": "Needs short, punchy titles on every item.",
                "preview_variant": "style_clean_grid",
            },
            {
                "label": "Rich showcase",
                "see": f"Full-width visual hero with slow zoom and bold contrast on {bname}.",
                "best_if": "you want a standout launch look that feels memorable.",
                "tradeoff": "Higher cost and relies on sharp hero photography.",
                "preview_variant": "style_elegant",
            },
        ]
    if "elegant" in fw or "classy" in fw or "luxury" in fw:
        return [
            {
                "label": "Quiet editorial",
                "see": f"Soft ivory space and delicate labels framing each {bname} item.",
                "best_if": "you want understatement and calm confidence.",
                "tradeoff": "Depends heavily on well-lit, consistent photos.",
                "preview_variant": "style_minimal",
            },
            {
                "label": "Classic boutique",
                "see": f"Warm tones, glass menu bar and slow zoom across {bname} photos.",
                "best_if": "you sell curated or higher-priced items.",
                "tradeoff": "Higher design cost and longer polish time.",
                "preview_variant": "style_elegant",
            },
            {
                "label": "Tailored grid",
                "see": f"Balanced symmetrical rows showing prices and details cleanly for {bname}.",
                "best_if": "you want refined order across a larger catalog.",
                "tradeoff": "Needs uniform product photos to keep symmetry.",
                "preview_variant": "style_clean_grid",
            },
        ]
    # Default "modern" (or futuristic/sleek/trendy)
    return [
        {
            "label": "Minimalist",
            "see": f"Plenty of open space where items from {bname} fade in softly as visitors scroll.",
            "best_if": f"you want {bname} to feel calm and keep attention on photos and prices.",
            "tradeoff": "Lower cost and fast to build, but relies on clean photos.",
            "preview_variant": "style_minimal",
        },
        {
            "label": "Bold",
            "see": f"High-contrast cards for {bname} that lift on hover with a bouncy {business['action']} button.",
            "best_if": "you want energy and eye-catching appeal for younger buyers.",
            "tradeoff": "Extra styling time to keep bright colours readable.",
            "preview_variant": "style_bold",
        },
        {
            "label": "Elegant",
            "see": f"Warm boutique layout with a frosted glass menu bar and gentle slow zoom on {bname} photos.",
            "best_if": "you want a refined showroom feel for higher-priced items.",
            "tradeoff": "Higher cost and needs strong, consistent photos.",
            "preview_variant": "style_elegant",
        },
    ]


def build_choices(brief, point, vague_words: list[str], question_text: str) -> dict:
    """Return structured choices, business preview data, and detected topic."""
    business = detect_business(brief)
    budget = extract_budget(brief)
    topic, focus_word = detect_topic(vague_words, point.category, question_text)

    if topic is None:
        return {
            "has_choices": False,
            "word_type": None,
            "focus_word": focus_word,
            "choices": [],
            "business": business,
            "budget": budget,
        }

    bname = business["name"]
    if topic == "look":
        options = _options_for_look(focus_word, business)
    elif topic == "speed":
        options = [
            {
                "label": "Text appears first",
                "see": f"Names and prices for {bname} show up immediately, then photos follow.",
                "best_if": "visitors browse on slow mobile data and leave if the screen stays blank.",
                "tradeoff": "Lowest cost, though photos pop in a moment later.",
                "preview_variant": "speed_instant",
            },
            {
                "label": "Smooth loading boxes",
                "see": f"Placeholder boxes hold space for {bname} items so nothing jumps while loading.",
                "best_if": "you want the site to feel steady and smooth on every screen.",
                "tradeoff": "Slightly more build time than a plain page.",
                "preview_variant": "speed_progressive",
            },
            {
                "label": "Instant page switches",
                "see": f"Moving between {bname} items happens immediately with no white flash.",
                "best_if": "shoppers click many items in one visit and expect app-like speed.",
                "tradeoff": "Highest cost and more work to maintain.",
                "preview_variant": "speed_rich",
            },
        ]
    elif topic == "ease":
        options = [
            {
                "label": "1-step direct action",
                "see": f"One clear button takes visitors straight to {business['action'].lower()} with zero detours.",
                "best_if": f"most visitors open {bname} to do one main thing fast.",
                "tradeoff": "Simplest flow, with fewer extra menus shown upfront.",
                "preview_variant": "ease_simple",
            },
            {
                "label": "Guided 3 steps",
                "see": f"A short 3-step guide walks new buyers through choosing from {bname}.",
                "best_if": "first-time customers often ask questions before ordering.",
                "tradeoff": "Adds two extra screens and slightly more build time.",
                "preview_variant": "ease_guided",
            },
            {
                "label": "Filter & jump",
                "see": f"Quick filter chips let returning buyers jump to exact {bname} items.",
                "best_if": "you offer many items and shoppers already know what they want.",
                "tradeoff": "More layout planning needed on small phone screens.",
                "preview_variant": "ease_full",
            },
        ]
    elif topic == "security":
        options = [
            {
                "label": "Email & password login",
                "see": f"Standard encrypted sign-in with email, password and reset link for {bname}.",
                "best_if": "you want familiar, trusted protection at low cost.",
                "tradeoff": "Lowest cost, though buyers sometimes forget passwords.",
                "preview_variant": "security_email",
            },
            {
                "label": "Phone code (OTP) login",
                "see": f"Shoppers enter a short text code to access {bname} without a password.",
                "best_if": "most buyers prefer using their mobile number.",
                "tradeoff": "Small ongoing cost for each text message sent.",
                "preview_variant": "security_otp",
            },
            {
                "label": "2-step verified login",
                "see": f"Password plus extra code check and new-device alerts for {bname} accounts.",
                "best_if": "you handle high-value orders or sensitive customer details.",
                "tradeoff": "Highest cost and one extra step every sign-in.",
                "preview_variant": "security_2fa",
            },
        ]
    elif topic == "size":
        options = [
            {
                "label": "Up to 300 visitors / day",
                "see": f"Right-sized setup keeping {bname} smooth during a normal launch.",
                "best_if": "you are starting out and want low monthly hosting cost.",
                "tradeoff": "Lowest cost today; needs an upgrade if traffic jumps.",
                "preview_variant": "size_small",
                "metric": "300 / day",
                "bar_pct": 35,
            },
            {
                "label": "Up to 3,000 visitors / day",
                "see": f"Steady headroom so {bname} stays quick during weekend peaks and ads.",
                "best_if": "you plan regular promotions and growing monthly orders.",
                "tradeoff": "Moderate build and hosting cost upfront.",
                "preview_variant": "size_medium",
                "metric": "3,000 / day",
                "bar_pct": 68,
            },
            {
                "label": "10,000+ peak spikes",
                "see": f"Automatic extra capacity so {bname} stays online during major sales.",
                "best_if": "you expect flash sales or viral launches across cities.",
                "tradeoff": "Highest build and monthly hosting cost.",
                "preview_variant": "size_large",
                "metric": "10,000+ / day",
                "bar_pct": 100,
            },
        ]
    elif topic == "cost":
        options = [
            {
                "label": "Essentials only",
                "see": f"Core pages and {business['action'].lower()} for {bname} with no extra add-ons.",
                "best_if": "you want to launch on the tightest possible budget.",
                "tradeoff": "Lowest cost, fewer extras until phase two.",
                "preview_variant": "compare_card",
                "compare_rows": [
                    ("Included", f"Core {bname} pages + {business['action'].lower()}"),
                    ("Cost level", "Lowest"),
                    ("Upgrade path", "Add extras later"),
                ],
            },
            {
                "label": "Balanced value",
                "see": f"Core pages plus search, order alerts and smooth phone layout for {bname}.",
                "best_if": "you want strong everyday features without overpaying.",
                "tradeoff": "Moderate cost and slightly longer build time.",
                "preview_variant": "compare_card",
                "compare_rows": [
                    ("Included", "Core pages + search + mobile polish"),
                    ("Cost level", "Mid-range"),
                    ("Upgrade path", "Ready for steady growth"),
                ],
            },
            {
                "label": "All-in custom",
                "see": f"Tailored design, custom tools and full automation built for {bname}.",
                "best_if": "budget is flexible and you want everything built at once.",
                "tradeoff": "Highest upfront cost and longest delivery time.",
                "preview_variant": "compare_card",
                "compare_rows": [
                    ("Included", "Custom design + extra features + automation"),
                    ("Cost level", "Highest"),
                    ("Upgrade path", "Complete from day one"),
                ],
            },
        ]
    elif topic == "time":
        options = [
            {
                "label": "Core launch first",
                "see": f"Get the main {bname} pages live quickly, then add extras right after.",
                "best_if": "you need something working right away.",
                "tradeoff": "Fastest launch, but secondary features come later.",
                "preview_variant": "compare_card",
                "compare_rows": [
                    ("Pace", "Fastest"),
                    ("First release", f"Core {bname} pages"),
                    ("Follow-up", "Extras added in week 2–3"),
                ],
            },
            {
                "label": "Two-phase rollout",
                "see": f"Launch the essentials on schedule, then add polish and extras smoothly.",
                "best_if": "you want steady progress with time to review each part.",
                "tradeoff": "Balanced pace, needs one mid-project review.",
                "preview_variant": "compare_card",
                "compare_rows": [
                    ("Pace", "Balanced"),
                    ("First release", "Full storefront + review"),
                    ("Follow-up", "Refinements + extras"),
                ],
            },
            {
                "label": "Full release together",
                "see": f"Build, review and launch every {bname} feature at the same time.",
                "best_if": "you have a fixed launch day with everything complete.",
                "tradeoff": "Longest timeline before anything goes live.",
                "preview_variant": "compare_card",
                "compare_rows": [
                    ("Pace", "Thorough"),
                    ("First release", "Everything complete"),
                    ("Follow-up", "Maintenance only"),
                ],
            },
        ]
    else:  # quality
        options = [
            {
                "label": "Clean & dependable",
                "see": f"Solid, tested pages for {bname} using reliable ready-made parts.",
                "best_if": "you want smooth day-to-day reliability without custom flair.",
                "tradeoff": "Lowest cost, less unique visual personality.",
                "preview_variant": "text_card",
                "card_note": f"Focus: reliability and easy upkeep for {bname}.",
            },
            {
                "label": "Polished custom feel",
                "see": f"Carefully tuned spacing, smooth motion and cohesive copy for {bname}.",
                "best_if": "you want visitors to immediately trust your brand.",
                "tradeoff": "Moderate extra time for visual review and tweaks.",
                "preview_variant": "text_card",
                "card_note": f"Focus: strong first impression for {bname}.",
            },
            {
                "label": "Flagship finish",
                "see": f"Bespoke layouts, thorough device testing and fine detail on every screen.",
                "best_if": f"{bname} competes at the top end and every detail matters.",
                "tradeoff": "Highest cost and longest review cycle.",
                "preview_variant": "text_card",
                "card_note": f"Focus: bespoke finish across every {bname} screen.",
            },
        ]

    options = _pick_recommended(options, topic, budget, business)
    return {
        "has_choices": True,
        "word_type": topic,
        "focus_word": focus_word,
        "choices": options,
        "business": business,
        "budget": budget,
    }
