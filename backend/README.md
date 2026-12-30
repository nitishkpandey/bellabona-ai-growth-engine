# Growth engine backend

A private, local CRM with four engines around it: employer research, outreach drafts with a simulated voice call, ads from a brief, and a public lunch calculator. It stores companies with their evidence, scores them with visible reasons, and keeps every run. It cannot contact anyone: no sending, dialling or booking code exists.

## Set up and start

Run from `backend/`. The first setup needs a package cache or internet. These commands use public company examples with fictional contact labels. Use an empty database for them: set `BACKEND_DB` to a new file. Never mix these examples into a live research export. For your own research, pass your private CSV path instead. Discovery downloads and website audits use the network.

```sh
uv sync --frozen --python 3.12
uv run --offline python manage.py migrate
uv run --offline python manage.py createsuperuser
uv run --offline python manage.py import_campaign
uv run --offline python manage.py import_sites ../campaigns/sites.example.csv
uv run --offline python manage.py run_scoring --explain
uv run --offline python manage.py runserver 127.0.0.1:8000
```

Open http://127.0.0.1:8000/dashboard/. Never bind the server to another address. The dashboard shows each campaign with its saved run, best places, forecast and open work. Everyone sees only the blocks whose tables they may open. It is a React app in `../frontend/apps/dashboard`; Django serves its built files behind the staff login. All its numbers come from `GET /api/v1/overview/`, which needs the same login, only reads, and is described in `app/api/v1/campaigns.py`. After a change, run `pnpm build` in the main folder and reload. While it is not built, the admin's own start page, http://127.0.0.1:8000/admin/, takes its place.

To start the CRM and the calculator together, use `./dev` in the repository's main folder. The [main README](../README.md) describes it.

## Everyday commands

| Task | Command (after `uv run --offline python manage.py`) |
|---|---|
| Load the synthetic test rows | `import_development` |
| Score them, separately from real companies | `run_scoring --data-class synthetic` |
| Export the latest research run, in the order and with the points of the dashboard | `export_run --output var/ranked.csv` |
| Look at a run in the terminal, without names of people | `export_run` |
| Delete calculator requests that are too old | `remove_expired_leads` |
| Export another run | `export_run --run RUN_ID --output var/run.csv` |
| Accept changed values from a file | `import_campaign --update` or `import_sites --update` |

To bring research from another database file into this one, use `import_research var/YOUR_RESEARCH.sqlite3`. Several files are possible. Add `--withhold var/LIST.csv` to leave out contacts that must not be used. Everything already in your database stays: logins, reviews, calls with their consent, requests and erasures.

Imports can be repeated safely. An import that disagrees with the CRM stops and names the difference. Staff numbers and canteen status set by a reviewer are never overwritten.

**Change a requirement live:** in the admin open Campaigns, edit it (for example minimum employees 50 to 200), save, tick it and choose "Score research companies". Earlier runs stay as they were.

**Change city or persona:** on the start page choose "Change city or persona", save, then "Rank and draft for ...". This makes a new run and drafts from the research on file. It reads no website. If the city has research on file, its region and source are set with it. Without research the run says so and stays empty. In the working database only employers with verified facts get drafts; previews of unverified ones need a separate database.

**Add a city:** use `run_city` below, or import research with `import_sites FILE --search-city CITY`, then set the campaign's city, region, source city and source region. Until then a run shows a coverage warning and no results.

## Draft, approve, edit

1. `run_scoring`, then `draft_email` (or `draft_email --site datev-pa`). If the run has a saved research order, the best company in it comes first. Running it again finds the same draft.
2. In the admin open Drafts. Check the text against its sources and choose "Approve this text" or "Reject this text".
3. Change a word and save. The approval disappears. Approving and editing in one step also needs a second look.
4. The campaign writes to `HR` by default. Set its persona to `CFO`, run both commands again and compare the two drafts. Set it back to `HR` afterwards. A database made before 28 December 2026 keeps its persona until you change it there or run `import_campaign --update`.

A draft for a company that is not a qualified lead is labelled as an internal preview. Reviewing needs the permission "Can approve or reject drafts". The wording lives in `engines/outreach_engine/copy/email_de.json`.

## Message sequences

`draft_sequences` drafts three emails and three LinkedIn messages for the ten best-ranked employers of a saved run:

```sh
uv run --offline python manage.py draft_sequences --folder my-sequences
```

