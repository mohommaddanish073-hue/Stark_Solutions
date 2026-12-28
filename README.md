# BriefReady

**Clear before it is built.**

BriefReady turns a client's short, vague message into a clear project brief. It shows what is confirmed, what is unclear and what is missing, without presenting guesses as facts.

Built by **Stark_Solutions** for **Hack the Future**.

---

## Contents

- [The problem](#the-problem)
- [How it works](#how-it-works)
- [Labels](#labels)
- [Features and status](#features-and-status)
- [Getting started](#getting-started)
- [Tech stack](#tech-stack)
- [Privacy and security](#privacy-and-security)
- [Roadmap](#roadmap)
- [Research](#research)
- [Team](#team)

## The problem

Freelancers and small teams often receive project requests by chat or email, such as:

> "Build a modern website quickly."

| The request says | Still unknown | If guessed wrongly |
|---|---|---|
| "website" | Its purpose and pages | The wrong product is built |
| "modern" | Which style the client means | The design is redone |
| "quickly" | The actual date | A deadline is missed |
| Nothing about content | Who provides text and images | Work stops while waiting |
| Nothing about "done" | How the work will be accepted | Disputes and unpaid changes |

**Who it is for:** freelance web developers (primary), freelance designers, and small teams and agencies.

## How it works

```mermaid
flowchart TD
    A[Paste the client's request] --> B[Analyse with rules and Gemini]
    B --> C[Check that every quote exists in the request]
    C --> D[Review: Confirmed / Unclear / Missing]
    D --> E[Clarify open points]
    E --> F[Edit the brief]
    F --> G[Copy or export as PDF]
```

1. **Paste** one client request.
2. **Review** each point, with the client's own words as proof.
3. **Ask** the client using the suggested questions.
4. **Record** answers. Your own suggestion is only a *proposal* until the client agrees.
5. **Edit, copy or export** the brief.

### Example

> "I want an attractive e-commerce website for my clothing business, with user login, product pages and online payment. Make it modern, as soon as possible. My budget is Rs 30,000."

| Confirmed | Unclear | Missing |
|---|---|---|
| E-commerce website | "attractive" | Number of products |
| User login | "modern" | Who provides images and text |
| Product pages | "as soon as possible" | Payment gateway |
| Online payment | | Definition of done |
| Budget: Rs 30,000 | | |

## Labels

| Label | Meaning |
|---|---|
| ✅ **Confirmed** | Clearly stated in the request, or answered by the client |
| ⚠️ **Unclear** | Vague, needs a choice, quote not found, or only proposed by the freelancer |
| ❌ **Missing** | A needed decision that the request does not mention |

A quote check proves that the words exist in the request. It does not prove what they mean, so always review the results.

## Features and status

BriefReady is a hackathon project under active development.

**Working in the core version**
- [x] Paste a request and see it beside the review
- [x] Confirmed, Unclear and Missing labels with quotes
- [x] Completeness score
- [x] Client answers and proposals
- [x] Editable brief, copy and PDF export
- [x] Saved briefs and delete
- [x] Demo mode (no API key needed)

**Planned**
- [ ] spaCy rules for vague words and dates
- [ ] Full guided clarification, with reference links and notes
- [ ] Requirement Evidence Tracker: click a point to highlight its source
- [ ] Decision Impact Options: how a choice may affect scope and effort
- [ ] Answer and Change Trail: old value, new value and who changed it
- [ ] Public deployment

## Getting started

### Requirements
- Python **3.12 or newer**
- Git
- A Google Gemini API key (only for live analysis)

### 1. Download

```bash
git clone <your-repository-url> briefready
cd briefready
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

Activate it:

```bash
# Windows (PowerShell)
.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate
```

### 3. Install

```bash
pip install -r requirements.txt
```

### 4. Configure

```bash
# Windows
copy .env.example .env

# macOS / Linux
cp .env.example .env
```

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | A long random string |
| `DJANGO_DEBUG` | `True` for local use only |
| `DJANGO_ALLOWED_HOSTS` | Allowed host names |
| `GEMINI_API_KEY` | Your Gemini key |
| `GEMINI_MODEL` | A currently supported Gemini model name |
| `BRIEFREADY_DEMO_MODE` | `True` uses the built-in sample |

### 5. Run

```bash
python manage.py migrate
python manage.py runserver
```

Open <http://127.0.0.1:8000>.

### Try it without an API key
Keep `BRIEFREADY_DEMO_MODE=True`, click **New Brief**, then **Try an example**, then **Analyze Request**. Demo mode analyses only this sample.

### Use live analysis
Set `BRIEFREADY_DEMO_MODE=False`, add `GEMINI_API_KEY` and `GEMINI_MODEL`, then restart the server.

### Run tests

```bash
python manage.py test
```

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript (Bootstrap planned) |
| Backend | Python, Django |
| AI | Google Gemini API |
| Validation | Pydantic |
| Language rules | spaCy (planned) |
| Database | SQLite |
| PDF | ReportLab |
| Hosting | Render (planned) |

## Privacy and security

- In live mode, the request text is sent to Google Gemini. On the free tier, Google may use it to improve its products. **Do not paste private or sensitive data.**
- The API key stays on the server. Never commit your `.env` file.
- There is no login. A saved brief opens only in the same browser session.
- BriefReady does not connect to other apps or fetch outside data. Gemini is used only to analyse the text.

## Roadmap

| Round | Dates | Work |
|---|---|---|
| 1. Plan | By 26 Dec 2026 | Research, user flow, mockups, roles |
| 2. Build | 27–30 Dec 2026 | Core flow, Evidence Tracker, testing, public link |
| 3. Finish | 1–4 Jan 2027 | Remaining improvements, user testing, fixes |

**Future ideas:** user accounts, a client approval link, a permanent database, screenshot reading and conflict detection.

**Targets to test (not yet measured):** a first draft in under 1 minute, every Confirmed item traceable to a quote or client answer, and 4 of 5 test users willing to send the questions.

## Research

This research shows that the problem exists. It does not test BriefReady.

- [iHire, The Freelance Revolution (2026)](https://www.ihire.com/resourcecenter/employer/pages/the-freelance-revolution-insights-into-the-2026-us-workforce): 36.1% of people with freelance experience cited unclear expectations or scope.
- [Wripple and MDRG survey, via MarketingProfs](https://www.marketingprofs.com/charts/2024/51144/the-top-challenges-freelancers-face-with-clients): 38% of 200 marketing freelancers cited a lack of clarity.
- [Malt and BCG, Freelancing in Europe 2024](https://pages.malt.com/hubfs/FIE_2024/FILES/pdf_FIE-2024_digital_en.pdf): 47% named inadequate project briefing.
- [Lustig et al., 2020](https://www.microsoft.com/en-us/research/wp-content/uploads/2020/04/cscw2020_freelance_economy.pdf): interviews about the difficulty of describing freelance tasks.
- [SWE-Clar, arXiv 2610.31854](https://arxiv.org/abs/2610.31854): whether coding agents can clarify incomplete requests.

## Concept video

[Watch the 2-minute walkthrough](https://drive.google.com/file/d/1MU0MJgLopzAvOhzMN1vDnNeCGf5c4Rw9/view?usp=drive_link). It shows the concept, not a completed product.

## Team

| Member | Role |
|---|---|
| Rishikesh Malani | Research, testing and integration |
| Mohammad Danish | Backend and database |
| Parag Bakhtani | Frontend and UI/UX |
| Om Kardile | API integration and logic |

Vishwakarma Institute of Technology (VIT), Pune

## Disclosure

AI tools helped draft and design this project. Libraries, services and AI tools used in the build are listed above or will be added.
