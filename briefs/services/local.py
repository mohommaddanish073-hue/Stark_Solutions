"""Rule based analysis used only when the AI is not available.

It finds vague words, dates and amounts with fixed rules, and adds the core
missing categories. It never confirms a point without exact words from the
client. The same shape as the AI reply is returned, so the normal cleaning,
saving, review and PDF code works without changes.
"""
from briefs.schemas import AnalysisReply
from briefs.services import rules

PROJECT_TYPES = ["Website", "Logo", "Graphic Design", "Thumbnail", "Video Editing", "Writing", "Other"]

# One explanation, question and 3 choices for each vague word in rules.VAGUE_WORDS.
VAGUE_HELP = {
    "modern": {
        "category": "Visual style",
        "reason": "Modern can mean many styles, so the client needs to choose one.",
        "question": "Which style feels closest to what you want?",
        "suggestion": "A clean and minimal style.",
        "priority": 6,
        "choices": [
            ("Clean and minimal", "Open space, simple type and few decorations.", "Less custom design work and a calm look."),
            ("Bold and colourful", "Strong colours and large pictures.", "Needs more design rounds to get the colours right."),
            ("Elegant and premium", "Soft colours, fine lines and careful spacing.", "Needs more time on images and typography."),
        ],
    },
    "simple": {
        "category": "Visual style",
        "reason": "Simple can mean few features or a plain look.",
        "question": "What should be simple: the look, the features or the process?",
        "suggestion": "A plain look with only the main features.",
        "priority": 6,
        "choices": [
            ("Plain look", "Few colours and a clear layout.", "Faster design work."),
            ("Few features", "Only the core pages or items.", "Smaller scope and less work."),
            ("Easy to use", "A clear flow that is easy to follow.", "More time on testing each step."),
        ],
    },
    "clean": {
        "category": "Visual style",
        "reason": "Clean can mean a plain look, tidy text or simple colours.",
        "question": "What should look clean?",
        "suggestion": "A minimal layout with clear text.",
        "priority": 6,
        "choices": [
            ("Minimal layout", "Open space and few elements.", "Less design work."),
            ("Clear text", "Short text with a clear order.", "More time on wording and layout."),
            ("Simple colours", "Two or three calm colours.", "Faster colour choices."),
        ],
    },
    "attractive": {
        "category": "Visual style",
        "reason": "Attractive is a matter of taste, so the client needs to describe it.",
        "question": "What makes a design attractive to you?",
        "suggestion": "A design that matches the client's examples.",
        "priority": 6,
        "choices": [
            ("Strong images", "Large photos or graphics.", "Needs good image files from the client."),
            ("Calm colours", "Soft colours and simple shapes.", "A simple, low-risk style."),
            ("Clear layout", "Easy to read with a clear order.", "More time on spacing and structure."),
        ],
    },
    "professional": {
        "category": "Visual style",
        "reason": "Professional can mean trust, polish or a formal tone.",
        "question": "What feels professional to you?",
        "suggestion": "A calm, polished and consistent style.",
        "priority": 6,
        "choices": [
            ("Formal and corporate", "A serious, business-like style.", "Standard layout and colours."),
            ("Calm and trustworthy", "Soft colours and clear text.", "More focus on colour and type."),
            ("Polished and consistent", "The same style on every page or item.", "More time on checks."),
        ],
    },
    "nice": {
        "category": "Visual style",
        "reason": "Nice is a matter of taste, so the client needs to describe it.",
        "question": "What do you like in a good example?",
        "suggestion": "A simple and clear style that matches the client's examples.",
        "priority": 6,
        "choices": [
            ("Simple and clear", "Few elements and easy text.", "Fast and safe direction."),
            ("Bright and friendly", "Strong colours and a warm look.", "More time on colour choices."),
            ("Premium look", "Soft colours and careful spacing.", "More time on images and type."),
        ],
    },
    "futuristic": {
        "category": "Visual style",
        "reason": "Futuristic can mean tech style, dark colours or motion.",
        "question": "Which futuristic style do you mean?",
        "suggestion": "A dark, tech-style look.",
        "priority": 6,
        "choices": [
            ("Dark and tech", "Dark colours with glowing accents.", "More time on contrast and testing."),
            ("Bright and minimal", "White space with sharp shapes.", "Simple and fast layout."),
            ("Motion and 3D", "Moving parts or 3D shapes.", "More time and testing on phones."),
        ],
    },
    "soon": {
        "category": "Deadline",
        "reason": "\"soon\" is not a date, so the deadline stays unclear.",
        "question": "By what date do you need it finished?",
        "suggestion": "Agree a clear date with the client.",
        "priority": 2,
        "choices": [
            ("Within one week", "About seven days from now.", "A rush schedule; scope may need to be smaller."),
            ("Within one month", "About four weeks from now.", "A normal schedule with regular updates."),
            ("On a fixed date", "The client has an exact date.", "We plan the work backwards from that date."),
        ],
    },
    "quickly": {
        "category": "Deadline",
        "reason": "\"quickly\" is not a date, so the deadline stays unclear.",
        "question": "By what date do you need it finished?",
        "suggestion": "Agree a clear date with the client.",
        "priority": 2,
        "choices": [
            ("Within one week", "About seven days from now.", "A rush schedule; scope may need to be smaller."),
            ("Within one month", "About four weeks from now.", "A normal schedule with regular updates."),
            ("On a fixed date", "The client has an exact date.", "We plan the work backwards from that date."),
        ],
    },
    "urgent": {
        "category": "Deadline",
        "reason": "\"urgent\" is not a date, so the deadline stays unclear.",
        "question": "By what date do you need it finished?",
        "suggestion": "Agree a clear date with the client.",
        "priority": 2,
        "choices": [
            ("Within one week", "About seven days from now.", "A rush schedule; scope may need to be smaller."),
            ("Within one month", "About four weeks from now.", "A normal schedule with regular updates."),
            ("On a fixed date", "The client has an exact date.", "We plan the work backwards from that date."),
        ],
    },
    "asap": {
        "category": "Deadline",
        "reason": "\"ASAP\" is not a date, so the deadline stays unclear.",
        "question": "By what date do you need it finished?",
        "suggestion": "Agree a clear date with the client.",
        "priority": 2,
        "choices": [
            ("Within one week", "About seven days from now.", "A rush schedule; scope may need to be smaller."),
            ("Within one month", "About four weeks from now.", "A normal schedule with regular updates."),
            ("On a fixed date", "The client has an exact date.", "We plan the work backwards from that date."),
        ],
    },
    "as soon as possible": {
        "category": "Deadline",
        "reason": "\"as soon as possible\" is not a date, so the deadline stays unclear.",
        "question": "By what date do you need it finished?",
        "suggestion": "Agree a clear date with the client.",
        "priority": 2,
        "choices": [
            ("Within one week", "About seven days from now.", "A rush schedule; scope may need to be smaller."),
            ("Within one month", "About four weeks from now.", "A normal schedule with regular updates."),
            ("On a fixed date", "The client has an exact date.", "We plan the work backwards from that date."),
        ],
    },
    "a few": {
        "category": "Quantity",
        "reason": "\"a few\" does not give an exact number.",
        "question": "How many do you mean by \"a few\"?",
        "suggestion": "Ask the client for an exact number.",
        "priority": 3,
        "choices": [
            ("2 or 3", "A small number.", "A small scope, done quickly."),
            ("4 or 5", "A medium number.", "A bit more time for each item."),
            ("More than 5", "A larger number.", "Needs a plan and more time."),
        ],
    },
    "some": {
        "category": "Quantity",
        "reason": "\"some\" does not give an exact number.",
        "question": "How many do you mean by \"some\"?",
        "suggestion": "Ask the client for an exact number.",
        "priority": 3,
        "choices": [
            ("2 or 3", "A small number.", "A small scope, done quickly."),
            ("4 or 5", "A medium number.", "A bit more time for each item."),
            ("More than 5", "A larger number.", "Needs a plan and more time."),
        ],
    },
    "cheap": {
        "category": "Budget",
        "reason": "\"cheap\" is not a budget amount.",
        "question": "What budget range do you have in mind?",
        "suggestion": "Ask the client for a clear budget range.",
        "priority": 2,
        "choices": [
            ("Under Rs 10,000", "A small budget.", "We keep the scope small."),
            ("Rs 10,000 to Rs 30,000", "A medium budget.", "A normal scope for a small project."),
            ("Above Rs 30,000", "A larger budget.", "More room for extra features."),
        ],
    },
    "affordable": {
        "category": "Budget",
        "reason": "\"affordable\" is not a budget amount.",
        "question": "What budget range do you have in mind?",
        "suggestion": "Ask the client for a clear budget range.",
        "priority": 2,
        "choices": [
            ("Under Rs 10,000", "A small budget.", "We keep the scope small."),
            ("Rs 10,000 to Rs 30,000", "A medium budget.", "A normal scope for a small project."),
            ("Above Rs 30,000", "A larger budget.", "More room for extra features."),
        ],
    },
}

