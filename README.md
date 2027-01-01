# powercut

[![PyPI](https://img.shields.io/pypi/v/pytest-powercut)](https://pypi.org/project/pytest-powercut/)
[![Python](https://img.shields.io/pypi/pyversions/pytest-powercut)](https://pypi.org/project/pytest-powercut/)
[![CI](https://github.com/byabasaija/pytest-powercut/actions/workflows/ci.yml/badge.svg)](https://github.com/byabasaija/pytest-powercut/actions/workflows/ci.yml)
[![License](https://img.shields.io/pypi/l/pytest-powercut)](https://github.com/byabasaija/pytest-powercut/blob/main/LICENSE)
[![Published on Django Packages](https://img.shields.io/badge/Published%20on-Django%20Packages-0c3c26)](https://djangopackages.org/packages/p/pytest-powercut/)

**powercut crashes your code at every step in tests, and proves nothing is lost or done twice.**

A payout, a checkout or a signup takes several steps: save a row, call a provider, save again. If the process dies between two of them, a payment can be executed with no record of it, or executed twice on retry. A database rollback cannot help: it only undoes your own database.

powercut is a pytest plugin. It finds every step your code takes, crashes at each one in turn, runs your recovery, and checks the rules you give it. It also makes each HTTP call time out after reaching the provider, the failure your code's own error handling has to survive.

**Works with** pytest, the Django ORM, `requests` and `httpx`, on Python 3.11+. FastAPI, SQLAlchemy and async code are not supported yet; if that is your stack, [open an issue](https://github.com/byabasaija/pytest-powercut/issues) so it is clear where to start.

> **Status:** alpha. The API may change before 1.0.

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
powercut: 2 of 4 crash points failed; 1 of 1 timeouts failed

step 2/4: crash after POST https://provider.example/payouts (response lost)
  at loans/provider.py:9, in send_payout
    response = requests.post(
  payout_is_recorded: executed ['loan-1'], recorded []

step 3/4: crash after UPDATE loans_loan
  at loans/services.py:20, in disburse_naive
    loan.save()
  payout_is_recorded: executed ['loan-1'], recorded []

timeout 1/1: POST https://provider.example/payouts timed out after reaching the provider
  at loans/provider.py:9, in send_payout
    response = requests.post(
  payout_is_recorded: executed ['loan-1'], recorded []
```

Recording the payout as pending before executing it, and reconciling pending payouts against the provider on restart, makes the same test pass at every crash point and timeout. Both versions are in [`example/`](https://github.com/byabasaija/pytest-powercut/tree/main/example). It also has two notification bugs and their fixes: an alert lost between a commit and its `on_commit` callback, and SMS messages sent again after a rollback.

When a test fails, run it with `-v` to list every step, the failing ones marked, and with `--powercut-step N --pdb` to stop inside one crash point. See [Debugging a crash point](#debugging-a-crash-point).

## Installation

```sh
pip install pytest-powercut
```

Requires Python 3.11+ and pytest 8+. powercut has no other dependencies; it hooks into Django 5.2+, `requests` and `httpx` when they are installed.

## Django setup

- **Use [pytest-django](https://pytest-django.readthedocs.io/)** and mark each test `@pytest.mark.django_db(transaction=True)`. powercut needs real commits, and fails the test with a message if the test runs inside a transaction.
- **Create test data in `setup`.** Before each run, powercut deletes the rows of the tables that earlier runs wrote. Rows created before `run()` in those tables are seen by the first run only. Rows in other tables, such as content types, are kept.
- **Do not rely on IDs.** ID sequences are not reset between runs.
- **Database rights:** the test's database user needs `DELETE` on the tables the tests write.
- **Tables with triggers:** on PostgreSQL, a table's own triggers are off while powercut empties it, as they are for `flush`, so a trigger that keeps a ledger append-only does not refuse the reset. Turning them off needs ownership of the table, which the user that ran the migrations has. MySQL and SQLite cannot turn triggers off: if one refuses the reset, the test fails and asks for `reset`.
- **Other resets:** `reset=powercut.flush` empties every table instead, and needs `TRUNCATE`, and on PostgreSQL ownership of the ID sequences. Under row-level security, pass your own `reset`. See [Usage](#usage).

## Usage

The `powercut` fixture has one method:

```python
powercut.run(
    scenario,
    *,
    setup=None,
    recover=None,
    invariants=(),
    effects=(),
    timeouts=True,
    reset=None,
)
```

- **`scenario`**: the operation under test, as a function with no arguments.
- **`setup`**: builds the starting state. It runs before every run, after the tables that earlier runs wrote are emptied. Create test data here, not before `run()`.
- **`recover`**: what your system runs after a restart, such as a reconciliation job.
- **`invariants`**: functions that `assert` a rule that must hold however the scenario ended, rather than an expected result. For example: every executed payment has a record; nothing is executed twice; nothing is left pending.
- **`effects`**: dotted paths of other functions with side effects, such as a task queue or an SMS client, to crash before and after each call. See [Other side effects](#other-side-effects).
- **`timeouts`**: whether to add a timeout run at each HTTP call. See [Timeouts](#timeouts).
- **`reset`**: a function that replaces emptying the written tables, called before every run, the first included. Use it for writes powercut does not see, such as from database triggers or another connection, or for a database role that cannot see every row, such as under row-level security. `reset=powercut.flush` empties every table, as Django's `flush` does: it needs `TRUNCATE` rights and is slower.

It has four attributes to read:

- **`powercut.steps`**: the labels of the steps found in the run without a crash, such as `"after INSERT INTO loans_payout"` or `"before POST https://provider.example/payouts"`. Copy calls for the ready-made invariants from here.
- **`powercut.sent`**: the HTTP requests that reached a provider in the current run, recovery included. Read it in invariants: once `run` returns, it holds only the last run's requests. Each has `call` (such as `"POST https://provider.example/payouts/{id}"`), `method`, `url`, `headers`, `body`, `json()` and the response's `status_code`, which is `None` when sending raised after connecting, such as on a timeout. Requests that failed to connect, such as a refused connection, are left out. A request that reached the provider was not necessarily executed: the provider may have rejected it, or deduplicated a retry by its idempotency key. One that timed out may have been executed all the same.
- **`powercut.calls`**: the same for calls to the functions in `effects`. Each has `call` (its dotted path), `args`, `kwargs` and `exception`, which is what the call raised, or `None` if it returned. A call that raised is still recorded, since it may have taken effect.
- **`powercut.in_flight`**: the request or call in flight at the crash or timeout of the current run: sent, but its response or result lost. It is `None` in the run without a crash and at a crash before a call. Read it in invariants.

Django tests must use `@pytest.mark.django_db(transaction=True)`, so that commits are real.

powercut is typed. To annotate the fixture, import its type: `from pytest_powercut import Powercut`.

## Which invariants to write

Most systems that call outside services need the same three rules. `pytest_powercut.invariants` provides each:

```python
from pytest_powercut.invariants import at_most_once, every_call_recorded, nothing_left

PAYOUT = "POST https://provider.example/payouts"

powercut.run(
    setup=setup,
    scenario=lambda: client.post("/loans/1/disburse/with-intent"),
    recover=lambda: call_command("reconcile_payouts"),
    invariants=[
        # Nothing done twice: no payout sent twice for the same reference.
        at_most_once(PAYOUT, key=lambda r: r.json()["reference"]),
        # Nothing lost: every payout sent has a record.
        every_call_recorded(
            PAYOUT,
            recorded=lambda r: Payout.objects.filter(
                reference=r.json()["reference"]
            ).exists(),
        ),
        # Nothing half done: no payout left pending after recovery.
        nothing_left(lambda: Payout.objects.filter(status="pending")),
    ],
)
```

Calls are matched as they appear in step labels; copy them from `powercut.steps` or a report. The test fails if a helper's call is sent in no run, recovery included, so a call with a typo cannot make it pass. `at_most_once` checks that nothing is sent twice, the rule for a provider that executes every request it receives. Its `key` returns what identifies the operation, such as a reference in the body. It is required: a whole request often differs on every attempt, such as with a signed body, a timestamp or a request ID, and then nothing ever repeats and the check cannot fail.

Without idempotency keys, as with most SMS and email providers, a call whose response is lost cannot be told apart from one never made, so exactly once is impossible. The best guarantee is that only the call in flight at the crash is done twice. Check it with `allow_in_flight=True`: the key of `powercut.in_flight` may be sent twice, and any other repeat still fails.

If the provider deduplicates by idempotency key, a retry is safe, and the rule is about keys: every request has one, every retry reuses its operation's key, and no two operations share a key, or the provider drops the second as a duplicate. Check it with `same_idempotency_key` instead of `at_most_once`:

```python
from pytest_powercut.invariants import same_idempotency_key

same_idempotency_key(
    PAYOUT,
    header="Idempotency-Key",
    per=lambda r: r.json()["reference"],
)
```

`per` identifies the operation. For a key sent in the body, pass `key=lambda r: r.json().get("idempotency_key")` instead of `header`. After a request the provider rejected with a 4xx status, which it did not execute, a retry with a new key is accepted; 409, which providers return while a request with the same key is still running, is not a rejection.

Write your own invariants for rules specific to your system.

## Other side effects

Database writes and HTTP calls are found on their own. Name other functions with side effects in `effects`, such as a task queue, an email sender or an SMS client that does not use `requests` or `httpx`. This includes a function you replace in the test to fake a provider:

```python
from pytest_powercut.invariants import at_most_once

powercut.run(
    setup=setup,
    scenario=lambda: client.post("/loans/1/disburse"),
    recover=reconcile,
    effects=["loans.tasks.notify_borrower.delay", "loans.sms.send"],
    invariants=[
        at_most_once("loans.sms.send", key=lambda c: c.kwargs["phone"]),
    ],
)
```

Each call is a step, before and after, such as `"before loans.sms.send"` and `"after loans.sms.send (result lost)"`, and is refused after a crash. Calls in `recover()` are recorded but are not crashed.

Name a function where your code looks it up, as with `mock.patch`: if `loans/views.py` does `from loans.sms import send`, name `loans.views.send`. Functions, methods, class and static methods, and methods of an object, such as a Celery task's `delay`, are supported. A path that cannot be found fails the test.

The ready-made invariants check effects by their path. For an effect, `at_most_once`'s `key` receives the call, such as `lambda c: c.kwargs["phone"]`. `same_idempotency_key` reads the key with `key`, as an effect has no headers.

## Timeouts

The most common failure with an outside provider is not a crash: the request reaches the provider, which executes it, but the response is lost to a timeout, and your code keeps running. Its error handling then decides what happens: it may retry with a new idempotency key, mark a payout failed although it was executed, or leave it pending.

So besides the crash points, powercut runs the scenario once per HTTP call found in the run without a crash. At that call, the request reaches your fake provider, then your code gets `requests.exceptions.ReadTimeout` or `httpx.ReadTimeout` instead of the response. The scenario goes on: later writes and calls are not refused. Then `recover()` runs and the invariants are checked. In `powercut.sent`, the request has `status_code` `None`.

An exception the timeout leads to, such as a view that lets it become a 500 error, ends the scenario as it would end a real request, and is not a failure. Timeout runs are reported apart from crash points:

```
timeout 1/1: POST https://provider.example/payouts timed out after reaching the provider
```

Pass `timeouts=False` to leave them out, for example when the code under test makes no call whose response matters. A timeout before the request reaches the provider, such as a connection timeout, is not simulated: the provider has executed nothing, so it is an ordinary error, which a fake provider can raise.

## Writing a test

- **Fake providers at the HTTP level**, with `responses`, `requests-mock`, `respx` or `httpx.MockTransport`. A `MagicMock` client or a patched `requests.post` makes no HTTP call, so powercut sees no step. A scenario without steps fails, as it would prove nothing.
- **Name every function you replace in `effects`.** A client built on `urllib` or a vendor SDK cannot be faked at the HTTP level, so you replace one of your functions instead, with `monkeypatch.setattr` or `mock.patch`. powercut does not see calls to it unless it is named in `effects`: they are neither crashed nor checked, and the test passes on code that sends a message twice or loses it. Replace the function before `run()`, then name it, and powercut wraps your fake. To catch a client you forgot to fake, block real network access, for example with `pytest-socket`, allowing your database's host.
- **Reset all state in `setup()`.** powercut empties the tables that earlier runs wrote; everything else is yours to reset, such as caches, cached tokens and the fake's records of calls. Without Django, nothing is reset between runs.
- **Let time pass in `recover()`.** Recovery jobs often skip work that is only minutes old. Move the clock forward, for example by patching `django.utils.timezone.now`, so they act as they would after a restart.
- **Call background work directly.** Threads are not supported: call a thread's target from the scenario.
- **Check that your invariants can fail.** Pair each "nothing lost" rule with one that rules out a false success, such as "a payout marked succeeded was executed by the provider", and run the test once without your fix to see it fail.

## Debugging a crash point

A failing report ends with the command that runs only its first failing crash point or timeout. Run pytest with `-v` to also list every step and timeout, the failing ones marked. To debug one crash point, run only it:

```sh
pytest tests/test_disburse.py --powercut-step 2 --pdb
```

The run without a crash still runs first, to find the steps. In crash point 2, a failed invariant or an error in an invariant or `recover()` then raises where it happens instead of going into the report, so `--pdb` stops there, and breakpoints in your code are reached once. To debug a timeout run, use `--powercut-timeout N` instead. In a test that calls `powercut.run` more than once, each call that has point N runs it, and the others run only without a crash; the test fails if none has it.

## For coding agents

[`skills/powercut/SKILL.md`](https://github.com/byabasaija/pytest-powercut/blob/main/skills/powercut/SKILL.md) is an [Agent Skill](https://agentskills.io): it tells coding agents when to write a powercut test and how. To use it with Claude Code, copy the `skills/powercut` folder into your project's `.claude/skills/`.

## How it works

1. The scenario runs once to discover its steps: after each database write, after each commit of a transaction that wrote, and before and after each HTTP request and each call to a function in `effects`. Writes and commits on a database other than `default` are labelled `on <alias>`.
2. For each step, the rows of the tables that earlier runs wrote are deleted, `setup()` runs, and the scenario runs until that step, where powercut raises an exception derived from `BaseException`, so `except Exception` cannot catch it. Open transactions roll back, and `on_commit` callbacks of a transaction committed at the crash do not run; the step's label counts them, such as `after COMMIT (2 on_commit callbacks not run)`.
3. Until the scenario has unwound, further writes, commits, HTTP calls and effects are refused, since no code runs after a real crash. Refused attempts are reported under a failing crash point, or as a `PowercutWarning`; to fail the test on them instead, run pytest with `-W error::pytest_powercut.PowercutWarning`.
4. Then each HTTP call gets a timeout run: the request reaches the provider, the code gets a read timeout instead of the response, and the scenario goes on.
5. After each crash or timeout, `recover()` runs, then every invariant. Failures are reported per crash point, with the line of your code that performed the step. An error in `recover()` is reported the same way, with the line that raised it. So is an error other than a failed assertion in an invariant, except in the run without a crash, where it is raised as usual, since it most likely means a bug in the test.

## Limitations

- Supports the Django ORM, `requests` and `httpx.Client`. Async code, `httpx.AsyncClient` and SQLAlchemy are not supported yet.
- Only database writes, commits, HTTP calls and the functions named in `effects` are steps. Other side effects, such as writing files, are neither crash points nor refused after a crash.
- One crash or timeout per run: recovery itself is not crashed, and its calls do not time out.
- Threads and concurrent requests are not supported.
- Scenarios must take the same steps on every run. Crash points a run does not reach are reported.
- Before each run, powercut deletes the rows of the tables that earlier runs wrote, setup and recovery included. Rows in tables no run writes are kept, such as content types and permissions, and IDs are not reset, so do not assume an ID such as 1. Create test data in `setup`: rows created before `run()` in a table a run writes, by a fixture or a data migration, are seen by the first run only. Writes powercut does not see are not deleted: pass `reset`.
- Each crash point is a full run with real commits. Keep scenarios short, or mark powercut tests and deselect them locally with `-m "not <marker>"`.
- A fake provider is your model of the real one. If the model is wrong, so are the results.

## Contributing

Bug reports and ideas are welcome in [issues](https://github.com/byabasaija/pytest-powercut/issues). See [CONTRIBUTING.md](https://github.com/byabasaija/pytest-powercut/blob/main/CONTRIBUTING.md).

## License

[MIT](https://github.com/byabasaija/pytest-powercut/blob/main/LICENSE)
