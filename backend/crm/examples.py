"""Invented employers and real ones in one database.

New databases start empty. Older ones began with invented employers, and the tests still use some.
They count only while there is no real research. After that they stay on file with their runs,
drafts and reviews, but no new run, number or list of drafts takes them in.
"""

from django.db.models import Model, QuerySet

from discovery.models import Candidate

from .models import DataClass, Site
from .safety import EXAMPLE


def has_real_research() -> bool:
    places = Candidate.objects.exclude(candidate_id__startswith=EXAMPLE)
    sites = Site.objects.filter(data_class=DataClass.RESEARCH)
    return places.exists() or sites.exclude(site_id__startswith=EXAMPLE).exists()


def has_research() -> bool:
    return Candidate.objects.exists() or Site.objects.filter(data_class=DataClass.RESEARCH).exists()


def without_examples[M: Model](rows: QuerySet[M], name: str) -> QuerySet[M]:
    """These rows, without the invented employers as soon as there are real ones."""
    return rows.exclude(**{f"{name}__startswith": EXAMPLE}) if has_real_research() else rows
