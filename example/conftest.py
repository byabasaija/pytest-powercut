import json

import pytest
import responses

from loans.provider import PROVIDER_URL


class FakeProvider:
    """In-memory stand-in for the payment provider.

    Like a provider without idempotency keys, it pays every request, even one
    that repeats a reference.
    """

    def __init__(self):
        self.payouts = []

    def reset(self):
        self.payouts.clear()

    def create_payout(self, request):
        self.payouts.append(json.loads(request.body))
        return (201, {}, json.dumps({"status": "paid"}))


@pytest.fixture
def provider():
    fake = FakeProvider()
    with responses.RequestsMock() as mock:
        mock.add_callback(
            responses.POST, f"{PROVIDER_URL}/payouts", callback=fake.create_payout
        )
        yield fake
