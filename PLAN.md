# Plan

What powercut is, what version 1 does, and the order of work. Agreed before any code was written.

## The problem

Work that does several steps with effects outside your database can be cut in the middle by a restart or a crash:

| Work | What a crash in the middle causes |
|---|---|
| Payouts and loan disbursements | Money sent with no record, or the balance never updated |
| Checkout | Card charged but no order, or stock held forever |
| Emails and SMS | Sent twice, or never sent |
| Signups synced to Stripe or Auth0 | User exists on one side only |
| File uploads | File with no row, or a row pointing at nothing |
| Provisioning | A VM or bucket created but not recorded |
| Batch jobs | Part of a batch processed twice after restart |
| AI agents calling tools | A tool with side effects runs, the agent crashes before recording it, and repeats it |

A database rollback undoes only your own database. It can't take back money, a message or a VM. Teams usually find these gaps in production, because testing every crash point by hand is tedious.

The rules worth checking are the same everywhere:

- **Nothing lost:** every outside effect has a record.
- **Nothing done twice:** retries and recovery never repeat an effect.
- **Nothing left half done:** no orphaned rows, files or resources.

The flagship example is a loan disbursement where the payout went out and the step updating the borrower's balance failed, so someone had to find those by hand.

## How it's used

One fixture, three arguments:

```python
@pytest.mark.django_db(transaction=True)
def test_disbursement_survives_crashes(powercut):
    powercut.run(
        scenario=lambda: client.post("/loans/1/disburse"),
        recover=lambda: call_command("settle_pending"),
        invariants=[payout_is_recorded, balance_reduced_once],
    )
```

- **scenario:** the work under test, as a normal test would run it.
- **recover:** what the system does after a restart, such as a scheduled job.
- **invariants:** plain functions that check the database. `powercut.sent` lists the outside calls that reached the provider before the crash, so an invariant can tell whether money really moved.
- `transaction=True` is required: pytest-django's default mode never commits, and commits are what powercut crashes around.

## What counts as a step

powercut runs the scenario once normally and records:

- **every database write** (Django's `connection.execute_wrapper`): one crash point after each.
- **every outgoing HTTP call** (`requests.Session.send`, `httpx.Client.send`, above mocking libraries such as `responses` and `respx`, so existing mocks keep working): two crash points:
  - before sending: the provider never got it.
  - after sending, before the code sees the answer: the provider acted and the code doesn't know. The dangerous one.

## How a crash is faked

At the chosen point powercut raises a special exception that `except Exception` doesn't catch. Uncommitted database work rolls back, as in a real crash. Then powercut runs `recover` and checks every invariant.

A fake crash still runs `finally` blocks and `with` cleanup, which a real `kill -9` doesn't. So after the crash, powercut refuses every further database write and HTTP call until the scenario has unwound, and reports where cleanup code tried one ("on a real crash this never runs"). What's left are in-memory differences, which a crash discards anyway.

If application code swallows the crash (for example a bare `except:`), powercut reports that too.

## Version 1 scope

- Django ORM, `requests`, `httpx`; synchronous code; Python 3.11+.
- Developed on Python 3.13 and Django 6.1; CI on Django 5.2 LTS and 6.1.
- powercut itself depends only on pytest. Django, `requests` and `httpx` are used when installed.
- No config file, no CLI, no UI.
- About 500 lines of plugin code. More than that means the scope is wrong.

## Not in version 1

SQLAlchemy and FastAPI, async code, a real `kill -9` mode, two crashes in one run (including a crash during recovery), concurrent requests, a static lint rule. Chaos engineering in running systems is out of scope for good: it's a different tool.

## Known limits, to state in the README

- **Fake crash vs. real crash:** handled by refusing writes and calls after the crash; real kill is a possible version 2.
- **The provider is faked:** its behaviour is the user's model, and a wrong model gives false confidence.
- **One crash per run:** recovery itself can also crash.
- **Writing invariants takes work:** ship ready-made ones for common patterns.
- **Speed:** N crash points times a test with real commits. Keep scenarios short; allow running only in CI.

## Order of work

1. **Prove the core works, end to end.** Project skeleton (uv, `pyproject.toml` with the `pytest11` entry point, `src/` layout, ruff); a tiny Django loans app in `example/` with a naive disbursement (pay, then update the balance) and a safe one (reserve, pay, confirm, plus a `settle_pending` command), and a fake lender API using `responses`; discovery, the crash runner, recovery and invariants, bare-bones output. Done when `pytest example/` shows the naive version failing at "crash after payout sent: balance not reduced" and the safe version passing. About 150 to 250 lines of plugin code.
2. Refuse writes and calls after a crash; `httpx` support.
3. The report; tests for powercut itself with `pytester`; CI matrix.
4. The README, with the naive and safe reports side by side.
5. Run it on a real production codebase and record crash points, run time and findings.
6. Publish 0.1 on PyPI (trusted publishing from GitHub Actions), write it up.

## Names

- PyPI package and GitHub repo: `pytest-powercut` (pytest's plugin list only includes `pytest-` names).
- Fixture: `powercut`. Everywhere else, including this file: powercut.