_DEFAULT_HELP = {
    "category": "Unclear detail",
    "reason": "This word does not give a clear answer.",
    "question": "What exactly do you mean by this word?",
    "suggestion": "Ask the client to describe it with clear words.",
    "priority": 3,
    "choices": [
        ("Explain in one sentence", "The client writes the exact meaning.", "We follow the client's words."),
        ("Show an example", "The client shares a link or picture.", "We match the example."),
        ("Agree it later", "The point stays open for now.", "The point stays Unclear until answered."),
    ],
}

# Core 8 categories added as Missing when the request does not cover them.
REQUIRED_MISSING = [
    ("Objective", 1, "What is the main goal of this project?"),
    ("Audience", 3, "Who will use this system or website?"),
    ("Deliverables", 3, "What key features or deliverables should be included?"),
    ("Budget", 2, "What budget range do you have in mind?"),
    ("Deadline", 2, "By what date do you need it finished?"),
    ("References", 4, "Do you have examples or links you like?"),
    ("Revisions", 5, "How many revision rounds should be included?"),
    ("Definition of done", 5, "What must work before you call it finished?"),
]

# Project-specific fallback questions (up to 5) when AI is unavailable.
PROJECT_SPECIFIC_QUESTIONS = [
    (
        ("hospital", "clinic", "healthcare", "medical", "patient"),
        [
            ("User roles", 3, "Which user roles need access (for example doctors, nurses, admins, patients)?"),
            ("Key modules", 3, "Which key modules are required (for example appointments, billing, records, pharmacy)?"),
            ("Patient data privacy", 2, "What patient data privacy or compliance rules must be followed?"),
            ("Expected number of users", 3, "How many staff and patients are expected to use the system?"),
        ],
    ),
    (
        ("e-commerce", "ecommerce", "online store", "shop", "marketplace"),
        [
            ("Payment methods", 3, "Which payment methods do you need (for example UPI, cards, cash on delivery)?"),
            ("Shipping options", 3, "How will shipping, delivery zones or pickup be handled?"),
            ("Inventory tracking", 4, "Do you need automatic stock and size/variant tracking?"),
        ],
    ),
    (
        ("booking", "appointment", "reservation", "salon", "hotel"),
        [
            ("Booking flow", 3, "What steps should a customer take to book a slot?"),
            ("Cancellation policy", 4, "What are the rules for rescheduling or cancelling a booking?"),
            ("Reminders", 4, "Should customers receive email or SMS reminders?"),
        ],
    ),
]


