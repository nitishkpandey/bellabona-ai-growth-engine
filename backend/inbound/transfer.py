"""Carries leads from the hosted page to the private CRM, and into a spreadsheet."""

import json
from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.dateparse import parse_datetime

from engines.inbound_engine.lead_capture import (
    KeyReused,
    current_leads,
    expiry,
    keep_days,
    save_submission,
)

from .models import Lead

FIELDS = ("submission_key", "name", "company", "email", "headcount", "creative_id")


class TransferProblem(Exception):
    """A line that is not a lead. The message never repeats its content."""


def _rows() -> list[dict]:
    return [
        {**{name: getattr(lead, name) for name in FIELDS}, "created_at": lead.created_at}
        for lead in current_leads().order_by("created_at", "pk")
    ]


def leads_as_lines() -> str:
    """One JSON object per lead, exactly as stored. The last line proves that none is missing."""
    rows = [{**row, "keep_days": keep_days()} for row in _rows()]
    rows.append({"leads": len(rows)})
    return "".join(json.dumps(row, default=lambda t: t.isoformat()) + "\n" for row in rows)


def leads_as_csv() -> str:
    """For people. Text that a spreadsheet would calculate is defused, so never import this."""
    # Loaded only here, because the hosted page must not load the lead engine.
    from engines.lead_engine.export import rows_to_csv

    return rows_to_csv([{**row, "created_at": row["created_at"].isoformat()} for row in _rows()])


class _WithoutPromise(ValueError):
    """A line as the website wrote it before it named how long it keeps a request."""


def _read(line: str) -> tuple[dict, datetime, int]:
    row = json.loads(line)
    if isinstance(row, dict) and set(row) == {*FIELDS, "created_at"}:
        raise _WithoutPromise
    if not isinstance(row, dict) or set(row) != {*FIELDS, "created_at", "keep_days"}:
        raise ValueError
    promised = row.pop("keep_days")
    if type(promised) is not int:
        raise ValueError
    created_at = parse_datetime(row.pop("created_at"))
    if created_at is None or created_at.tzinfo is None or type(row["headcount"]) is not int:
        raise ValueError
    return row, created_at, promised


def deletion_note(submission_key: str) -> str:
    """Written into the log when staff delete a request, so that it is not collected again."""
    return f"Deleted request {submission_key}"


@transaction.atomic
def import_lines(lines) -> dict:
    """Add new leads with one task each. Leads already here are kept as they are."""
    from django.contrib.admin.models import DELETION, LogEntry  # The public site has no admin.

    *lines, last = [line for line in lines if line.strip()] or [""]
    if last.strip() != json.dumps({"leads": len(lines)}):
        raise TransferProblem("The transfer is empty or cut off. Nothing imported.")
    counts = {"new": 0, "known": 0, "edited here": 0}
    for number, line in enumerate(lines, start=1):
        try:
            row, created_at, promised = _read(line)
            if keep_days() > promised:
                raise TransferProblem(
                    f"The website promises to delete requests after {promised} days, but here they "
                    f"would stay for {keep_days()}. Nothing imported. Start this with "
                    f"LEAD_KEEP_DAYS={promised}, and the app too."
                )
            if created_at < expiry(keep_days()):
                counts["expired"] = counts.get("expired", 0) + 1
                continue
            note = deletion_note(row["submission_key"])
            if LogEntry.objects.filter(action_flag=DELETION, change_message=note).exists():
                counts["deleted here"] = counts.get("deleted here", 0) + 1
                continue
            known = Lead.objects.filter(submission_key=row["submission_key"]).exists()
            lead = save_submission(row)
        except KeyReused:
            counts["edited here"] += 1
        except (ValueError, TypeError, ValidationError) as error:
            if number == 1 and isinstance(error, _WithoutPromise):  # Later it is a damaged line.
                raise TransferProblem(
                    "The website runs an older version that does not say how long it keeps "
                    "requests. Nothing imported. Publish the current version there, then collect "
                    "them again."
                ) from None
            raise TransferProblem(f"Line {number} is not a valid lead. Nothing imported.") from None
        else:
            counts["known" if known else "new"] += 1
            if not known:
                Lead.objects.filter(pk=lead.pk).update(created_at=created_at)
    return counts