- `--run RUN_ID` uses an older run, `--limit 5` changes the number of employers. The persona, language, channels and number of steps come from the campaign settings saved with the run.
- Only eligible research companies count. Excluded companies and a second record of the same employer are left out. If fewer than ten remain, the command shows the shortfall and does not fill it up.
- `--include-unverified` adds companies that still need checking, as an internal preview. It only works with a separate database: copy a pilot database, set `BACKEND_DB` to the copy and run `migrate` first.
- The first message opens with the newest current signal, such as a job advert, or else with the published address. Without a source there is no draft.
- A signal is current if it is verified, local and dated, and its date is recent enough and not after the day the page was read, which cannot be in the future. For a move, enter the day it happened as the event date; for a job advert, the day it was published. The day of checking never makes old news current. Signals whose saved excerpt says cancelled, planned, expired or filled are not used, and neither are signals withdrawn or corrected since the run.
- The limits are 60 days for a job advert and 180 for an opening or move. These are assumptions, set in `config/settings.py` (`SIGNAL_MAX_AGE_DAYS`). A campaign can change them under later settings: `"outreach": {"signal_max_age_days": {"office_or_hr_vacancy": 30}}`. The next scoring run uses the new value.
- If `rank_research --save` has stored a research order for the run, the drafts follow it. They are labelled as an estimated rank, not a verified score. A company whose known contacts do not fit the persona is left out and counted as a gap. No other contact takes its place.
- There is wording for Office Manager, HR, CFO, Facility Manager, Managing Director and Procurement. A managing director counts as a potential decision-maker. Buying authority stays unconfirmed until there is separate proof.
- Review the drafts in the admin as described above. Running the command again keeps edits and decisions. Name a new folder each time; `sequences.csv` there shows the current status.
- If a fact, its source, the date of a signal or the wording changes, new drafts are created next to the old ones.
- Rank, score, eligibility, buyer and run ID in the export belong to the selected run. The admin shows the run a draft was first made from.
- The wording and suggested days are in `engines/outreach_engine/copy/sequence_de.json`. These are fixed templates: no AI model writes them. The first messages state the staff number at that office, or a range if two sources are close together, with the year if the source gives one. The question changes if a staff restaurant is documented, and one tip follows the industry. Each stated fact has its source, and a fact corrected since is left out of new drafts. The greeting shows the contact's name on the dashboard, but no saved text holds it. `sequence_en.json` holds the same messages in English. The files ending in `_1` and `_2` hold earlier wording, so that drafts of earlier runs can still be read in English. An English page shows them for reading, next to the German text that is approved. Change both files together: a test compares their blanks and lists. The days are suggestions only and nothing is scheduled or sent.

## Simulated voice call

A voice agent talks to a person at this computer who plays an invented prospect, in German or in English. You choose the language before the call, and the page, the questions, the spoken replies and the result on the page follow it. Both languages use the same call: same consent, questions, objections, booking and CRM record. The CRM entry itself is always in English. There is no telephone, calendar or outside service. Speech recognition (Whisper), the language model (Qwen on Ollama) and the voice (Piper for German, the voice built into macOS for English) all run locally. If one voice is missing, the other language still works.

`./dev` starts the language model by itself if the speech tools are in `local/`. To start it by hand instead, use terminal 1 for the model on a private address:

```bash
zsh ../local/local.sh
```

Terminal 2:

```bash
uv run --offline python manage.py migrate
uv run --offline python manage.py createsuperuser   # only once
uv run --offline python manage.py prepare_voice     # wait for "ready"
uv run --offline python manage.py create_voice_call --company "Acme Office"
uv run --offline python manage.py runserver 127.0.0.1:8000
```

`prepare_voice` loads the campaign's model with its context size, which may take up to 90 seconds, and then checks one request against the normal limit of 8 seconds per turn. It stops with an error if the server or the model is missing. The model stays loaded for 15 minutes without use. After a longer break, run it again.

`create_voice_call` creates a new synthetic company and prints the address of the call page. The form above the list of simulated voice calls in the admin does the same. For an English call add `--language en`, or choose English in the form. The call page says which speech tool or model is missing. Add `--campaign VERSION` to both commands if there are several campaigns. Use headphones, so the microphone does not pick up the agent.

1. The agent says that it is an AI and asks for permission to record. The browser only asks for the microphone after the consent button.
2. It asks about people on site, lunch today and the person's role, and answers objections about a canteen or the price.
3. It repeats one time with date and time zone. Only a clear yes to exactly that time creates one simulated booking. Another date, year or time is repeated and needs a new yes. An impossible or contradicting date leads to a question.
4. Outcome, summary and next action are on the call's page in the admin.
5. After a reload, the page offers to continue the open call. A question is repeated a limited number of times, then the call ends without a booking.

