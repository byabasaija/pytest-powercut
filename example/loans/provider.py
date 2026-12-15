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
