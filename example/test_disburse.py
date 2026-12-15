from decimal import Decimal

import pytest
from django.core.management import call_command

from loans.models import Loan, Payout


@pytest.fixture
def create_loan(provider):
    def setup():
        provider.reset()
        Loan.objects.create(id=1, phone="+256700000001", amount=Decimal("100.00"))

    return setup


def reconcile():
    call_command("reconcile_payouts")


@pytest.fixture
def invariants(provider):
    def payout_is_recorded():
        executed = sorted(payout["reference"] for payout in provider.payouts)
        succeeded = sorted(
            Payout.objects.filter(status=Payout.Status.SUCCEEDED).values_list(
                "reference", flat=True
            )
        )
        assert executed == succeeded, f"executed {executed}, recorded {succeeded}"

    def balance_matches_payouts():
        for loan in Loan.objects.all():
            executed = sum(
                Decimal(payout["amount"])
                for payout in provider.payouts
                if payout["reference"] == f"loan-{loan.id}"
            )
            assert loan.balance == executed, (
                f"balance {loan.balance}, executed {executed}"
            )

    def no_pending_payouts():
        pending = list(
            Payout.objects.filter(status=Payout.Status.PENDING).values_list(
                "reference", flat=True
            )
        )
        assert not pending, f"pending {pending}"

    return [payout_is_recorded, balance_matches_payouts, no_pending_payouts]


@pytest.mark.django_db
def test_naive_disbursement_pays_and_records(client, provider):
    loan = Loan.objects.create(phone="+256700000001", amount=Decimal("100.00"))

    response = client.post(f"/loans/{loan.id}/disburse/naive")

    assert response.status_code == 200
    loan.refresh_from_db()
    assert loan.balance == Decimal("100.00")
    assert loan.disbursed
    assert Payout.objects.get().reference == f"loan-{loan.id}"
    assert [payout["reference"] for payout in provider.payouts] == [f"loan-{loan.id}"]


@pytest.mark.django_db(transaction=True)
def test_naive_disbursement_steps(client, create_loan, powercut):
    powercut.run(
        setup=create_loan, scenario=lambda: client.post("/loans/1/disburse/naive")
    )

    assert powercut.steps == [
        "before POST https://provider.example/payouts",
        "after POST https://provider.example/payouts (response lost)",
        "after UPDATE loans_loan",
        "after INSERT INTO loans_payout",
    ]


@pytest.mark.django_db(transaction=True)
def test_disbursement_with_intent_steps(client, create_loan, powercut):
    powercut.run(
        setup=create_loan,
        scenario=lambda: client.post("/loans/1/disburse/with-intent"),
    )

    assert powercut.steps == [
        "after INSERT INTO loans_payout",
        "before POST https://provider.example/payouts",
        "after POST https://provider.example/payouts (response lost)",
        "after UPDATE loans_loan",
        "after UPDATE loans_payout",
    ]


@pytest.mark.django_db(transaction=True)
def test_naive_disbursement_survives_crashes(client, create_loan, invariants, powercut):
    powercut.run(
        setup=create_loan,
        scenario=lambda: client.post("/loans/1/disburse/naive"),
        recover=reconcile,
        invariants=invariants,
    )


@pytest.mark.django_db(transaction=True)
def test_disbursement_with_intent_survives_crashes(
    client, create_loan, invariants, powercut
):
    powercut.run(
        setup=create_loan,
        scenario=lambda: client.post("/loans/1/disburse/with-intent"),
        recover=reconcile,
        invariants=invariants,
    )