| Decided by the language model | Decided by fixed rules |
|---|---|
| What a statement means: answer, objection, question, wish for another time | AI disclosure, consent, clear refusals, withdrawn consent |
| Which facts were stated. A number counts only if it was really said | Every spoken sentence (`voice_de.json` and `voice_en.json` in `engines/outreach_engine/copy/`) and prices (campaign) |
| A vague refusal, which leads to a question whether to stop | Confirmation, booking, outcome, next action and all CRM writes |

The model does not write replies. This keeps it from inventing prices or promises, but unexpected questions only get a note that the question is open.

Recordings and transcripts are in `var/voice/SESSION_ID/`, readable only by the current user and outside Git. They are deleted by "Aufnahme löschen" or "Delete the recording" on the call page, during the call and at any time after it, and at once when the person withdraws consent. If the agent asked whether to go on recording and nobody answered for an hour, the recording is deleted when a call page is next opened or a call is created. Finished calls are otherwise kept until someone deletes them. The CRM keeps categories and numbers, not the words spoken.

The English voice is `Samantha`; `VOICE_ENGLISH` names another one from `say -v '?'`.

Settings: `VOICE_HOME` (speech tools, by default the ignored folder `local/` in the project) and `VOICE_MODEL_URL` (only an address on this computer is accepted). The persona, prices and model come from the campaign, and each call keeps the values it started with.

## Ads from a brief

One command turns a German brief into finished ads: a static picture, a carousel and a short video. Nothing is published and no AI service is used.

```sh
uv run --offline python manage.py migrate
uv run --offline python manage.py import_campaign   # only once
uv run --offline python manage.py make_creatives creative/briefs/launch.json --output launch-2   # all 30 ads, about a minute
open var/creatives/launch-2/index.html
```

- To change an ad, edit a copy of the brief, such as its `hook` or `persona`, and run the command with a new `--output`. Prices and the usual call to action come from the campaign.
- A second run into the same folder reuses unchanged ads. With `--reuse launch-2`, a new `--output` copies unchanged ads from that batch and leaves it as it is, so you can always go back.
- Each batch folder holds the ads, `index.html`, `index.json`, `index.csv`, `overview.png`, contact sheets, `quality_report.json` with times and costs, and the `brief.json` it was made from.
- A brief holds one story or a batch. Each ad has its own `creative_id`, format and platform. Once an ad was shown to people, a new text needs a new ID, otherwise results get mixed up.
- A corrected ad names the earlier one, such as `"replaces": "NUE-06-STATIC"`. The dashboard then shows only the corrected ad. The earlier one stays on record with its results.
- `approved/` holds ads that passed the automatic checks. They still need a person's review, whatever the folder is called. `rejected/` holds those that failed. The command ends with an error if any ad was rejected. `index.html` still works after moving the folder.
- The checks refuse typed prices, offers, reviews, customers and companies from the CRM. They also refuse text that does not fit, is covered, is too small or has too little contrast. Every video is decoded.
- They also refuse repeated ads, simple spelling slips, and a call to action that does not fit the persona (`engines/creative_engine/settings/brand.json`).
- The checks only find known kinds of mistakes, so passing them never means an ad is true. For each ad, `index.html` and `index.csv` list every visible text that has no source (`texts_to_check`). A person must review those, and spelling and brand use.
- Colours, product statements with their sources, and picture sizes are in `engines/creative_engine/settings/`. Colours and font match the public website. The logo is not used. Check the sizes in the ad managers before any upload.
- The website does not list Nuremberg, so any text that promises delivery is refused until the city is added to `delivery_confirmed_in` in `engines/creative_engine/settings/facts.json`.
- In the admin, "Release: I read every text and every claim is true" on a registered ad records who released it and lists its unsourced texts first. Real results are refused for an ad nobody released. Simulated ones are not.
- `?creative_id=…` in the address of the request form stores the ID with the test lead.
- Ten stories are planned in `creative/briefs/story_plan.json`. All ten are in `creative/briefs/launch.json`, each as a static ad, a carousel and a video. `pilot.json` holds the first two only.
- The program draws all pictures. The fonts Figtree and Caveat use the SIL Open Font License, included in `creative/assets/`.

## From results to the next ads

All numbers here are invented and marked as simulated. Nothing is published. The steps need the finished batch `launch-2` from above and give the same result every time, because they start with a new database and use no language model:

