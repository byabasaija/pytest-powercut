"""Client for the payment provider's HTTP API."""

import requests

PROVIDER_URL = "https://provider.example"


def send_payout(reference, phone, amount):
    response = requests.post(
        f"{PROVIDER_URL}/payouts",
        json={"reference": reference, "phone": phone, "amount": str(amount)},
        timeout=10,
    )
    response.raise_for_status()


def find_payout(reference):
    """Return the provider's record of a payout, or None if it has none."""
    response = requests.get(f"{PROVIDER_URL}/payouts/{reference}", timeout=10)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.json()
