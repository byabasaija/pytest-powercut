# Changelog

All notable changes to this project are documented in this file. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.0] - 2026-12-22

Tests that passed with 0.4.0 may fail: IDs are no longer reset between runs, and rows created before `powercut.run` are no longer removed. Pass `reset=powercut.flush` to empty every table as before. `at_most_once` without `key` now raises `TypeError`: pass what identifies the operation, such as `key=lambda r: r.json()["reference"]`. Commits with `on_commit` callbacks have a new step label, so tests that compare `powercut.steps` may need updating.

### Added

- A failing report ends with the command that runs only its first failing crash point or timeout, such as `pytest tests/test_pay.py::test_charge --powercut-step 2 --pdb`, quoted for the shell, cmd and PowerShell included.
- `powercut.in_flight`: the request or call whose response or result the current run lost at its crash or timeout, or `None`. `at_most_once(..., allow_in_flight=True)` lets that operation be done twice, the best guarantee without idempotency keys; any other repeat still fails.
- `reset=` on `powercut.run`: a function called before every run in place of emptying the written tables, for writes powercut does not see or a database role that cannot see every row. `powercut.flush` empties every table of the databases the test may use, as Django's `flush` does.

### Changed

- Before each run, only the tables that earlier runs wrote are emptied, with `DELETE`, instead of flushing every table. Runs are faster in projects with many models, and need no `TRUNCATE` rights or sequence ownership, so the tests can run as a restricted database role. Rows in tables no run writes, such as content types and permissions, are kept, and ID sequences are not reset. On PostgreSQL, the tables' own triggers are off during the reset, as they are for `flush`'s `TRUNCATE`, so a trigger that keeps a ledger append-only does not refuse it; this needs ownership of those tables. A reset that fails names the error and points to `reset=`. A row created before `run()` in a table that a run writes, by a fixture or a data migration, is seen by the first run only: create test data in `setup`.
- A commit with `on_commit` callbacks is labelled with their number, such as `after COMMIT (2 on_commit callbacks not run)`, so a report shows that the gap between a commit and its callbacks was tested. Tests that compare `powercut.steps` need the new label.
- In a test that calls `powercut.run` more than once, `--powercut-step N` and `--powercut-timeout N` run point N in each call that has it, and the test fails only if none has it. A call with fewer points failed the test, so the printed rerun command could fail before reaching the call it was for.
- `key` is required in `at_most_once`. The default compared whole requests, or the `repr` of an effect's arguments, which can differ on every attempt, as with a signed body, a timestamp, a request ID or an object's address. Then no key repeated and the invariant could not fail.

## [0.4.0] - 2026-12-22

Tests that passed with 0.3.0 may fail: timeout runs are on by default, so code that retries blindly after a timeout, or marks a payment failed that the provider executed, now fails its invariants. Pass `timeouts=False` to `powercut.run` to leave them out.

### Added

- Timeout runs: each HTTP call gets a run in which the request reaches the provider, the code gets `requests.exceptions.ReadTimeout` or `httpx.ReadTimeout` instead of the response, and the scenario goes on, then recovery and the invariants run. Reports list them as `timeout N/M` after the crash points. `timeouts=False` on `powercut.run` turns them off, and `--powercut-timeout N` runs only timeout N, as `--powercut-step` does for crash points.
- `--powercut-step N` runs only crash point N of each `powercut.run`, after the run without a crash. Its failed invariants, and errors in invariants or `recover()`, raise where they happen instead of going into the report, so `--pdb` and breakpoints stop there.
- With `-v`, a report ends with every step and timeout of the scenario, the failing ones marked.
- `effects=` on `powercut.run` names other functions with side effects by dotted path, such as a Celery task's `delay` or an SMS client, as for `mock.patch`. Each call is a step, before and after, and is refused after a crash. Calls are recorded in `powercut.calls` as `EffectCall`, and the ready-made invariants check them by path.

### Changed

- An error other than a failed assertion in an invariant, such as a `KeyError` on state a crash left behind, is reported under its crash point with the line that raised it, and the other crash points are still checked. It stopped the whole run. In the run without a crash, it is still raised, as it most likely means a bug in the test.

### Fixed

- Writes that start with a comment, MySQL and SQLite's `REPLACE INTO`, PostgreSQL's `MERGE INTO`, and writes in a `WITH` statement, in its main statement or in a common table expression, are steps. They ran without a crash point and were not refused after a crash.

## [0.3.0] - 2026-12-22

Tests that passed with 0.2.0 may fail or report differently: commits are new steps, so step lists and reports change; a scenario without steps fails; a ready-made invariant whose call is never sent fails; and requests that time out appear in `powercut.sent`. Each such failure points to a test that proved less than it seemed.