```sh
export BACKEND_DB="$PWD/var/feedback-trial.sqlite3"   # must not exist yet
uv run --offline python manage.py migrate
uv run --offline python manage.py import_campaign
uv run --offline python manage.py register_creatives launch-2
uv run --offline python manage.py simulate_performance --source trial-a --seed 7 --start 2027-01-04 --end 2027-01-17 --batch launch-2
uv run --offline python manage.py import_performance var/experiments/trial-a.csv
uv run --offline python manage.py plan_next_batch --source trial-a --no-model
uv run --offline python manage.py simulate_performance --source trial-b --seed 8 --start 2027-01-04 --end 2027-01-17 --batch launch-2
uv run --offline python manage.py import_performance var/experiments/trial-b.csv
uv run --offline python manage.py plan_next_batch --source trial-b --no-model
open var/experiments/trial-a/report.html var/experiments/trial-b/report.html
unset BACKEND_DB
```

- To try your own numbers, edit a CSV and import it with a new `--source`. Stored results are never changed. To repeat it, use new source names and a new database file.
- `--no-model` keeps original brief hooks and uses only written alternatives from the story in `hooks.json`. It skips saved model hooks, including button-only changes that would keep them. Older hooks without source metadata must match the written list. Use a fresh `--output` name when switching modes to preserve earlier reports.
- Limits, comparison groups and the number of variants are in `engines/creative_engine/feedback_settings.json`, written hooks in `hooks.json`. The limits are assumptions.
- If the price, button or approved wording changed, the next batch first renews the affected ads with nothing else changed. New headlines are tested after the renewed ads have their own results. A renewed ad is never compared with its older version.
- Ads are registered only if the brief and prices still match the finished files. Batches made before this check are drawn again for the comparison, so the first registration can take about a minute.

## Business case page

The public page is a separate local site without any CRM pages. It compares the employer costs of a canteen, delivered office lunch and a meal allowance, and needs no AI:

```sh
export BACKEND_DB="$PWD/var/business-case.sqlite3"   # optional, keeps test entries apart
uv run --offline python manage.py migrate
uv run --offline python manage.py import_campaign   # optional, gives the city and the button text
uv run --offline python manage.py runserver 127.0.0.1:8001 --settings config.form_settings
```

Open http://127.0.0.1:8001/?creative_id=SIM-07 and enter invented details. The report button opens one printable page. After a request, the CRM shows one inbound test lead and one follow-up task, even after a double click.

- The example values, the highest allowed costs and the number of new requests per hour, per visitor and in total, are in `inbound/settings.json`. The examples come from the acceptance cases. They are not market prices, and the page says which costs are still examples.
- The calculator uses query parameters. Comparison inputs can appear in browser history and server logs. Only the contact form fields and attribution are saved with the request. The form submits contact details by POST.
- With several campaigns in the database, set `FORM_CAMPAIGN` to the version whose city and button the page should show. Without it the page names no city and the log says why.
- A dot before three digits separates thousands (`1.000`). A number that starts with zero, such as `0.500`, is never read as thousands. It is refused, because amounts have at most two decimals.
- Costs per meal are what the employer pays. The part employees pay, taxes and one-off investments are left out.
- Requests are deleted after `LEAD_KEEP_DAYS` days (see `config/settings.py`). An expired request is no longer shown or exported, and is deleted when the list of leads is opened or by `remove_expired_leads`.
- Monthly amounts are rounded to cents, a year is twelve of them.
- Colours, font and spacing are variables at the top of `inbound/templates/inbound/style.css`. They follow the public Bella&Bona website, whose use still needs approval. The site hands out the font from `creative/assets/` itself, so no page loads anything from elsewhere.
- Only the calculated lowest cost is highlighted, and a tie is named as a tie.

## Discovery pilot

Use a separate database, so the pilot never touches your working CRM:

```sh
export BACKEND_DB="$PWD/var/pilot.sqlite3"
uv run python manage.py migrate
uv run python manage.py import_campaign
uv run python manage.py import_sites ../campaigns/sites.example.csv
uv run python manage.py discover
uv run python manage.py audit_sample
unset BACKEND_DB
```

