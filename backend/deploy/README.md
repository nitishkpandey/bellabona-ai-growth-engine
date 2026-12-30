# Hosting the business case page

Status: prepared and tested on a local computer only. Nothing is hosted yet. Publishing and paying need Nitish's approval.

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

Official pages read on 28 December 2026. Prices exclude tax.

| | Render | Railway | PythonAnywhere EU |
|---|---|---|---|
| Smallest always-on setup | $7 service + $0.25 for a 1 GB disk = **$7.25 a month** | $5 a month including $5 of usage | €10 a month |
| Free tier | Sleeps after 15 minutes, about a minute to wake, loses local files, no SSH. Free Postgres expires after 30 days | $5 of usage a month, sleeps after 5 to 10 minutes, 0.5 GB volume | One limited web app |
| Persistent storage | Disk with daily snapshots, kept 7 days | Volume. Backup schedule must be switched on | 5 GB |
| EU region | Frankfurt | Amsterdam | EU site |
| Fits our setup | `uv.lock`, health check, SSH, settings as a file | Similar | Own server setup, no health check |

**Render**, because of the fixed price, snapshots without setup, Frankfurt, and HTTP request logs being a feature of its larger plans only. Railway is the cheaper fallback, with `BACKEND_VISITOR_HEADER=X-Real-IP`.

- **SQLite, not Postgres:** one small process writes a few rows. The CRM's history protection uses SQLite triggers, so Postgres would need new migrations. Postgres would cost at least $6 a month more.
- **No Docker:** the provider installs Python and the locked packages itself. An image would add a second thing to maintain and patch.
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

For Render, `PUBLIC_PROVIDER` must name a company in the USA: `Render Services, Inc., USA (server in Frankfurt; EU-US Data Privacy Framework or EU standard contractual clauses)`. Its [data processing agreement](https://render.com/dpa) relies on the EU-US Data Privacy Framework or else on the EU standard contractual clauses. The notice names a legal basis and the visitor's rights. It is a draft: have it checked before the link is shared.

The provider must terminate HTTPS and set the original protocol header. For Render's public Cloudflare route, use `BACKEND_VISITOR_HEADER=CF-Connecting-IP`. [Render explains the public and private routes](https://render.com/articles/host-pocketbase-on-render). Cloudflare supplies the visitor address and can reject a client-supplied value before Django sees it. Private-network requests bypass this protection. Use a dedicated demo environment with no untrusted private callers. If the route changes, verify the proxy again before sharing the URL. The per-visitor counter is in memory and resets at restart. A missing header can group visitors behind one proxy.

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

## Publish, after approval

1. Push the reviewed commit to a private GitHub repository. `var/`, databases, exports, `.env*`, recordings and models are ignored by Git, and Render only receives what is in Git. Check with `git ls-files`.
2. In Render choose New, Blueprint, and select the repository. It reads `render.yaml`. Confirm the price shown.
3. Fill in the settings Render asks for. The host name is shown once the service exists. If it differs from your entry, the health check fails and the log says `Invalid HTTP_HOST header`. Correct `BACKEND_ALLOWED_HOSTS` and deploy again.
4. Wait for the health check. The start script checks the settings, migrates the database, loads the campaign and then takes requests.
5. Open the address signed out, on a computer and a phone. Send one invented request. Open `/admin/`, which must say Not Found.
6. Check the visitor limit using synthetic details and a fresh counter. Include the request in step 5 in the total. Ten distinct new requests from the same connection should be accepted within the hour and the next should return 429. A retry of an accepted request should still succeed. A different network should still be able to submit. Stop and review the proxy configuration if visitors share a quota unexpectedly or a missing visitor address is logged. Check that the normal public route is through Cloudflare.
7. Add your public SSH key to Render and collect the leads as below.

Without Render: `UV_PROJECT_ENVIRONMENT=.venv uv sync --frozen --only-group public`, then `./deploy/start.sh`.

## Collect leads into the private CRM

From `backend/` on your computer. The SSH address is on the service's Connect menu:

```sh
ssh SERVICE@ssh.frankfurt.render.com \
  'cd /opt/render/project/src/backend && .venv/bin/python manage.py export_leads --settings config.public_settings' \
  | uv run --offline python manage.py import_leads
```

It can be repeated. Leads already in the CRM keep their edits and task status. Collect more often than `PUBLIC_KEEP_DAYS`. Render does not document whether its settings exist in such an SSH command. If it stops with "cannot start", open a normal SSH session and test there first. Nothing is written to a file on the way. An empty or cut-off transfer stops with an error.

For a spreadsheet: `uv run --offline python manage.py export_leads --csv > var/leads.csv`. Run this in the CRM, not on the server. Cells that a spreadsheet would calculate get an apostrophe.

**Delete one person:** delete the request under Inbound. A later collection does not bring it back. It is still on the server until you run the command above there with `remove_lead KEY` instead of `export_leads`. The key is in the export beside the email address. Also delete old spreadsheets.

## Backup and rollback

- Collect the leads before every deploy. That is the backup that does not depend on the provider.
- **A deploy fails:** the page is down until it is fixed. With a disk, Render stops the old version before it starts the new one. The log names the setting or command that failed.
- **Code went wrong:** choose Rollback on the earlier deploy in Render. The database stays as the newer version left it, so a migration must always work with the previous code too.
- **Database went wrong:** the collected leads are the way back. Over SSH move the file `BACKEND_DB` and its `-wal` and `-shm` files aside, restart, and the start script creates an empty inbox. Render advises against restoring databases from disk snapshots, so they are only the last resort. A snapshot also brings back people who were deleted.
- **Take the page down:** suspend the service. That also stops the automatic deletion, so collect the leads first and delete the service with its disk soon after.

## Reviewed warnings

`manage.py check --deploy` reports W005 and W021. Both would extend HTTPS rules to every subdomain and to browser lists, which is only right for a domain of our own.