def project_specific_questions(text: str) -> list[tuple[str, int, str]]:
    lower = (text or "").lower()
    items = []
    seen = set()
    for keywords, rows in PROJECT_SPECIFIC_QUESTIONS:
        if any(kw in lower for kw in keywords):
            for cat, prio, q in rows:
                ck = cat.lower()
                if ck not in seen:
                    seen.add(ck)
                    items.append((cat, prio, q))
    return items[:5]


def explain_vague_words(text: str) -> list[dict]:
    """Each vague word once, with its explanation and the question to ask."""
    rows = []
    seen = set()
    for hit in rules.find_vague_words(text or ""):
        word = hit["word"]
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        if key in VAGUE_HELP:
            help_text = VAGUE_HELP[key]
            rows.append(
                {
                    "word": word,
                    "category": help_text["category"],
                    "explanation": help_text["reason"],
                    "question": help_text["question"],
                    "suggestion": help_text["suggestion"],
                }
            )
        else:
            fallback = rules._fallback_item(word, hit["start"], hit["end"])
            rows.append(
                {
                    "word": word,
                    "category": fallback["category"],
                    "explanation": fallback["reason"],
                    "question": fallback["question"],
                    "suggestion": _DEFAULT_HELP["suggestion"],
                }
            )
    return rows