- `discover` reads the campaign's regional OpenStreetMap extract. It downloads it once (about 97 MB) into `var/sources/`, with its source, licence and date. After that it works offline.
- `audit_sample` reads the websites of the sampled employers and writes `var/pilot/review.csv` and `var/pilot/summary.json`. The sheet contains names of managers, so keep it private.
- Website rules are in `integrations/scraping/web.py`: robots.txt first, one request at a time per domain, 3 to 5 seconds between requests, at most two retries, stop on 403, 24-hour cache. LinkedIn, the Bundesagentur portal and similar sources are blocked.
- `discover --seed N` draws another sample. The same seed, extract, settings and hand-researched companies always give the same one.
- To cover another city in the same extract, change the campaign city and run `discover`. Before `audit_sample`, also set the source city and source region. A city outside the extract gives a warning and no results.
- Everything found is stored as reported, not verified, and earns no points until a person confirms it.
- Data from OpenStreetMap: © OpenStreetMap contributors, ODbL 1.0.

## One command for a city

`run_city` does the whole path for a campaign's city: find employers, read their websites, order them, draft messages and list the gaps.

```sh
export BACKEND_DB="$PWD/var/my-city.sqlite3"   # keeps a trial apart from your data
uv run python manage.py migrate
uv run python manage.py import_campaign
uv run python manage.py run_city --city München
unset BACKEND_DB
```

- `--city` takes a city of `campaigns/cities.json`, which names its region and its map. For a city that is not in the table, add one line there. The campaign moves to the city together with its first results. If the run fails, it stays where it was. Without `--city` the campaign's own city is used.
- It reads 15 companies at a time and stops once `--limit` of them can get a draft, at the latest after `--sample` companies (60). Expect about 13 minutes for 60.
- `--companies FILE` reads your own list instead of the map's companies. The columns are those of the hand-picked employers below. Places in nearby towns count if the map knows their distance and it is within the radius. Whatever is left out is named.
- **Tested on 28 December 2026: no draft in any trial.** 60 small offices each in Nuremberg and Bremen, then a hand-picked list of 94 employers in and around Nuremberg. Of those 94, the ranking had a staff number for 4 and an HR or office contact for 8, and no employer had both. The command says so instead of guessing.
- What has worked is adding facts from further sources, such as a business directory and job adverts, with `rank_research FACTS.csv --save` and then `draft_sequences`. That gave 43 ready companies for Nuremberg at first, and 30 after wrong figures were corrected. In a check of the eight employers with a confirmed HR contact, a site figure from another source led to draft previews for six. Five of those figures come from an undated directory. `run_city` does not look for such sources itself. The same steps in Bremen, with the employer lists of the local economic agency and 34 employers, led to previews for one. Site figures and HR contacts had to be looked up by hand. The files are described under hand-picked employers.
- `--file EXTRACT` uses a map file you already have. `--limit` is the number of ready employers at which reading stops. Every ready employer gets drafts. `--folder NAME` names the results folder. Without it, the folder is named after the time.
- A repeated run goes on with companies that were never read for this persona. After those it reads the ones again that were read longest ago. Websites that failed also wait for their next turn.
- Every step and every website that could not be read is logged on the terminal, with places named by a number.
- `var/<folder>/` holds `facts.csv`, `research_ranking.csv`, `sequences.csv` and `summary.json`. `research_ranking.csv` also numbers places without any research, so its last numbers can be higher than on the dashboard. They can contain names, so keep them private.
- The order is estimated, not verified. If contacts are missing, the command reports the shortfall and does not fill it up.
- It reads websites under the rules above. Nothing is sent.

**Every week, if you want it.** This is off. To switch it on, run `crontab -e` and add one line with your own path:

```
0 6 * * 1 cd "/path/to/backend" && .venv/bin/python manage.py run_city >> var/weekly.log 2>&1
```

It reads the next companies of the campaign's city every Monday at 6:00 and writes the log to `var/weekly.log`. It uses the app's own database, and new drafts still need approval. The Mac must be awake. macOS also asks for "Full Disk Access" for `cron` if the project is on the Desktop. Remove the line to switch it off.

Each run leaves a folder `var/city-...` with names of contacts. Delete old ones regularly, and always after you erased a person, because erasing changes only the database.

## Hand-picked employers

A random sample from the map contains mostly small offices. This command reads a list you choose:

```sh
mkdir -p var/my-run
export BACKEND_DB="$PWD/var/my-run/run.sqlite3"
uv run python manage.py migrate
uv run python manage.py import_campaign
uv run python manage.py import_sites
uv run python manage.py enrich_targets my-employers.csv --folder my-run
unset BACKEND_DB
```

