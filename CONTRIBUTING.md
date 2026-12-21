# Contributing

Thanks for your interest in powercut. It's early, so the code and these notes will change.

## Before you start

Open an issue before a large pull request, so we can agree on the approach first. Small fixes (typos, docs, obvious bugs) can go straight to a pull request.

powercut keeps a small scope on purpose: one fixture, no config file, no command of its own beyond a pytest option for debugging. If a change adds a new framework or mode, please discuss it in an issue first.

## Development setup

powercut uses [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/byabasaija/pytest-powercut.git
cd pytest-powercut
uv sync
uv run pytest
uv run ruff check .
uv run ruff format .
uv run mypy
```

`pytest example/` has one failing test by design: it shows the bug powercut finds. `uv run pytest` checks that it fails as expected.

## Pull requests

- Keep each pull request to one change.
- Add or update tests for behaviour changes.
- Make sure `uv run pytest`, `uv run ruff check .` and `uv run mypy` pass.
