from decimal import Decimal

import pytest

from loans.models import Loan, Payout


@pytest.mark.django_db
def test_naive_disbursement_pays_and_records(client, provider):
    loan = Loan.objects.create(phone="+256700000001", amount=Decimal("100.00"))

    response = client.post(f"/loans/{loan.id}/disburse")

    assert response.status_code == 200
    loan.refresh_from_db()
    assert loan.balance == Decimal("100.00")
    assert loan.disbursed
    assert Payout.objects.get().reference == f"loan-{loan.id}"
    assert list(provider.payouts) == [f"loan-{loan.id}"]


@pytest.mark.django_db
def test_naive_disbursement_steps(client, provider, powercut):
    loan = Loan.objects.create(phone="+256700000001", amount=Decimal("100.00"))

    powercut.run(scenario=lambda: client.post(f"/loans/{loan.id}/disburse"))

    assert powercut.steps == [
        "before POST https://provider.example/payouts",
        "after POST https://provider.example/payouts (response lost)",
        "after UPDATE loans_loan",
        "after INSERT INTO loans_payout",
    ]


@pytest.mark.django_db
def test_naive_disbursement_crash_after_payout_sent(client, provider, powercut):
    loan = Loan.objects.create(phone="+256700000001", amount=Decimal("100.00"))

    powercut.run(
        scenario=lambda: client.post(f"/loans/{loan.id}/disburse"),
        crash_at=1,
    )

    assert powercut.crashed_at == (
        "after POST https://provider.example/payouts (response lost)"
    )
    loan.refresh_from_db()
    assert list(provider.payouts) == [f"loan-{loan.id}"]
    assert loan.balance == Decimal("0.00")
    assert not Payout.objects.exists()