- The CSV needs `company`, `industry`, `website`, `address`, `city` and `address_source`. `postal_code` helps to find the distance.
- Choosing the employers is manual. Reading, extracting, scoring and exporting are automatic.
- It follows up to seven further pages per website (`--extra-pages`): the city's page, jobs, benefits, news. All website rules above still apply.
- Results go to `var/<folder>/`. The command replaces earlier results there, so use a new folder for each run. The review sheet contains names, so keep it private.
- Repeated rows count once. A repeated row with another website, industry or postal code is refused.
- Staff in the whole city and at the site are counted apart. Only a site figure can complete a site.
- To read chosen pages instead, such as a press release or a benefits page: `manage.py check_sources pages.csv --folder my-pages`, with the same `BACKEND_DB`. The CSV needs `employer_id`, `url` and `source_type`, and optionally `found_by`. Findings go to private files, not to the CRM.
- `check_sources` counts a move only with an exact day inside the campaign limit. A job advert without a date counts only while its page was read within the limit. Older, planned or undated events stay in the file as `not_current` with the reason.
- To order researched employers: `manage.py rank_research facts.csv --folder my-ranking --as-of 2026-12-27`. The CSV needs `site_id, field, value, scope, source_url, excerpt, event_date, checked_on, method`, and may add `person` (without it a contact does not count) and `reported_on` (an announcement whose moving day is unknown). Points and roles are in `engines/lead_engine/research_ranking.json`; use `--criteria` for another file. This is a research order, not a lead score. An unknown canteen stays unknown.
- Without `--save`, `rank_research` writes nothing to the CRM. With `--save` it imports the facts as unverified evidence and keeps the order with a new run. Repeating it adds no duplicates. `--signals FILE` adds the current signals from `check_sources`. `--campaign VERSION` is needed if there are several.
- Values and excerpts that name a person are refused or shortened on import. Names belong only in contacts. Deleting or renaming a contact leaves a fingerprint of the old name, so neither an import nor a website brings it back. The fingerprint is not anonymous data.
- A site whose robots.txt or terms forbid reading is not read again, and what was read there earlier is removed.
- For a PDF, put its text next to the list and name it in `text_file`, with `checked_on`. Form feeds separate the pages.
- A city can be written in any of the spellings in `crm/city_names.json`. Job titles that count as buyers are in `engines/lead_engine/job_titles.json`. Both can be extended without code.
- robots.txt or a page header may also forbid a single page. Then only what came from that page is removed.

## How it fits together

