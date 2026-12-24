from datetime import date

import pytest
from notify import alerts, digest, sms
from notify.models import Alert, Subscriber

from pytest_powercut.invariants import at_most_once, nothing_left

DAY = date(2026, 12, 24)
PHONES = ["+256700000001", "+256700000002", "+256700000003"]


def check_fire(powercut, fire):
    powercut.run(
        setup=lambda: Alert.objects.create(id=1),
        scenario=lambda: fire(1),
        recover=lambda: fire(1),
        invariants=[
            nothing_left(lambda: Alert.objects.filter(fired=True, notification=None)),
        ],
    )


@pytest.mark.django_db(transaction=True)
def test_naive_alert_survives_crashes(powercut):
    check_fire(powercut, alerts.fire_naive)


@pytest.mark.django_db(transaction=True)
def test_alert_survives_crashes(powercut):
    check_fire(powercut, alerts.fire)


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(sms, "send", lambda phone, text: sent.append(phone))
    return sent


def check_digest(powercut, outbox, send_digest, *, allow_in_flight):
    def setup():
        outbox.clear()
        Subscriber.objects.bulk_create(Subscriber(phone=phone) for phone in PHONES)

    def everyone_reached():
        missing = sorted(set(PHONES) - set(outbox))
        assert not missing, f"never sent to {missing}"

    powercut.run(
        setup=setup,
        scenario=lambda: send_digest(DAY),
        recover=lambda: send_digest(DAY),
        effects=["notify.sms.send"],
        invariants=[
            at_most_once(
                "notify.sms.send",
                key=lambda call: call.args[0],
                allow_in_flight=allow_in_flight,
            ),
            everyone_reached,
        ],
    )


@pytest.mark.django_db(transaction=True)
def test_naive_digest_survives_crashes(powercut, outbox):
    check_digest(powercut, outbox, digest.send_digest_naive, allow_in_flight=True)


@pytest.mark.django_db(transaction=True)
def test_digest_survives_crashes(powercut, outbox):
    check_digest(powercut, outbox, digest.send_digest, allow_in_flight=True)


@pytest.mark.django_db(transaction=True)
def test_digest_sends_each_message_once(powercut, outbox):
    """Fails by design: without idempotency keys, the message in flight at a
    crash can go out twice."""
    check_digest(powercut, outbox, digest.send_digest, allow_in_flight=False)