### Added

- `same_idempotency_key` in `pytest_powercut.invariants`: nothing done twice with a provider that deduplicates by idempotency key. Every request must have a key, each operation one key, and each key one operation. A new key is accepted after a request the provider rejected with a 4xx status other than 409. `at_most_once` fails on such a provider's safe retries, as it counts requests sent, not executed.
- `status_code` and `headers` on the requests in `powercut.sent`. Headers are case-insensitive.

### Changed

- `SentRequest` has two new required fields, `status_code` and `headers`, so code that creates one, such as a test of an invariant, must pass them.
- A request whose sending raised after connecting, such as on a timeout or a dropped connection, is recorded in `powercut.sent` with `status_code` None, since the provider may have executed it. It was left out. Requests that failed to connect, such as a refused connection or a failed DNS lookup, are still left out.

### Fixed

- Commits are crash points. A step after each commit of a transaction that wrote, labelled `after COMMIT`, tests the state where a transaction has committed and the next step has not run. A crash after a write inside a transaction rolls it back, so this state was never tested before, including for Django operations that run in their own transaction, such as `delete()`. `on_commit` callbacks of a transaction committed at the crash do not run.
- A transaction managed with `set_autocommit(False)` is rolled back when a crash ends the scenario, as on a real crash. Recovery and invariants saw its uncommitted writes.
- A scenario without steps fails instead of passing. A provider faked with a mocked client or a patched `requests.post` makes no HTTP request, so powercut had nothing to crash and the test proved nothing.
- A test fails if a ready-made invariant checks a call that no run sends, and the report lists the calls that were sent. A call with a typo matched no request, so the invariant held at every crash point. Calls sent only by recovery after a crash count as sent.
- An invariant without a `__name__`, such as a `functools.partial` or a callable object, is named in reports by its function or class. A failing one raised `AttributeError`, hiding the violation.
- HTTP step labels replace short provider IDs, such as `pay_01f93c15`, with `{id}`: an optional prefix, then eight or more letters and digits. Such IDs, generated per run, made crash points fail as not reached.

## [0.2.0] - 2026-12-21

### Added

- `powercut.sent`: the HTTP requests that reached a provider in the current run, recovery included, for invariants to read.
- Ready-made invariants in `pytest_powercut.invariants` for the three classic rules: `at_most_once` (nothing done twice), `every_call_recorded` (nothing lost) and `nothing_left` (nothing half done).
- An Agent Skill, `skills/powercut/SKILL.md`, that tells coding agents when and how to write a powercut test.
- Type hints and a `py.typed` marker. `Powercut`, `PowercutWarning`, `Crash` and `SentRequest` can be imported from `pytest_powercut`.
- The test suite runs on PostgreSQL, MySQL, Windows and macOS.

### Fixed

- In a Django project, tests without database access, such as scenarios that only make HTTP calls, no longer fail with "Database access not allowed". Following pytest-django, powercut uses no database unless the test has the `django_db` marker or a database fixture.
- On Windows, the report no longer fails for code on a different drive from the working directory: such locations are shown as absolute paths.

## [0.1.1] - 2026-12-16

### Fixed

- HTTP step labels replace path segments generated per run, such as UUIDs, numbers and provider IDs, with `{id}`, and drop the query string and credentials. Such values made every crash run look like a different path, and could expose secrets in reports.
- An exception from `recover()`, or from the scenario during a crash run, is reported under its crash point with the line that raised it, and later crash points are still checked. An exception that replaces the crash counts as the crash.

## [0.1.0] - 2026-12-16

Initial release.

### Added

- The `powercut` fixture, with `run(scenario, *, setup, recover, invariants)`: it discovers the steps of a scenario, crashes at each one in turn, runs recovery and checks the invariants.
- Steps after each Django ORM write, and before and after each `requests` and `httpx.Client` call.
- Writes and HTTP calls attempted after a crash are refused, and reported under a failing crash point or as a `PowercutWarning`.
- A failure report grouped by crash point, with the line of code that performed each step. Crash points a run does not reach, and crashes caught by the code under test, are reported.
- Between runs, the databases the test may use are flushed as Django's transactional tests do.

[Unreleased]: https://github.com/byabasaija/pytest-powercut/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/byabasaija/pytest-powercut/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/byabasaija/pytest-powercut/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/byabasaija/pytest-powercut/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/byabasaija/pytest-powercut/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/byabasaija/pytest-powercut/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/byabasaija/pytest-powercut/releases/tag/v0.1.0
