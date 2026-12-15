from django.db import transaction

from loans import provider
from loans.models import Loan, Payout


def disburse_naive(loan_id):
    """Send the money, then record it.

    A crash after send_payout() returns leaves money sent with no Payout
    row and the balance unchanged.
    """
    loan = Loan.objects.get(id=loan_id)
    reference = f"loan-{loan.id}"

    provider.send_payout(reference, loan.phone, loan.amount)

    loan.balance += loan.amount
    loan.disbursed = True
    loan.save()
    Payout.objects.create(
        loan=loan,
        reference=reference,
        amount=loan.amount,
        status=Payout.Status.SUCCEEDED,
    )


def disburse_with_intent(loan_id):
    """Record the payout as pending, execute it, then confirm it.

    A crash at any point leaves either no payout or a pending one, which
    reconcile_payouts() resolves from the provider's record.
    """
    loan = Loan.objects.get(id=loan_id)
    payout = Payout.objects.create(
        loan=loan, reference=f"loan-{loan.id}", amount=loan.amount
    )

    provider.send_payout(payout.reference, loan.phone, payout.amount)

    confirm_payout(payout)


def confirm_payout(payout):
    with transaction.atomic():
        loan = Loan.objects.select_for_update().get(id=payout.loan_id)
        loan.balance += payout.amount
        loan.disbursed = True
        loan.save()
        payout.status = Payout.Status.SUCCEEDED
        payout.save()


def reconcile_payouts():
    for payout in Payout.objects.filter(status=Payout.Status.PENDING):
        if provider.find_payout(payout.reference):
            confirm_payout(payout)
        else:
            # A production job would only fail payouts older than the
            # provider's processing window, as a request may still be in flight.
            payout.status = Payout.Status.FAILED
            payout.save()