| File | Responsibility |
|---|---|
| `crm/models.py` | Tables, validation and database constraints |
| `engines/lead_engine/scoring.py` | The only scoring, eligibility and qualification rules. No database access |
| `engines/lead_engine/verification.py` | Turns records into verified facts and saves a run |
| `crm/coverage.py`, `city_names.json` | Spellings of one city. Decides whether research covers the campaign's city and region |
| `crm/importers.py`, `engines/lead_engine/export.py` | Files in and out |
| `engines/lead_engine/deduplication.py` | Compares names and addresses. No database access |
| `crm/contacts.py` | The only way contacts are added, and the memory of deleted ones |
| `crm/safety.py` | The simulation-only decision |
| `crm/admin.py`, `crm/management/commands/` | Thin entry points |
| `engines/outreach_engine/personalisation.py`, `approval.py` | Single draft with its sources, and who may approve it |
| `outreach/models.py` | Drafts, calls and bookings. An edit withdraws the approval |
| `engines/outreach_engine/validation.py` | What must hold before a message is written, such as a current signal |
| `engines/outreach_engine/sequences.py`, `copy/` | Message sequences and their export, their wording |
| `engines/outreach_engine/qualification.py` | Questions and answers of the simulated call, the same for both languages |
| `engines/outreach_engine/german.py`, `english.py`, `named_time.py` | What a statement means: refusal, consent, a clear yes, numbers and times |
| `engines/outreach_engine/booking.py` | Invented calendar and the simulated booking |
| `core/llm/local_model.py` | The only request to the language model, and only on this computer |
| `engines/outreach_engine/understanding.py` | What a prospect meant, with strict checks of the model's answer |
| `engines/outreach_engine/voice.py` | Consent, turns, recording and CRM result of a call |
| `integrations/voice/speech.py`, `speech_worker.py` | Listening and speaking with the local models |
| `outreach/voice_audio.py` | The spoken call and its private recordings |
| `outreach/voice_views.py` | Staff page for the call |
| `engines/creative_engine/copywriter.py`, `settings/` | What a brief needs and what an ad may say |
| `engines/creative_engine/draw.py`, `templates/` | Text, illustrations and compositions |
| `engines/creative_engine/results.py`, `report.py`, `simulation.py` | Imported and simulated ad results, and their report |
| `creative/briefs/`, `creative/assets/` | The planned ads and the fonts |
| `engines/creative_engine/quality.py` | Checks of finished files |
| `engines/creative_engine/export.py`, `renderers/` | Output folder, index and the files of each format |
| `engines/inbound_engine/calculator.py` | Employer costs and break-even. No Django or database |
| `engines/inbound_engine/lead_capture.py` | Saves requests once, limits them per hour, deletes them when their time is over |
| `engines/inbound_engine/followup.py` | The internal task behind every request |
| `inbound/`, `config/form_settings.py` | Comparison page, report, tables of requests and tasks |
| `inbound/visitors.py`, `middleware.py` | Requests per visitor, security headers |
| `inbound/transfer.py` | Leads from the hosted page into this CRM, or into a spreadsheet |
| `app/dashboard.py`, `../frontend/apps/dashboard/` | The staff dashboard: who gets it, and the React app |
| `app/api/v1/campaigns.py`, `planning/overview.py` | `GET /api/v1/overview/` and its numbers |
| `app/api/v1/leads.py`, `crm/history.py` | `GET /api/v1/leads/` and below: saved runs, one run, one employer |
| `app/api/v1/outreach.py`, `voice.py` | Drafts and their review, simulated calls |
| `app/api/v1/creatives.py` | Ads and the release of one |
| `app/api/v1/inbound.py` | Calculator requests and their follow-up |
| `app/api/v1/staff.py` | Who may ask these endpoints |
| `planning/navigation.py` | The six sections of all staff pages |
| `config/admin.py`, `planning/static/planning/overview.js` | The admin's start page, used while the dashboard is not built |
| `planning/economics.py`, `report.py`, `assumptions.json` | Forecast and the printable launch plan |
| `config/public_settings.py`, `deploy/` | Hosting the comparison page and its hourly deletion. Steps in `deploy/README.md` |
| `integrations/search/openstreetmap.py`, `engines/lead_engine/discovery.py` | Extract, duplicates, sample, copy into the CRM |
| `engines/lead_engine/sources.py` | Chosen pages about known employers, results for review only |
| `engines/lead_engine/names.py` | Keeps names of people out of evidence |
| `engines/lead_engine/shortlist.py`, `research.py` | Research order, and saving it with its facts in the CRM |
| `outreach/management/commands/run_city.py` | The whole path for one city |
| `engines/lead_engine/targets.py` | Hand-picked employers, same audit as the random sample |
| `integrations/scraping/web.py`, `robots.py` | Website access and its rules |
| `engines/lead_engine/extract.py` | Page text and links |
| `engines/lead_engine/enrichment.py` | Reads the websites of a sample, saves findings as evidence, writes the review sheet |
| `engines/lead_engine/headcount.py`, `canteen.py` | Staff numbers, canteens and lunch benefits on a page |
| `engines/lead_engine/decision_makers.py`, `signals.py` | Published managers and contacts, vacancies and moves |
| `engines/lead_engine/german_text.py` | Sentences, months and city names, used by the four readers above |

```text
Company 1─n Site 1─n Evidence        Campaign 1─n CampaignRun 1─n ScoreResult n─1 Site
Company 1─n Contact                  (a run copies the settings, scores, reasons and evidence)
```

- A value on a site earns points only when verified evidence for that exact site agrees with it.
- Unknown earns zero. Sources that disagree earn zero and send the site to review.
- Ranking order: eligible, review, excluded. Inside a group: score, then sites without a documented canteen, then site ID.
- Eligible means worth researching. Qualified also requires proven on-site attendance, a proven lunch gap, delivery not ruled out, a verified buyer for the campaign's persona and genuine interest. The score plays no part.
- An export prefers the verified buyer for the persona the run was scored with. Any other contact is labelled `unmatched`.

## Launch plan

One A4 page with budget, funnel, weekly plan, experiments and compliance for the campaign's city. Everything in it is a forecast unless it says otherwise.

```sh
uv run --offline python manage.py build_launch_plan
uv run --offline python manage.py build_launch_plan --target 30
uv run --offline python manage.py build_launch_plan --target 30 --days 60 --ad-budget 3000
uv run --offline python manage.py build_launch_plan --campaign other_city.json --assumptions my_assumptions.json --output var/planning/other
```

