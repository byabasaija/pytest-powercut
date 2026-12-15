import json

import pytest
import responses

from loans.provider import PROVIDER_URL


class FakeProvider:
    """In-memory stand-in for the payment provider."""

    def __init__(self):
        self.payouts = {}

    def create_payout(self, request):
        body = json.loads(request.body)
        self.payouts[body["reference"]] = body
        return (201, {}, json.dumps({"status": "paid"}))


@pytest.fixture
def provider():
    fake = FakeProvider()
    with responses.RequestsMock() as mock:
        mock.add_callback(
            responses.POST, f"{PROVIDER_URL}/payouts", callback=fake.create_payout
        )
        yield fake
