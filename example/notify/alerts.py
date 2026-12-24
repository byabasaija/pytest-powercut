from django.db import transaction

from notify.models import Alert, Notification


def fire_naive(alert_id):
    """Mark the alert fired, then notify once the transaction commits.

    A crash after the commit leaves the alert fired with no notification,
    and firing it again does nothing.
    """
    with transaction.atomic():
        alert = Alert.objects.select_for_update().get(id=alert_id)
        if alert.fired:
            return
        alert.fired = True
        alert.save()
        transaction.on_commit(lambda: Notification.objects.create(alert=alert))


def fire(alert_id):
    """Mark the alert fired and notify in the same transaction."""
    with transaction.atomic():
        alert = Alert.objects.select_for_update().get(id=alert_id)
        if alert.fired:
            return
        alert.fired = True
        alert.save()
        Notification.objects.create(alert=alert)
