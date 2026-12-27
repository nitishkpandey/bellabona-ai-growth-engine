# Nuremberg office lunch pilot

Local Django prototype for researching workplaces, scoring evidence, reviewing a German outreach draft and capturing a test request. All actions stay local. There is no email sender, dialler or booking provider.

## Reproduce the baseline

Use Python 3.12 and uv. Start in a fresh clone. No third-party API key is needed. The first dependency install may use the internet.

```sh
cd backend
uv sync --frozen --python 3.12
uv run --offline pytest -q --cov=crm --cov=discovery --cov=outreach --cov=inbound
uv run --offline python manage.py migrate
uv run --offline python manage.py import_campaign
uv run --offline python manage.py import_sites ../foundation/sites.example.csv
uv run --offline python manage.py run_scoring --explain
uv run --offline python manage.py draft_email
```

The example CSV preserves five public company locations for regression checks. Its contact labels and roles are placeholders. Keep it in a disposable database. Do not count those contacts as research. The separate development JSON exercises synthetic cases. Private research CSVs, model weights, secrets, generated assets and databases stay outside Git.

See [the operator guide](backend/README.md) for running the staff CRM on loopback port 8000 and the separate local form on 8001. Use invented form data. Neither server is configured for public deployment.

## Workflow and limits

1. Campaign settings select the city, source, persona and scoring weights. Discovery uses a regional OpenStreetMap extract, resolves duplicate locations and samples employers. The optional audit reads public websites. Check source permissions before using it. Map data © OpenStreetMap contributors, ODbL 1.0, via Geofabrik.
2. The CRM links evidence to locations and saves a ranked snapshot. Unknown facts earn no points. A researched company alone does not count as a qualified lead.
3. One German email preview supports staff approval and rejection. An edit clears approval. The separate request form writes a test lead and one internal task per submission key.
4. Full sequences, simulated voice qualification, the creative batch and public calculator are still pending. The initial discovery sample did not establish workplace size or lunch need.

## Before each commit

Inspect the staged file list and diff, check for private data and secrets, run the full suite, Django checks, migration drift and Ruff. Test a clean checkout before sharing. Only stage reviewed paths.
