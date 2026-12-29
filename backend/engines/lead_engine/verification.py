"""Turn stored records into verified facts, and score them into a frozen run."""

import datetime as dt
import hashlib
import json
import logging
from collections.abc import Iterable
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from crm.coverage import coverage_warning, same_place
from crm.examples import without_examples
from crm.models import Campaign, CampaignRun, Contact, DataClass, Evidence, ScoreResult, Site
from crm.safety import SIMULATION
from engines.lead_engine.signals import signal_age_limits, why_not_fresh

from .scoring import SiteFacts, rank_key, score_site
from .signals import closing_day, is_over, why_not_current

logger = logging.getLogger(__name__)
VERIFIED = Evidence.Confidence.VERIFIED


def is_verified_buyer(contact: Contact, persona: str) -> bool:
    return contact.lunch_authority == Contact.Authority.CONFIRMED and same_place(
        contact.persona, persona
    )


def _as_text(value):
    if value is None or value == Site.Canteen.UNKNOWN:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _signal_types(evidence: list[Evidence], settings: dict, today: dt.date) -> tuple[list, list]:
    """The verified local signals that are current, and why the others are not."""
    current, stale = [], []
    try:
        limits = signal_age_limits(settings)
    except ValidationError:
        limits = {}  # Without a usable limit no signal earns points. Drafting refuses to start.
    rows = [
        (e, why_not_current(e.value, e.excerpt, today))
        for e in evidence
        if e.field == Evidence.Field.SIGNAL
        and e.confidence == VERIFIED
        and e.scope in (Evidence.Scope.SITE, Evidence.Scope.CITY)
    ]
    cancelled = {e.value for e, reason in rows if reason == "cancelled"}
    for e, reason in rows:
        if not reason and e.value in cancelled:
            reason = "cancelled"
        reason = reason or why_not_fresh(e.value, e.event_date, e.checked_on, today, limits)
        if reason:
            stale.append(f"{e.value} ({reason})")
        else:
            current.append(e.value)
    return current, stale


def build_facts(site: Site, settings: dict, today: dt.date | None = None) -> SiteFacts:
    evidence = list(site.evidence.all())
    conflicts, notes = [], {}

    def site_values(field):
        return {e.value for e in evidence if e.field == field and e.scope == Evidence.Scope.SITE}

    def backed(field, value, factor):
        """Return the value only if verified evidence for this exact site agrees with it."""
        rows = [e for e in evidence if e.field == field and e.scope == Evidence.Scope.SITE]
        claimed = _as_text(value)
        if len({e.value for e in rows} | ({claimed} - {None})) > 1:
            conflicts.append(field)
            return None
        if claimed is None:
            if rows:
                notes[factor] = f"Evidence for {field} is on file but not accepted on the site yet"
            return None
        if not any(e.confidence == VERIFIED for e in rows):
            notes[factor] = f"{field} is recorded as {claimed} without verified evidence"
            return None
        return value

    site_staff = backed("site_staff", site.site_staff, "local_size")
    if site.canteen == Site.Canteen.REPORTED:
        canteen = site.canteen
        if "no" in site_values("canteen"):
            conflicts.append("canteen")
    else:
        canteen = backed("canteen", site.canteen, "lunch_gap") or Site.Canteen.UNKNOWN
        if site.canteen == Site.Canteen.YES and "canteen" not in conflicts:
            canteen = (
                Site.Canteen.YES
            )  # Unproven, but caution costs points rather than earning them.
    dissatisfied = backed("lunch_dissatisfaction", site.lunch_dissatisfied, "lunch_gap")
    attendance = backed("attendance", site.attendance_confirmed, "attendance")
    delivery = backed("delivery", site.delivery_confirmed, "delivery")

    def verified_yes(field):
        return any(
            e.field == field
            and e.value == "yes"
            and e.confidence == VERIFIED
            and e.scope == Evidence.Scope.SITE
            for e in evidence
        )

    closings = [
        closing_day(str(e.event_date or e.date_as_published))
        for e in evidence
        if e.field == "closed" and e.scope == Evidence.Scope.SITE and e.value == "yes"
    ]
    if None in closings or (closings and len(site_values("closed")) > 1):
        conflicts.append("closed")

    if len(site_values("genuine_interest")) > 1:
        conflicts.append("genuine_interest")

    current_signals, stale = _signal_types(evidence, settings, today or timezone.localdate())
    if stale:
        notes["signals"] = f"Verified signals on file are not current: {', '.join(sorted(stale))}"

    contacts = list(site.company.contacts.all())
    confirmed = [c for c in contacts if c.lunch_authority == Contact.Authority.CONFIRMED]
    verified_buyer = any(is_verified_buyer(c, settings["persona"]) for c in contacts)
    if confirmed and not verified_buyer:
        known = ", ".join(sorted({c.persona or "no persona recorded" for c in confirmed}))
        notes["buyer"] = f"Verified contact is for {known}; campaign targets {settings['persona']}"

    return SiteFacts(
        site_id=site.site_id,
        is_research=site.data_class == DataClass.RESEARCH,
        agency_listing=site.agency_listing,
        industry=site.company.industry,
        site_staff=site_staff,
        canteen=canteen,
        lunch_dissatisfied=dissatisfied,
        attendance_confirmed=attendance,
        signal_types=tuple(current_signals),
        verified_buyer=verified_buyer,
        delivery_confirmed=delivery,
        genuine_interest=verified_yes("genuine_interest"),
        simulated_interest=verified_yes("simulated_interest"),
        # Unproven, but caution costs a lead and earns none.
        closed="closed" not in conflicts
        and bool(closings)
        and is_over(min(filter(None, closings), default=""), today or timezone.localdate()),
        conflicts=tuple(conflicts),
        notes=notes,
    )


