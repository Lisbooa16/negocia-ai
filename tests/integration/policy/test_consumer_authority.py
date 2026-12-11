import pytest

from modules.debts.infrastructure.django.models import Customer
from modules.policy.infrastructure.django.models import NegotiationPolicy
from tests.integration.consumer_access.conftest import login
from tests.integration.debts.conftest import create as customer

from .helpers import creditor, payload, url

pytestmark = pytest.mark.django_db


def test_real_consumer_session_has_no_staff_authority(world, consumer_client):
    a, _, _ = world
    consumer = customer(a)
    login(consumer_client, a, Customer.objects.get(pk=consumer.id))
    assert consumer_client.get(url(a)).status_code == 403
    assert consumer_client.post(url(a), payload(creditor(a)), format="json").status_code == 403
    assert not NegotiationPolicy.objects.exists()
