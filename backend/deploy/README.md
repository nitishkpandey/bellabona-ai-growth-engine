# Hosting the business case page

Status: online since 30 December 2026 at <https://office-lunch-production.up.railway.app>, on Railway's 30-day trial. For invented test data only, until step 9 below is done.

```text
 Visitor ──HTTPS──> Hosting provider ──> gunicorn, one process ──> SQLite file on a disk
                                         config.public_settings     leads, tasks, campaign
                                         page, report, health        │
                                                                     │ export_leads, over SSH,
                                                                     │ started from your computer
                                                                     v
 Private CRM on your computer <── import_leads ── the one place where leads are worked on
 (admin, research, drafts, voice, creatives: never hosted)
```

The hosted database is an inbox. It creates each lead with its one task, and deletes both after `PUBLIC_KEEP_DAYS`. The hosted site has no admin, no login and no address that shows a lead.

## Choice of provider

Official pages read on 28 and 30 December 2026. Prices exclude tax.

| | Render | Railway | PythonAnywhere EU |
|---|---|---|---|
| Smallest always-on setup | $7 service + $0.25 for a 1 GB disk = **$7.25 a month** | $5 a month including $5 of usage | €10 a month |
| Free tier | Sleeps after 15 minutes, about a minute to wake, loses local files, no SSH. Free Postgres expires after 30 days | $5 of usage a month, sleeps after 5 to 10 minutes, 0.5 GB volume | One limited web app |
| Persistent storage | Disk with daily snapshots, kept 7 days | Volume. Backup schedule must be switched on | 5 GB |
| EU region | Frankfurt | Amsterdam | EU site |
| Payment card | Needed | Not needed | Not stated |
| Fits our setup | `uv.lock`, health check, SSH, settings as a file | `Dockerfile`, health check, SSH | Own server setup, no health check |

**Railway**, because it is free without a payment card and keeps the database file. A new account starts with a 30-day trial that does not sleep and lets you choose Amsterdam. **The trial does not continue by itself:** after 30 days, or when its $5 is used up, the page stops, and 30 days later Railway deletes the volume. Before day 30 collect the leads, choose Free on the Plans page and deploy again. On Free the page sleeps after 5 to 10 minutes without visitors. The first page view or request after that takes longer or may have to be repeated, which never saves it twice. While it sleeps or is stopped it also deletes nothing, so on Free open it once a day or use a paid plan. For a permanent page Render is the better choice: fixed price, daily snapshots, Frankfurt.

- **SQLite, not Postgres:** one small process writes a few rows. The CRM's history protection uses SQLite triggers, so Postgres would need new migrations. Postgres would cost at least $6 a month more.
- **One small Dockerfile**, because the page also needs `campaigns/` beside `backend/`. Railway would otherwise take the repository for a Node project. It installs the same locked packages as on your computer.
- A disk allows one instance, and each deploy interrupts the page briefly.

