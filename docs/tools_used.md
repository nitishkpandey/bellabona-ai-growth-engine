# Tools: used, prepared and only proposed

"Used" means that it runs in this project today. Nothing here sends, calls or publishes. No paid service is connected.

## Used

| Build | Tool | What for |
|---|---|---|
| All | Python, Django, SQLite | CRM, staff pages, scoring, saved runs |
| All | React, TypeScript, Vite | Dashboard, the first page after signing in |
| All | Claude Code, Codex | Writing the code, and independent reviews. The skills used are in the [README](../README.md#ai-tools-and-skills-used-to-build-it) |
| Lead engine | OpenStreetMap extract from Geofabrik, osmium | Finding workplaces in a city |
| Lead engine | Own website reader (`integrations/scraping/`) | Public company pages, robots.txt first |
| Outreach | Fixed German templates, with an English version for reading | Three emails and three LinkedIn messages per employer |
| Voice agent | Whisper | Understanding speech in German and English |
| Voice agent | Qwen3 4B on Ollama | Sorting what a person meant. It writes no replies |
| Voice agent | Piper (German), the voice built into macOS (English) | Speaking |
| Creative engine | Pillow, FFmpeg, Figtree and Caveat fonts | Pictures, carousels and videos |
| Creative engine | Written templates and rules | Texts, layout and the quality check |
| Creative engine | Qwen3 4B on Ollama, optional | Suggesting new opening lines for the next batch. Rules check them, and a person releases each ad |
| Inbound | Django page, plain CSS | Lunch cost calculator, request form and follow-up task |
| Checks | GitHub Actions | Offline tests and code checks after each push |
| Checks | pytest, Playwright with Chrome, Ruff, Pyright | Tests and code quality |

The speech tools and the language model run on one computer. No statement leaves it.

## Simulated or replaced by something free

| Step | Here | With a budget |
|---|---|---|
| Phone call | A call page in the browser. A colleague plays the prospect | A telephony provider, after legal review |
| Booking a tasting | A record marked "simulated" in the CRM | A calendar service |
| Sending email and LinkedIn messages | A person approves a draft. Then nothing happens | An email service and manual LinkedIn messages |
| Ad results | Invented numbers, marked as simulated | Exports from the ad accounts |
| Company data | Public pages and hand-checked sources | A licensed company database |

## Prepared, not running

- **Render** for hosting the calculator. Configuration and steps are in [backend/deploy](../backend/deploy/README.md). It is not published yet.

## Only proposed

- **Google Search, Meta and LinkedIn ads**, printed letters, customer introductions and human calls. They are in the launch plan with their assumptions. None is set up, and no money was spent.

## Known limits

- The voice agent was tested with synthetic voices and the real local models. A real person at a microphone is still to be tested.
- English calls need macOS, because they use its built-in voice.
- No researched company is a qualified lead yet. That needs a confirmed fit, a verified buyer and real interest.
- The automatic text check misses many false claims. A person must read every ad before its release.
- The forecast expects 6 qualified leads in 30 days, not the target of 20.