def _evidence_snapshot(site: Site) -> list[dict]:
    """Excerpts stay on the live record: they may name people, and a run can never be erased."""
    return [
        {
            "field": e.field,
            "value": e.value,
            "scope": e.scope,
            "confidence": e.confidence,
            "source_url": e.source_url,
            "checked_on": str(e.checked_on),
            "event_date": str(e.event_date) if e.event_date else None,
        }
        for e in site.evidence.all()
    ]


@transaction.atomic
def run_campaign(
    campaign: Campaign, data_class: str, also: Iterable[int] = (), run_id: UUID | None = None
) -> CampaignRun:
    """Score one class of records with the saved settings and freeze the outcome.

    `also` names sites researched for a neighbouring city that this campaign found as well.
    `run_id` is the number the new run gets. A number can only be used once.
    """
    if campaign.mode != SIMULATION:
        raise ValidationError("Only simulation mode exists.")
    if data_class not in DataClass.values:
        raise ValidationError(f"Unknown data class: {data_class}")
    campaign = Campaign.objects.get(pk=campaign.pk)
    campaign.full_clean()
    settings = {**campaign.as_settings(), "source_region": campaign.source_region}

    warning = coverage_warning(campaign)
    sites = []
    if not warning:
        records = without_examples(Site.objects.filter(data_class=data_class), "site_id")
        records = records.select_related("company").prefetch_related(
            "evidence", "company__contacts"
        )
        extra = set(also)
        sites = [s for s in records if same_place(s.search_city, campaign.city) or s.pk in extra]
        if not sites:
            warning = f"No {data_class} records are on file for {campaign.city}."

    run = CampaignRun.objects.create(
        **({"id": run_id} if run_id else {}),
        campaign=campaign,
        campaign_version=campaign.version,
        data_class=data_class,
        settings=settings,
        settings_hash=hashlib.sha256(
            json.dumps(settings, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest(),
        coverage_warning=warning,
        notes=[f"The {campaign.radius_km} km radius was not checked: sites have no coordinates."],
    )
    scored = []
    for site in sites:
        facts = build_facts(site, settings)
        scored.append((score_site(facts, settings), facts, site))
    scored.sort(key=lambda item: rank_key(item[0]))
    ScoreResult.objects.bulk_create(
        ScoreResult(
            run=run,
            site=site,
            rank=rank,
            site_ref=site.site_id,
            company_name=site.company.name,
            industry=site.company.industry,
            city=site.city,
            address=site.address,
            site_staff=facts.site_staff,
            canteen=facts.canteen,
            size=score.size,
            eligibility=score.eligibility,
            eligibility_reasons=score.eligibility_reasons,
            score=Decimal(str(score.score)),
            factors=score.factors,
            evidence=_evidence_snapshot(site),
            low_priority=score.low_priority,
            qualified=score.qualified,
        )
        for rank, (score, facts, site) in enumerate(scored, start=1)
    )
    logger.info("Run %s: scored %d %s sites", run.pk, len(scored), data_class)
    return run