Sources: [Render pricing](https://render.com/pricing), [free tier](https://render.com/docs/free), [disks](https://render.com/docs/disks), [regions](https://render.com/docs/regions), [SSH](https://render.com/docs/ssh), [logs](https://render.com/docs/logging), [Railway plans](https://docs.railway.com/pricing/plans), [free plan](https://docs.railway.com/pricing/free-plan), [backups](https://docs.railway.com/volumes/backups), [headers](https://docs.railway.com/networking/public-networking/specs-and-limits), [PythonAnywhere EU](https://eu.pythonanywhere.com/pricing/)

## Settings

All but `FORM_CAMPAIGN` are required. Without them the site does not start and names what is missing. See `env.example`.

| Variable | Meaning |
|---|---|
| `BACKEND_SECRET_KEY` | At least 50 random characters. Only for this site |
| `BACKEND_ALLOWED_HOSTS` | Host names without `https://` |
| `BACKEND_DB` | Full path on the disk. Its folder must exist |
| `BACKEND_VISITOR_HEADER` | Header in which the provider sends the visitor's address |
| `PUBLIC_OPERATOR`, `PUBLIC_CONTACT`, `PUBLIC_PROVIDER` | Shown in the privacy notice |
| `PUBLIC_KEEP_DAYS` | Requests are deleted after this many days. The CRM keeps them for `LEAD_KEEP_DAYS`, 14 by default. `import_leads` refuses if that is longer |
| `FORM_CAMPAIGN` | Optional. The campaign version whose city and button the page shows, if the database has several. Otherwise the page names no city and the log says why |

`PUBLIC_PROVIDER` must name the company, its country and what the transfer rests on. Railway lists the EU-US Data Privacy Framework in its [trust center](https://trust.railway.com). Its [data processing agreement](https://railway.com/legal/dpa) only counts once it is signed, so sign it before real people use the page. For Render: `Render Services, Inc., USA (server in Frankfurt; EU-US Data Privacy Framework or EU standard contractual clauses)`, see its [agreement](https://render.com/dpa). The notice names a legal basis and the visitor's rights. It is a draft: have it checked before the link is shared.

The provider must end HTTPS, say so in `X-Forwarded-Proto`, and put the visitor's address in a header that visitors cannot set themselves. [Railway sends `X-Real-IP`](https://docs.railway.com/networking/public-networking/specs-and-limits), Render's public route `CF-Connecting-IP`. The counter per visitor is in memory and starts again at a restart. If the header is missing, all visitors share one limit and the log says so.

## Try it locally

```sh
export BACKEND_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')"
export BACKEND_ALLOWED_HOSTS=127.0.0.1 BACKEND_DB="$PWD/var/public-test.sqlite3"
export BACKEND_VISITOR_HEADER=X-Visitor PUBLIC_OPERATOR=Test PUBLIC_CONTACT=Test
export PUBLIC_PROVIDER="this computer" PUBLIC_KEEP_DAYS=1 PORT=8002 BIND_ADDRESS=127.0.0.1
./deploy/start.sh
curl http://127.0.0.1:8002/health/   # any other page redirects to HTTPS
```

`uv run --offline --with playwright==1.66.1 pytest -m e2e tests/e2e/test_public_site.py` does the same with HTTPS and a browser.

## Publish on Railway, after approval

1. Push the reviewed commit to the private GitHub repository. `var/`, databases, exports, `.env*`, recordings and models are ignored by Git, and the `.dockerignore` keeps them out of the image as well.
2. In Railway choose New Project, Deploy from GitHub repo, and select the repository. Give Railway access to this one only. It finds the `Dockerfile`. The first deploy fails, because the settings are still missing.
3. In the service open Settings. Under Scale, Regions choose **EU West (Amsterdam)** before adding the volume. Under Networking generate a domain with port `8080`. Under Deploy set the healthcheck path `/health/`. Under Source switch off automatic deploys, because each deploy interrupts the page briefly.
4. On the project canvas press Cmd+K, choose Volume, select the service and enter the mount path `/data`.
5. Under Variables open the Raw Editor and paste this with your own contact address. Add `BACKEND_SECRET_KEY` as a separate variable, made with the command in `env.example`, and choose Seal in its menu. Never reuse the key of your own computer. Railway puts in the domain itself. Its health check calls with the second host name.

   ```text
   PORT=8080
   RAILWAY_DEPLOYMENT_DRAINING_SECONDS=35
   BACKEND_ALLOWED_HOSTS=${{RAILWAY_PUBLIC_DOMAIN}},healthcheck.railway.app
   BACKEND_DB=/data/leads.sqlite3
   BACKEND_VISITOR_HEADER=X-Real-IP
   PUBLIC_OPERATOR=Nitish Kumar Pandey
   PUBLIC_CONTACT=
   PUBLIC_PROVIDER=Railway Corporation, USA (server in Amsterdam; EU-US Data Privacy Framework or EU standard contractual clauses)
   PUBLIC_KEEP_DAYS=14
   ```

6. Deploy. The start script checks the settings, migrates the database, loads the campaign and then takes requests. If a setting is wrong, the log names it.
7. Open the address signed out, on a computer and a phone. Send one invented request. Open `/admin/`, which must say Not Found.
8. Check the visitor limit with invented details. Ten new requests from one connection are accepted within an hour, counting the one in step 7. The next one returns 429. Another network must still be able to send one. Send a request with a made-up `X-Real-IP` header too: it must still count for the same visitor. If one of these fails, take the page down.
9. Before real people use the page: sign the data processing agreement, have the notice checked, and use a paid plan that never sleeps, so that requests are deleted on time. Leave volume backups off, because they would keep deleted requests longer.

**On Render instead**, for a fixed price and a payment card: choose New, Blueprint, and select the repository. It reads `render.yaml` and asks for the settings. Use `BACKEND_VISITOR_HEADER=CF-Connecting-IP`. **On another server:** `UV_PROJECT_ENVIRONMENT=.venv uv sync --frozen --only-group public`, then `./deploy/start.sh`.

## Collect leads into the private CRM

From `backend/` on your computer, with the [Railway CLI](https://docs.railway.com/cli) signed in and linked to the project. Once before, make a key only for this and register it: `ssh-keygen -t ed25519 -f ~/.ssh/railway-office-lunch`, then `railway ssh keys add --key ~/.ssh/railway-office-lunch.pub`. Replace `office-lunch` with the name of your service, and open the page first if it may be asleep:

```sh
railway ssh --service office-lunch -i ~/.ssh/railway-office-lunch -- \
  "cd /app/backend && .venv/bin/python manage.py export_leads --settings config.public_settings" < /dev/null \
  | uv run --offline python manage.py import_leads
```

It can be repeated. Leads already in the CRM keep their edits and task status. Collect more often than `PUBLIC_KEEP_DAYS`. Nothing is written to a file on the way. An empty or cut-off transfer stops with an error. The first connection asks whether you trust the server, because Railway publishes no fingerprint. If the key changes later, stop and find out why. On Render the same command runs over the SSH address in the Connect menu, in `/opt/render/project/src/backend`.

For a spreadsheet: `uv run --offline python manage.py export_leads --csv > var/leads.csv`. Run this in the CRM, not on the server. Cells that a spreadsheet would calculate get an apostrophe.

**Delete one person:** delete the request under Inbound. A later collection does not bring it back. It is still on the server until you run the command above there with `remove_lead KEY` instead of `export_leads`. The key is in the export beside the email address. Also delete old spreadsheets.

## Backup and rollback

- Collect the leads before every deploy. That is the backup that does not depend on the provider.
- **A deploy fails:** the page is down until it is fixed. With a disk, the host stops the old version before it starts the new one. The log names the setting or command that failed.
- **Code went wrong:** choose Rollback on the earlier deploy. The database stays as the newer version left it, so a migration must always work with the previous code too.
- **Database went wrong:** the collected leads are the way back. Move the file `BACKEND_DB` and its `-wal` and `-shm` files aside, on Railway with `railway volume files rename`, restart, and the start script creates an empty inbox.
- **Take the page down:** remove the deployment. That also stops the automatic deletion, so collect the leads first and delete the service with its volume soon after. Railway deletes a volume for good within 48 hours.

## Reviewed warnings

`manage.py check --deploy` reports W005 and W021. Both would extend HTTPS rules to every subdomain and to browser lists, which is only right for a domain of our own.
