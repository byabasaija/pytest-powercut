import json
import re

import pytest
import responses

from loans.provider import PROVIDER_URL


class FakeProvider:
    """In-memory stand-in for the payment provider.

    Like a provider without idempotency keys, it executes every request, even
    one that repeats a reference.
    """

    def __init__(self):
        self.payouts = []

    def reset(self):
        self.payouts.clear()

    def create_payout(self, request):
        payout = {**json.loads(request.body), "status": "succeeded"}
        self.payouts.append(payout)
        return (201, {}, json.dumps(payout))

    def get_payout(self, request):
        reference = request.url.rsplit("/", 1)[-1]
        for payout in self.payouts:
            if payout["reference"] == reference:
                return (200, {}, json.dumps(payout))
        return (404, {}, json.dumps({"error": "not_found"}))


@pytest.fixture
def provider():
    fake = FakeProvider()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.add_callback(
            responses.POST, f"{PROVIDER_URL}/payouts", callback=fake.create_payout
        )
        mock.add_callback(
            responses.GET,
            re.compile(rf"{re.escape(PROVIDER_URL)}/payouts/[^/]+"),
            callback=fake.get_payout,
        )
        yield fake
