# AI growth engine for Bella&Bona in Nuremberg

A working prototype for the "AI Growth Intern" case study. It finds companies in a city, ranks them, drafts messages, practises a sales call, makes ads and collects requests through a lunch cost calculator.

**Author:** Nitish Kumar Pandey ([@nitishkpandey](https://github.com/nitishkpandey))

This is an independent case study, not a Bella&Bona product. **It contacts nobody:** there is no code that sends a message, makes a phone call or publishes an ad.

## What it does

| Engine | You give it | You get |
|---|---|---|
| 1. Leads | A city and a buyer, such as HR | A ranked list of companies with points, reasons, sources and a CSV |
| 2. Outreach | The ranked list | Three emails and three LinkedIn messages per company, to approve or reject |
| 2. Voice call | You, playing the prospect | A simulated call in English or German, with a summary and the next step in the CRM |
| 3. Creatives | A brief | 30 ads: 10 ideas, each as a picture, a carousel and a video. In German and English |
| 4. Inbound | A visitor's numbers | A cost comparison, a saved request and a follow-up task |

It also makes a one-page launch plan with budget, funnel and 30-day steps.

## Results for Nuremberg, 30 December 2026

| | |
|---|---|
| Companies researched | 115 |
| Ready for outreach | 30 |
| Messages drafted for one buyer role | 180 |
| Qualified leads | 0, because nobody was contacted. A lead needs real interest |
| Forecast for 30 days | 6 of 20 leads for €4,550. An estimate, not a result |

The research names real people, so it is not in this repository. A new installation starts without companies.

## Start the app

You need macOS or Linux, [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) 22.12 or newer and [pnpm](https://pnpm.io/) 12.

**1. Install, only once.** In the project folder:

```sh
cd backend && uv sync --frozen --python 3.12 && cd ..
pnpm install --frozen-lockfile
```

**2. Start:**

```sh
./dev
```

The first start asks you to choose a user name and password. They stay on your computer. It then draws the ads, which takes about two minutes.

**3. Open:**

- Dashboard: http://127.0.0.1:8000/dashboard/
- Lunch calculator: http://127.0.0.1:8001/

**4. Stop** with `Ctrl+C`. Your data is kept.

To show the app to somebody, start it with `./dev --no-restart`. Then a changed file does not restart it.

### Bring in companies

Start the app once first. Then run one of these in `backend/`:

```sh
# Load research you already have, then click "Rank and draft" on the overview
uv run --offline python manage.py import_research var/YOUR_RESEARCH.sqlite3

# Or research a city from public websites. It ranks and drafts by itself.
# About 13 minutes for 60 companies
uv run python manage.py run_city --city München
```

Small companies publish little, so `run_city` alone may find none that is ready for outreach. 19 cities are prepared in `campaigns/cities.json`.

### Change the city or the buyer

On the overview, click **Change city or persona**, save, then click **Rank and draft**. Older results are kept.

### Talk to the voice agent

The call needs speech tools and a language model of several gigabytes. They are not in this repository. Without them everything else works, and the call page says what is missing. See the [voice section of the guide](backend/README.md#simulated-voice-call).

## Tech stack

| Part | Tool | What for |
|---|---|---|
| App | Python 3.12, Django | CRM, rules, login and all four engines |
| Data | SQLite | One database file |
| Dashboard | React, TypeScript, Vite | The pages for staff, in English and German |
| Leads | OpenStreetMap, osmium | Finding companies in a city |
| Leads | Own website reader | Reading public pages. It checks robots.txt first |
| Outreach | Fixed text templates | Messages that state only facts with a source |
| Voice | Whisper | Turning speech into text |
| Voice | Qwen3 4B on Ollama | Understanding what the caller means. It writes no replies |
| Voice | Piper (German), macOS voice (English) | Speaking |
| Creatives | Pillow, FFmpeg | Drawing pictures, carousels and videos |
| Inbound | Django, plain CSS | Calculator, request form and follow-up task |
| Hosting | Render, gunicorn | Prepared for the calculator, not online yet |
| Tests | pytest, Playwright | Rules, and real clicks in Chrome |
| Code quality | Ruff, Pyright, GitHub Actions | Style and type checks, and automatic tests after each push |

The voice tools run on your own computer. No recording leaves it.

## AI tools and skills used to build it

The app does not need these to run.

| Tool or skill | What for |
|---|---|
| Claude Code | Writing most of the code and running the tests |
| Codex | Independent reviews |
| Skill: system design | Choosing one simple app instead of many services |
| Skill: writing plans | Splitting the work into small steps |
| Skill: test-driven development | Writing a failing test before each fix |
| Skill: systematic debugging | Finding the cause of a fault before changing code |
| Skills: AI and data engineering | Checking the model's answers, and imports that can be repeated safely |
| Skill: security engineering | Login, permissions and personal data |
| Skill: frontend design | Clear and simple pages |
| Skills: verification and production readiness | Running every check before calling something done, and preparing the hosting |

## What is simulated

- **Calls and bookings:** they happen only in the browser and the CRM.
- **Ad results:** the numbers are invented and marked as simulated.
- **Messages and ads:** a person approves them. Then nothing is sent or published.

The full list, with what a paid version would use, is in [docs/tools_used.md](docs/tools_used.md).

## Folders

| Folder | Content |
|---|---|
| `backend/engines/` | The four engines |
| `backend/` | CRM, database, commands and tests |
| `frontend/apps/dashboard/` | The dashboard |
| `campaigns/` | Campaign settings and cities |
| `docs/` | Test guide and tools list |

## Run the tests

```sh
cd backend
uv run --offline pytest -q
```

More to read:

- [Test the whole app by hand](docs/e2e_test.md), about 20 minutes
- [Detailed guide with every command](backend/README.md)
- [Put the calculator online](backend/deploy/README.md)

## Credits

Map data © OpenStreetMap contributors, ODbL 1.0, via Geofabrik. Fonts: Figtree and Caveat, SIL Open Font License.
