from django.core.management.base import BaseCommand

from loans import services


class Command(BaseCommand):
    help = "Resolve pending payouts against the payment provider's records."

    def handle(self, *args, **options):
        services.reconcile_payouts()
