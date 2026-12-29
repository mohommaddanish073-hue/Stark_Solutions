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

# Core categories added as Missing when the request does not cover them.
REQUIRED_MISSING = [
    ("Objective", 1, "What is the main goal of this project?"),
    ("Deadline", 2, "By what date do you need it finished?"),
    ("Budget", 2, "What budget do you have in mind?"),
    ("Audience", 3, "Who is this for?"),
    ("Deliverables", 3, "What exactly do you need at the end?"),
    ("References", 4, "Do you have examples or links you like?"),
    ("Definition of done", 5, "What must work before you call it finished?"),
]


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
        help_text = VAGUE_HELP.get(key, _DEFAULT_HELP)
        rows.append(
            {
                "word": word,
                "category": help_text["category"],
                "explanation": help_text["reason"],
                "question": help_text["question"],
                "suggestion": help_text["suggestion"],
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
        help_text = VAGUE_HELP.get(row["word"].lower(), _DEFAULT_HELP)
        points.append(
            {
                "category": help_text["category"],
                "value": row["word"],
                "status": "unclear",
                "source_quote": row["word"],
                "reason": help_text["reason"],
                "question": help_text["question"],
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
