from decimal import Decimal

import pytest

from loans.models import Loan, Payout


@pytest.fixture
def create_loan(provider):
    def setup():
        provider.reset()
        Loan.objects.create(id=1, phone="+256700000001", amount=Decimal("100.00"))

    return setup


@pytest.fixture
def invariants(provider):
    def payout_is_recorded():
        sent = sorted(payout["reference"] for payout in provider.payouts)
        recorded = sorted(Payout.objects.values_list("reference", flat=True))
        assert sent == recorded, f"sent {sent}, recorded {recorded}"

    def balance_matches_payouts():
        for loan in Loan.objects.all():
            paid = sum(
                Decimal(payout["amount"])
                for payout in provider.payouts
                if payout["reference"] == f"loan-{loan.id}"
            )
            assert loan.balance == paid, f"balance {loan.balance}, paid out {paid}"

    return [payout_is_recorded, balance_matches_payouts]


@pytest.mark.django_db
def test_naive_disbursement_pays_and_records(client, provider):
    loan = Loan.objects.create(phone="+256700000001", amount=Decimal("100.00"))

    response = client.post(f"/loans/{loan.id}/disburse")

    assert response.status_code == 200
    loan.refresh_from_db()
    assert loan.balance == Decimal("100.00")
    assert loan.disbursed
    assert Payout.objects.get().reference == f"loan-{loan.id}"
    assert [payout["reference"] for payout in provider.payouts] == [f"loan-{loan.id}"]


@pytest.mark.django_db(transaction=True)
def test_naive_disbursement_steps(client, create_loan, powercut):
    powercut.run(setup=create_loan, scenario=lambda: client.post("/loans/1/disburse"))

    assert powercut.steps == [
        "before POST https://provider.example/payouts",
        "after POST https://provider.example/payouts (response lost)",
        "after UPDATE loans_loan",
        "after INSERT INTO loans_payout",
    ]


@pytest.mark.django_db(transaction=True)
def test_naive_disbursement_survives_crashes(client, create_loan, invariants, powercut):
    powercut.run(
        setup=create_loan,
        scenario=lambda: client.post("/loans/1/disburse"),
        invariants=invariants,
    )
