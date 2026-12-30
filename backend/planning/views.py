"""Staff pages of the overview. The admin wraps them with its login."""

from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import BadRequest, ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_POST

from crm.models import Campaign

from . import report
from .economics import PlanProblem
from .navigation import overview_url
from .overview import CAMPAIGN_TABLES, REFRESH
from .refresh import refresh


@require_POST
@permission_required(REFRESH, raise_exception=True)
def refresh_campaign(request: HttpRequest, pk: int) -> HttpResponse:
    campaign = get_object_or_404(Campaign, pk=pk)
    # The page gives each action a number of its own. A double click sends the same one twice.
    number = request.POST.get("request")
    try:
        run_id = UUID(number) if number else None
    except ValueError as error:
        raise BadRequest("The number of this request is not valid.") from error
    try:
        done = refresh(campaign, run_id)
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
        return redirect(overview_url(pk))
    target = f"{done.run.settings['city']}, {done.run.settings['persona']}"
    if done.repeated:
        messages.info(request, f"The run for {target} was already made. Nothing was added.")
        return redirect(overview_url(pk))
    messages.info(request, f"New run for {target}, from research on file.")
    if done.batch:
        batch = done.batch
        messages.success(
            request,
            f"Employers with drafts: {len(batch.sequences)}. "
            f"Messages: {len(batch.drafts)}, of which {batch.new_drafts} are new. "
            "Nothing was sent.",
        )
        if batch.to_role:
            messages.info(
                request,
                f"No {batch.persona} is known yet at {batch.to_role} of these employers. "
                "Find the person first.",
            )
        if batch.incomplete or batch.excluded:
            messages.info(
                request,
                f"Without drafts because facts are missing: {batch.incomplete}. "
                f"Excluded, for example because the office is closed: {batch.excluded}.",
            )
        if batch.problems:
            messages.warning(
                request,
                f"Also ready, but a needed fact has no matching source: {len(batch.problems)}.",
            )
    else:
        messages.warning(request, f"No drafts. {done.problem}")
    return redirect(overview_url(pk))


@require_GET
@permission_required(CAMPAIGN_TABLES, raise_exception=True)
def launch_plan(request: HttpRequest, pk: int) -> HttpResponse:
    """The same page as build_launch_plan, for this campaign's city. A forecast, not a result."""
    campaign = get_object_or_404(Campaign, pk=pk)
    try:
        page, _ = report.build(
            report.read_json(report.ASSUMPTIONS),
            campaign.as_settings(),
            report.qualified_so_far(campaign.city),
        )
    except PlanProblem as problem:
        messages.error(request, str(problem))
        return redirect(overview_url(pk))
    nav = render_to_string("planning/worknav_only.html", request=request)
    return HttpResponse(report.render({**page, "nav": nav}))
