"""Calls from before the change of 29 December 2026 no longer show a German name."""

from importlib import import_module

import pytest
from django.apps import apps

from crm.models import Company, DataClass

pytestmark = pytest.mark.django_db
OLD = "Musterwerk (simulation)"


def test_only_the_old_invented_company_gets_the_new_name():
    call = Company.objects.create(company_id="call", name=OLD, data_class=DataClass.SYNTHETIC)
    real = Company.objects.create(company_id="real", name=OLD, data_class=DataClass.RESEARCH)
    import_module("crm.migrations.0008_invented_company_of_calls").rename(apps, None)
    call.refresh_from_db()
    real.refresh_from_db()
    assert (call.name, real.name) == ("Acme Office", OLD)
