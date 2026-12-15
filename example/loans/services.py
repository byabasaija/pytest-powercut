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
    Payout.objects.create(loan=loan, reference=reference, amount=loan.amount)