def _choices(help_text: dict) -> list[dict]:
    return [
        {"label": label[:90], "description": description[:260], "effect": effect[:260]}
        for label, description, effect in help_text["choices"]
    ]


def analyze(request_text: str, requested_type: str) -> AnalysisReply:
    """Build an AI-shaped reply from fixed rules only."""
    text = request_text or ""
    findings = rules.analyze(text)
    points = []

    for row in explain_vague_words(text):
        key = row["word"].lower()
        help_text = VAGUE_HELP.get(key, _DEFAULT_HELP)
        points.append(
            {
                "category": row["category"],
                "value": row["word"],
                "status": "unclear",
                "source_quote": row["word"],
                "reason": row["explanation"],
                "question": row["question"],
                "priority": help_text["priority"],
                "choices": _choices(help_text),
            }
        )

    seen_dates, seen_amounts = set(), set()
    for item in findings["dates"]:
        key = item["text"].lower()
        if key in seen_dates:
            continue
        seen_dates.add(key)
        points.append(
            {
                "category": "Deadline",
                "value": item["text"],
                "status": "confirmed",
                "source_quote": item["text"],
                "reason": "The client wrote this date in the request.",
                "priority": 2,
            }
        )
    for item in findings["amounts"]:
        key = item["text"].lower()
        if key in seen_amounts:
            continue
        seen_amounts.add(key)
        points.append(
            {
                "category": "Budget",
                "value": item["text"],
                "status": "confirmed",
                "source_quote": item["text"],
                "reason": "The client wrote this amount in the request.",
                "priority": 2,
            }
        )

    present = {point["category"].lower() for point in points}
    for category, priority, question in REQUIRED_MISSING:
        if category.lower() in present:
            continue
        present.add(category.lower())
        points.append(
            {
                "category": category,
                "value": None,
                "status": "missing",
                "source_quote": None,
                "reason": "The request does not say this clearly.",
                "question": question,
                "priority": priority,
            }
        )
    for category, priority, question in project_specific_questions(text):
        if category.lower() in present:
            continue
        present.add(category.lower())
        points.append(
            {
                "category": category,
                "value": None,
                "status": "missing",
                "source_quote": None,
                "reason": "Important project-specific detail not stated in the request.",
                "question": question,
                "priority": priority,
            }
        )

    title = " ".join(text.split())[:70] or "Basic analysis"
    project_type = requested_type if requested_type in PROJECT_TYPES else "Other"
    return AnalysisReply.model_validate(
        {
            "project_title": title,
            "project_type": project_type,
            "overview": "",
            "points": points,
        }
    )
