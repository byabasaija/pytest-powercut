import pytest

from pytest_powercut._http import call_label


@pytest.mark.parametrize(
    ("url", "label"),
    [
        ("https://api.test/v1/payouts", "POST https://api.test/v1/payouts"),
        (
            "https://api.test/payouts/e9b425fe-0c1a-4b8e-9d3f-2a7c6e5b1d40",
            "POST https://api.test/payouts/{id}",
        ),
        (
            "https://api.test/loans/42/disburse",
            "POST https://api.test/loans/{id}/disburse",
        ),
        (
            "https://api.test/payouts/po_1NxKq8LkdIwHu7ix",
            "POST https://api.test/payouts/{id}",
        ),
        (
            "https://api.test/payouts/pay_01f93c15",
            "POST https://api.test/payouts/{id}",
        ),
        (
            "https://api.test/charges/ch-8f3k2x9q/refund",
            "POST https://api.test/charges/{id}/refund",
        ),
        ("https://api.test/payouts/01f93c15", "POST https://api.test/payouts/{id}"),
        ("https://api.test/oauth2/token", "POST https://api.test/oauth2/token"),
        ("https://api.test/api-v2/payouts", "POST https://api.test/api-v2/payouts"),
        ("https://api.test/payouts/loan-1", "POST https://api.test/payouts/loan-1"),
        ("https://api.test/payouts?token=secret", "POST https://api.test/payouts"),
        (
            "https://user:secret@api.test:8443/payouts",
            "POST https://api.test:8443/payouts",
        ),
        ("https://api.test/", "POST https://api.test/"),
    ],
)
def test_call_label(url, label):
    assert call_label("POST", url) == label
