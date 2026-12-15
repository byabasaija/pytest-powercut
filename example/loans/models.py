from django.db import models


class Loan(models.Model):
    phone = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    # Amount owed by the borrower.
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    disbursed = models.BooleanField(default=False)


class Payout(models.Model):
    """A payout to a borrower through the payment provider."""

    class Status(models.TextChoices):
        PENDING = "pending"
        SUCCEEDED = "succeeded"
        FAILED = "failed"

    loan = models.ForeignKey(Loan, on_delete=models.PROTECT)
    reference = models.CharField(max_length=50, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
