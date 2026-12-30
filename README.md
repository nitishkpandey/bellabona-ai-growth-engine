# Nuremberg office lunch pilot

Local Django prototype for researching workplaces, scoring evidence, reviewing a German outreach draft and capturing a test request. All actions stay local. There is no email sender, dialler or booking provider.

## Start the app

Once, on a new computer:

1. Install [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) 22.12 or newer and [pnpm](https://pnpm.io/) 12. Node and pnpm provide the command `pnpm dev` and build the dashboard. Once it was built, `./dev` also starts without them. If it was never built, the start stops and says what to install. It needs macOS or Linux with `python3`.
2. Install the packages. This may use the internet, and uv also fetches Python 3.12 if it is missing:

```sh
cd backend && uv sync --frozen --python 3.12 && cd ..
pnpm install --frozen-lockfile
```

Then, every time:

```sh
pnpm dev        # or ./dev
```

There is one app and one database, `backend/var/crm.sqlite3`. The first start asks for a user name and password. That is your local login; nothing leaves this computer. It also creates the campaign and draws the 60 launch ads, 30 in German and the same 30 in English, which takes about two minutes once. Then open the printed address, http://127.0.0.1:8000/dashboard/, and sign in. The calculator runs at http://127.0.0.1:8001/. `Ctrl+C` stops everything. Records and settings stay for the next start.

If the program's files change while it runs, for example after a Git checkout, it stops and starts itself again with the new files. To show the app to somebody, use `./dev --no-restart`, which leaves out this restart. Before the tables of the database change, it saves a copy in `backend/var/backups/`. If you forget the password, run `uv run python manage.py changepassword NAME` in `backend/`.

### Bring in companies

A new installation has no companies, and the dashboard says so. Voice, Creatives and the calculator work without them. To bring in companies researched in another database of this app, at any time and as often as you like, copy that file to `backend/var/`, stop the app with `Ctrl+C` and run this in `backend/`. Then start again.

```sh
uv run --offline python manage.py import_research var/YOUR_RESEARCH.sqlite3   # several files are possible
```

Add `--withhold var/LIST.csv` to leave out contacts that must not be used. Everything already in your database stays: logins, reviews, calls with their consent, requests and erasures. To research a new city from scratch, use `run_city --city NAME` in the [operator guide](backend/README.md).

Older versions put invented companies named "Example ..." into a new database. The import sets them aside. Their runs, drafts and reviews stay on file, marked as invented, and no longer count.

Starting reads no website, and sends, calls and publishes nothing. If the optional speech tools are in `local/`, it also starts the local language model for the voice agent and prints "ready" once it is loaded. Without them everything else works, and the call page says what is missing.

### The pages

Every page has the same six sections at the top. The [test guide](docs/e2e_test.md) goes through them click by click and says what to expect.

1. **Overview:** the campaign's city and persona, its numbers and its best employers. "Change city or persona" and then "Rank and draft for ..." switch the target. Older runs keep their results.
2. **Leads:** every saved run with its employers. An employer's page shows evidence with sources, missing facts and why it is or is not a qualified lead.
3. **Outreach:** three emails and three LinkedIn messages per employer, to read, change, approve or reject. Nothing is sent.
4. **Voice:** a simulated call in English or German. You speak as the prospect. Talking needs the [speech tools](backend/README.md#simulated-voice-call).
5. **Creatives:** the ads in both languages, with a release after a person has read every text. Their results are simulated.
6. **Inbound:** requests from the lunch calculator, each with one follow-up task.

Every page has a choice of English or Deutsch at the top right. It changes only what is shown. The staff pages start in English and the calculator in German. The launch plan follows it too. The page of an exported ad batch is in the language of its ads. Drafts, ads, company names, quotations and calls keep their own language. German wording is in `backend/crm/german/`, `backend/planning/german.json` and `frontend/apps/dashboard/src/language/german.ts`.

Which tools are used, which steps are simulated and what is only proposed: [docs/tools_used.md](docs/tools_used.md).

## Reproduce the baseline

Use Python 3.12 and uv. Start in a fresh clone. No third-party API key is needed. The first dependency install may use the internet.

```sh
cd backend
uv sync --frozen --python 3.12
uv run --offline pytest -q --cov=crm --cov=discovery --cov=outreach --cov=inbound --cov=engines --cov=core --cov=integrations
uv run --offline python manage.py migrate
uv run --offline python manage.py import_campaign
uv run --offline python manage.py import_sites ../campaigns/sites.example.csv
uv run --offline python manage.py run_scoring --explain
uv run --offline python manage.py draft_email
```

The example CSV preserves five public company locations for regression checks. Its contact labels and roles are placeholders. Keep it in a disposable database. Do not count those contacts as research. The separate development JSON exercises synthetic cases. Private research CSVs, model weights, secrets, generated assets and databases stay outside Git.

See [the operator guide](backend/README.md) for running the staff CRM on loopback port 8000 and the separate local form on 8001. Use invented form data. Neither local server is meant for the internet. The calculator alone has a separate, tested hosting setup in [backend/deploy](backend/deploy/README.md). Nothing is hosted yet.

## Workflow and limits

1. Campaign settings select the city, source, persona and scoring weights. Discovery uses a regional OpenStreetMap extract, resolves duplicate locations and samples employers. The optional audit reads public websites. Check source permissions before using it. Map data © OpenStreetMap contributors, ODbL 1.0, via Geofabrik.
2. The CRM links evidence to locations and saves a ranked snapshot. Unknown facts earn no points. A researched company alone does not count as a qualified lead.
3. One German email preview supports staff approval and rejection. An edit clears approval. The separate request form writes a test lead and one internal task per submission key.
4. `draft_sequences` writes three emails and three LinkedIn messages per employer from fixed templates. A voice agent talks German or English with a person who plays an invented prospect, on this computer only. A call can practise for a ranked company. Its result then stands on that company's page, marked as a simulation, and changes no lead.
5. `make_creatives` turns a brief into 30 ads. They need a person's review and release. The calculator compares employer costs and saves test requests.
6. `build_launch_plan` prints a one-page plan. Its base forecast is 6 qualified companies, not the target of 20. No researched company is a qualified lead yet.
7. `run_city` runs the research for the campaign's city. A repeated run goes on with companies it has not read yet. In trials with 60 offices each in Nuremberg and Bremen and 94 hand-picked employers, no website published enough for a draft. The 30 companies ready for Nuremberg needed facts from further sources, such as a business directory.

## Before each commit

Inspect the staged file list and diff, check for private data and secrets, run the full suite, Django checks, migration drift and Ruff. Test a clean checkout before sharing. Only stage reviewed paths.

GitHub repeats the offline tests, Ruff, the migration check and the dashboard build after every push (`.github/workflows/checks.yml`). The browser and spoken tests need a Mac and stay local.
