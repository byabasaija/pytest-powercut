from django.db import transaction

from notify import sms
from notify.models import Delivery, Digest, Subscriber


def send_digest_naive(day):
    """Send every subscriber the summary, then record it, in one transaction.

    A crash partway rolls back the record but not the messages, so the next
    run sends them again.
    """
    with transaction.atomic():
        if Digest.objects.filter(day=day).exists():
            return
        for subscriber in Subscriber.objects.all():
            sms.send(subscriber.phone, f"Your summary for {day}")
        Digest.objects.create(day=day)


def send_digest(day):
    """Record each delivery once the provider accepts it; a rerun resumes.

    Only the message in flight at a crash can go out twice: the provider
    took it, but its Delivery row was not saved.
    """
    for subscriber in Subscriber.objects.all():
        if Delivery.objects.filter(day=day, phone=subscriber.phone).exists():
            continue
        sms.send(subscriber.phone, f"Your summary for {day}")
        Delivery.objects.create(day=day, phone=subscriber.phone)
