# Changelog

All notable changes to this project are documented in this file. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-16

Initial release.

### Added

- The `powercut` fixture, with `run(scenario, *, setup, recover, invariants)`: it discovers the steps of a scenario, crashes at each one in turn, runs recovery and checks the invariants.
- Steps after each Django ORM write, and before and after each `requests` and `httpx.Client` call.
- Writes and HTTP calls attempted after a crash are refused, and reported under a failing crash point or as a `PowercutWarning`.
- A failure report grouped by crash point, with the line of code that performed each step. Crash points a run does not reach, and crashes caught by the code under test, are reported.
- Between runs, the databases the test may use are flushed as Django's transactional tests do.

[0.1.0]: https://github.com/byabasaija/pytest-powercut/releases/tag/v0.1.0
