import functools
import warnings
from collections.abc import Callable, Sequence

import pytest

from pytest_powercut import _django_orm, _effects, _httpx, _requests
from pytest_powercut._effects import EffectCall, current_calls
from pytest_powercut._http import SentRequest, checked_calls, current_sent
from pytest_powercut._report import (
    Step,
    format_exception,
    format_location,
    format_report,
    project_frame,
)


class Crash(BaseException):
    """A simulated process death.

    It derives from BaseException so that `except Exception` in application
    code cannot catch it, just as no handler runs when a process is killed.
    """


class PowercutWarning(UserWarning):
    """Code under test ran after a crash, which a real crash would prevent."""


# A function called with no arguments; its return value is ignored.
Action = Callable[[], object]

NO_STEPS = (
    "found no steps: the scenario made no database write, HTTP request or "
    "call to a function in effects=. A mocked client or a patched "
    "requests.post makes no HTTP request: fake providers at the HTTP level "
    "instead, or name the function in effects="
)


class Powercut:
    def __init__(
        self,
        databases: Sequence[str] = (),
        *,
        only_step: int | None = None,
        list_steps: bool = False,
    ) -> None:
        self.databases = databases
        # From --powercut-step: the number of the one crash point to run.
        self.only_step = only_step
        self.list_steps = list_steps
        self.steps: list[str] = []
        # The requests that reached a provider in the current run, recovery
        # included; for invariants.
        self.sent: list[SentRequest] = []
        # The same for calls to the functions in effects=.
        self.calls: list[EffectCall] = []

    def run(
        self,
        scenario: Action,
        *,
        setup: Action | None = None,
        recover: Action | None = None,
        invariants: Sequence[Action] = (),
        effects: Sequence[str] = (),
    ) -> None:
        """Crash the scenario at every step and check the invariants each time.

        Before each run the database is emptied and setup() is called. After
        the crash, recover() runs, then every invariant. The first run has no
        crash: it finds the steps and checks the invariants hold without one.
        A scenario without steps fails, since there is nothing to crash.

        `effects` names other functions with side effects, such as
        "app.tasks.notify.delay", by dotted path where the code looks them
        up, as for `mock.patch`. Each call to one is a step, as an HTTP call
        is.

        Writes, HTTP calls and effects attempted after the crash, such as in
        finally blocks, are refused, since on a real crash no further code
        runs. An exception that replaces the crash counts as the crash. An
        exception from an invariant is reported under its crash point; in the
        run without a crash, it is raised, as one from the scenario is.
        """
        try:
            targets = _effects.resolve(effects)
        except LookupError as error:
            pytest.fail(str(error), pytrace=False)
        runs = _Runs(
            self.databases,
            setup,
            scenario,
            recover,
            invariants,
            targets,
            self.sent,
            self.calls,
        )
        checked: set[str] = set()
        sent_token = current_sent.set(self.sent)
        calls_token = current_calls.set(self.calls)
        checked_token = checked_calls.set(checked)
        try:
            steps = runs.run_once()
            self.steps = [step.label for step in steps]
            if not steps:
                runs.failures.setdefault(None, []).insert(0, NO_STEPS)
            for index in self._crash_points(steps, runs):
                runs.run_once(index, steps[index].label)
        finally:
            current_sent.reset(sent_token)
            current_calls.reset(calls_token)
            checked_calls.reset(checked_token)

        for index, events in runs.after_crash.items():
            if index in runs.failures:
                runs.failures[index][:0] = events
                continue
            for event in events:
                warnings.warn(
                    f"crash {steps[index].label}: {event}; "
                    "on a real crash this code never runs",
                    PowercutWarning,
                    stacklevel=2,
                )

        # A call no run sends, such as one with a typo, would make the
        # invariants that check it hold at every crash point.
        # A single crash point does not run every recovery, so its calls may
        # be sent only in the others.
        sent_calls = sorted(runs.sent_calls)
        never_sent = [
            f"{call}: checked by an invariant, but sent in no run; "
            f"sent: {', '.join(sent_calls) or 'none'}"
            for call in sorted(checked - runs.sent_calls)
            if self.only_step is None
        ]
        if runs.failures or never_sent:
            report = format_report(steps, runs.failures, never_sent, self.list_steps)
            pytest.fail(report, pytrace=False)

    def _crash_points(self, steps: Sequence[Step], runs: "_Runs") -> Sequence[int]:
        if self.only_step is None:
            return range(len(steps))
        if not 1 <= self.only_step <= len(steps):
            pytest.fail(
                f"--powercut-step {self.only_step}: the scenario has "
                f"{len(steps)} step{'' if len(steps) == 1 else 's'}",
                pytrace=False,
            )
        # Errors raise where they happen, so that --pdb stops there.
        runs.raise_errors = True
        return [self.only_step - 1]


