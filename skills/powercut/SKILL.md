---
name: powercut
description: Write a pytest test that crashes code at every step and checks that nothing is lost or done twice. Use when Python code makes outside calls that must not be lost or repeated, such as payments, payouts, orders, emails, provisioning or syncing to another service, or when the user asks to test crash safety, idempotency, retries or reconciliation.
---

# Testing crash safety with powercut

powercut is a pytest plugin (`pip install pytest-powercut`). Its `powercut` fixture runs a scenario once to find its steps (each database write and commit, and before and after each HTTP request and each call to a function named in `effects`), then reruns it once per step, crashing there, running recovery and checking invariants. It also reruns it once per HTTP call with the response lost to a read timeout, while the code keeps running. The failure report names each crash point that breaks a rule, with the line of code.

Supported: the Django ORM, `requests` and `httpx.Client`. Not supported: async code, threads, SQLAlchemy.

## Write the test

```python
import pytest
from django.core.management import call_command
from pytest_powercut.invariants import at_most_once, every_call_recorded, nothing_left

from loans.models import Loan, Payout

PAYOUT = "POST https://provider.example/payouts"


@pytest.mark.django_db(transaction=True)
def test_disbursement_survives_crashes(client, provider, powercut):
    def setup():
        provider.reset()
        Loan.objects.create(id=1, phone="+256700000001", amount=100)

    powercut.run(
        setup=setup,
        scenario=lambda: client.post("/loans/1/disburse"),
        recover=lambda: call_command("reconcile_payouts"),
        invariants=[
            at_most_once(PAYOUT, key=lambda r: r.json()["reference"]),
            every_call_recorded(
                PAYOUT,
                recorded=lambda r: Payout.objects.filter(
                    reference=r.json()["reference"]
                ).exists(),
            ),
            nothing_left(lambda: Payout.objects.filter(status="pending")),
        ],
    )
```

- **`setup`** builds the starting state before every run. Create test data here, not in fixtures: before each run, the tables that earlier runs wrote are emptied. IDs are not reset, so do not assume an ID such as 1.
- **`scenario`** is the operation under test, with no arguments.
- **`recover`** is what the system runs after a restart: a reconciliation job, a scheduler task, a retry worker. Without one, most crash points fail, which may be the finding.
- **`invariants`** are rules that hold however the scenario ended. Use the three helpers for the classic rules, and write plain functions that `assert` for rules specific to the system. `powercut.sent` lists the HTTP requests that reached a provider in the current run.
- **`effects`** names other functions with side effects by dotted path, such as `["loans.tasks.notify_borrower.delay", "loans.sms.send"]`: a task queue, email or SMS that does not go through `requests` or `httpx`. Name them where the code looks them up, as for `mock.patch`. Their calls are in `powercut.calls`, and the helpers check them by path, such as `at_most_once("loans.sms.send", key=lambda c: c.kwargs["phone"])`.

## Rules that matter

- Mark Django tests `@pytest.mark.django_db(transaction=True)`, so commits are real.
- Fake providers at the HTTP level with `responses`, `requests-mock`, `respx` or `httpx.MockTransport`. A mocked client or a patched `requests.post` makes no HTTP call, so powercut sees no step and the test fails with "found no steps".
- If you replace a function that talks to a provider, with `monkeypatch.setattr` or `mock.patch`, name it in `effects`, as for a client built on `urllib` or a vendor SDK. Otherwise its calls are neither crashed nor checked, and the test passes on code that sends twice or loses a message.
- Reset all state in `setup`: caches, cached tokens, the fake's records.
- If the tests run as a database role that cannot see every row, such as under row-level security, or writes go through triggers or another connection, pass `reset=` with a function that empties the tables, or `reset=powercut.flush`.
- If recovery only handles work that is minutes old, move the clock forward in `recover`, for example by patching `django.utils.timezone.now`.
- Call a thread's target directly from the scenario.
- `at_most_once` is for providers that execute every request. Without idempotency keys, a lost response makes one duplicate unavoidable: pass `allow_in_flight=True` to allow only the retry of the call in flight at the crash. If the provider deduplicates by idempotency key, check `same_idempotency_key(call, header="Idempotency-Key", per=...)` instead: every request has a key, every retry of an operation reuses it, and no two operations share one.
- Copy calls for the helpers from `powercut.steps` or the report, such as `"POST https://provider.example/payouts/{id}"`.

## Check the test

1. Run it. A failure names the crash point or timeout, the line, and the broken rule. A failing `timeout N/M` shows the code mishandling a lost response, for example by retrying with a new key, or by marking as failed a payout the provider executed. To debug one, run `pytest <test> --powercut-step N --pdb`, or `--powercut-timeout N` for a timeout: its failures raise where they happen.
2. Fix the code, typically by recording intent before the outside call and reconciling it in recovery, rather than by weakening the invariant.
3. Confirm the test fails without the fix and passes with it. An invariant that never fails proves nothing.

Full documentation: https://github.com/byabasaija/pytest-powercut
