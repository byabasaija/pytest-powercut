# powercut

[![CI](https://github.com/byabasaija/pytest-powercut/actions/workflows/ci.yml/badge.svg)](https://github.com/byabasaija/pytest-powercut/actions/workflows/ci.yml)

**powercut crashes your code at every step in tests, and proves nothing is lost or done twice.**

A payout, a checkout or a signup takes several steps: save a row, call a provider, save again. If the process dies between two of them, a payment can be executed with no record of it, or executed twice on retry. A database rollback cannot help: it only undoes your own database.

powercut is a pytest plugin. It finds every step your code takes, crashes at each one in turn, runs your recovery, and checks the rules you give it.

> **Status:** pre-release. Work towards 0.1 is tracked in the [v0.1 milestone](https://github.com/byabasaija/pytest-powercut/milestone/1).

## Example

A loan disbursement that executes the payout, then records it:

```python
def disburse_naive(loan_id):
    loan = Loan.objects.get(id=loan_id)
    reference = f"loan-{loan.id}"

    provider.send_payout(reference, loan.phone, loan.amount)

    loan.balance += loan.amount
    loan.save()
    Payout.objects.create(
        loan=loan, reference=reference, amount=loan.amount, status="succeeded"
    )
```

An ordinary test of it passes. With powercut:

```python
import pytest
from django.core.management import call_command

from loans.models import Loan, Payout


@pytest.mark.django_db(transaction=True)
def test_disbursement_survives_crashes(client, provider, powercut):
    def setup():
        provider.reset()
        Loan.objects.create(id=1, phone="+256700000001", amount=100)

    def payout_is_recorded():
        executed = [payout["reference"] for payout in provider.payouts]
        succeeded = Payout.objects.filter(status="succeeded")
        recorded = list(succeeded.values_list("reference", flat=True))
        assert executed == recorded, f"executed {executed}, recorded {recorded}"

    powercut.run(
        setup=setup,
        scenario=lambda: client.post("/loans/1/disburse/naive"),
        recover=lambda: call_command("reconcile_payouts"),
        invariants=[payout_is_recorded],
    )
```

```
powercut: 2 of 4 crash points failed

step 2/4: crash after POST https://provider.example/payouts (response lost)
  at loans/provider.py:9, in send_payout
    response = requests.post(
  payout_is_recorded: executed ['loan-1'], recorded []

step 3/4: crash after UPDATE loans_loan
  at loans/services.py:20, in disburse_naive
    loan.save()
  payout_is_recorded: executed ['loan-1'], recorded []
```

Recording the payout as pending before executing it, and reconciling pending payouts against the provider on restart, makes the same test pass at every crash point. Both versions are in [`example/`](example/).

## Installation

```sh
pip install git+https://github.com/byabasaija/pytest-powercut
```

Requires Python 3.11+ and pytest 8+. powercut has no other dependencies; it hooks into Django 5.2+, `requests` and `httpx` when they are installed.

## Usage

The `powercut` fixture has one method:

```python
powercut.run(scenario, *, setup=None, recover=None, invariants=())
```

- **`scenario`**: the operation under test, as a function with no arguments.
- **`setup`**: builds the starting state. It runs before every run, after the database is emptied.
- **`recover`**: what your system runs after a restart, such as a reconciliation job.
- **`invariants`**: functions that `assert` a rule that must hold however the scenario ended, rather than an expected result. For example: every executed payment has a record; nothing is executed twice; nothing is left pending. To know what a provider executed, read your fake's records, such as `responses`' `calls`.

Django tests must use `@pytest.mark.django_db(transaction=True)`, so that commits are real.

## How it works

1. The scenario runs once to discover its steps: after each database write, and before and after each HTTP request.
2. For each step, the database is emptied, `setup()` runs, and the scenario runs until that step, where powercut raises an exception derived from `BaseException`, so `except Exception` cannot catch it. Open transactions roll back.
3. Until the scenario has unwound, further writes and HTTP calls are refused, since no code runs after a real crash. Refused attempts are reported.
4. `recover()` runs, then every invariant. Failures are reported per crash point, with the line of your code that performed the step.

## Limitations

- Supports the Django ORM, `requests` and `httpx.Client`. Async code, `httpx.AsyncClient` and SQLAlchemy are not supported yet.
- Only database writes and HTTP calls are steps. Other side effects, such as files, email or task queues, are neither crash points nor refused after a crash.
- One crash per run: recovery itself is not crashed.
- Scenarios must take the same steps on every run. Crash points a run does not reach are reported.
- Each run starts from an empty database, so create test data in `setup`, not in fixtures.
- Each crash point is a full run with real commits. Keep scenarios short.
- A fake provider is your model of the real one. If the model is wrong, so are the results.

## Contributing

Bug reports and ideas are welcome in [issues](https://github.com/byabasaija/pytest-powercut/issues). See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