class _Runs:
    """The runs of one scenario and what they found, by crash point index."""

    def __init__(
        self,
        databases: Sequence[str],
        setup: Action | None,
        scenario: Action,
        recover: Action | None,
        invariants: Sequence[Action],
        targets: Sequence[_effects.Target],
        sent: list[SentRequest],
        calls: list[EffectCall],
    ) -> None:
        self.databases = databases
        self.setup = setup
        self.scenario = scenario
        self.recover = recover
        self.invariants = invariants
        self.targets = targets
        self.sent = sent
        self.calls = calls
        self.failures: dict[int | None, list[str]] = {}
        # Whether errors in crash runs raise instead of being reported.
        self.raise_errors = False
        # The calls sent in any run, recovery included.
        self.sent_calls: set[str] = set()
        self.after_crash: dict[int, list[str]] = {}

    def run_once(
        self, crash_at: int | None = None, expected: str | None = None
    ) -> list[Step]:
        try:
            return self._run_once(crash_at, expected)
        finally:
            self.sent_calls.update(request.call for request in self.sent)
            self.sent_calls.update(call.call for call in self.calls)

    def _run_once(self, crash_at: int | None, expected: str | None) -> list[Step]:
        steps: list[Step] = []
        crashed = False

        def fail(message: str) -> None:
            self.failures.setdefault(crash_at, []).append(message)

        def before_effect(effect: str) -> None:
            # Only a crash run crashes, so crash_at is set.
            if crashed and crash_at is not None:
                self.after_crash.setdefault(crash_at, []).append(
                    f"refused after the crash: {effect} "
                    f"at {format_location(project_frame())}"
                )
                raise Crash(effect)

        def on_step(label: str) -> None:
            nonlocal crashed
            steps.append(Step(label, project_frame()))
            if len(steps) - 1 == crash_at:
                crashed = True
                raise Crash(label)

        self.sent.clear()
        self.calls.clear()
        _django_orm.reset(self.databases)
        if self.setup:
            self.setup()

        unwound = False
        try:
            with (
                _django_orm.watch_writes(self.databases, before_effect, on_step),
                _requests.watch_calls(before_effect, on_step, self.sent.append),
                _httpx.watch_calls(before_effect, on_step, self.sent.append),
                _effects.watch(self.targets, before_effect, on_step, self.calls.append),
            ):
                self.scenario()
        except Crash:
            unwound = True
        except Exception as error:
            if crash_at is None:
                raise
            if not crashed:
                fail(f"scenario raised {format_exception(error)}")
                return steps
            unwound = True
            self.after_crash.setdefault(crash_at, []).append(
                f"the crash was turned into {format_exception(error)}"
            )

        if crash_at is not None:
            problem = _unusable_crash_run(steps, crash_at, expected, unwound)
            if problem:
                fail(problem)
                return steps

        if self.recover:
            try:
                with (
                    _requests.watch_calls(_ignore, _ignore, self.sent.append),
                    _httpx.watch_calls(_ignore, _ignore, self.sent.append),
                    _effects.watch(self.targets, _ignore, _ignore, self.calls.append),
                ):
                    self.recover()
            except Exception as error:
                if self.raise_errors:
                    raise
                fail(f"recover raised {format_exception(error)}")
                return steps

        for invariant in self.invariants:
            try:
                invariant()
            except AssertionError as error:
                if self.raise_errors and crash_at is not None:
                    raise
                message = str(error).splitlines()[0] if str(error) else "failed"
                fail(f"{_name(invariant)}: {message}")
            except Exception as error:
                # Without a crash, an error is most likely a bug in the test.
                if crash_at is None or self.raise_errors:
                    raise
                fail(f"{_name(invariant)} raised {format_exception(error)}")
        return steps


def _name(invariant: Action) -> str:
    """Name an invariant in reports; partials and callable objects have no
    __name__ of their own."""
    if isinstance(invariant, functools.partial):
        return _name(invariant.func)
    return getattr(invariant, "__name__", None) or type(invariant).__name__


def _ignore(label: str) -> None:
    """Recovery is not crashed: its calls are recorded, but are not steps."""


def _unusable_crash_run(
    steps: Sequence[Step], crash_at: int, expected: str | None, unwound: bool
) -> str | None:
    """Explain why a crash run cannot be checked, or return None if it can."""
    if len(steps) <= crash_at:
        count = f"{len(steps)} step{'' if len(steps) == 1 else 's'}"
        return f"not reached: this run took a different path and ended after {count}"
    if steps[crash_at].label != expected:
        return (
            "not reached: this run took a different path and reached "
            f'"{steps[crash_at].label}" instead'
        )
    if not unwound:
        return (
            "the crash was caught by the code under test "
            "(for example, by a bare except)"
        )
    return None


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.getgroup("powercut").addoption(
        "--powercut-step",
        type=int,
        metavar="N",
        help="run only crash point N of each powercut.run, to debug it: "
        "failures raise where they happen, such as for --pdb",
    )


@pytest.fixture
def powercut(request: pytest.FixtureRequest) -> Powercut:
    return Powercut(
        databases=_django_orm.allowed_databases(request.node),
        only_step=request.config.getoption("powercut_step"),
        list_steps=request.config.getoption("verbose") > 0,
    )