- The options change one run only. Rates, prices, costs, weekly texts and sources are in `planning/assumptions.json`; edit it or pass a copy. No Python change is needed.
- `launch_plan.html`, `launch_plan.pdf` and `assumptions_audit.json` in `var/planning/` are always replaced together. The audit lists every value with its kind (measured, benchmark, price, hypothesis) and source.
- Budget and target are independent. A higher target does not raise the forecast; it raises the volumes and the spend needed for the target. A red volume is above what the settings say is available. "Not possible" means the target cannot be reached in time, even with every channel at its limit.
- Ads count only on the days left after preparation, 23 of 30 in the default plan. The page also shows how many introductions would be needed to reach the target without more ads.
- What was measured in one city is stored under that city in `markets`. Another city starts with unknown numbers.
- The PDF needs the installed Chrome, which gets no network access. `--no-pdf` skips it, `--browser` names another one. The command refuses to write a second page.
- If the research database has a scoring run for the city, the companies it calls qualified are shown as "Qualified so far". Otherwise the count noted with the market is used.

## Checks

```sh
uv lock --check
uv run --offline python manage.py check
uv run --offline python manage.py makemigrations --check --dry-run
uv run --offline pytest -q
uv run --offline pytest --cov=crm --cov=outreach --cov=inbound --cov=discovery --cov=creative --cov=planning --cov=engines --cov=core --cov=integrations --cov-report=term-missing
uv run --offline ruff check .
uv run --offline ruff format --check .
```

`uv run --offline pytest -m live_ai tests/live` checks real speech and the real model. It needs macOS, the speech tools and the running model, takes about one minute and saves its results in `var/voice_evidence/`. Run `prepare_voice` first. Set `VOICE_EVIDENCE` to another folder to keep earlier results. `uv run --offline --with playwright==1.66.1 pytest -m e2e` tests the public page, the call page and the launch plan in the installed Chrome. Run `tests/e2e/test_public_site.py` alone, because it starts a real server.

## Acceptance cases

| Case | Test |
|---|---|
| A01, A02, A03 | `tests/unit/test_scoring.py::test_acceptance_size` |
| A04 | `tests/unit/test_scoring.py::test_acceptance_a04_group_canteen_is_no_lunch_gap` and `tests/regression/test_qualification_and_import_integrity.py::test_acceptance_a04_group_canteen_evidence_changes_nothing` |
| A05 | `tests/unit/test_scoring.py::test_acceptance_a05_confirmed_dissatisfaction` |
| A06 | `tests/unit/test_scoring.py::test_acceptance_a06_simulated_interest_never_qualifies` |
| A07 | `tests/unit/test_scoring.py::test_acceptance_a07_approval_does_not_enable_live_mode` |
| A08, A21, A22 | `tests/unit/test_calculator.py::test_acceptance_…` |
| A09 | `tests/integration/test_business_case.py::test_acceptance_a09_…` |
| A10, A23 | `tests/integration/test_inbound_form.py::test_acceptance_a10_…` and `::test_acceptance_a23_…` |
| A14 | `tests/integration/test_drafts.py::test_acceptance_a14_edit_clears_approval` |
| E1 to E6 | `tests/unit/test_extract.py::test_extraction_cases` |
| A11, A16, A17 | `tests/integration/test_voice_calls.py::test_acceptance_a11_…`, `::test_acceptance_a16_…` and `::test_acceptance_a17_…` |
| A12 | `tests/regression/test_adaptability.py::test_acceptance_a12_new_city_reuses_nothing` |
| A13 | `tests/integration/test_imports.py::test_acceptance_a13_repeat_import_is_safe` |
| A15 | `tests/unit/test_scoring.py::test_acceptance_a15_signal_grants_no_permission` |
| A18, A19 | `tests/unit/test_scoring.py::test_acceptance_signal_types_count_once` |
| A20 | `tests/unit/test_scoring.py::test_acceptance_a20_full_score_is_still_not_qualified` |

## Personal data

The database, secret key and exports live in `var/`, which is private to your user account and ignored by Git. To erase a person, open the employer under Leads, then "Contacts on file" and "Erase this person". Then check the drafts for the name, remove them from the research CSV (otherwise the next import restores them) and delete old exports. Before an update changes the tables, `./dev` saves a copy of the database in `var/backups/` and keeps the newest two. Delete these too. Do not type names into evidence values: run history copies the values and links (not the excerpts) and cannot be edited. The website cache in `var/cache/` can hold names for up to 24 hours, or until the next audit. Delete that folder to clear it at once.

## Type check

```sh
uv run --offline pyright --pythonpath .venv/bin/python config crm discovery inbound outreach creative planning engines core
uv run --offline pyright --pythonpath ../local/.venv/bin/python outreach/speech_worker.py
```

The first command still reports known errors: most come from the Django type stubs, and three from the speech worker's imports, which only exist in the speech environment. The second command checks that file. A change should add none.
