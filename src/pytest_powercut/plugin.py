import functools
import warnings
from collections.abc import Callable, Iterator, Sequence

import pytest

from pytest_powercut import _django_orm, _effects, _httpx, _requests
from pytest_powercut._effects import EffectCall, current_calls, current_in_flight
from pytest_powercut._http import SentRequest, checked_calls, current_sent
from pytest_powercut._report import (
    Point,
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
        only_timeout: int | None = None,
        list_steps: bool = False,
        test_id: str | None = None,
    ) -> None:
        self.databases = databases
        # The pytest node ID of the test, for the command that reruns a point.
        self.test_id = test_id
        # From --powercut-step and --powercut-timeout: the number of the one
        # crash point or timeout to run.
        self.only_step = only_step
        self.only_timeout = only_timeout
        self.list_steps = list_steps
        self.steps: list[str] = []
        # The requests that reached a provider in the current run, recovery
        # included; for invariants.
        self.sent: list[SentRequest] = []
        # The same for calls to the functions in effects=.
        self.calls: list[EffectCall] = []
        # The tables written so far in this test, by database alias, across
        # its powercut.run calls; each run starts with them empty.
        self.tables: dict[str, set[str]] = {}
        # For --powercut-step and --powercut-timeout: whether a run() had
        # the point, and the most steps or HTTP calls one had.
        self.picked = False
        self.most: int | None = None

    @property
    def in_flight(self) -> SentRequest | EffectCall | None:
        """The request or call in flight at the crash or timeout of the
        current run: sent, but its response or result lost. None in the run
        without a crash and at a crash before a call. Read it in invariants."""
        return current_in_flight.get()

    def run(
        self,
        scenario: Action,
        *,
        setup: Action | None = None,
        recover: Action | None = None,
        invariants: Sequence[Action] = (),
        effects: Sequence[str] = (),
        timeouts: bool = True,
        reset: Action | None = None,
    ) -> None:
        """Crash the scenario at every step and check the invariants each time.

        Before each run, the tables that earlier runs wrote are emptied and
        setup() is called. Create test data in setup(), not before run():
        later runs would not see rows created before it in those tables. After
        the crash, recover() runs, then every invariant. The first run has no
        crash: it finds the steps and checks the invariants hold without one.
        A scenario without steps fails, since there is nothing to crash.

        `reset` replaces the emptying of written tables and is called before
        every run, the first included: for example, for writes powercut does
        not see, or a database role that cannot see every row. Pass
        `powercut.flush` to empty every table, as Django's flush does.

        `effects` names other functions with side effects, such as
        "app.tasks.notify.delay", by dotted path where the code looks them
        up, as for `mock.patch`. Each call to one is a step, as an HTTP call
        is.

        Writes, HTTP calls and effects attempted after the crash, such as in
        finally blocks, are refused, since on a real crash no further code
        runs. An exception that replaces the crash counts as the crash. An
        exception from an invariant is reported under its crash point; in the
        run without a crash, it is raised, as one from the scenario is.

        Unless `timeouts` is false, each HTTP call also gets a timeout run:
        the request reaches the provider, the code gets a read timeout
        instead of the response and keeps running, then recover() and the
        invariants run. An exception the timeout leads to ends the scenario,
        as it would end a real request, and is not a failure.
        """
        try:
            targets = _effects.resolve(effects)
        except LookupError as error:
            pytest.fail(str(error), pytrace=False)
        if self.only_timeout is not None and not timeouts:
            pytest.fail(
                "--powercut-timeout: this powercut.run has timeouts=False",
                pytrace=False,
            )
        runs = _Runs(
            self.databases,
            setup,
            scenario,
            recover,
            invariants,
            targets,
            self.sent,
            self.calls,
            self.tables,
            reset,
        )
        checked: set[str] = set()
        sent_token = current_sent.set(self.sent)
        calls_token = current_calls.set(self.calls)
        in_flight_token = current_in_flight.set(None)
        checked_token = checked_calls.set(checked)
        _django_orm.require_real_commits(self.databases)
        try:
            with _django_orm.track_tables(self.databases, runs.tables):
                steps, http_calls = runs.run_once()
                self.steps = [step.label for step in steps]
                if not steps:
                    runs.failures.setdefault(None, []).insert(0, NO_STEPS)
                if not timeouts:
                    http_calls = []
                for point in self._points(steps, http_calls, runs):
                    runs.run_once(point)
        finally:
            current_sent.reset(sent_token)
            current_calls.reset(calls_token)
            current_in_flight.reset(in_flight_token)
            checked_calls.reset(checked_token)

        for point, events in runs.after_crash.items():
            if point in runs.failures:
                runs.failures[point][:0] = events
                continue
            for event in events:
                warnings.warn(
                    f"crash {point.label}: {event}; "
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
            if self.only_step is None and self.only_timeout is None
        ]
        if runs.failures or never_sent:
            single = self.only_step is not None or self.only_timeout is not None
            report = format_report(
                steps,
                http_calls,
                runs.failures,
                never_sent,
                self.list_steps,
                None if single else self.test_id,
            )
            pytest.fail(report, pytrace=False)

    def flush(self) -> None:
        """Empty every table of the databases the test may use, for reset=."""
        _django_orm.flush(self.databases)

    def _points(
        self, steps: Sequence[Step], http_calls: Sequence[Step], runs: "_Runs"
    ) -> list[Point]:
        crashes = [
            Point("crash", index, step.label) for index, step in enumerate(steps)
        ]
        timeouts = [
            Point("timeout", index, call.label) for index, call in enumerate(http_calls)
        ]
        if self.only_step is not None and self.only_timeout is not None:
            pytest.fail(
                "use one of --powercut-step and --powercut-timeout", pytrace=False
            )
        if self.only_step is not None:
            points, number = crashes, self.only_step
        elif self.only_timeout is not None:
            points, number = timeouts, self.only_timeout
        else:
            return crashes + timeouts
        # A test can call run() several times; only those with the point
        # run it. check_picked() fails the test if none had it.
        self.most = max(self.most or 0, len(points))
        if not 1 <= number <= len(points):
            return []
        self.picked = True
        # Errors raise where they happen, so that --pdb stops there.
        runs.raise_errors = True
        return [points[number - 1]]

    def check_picked(self) -> None:
        """Fail if --powercut-step or --powercut-timeout named a point that
        no run() of the test had."""
        if self.picked or self.most is None:
            return
        step = self.only_step is not None
        option = "--powercut-step" if step else "--powercut-timeout"
        noun = "step" if step else "HTTP call"
        number = self.only_step if step else self.only_timeout
        pytest.fail(
            f"{option} {number}: no powercut.run in this test has "
            f"{_count(number or 0, noun)}; the most is {self.most}",
            pytrace=False,
        )


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


class _Runs:
    """The runs of one scenario and what they found, by point."""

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
        tables: dict[str, set[str]],
        reset: Action | None,
    ) -> None:
        self.databases = databases
        self.reset = reset
        self.setup = setup
        self.scenario = scenario
        self.recover = recover
        self.invariants = invariants
        self.targets = targets
        self.sent = sent
        self.calls = calls
        self.failures: dict[Point | None, list[str]] = {}
        # Whether errors in crash and timeout runs raise instead of being
        # reported.
        self.raise_errors = False
        # The calls sent in any run, recovery included.
        self.sent_calls: set[str] = set()
        self.after_crash: dict[Point, list[str]] = {}
        self.tables = tables

    def run_once(self, point: Point | None = None) -> tuple[list[Step], list[Step]]:
        """Run once, crashing or timing out at point; return the steps and
        the HTTP calls of the scenario."""
        try:
            return self._run_once(point)
        finally:
            self.sent_calls.update(request.call for request in self.sent)
            self.sent_calls.update(call.call for call in self.calls)

    def _run_once(self, point: Point | None) -> tuple[list[Step], list[Step]]:
        crash_at = point.index if point and point.kind == "crash" else None
        timeout_at = point.index if point and point.kind == "timeout" else None
        steps: list[Step] = []
        http_calls: list[Step] = []
        crashed = timed_out = False
        # The last request or call sent, until the next step.
        just_sent: SentRequest | EffectCall | None = None
        current_in_flight.set(None)

        def fail(message: str) -> None:
            self.failures.setdefault(point, []).append(message)

        def before_effect(effect: str) -> None:
            # Only a crash run crashes, so point is set.
            if crashed and point is not None:
                self.after_crash.setdefault(point, []).append(
                    f"refused after the crash: {effect} "
                    f"at {format_location(project_frame())}"
                )
                raise Crash(effect)

        def on_step(label: str) -> None:
            nonlocal crashed, just_sent
            sent, just_sent = just_sent, None
            steps.append(Step(label, project_frame()))
            if len(steps) - 1 == crash_at:
                crashed = True
                if sent and label.startswith(f"after {sent.call} ("):
                    current_in_flight.set(sent)
                raise Crash(label)

        def on_sent(request: SentRequest) -> None:
            nonlocal just_sent
            self.sent.append(request)
            just_sent = request
            if timed_out and current_in_flight.get() is None:
                current_in_flight.set(request)

        def on_called(call: EffectCall) -> None:
            nonlocal just_sent
            self.calls.append(call)
            just_sent = call

        def times_out(call: str) -> bool:
            nonlocal timed_out
            http_calls.append(Step(call, project_frame()))
            if point and len(http_calls) - 1 == timeout_at and call == point.label:
                timed_out = True
                return True
            return False

        self.sent.clear()
        self.calls.clear()
        if self.reset:
            self.reset()
        else:
            _django_orm.empty(self.tables)
        if self.setup:
            self.setup()

        unwound = False
        try:
            with (
                _django_orm.watch_writes(self.databases, before_effect, on_step),
                _requests.watch_calls(before_effect, on_step, on_sent, times_out),
                _httpx.watch_calls(before_effect, on_step, on_sent, times_out),
                _effects.watch(self.targets, before_effect, on_step, on_called),
            ):
                self.scenario()
        except Crash:
            unwound = True
        except Exception as error:
            if point is None:
                raise
            if not (crashed or timed_out):
                fail(f"scenario raised {format_exception(error)}")
                return steps, http_calls
            if crashed:
                unwound = True
                self.after_crash.setdefault(point, []).append(
                    f"the crash was turned into {format_exception(error)}"
                )

        if point is not None:
            reached = steps if point.kind == "crash" else http_calls
            problem = _unusable_run(point, reached, unwound or timed_out)
            if problem:
                fail(problem)
                return steps, http_calls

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
                return steps, http_calls

        for invariant in self.invariants:
            try:
                invariant()
            except AssertionError as error:
                if self.raise_errors and point is not None:
                    raise
                message = str(error).splitlines()[0] if str(error) else "failed"
                fail(f"{_name(invariant)}: {message}")
            except Exception as error:
                # Without a crash, an error is most likely a bug in the test.
                if point is None or self.raise_errors:
                    raise
                fail(f"{_name(invariant)} raised {format_exception(error)}")
        return steps, http_calls


def _name(invariant: Action) -> str:
    """Name an invariant in reports; partials and callable objects have no
    __name__ of their own."""
    if isinstance(invariant, functools.partial):
        return _name(invariant.func)
    return getattr(invariant, "__name__", None) or type(invariant).__name__


def _ignore(label: str) -> None:
    """Recovery is not crashed: its calls are recorded, but are not steps."""


def _unusable_run(point: Point, reached: Sequence[Step], done: bool) -> str | None:
    """Explain why a crash or timeout run cannot be checked, or return None
    if it can."""
    noun = "step" if point.kind == "crash" else "HTTP call"
    if len(reached) <= point.index:
        return (
            "not reached: this run took a different path and ended after "
            f"{_count(len(reached), noun)}"
        )
    if reached[point.index].label != point.label:
        return (
            "not reached: this run took a different path and reached "
            f'"{reached[point.index].label}" instead'
        )
    if not done:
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
    parser.getgroup("powercut").addoption(
        "--powercut-timeout",
        type=int,
        metavar="N",
        help="run only timeout N of each powercut.run, to debug it, "
        "as --powercut-step does",
    )


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    # Runs only if the test passed: then a point named on the command line
    # that no run() had would go unnoticed.
    result = yield
    fixture = getattr(item, "funcargs", {}).get("powercut")
    if isinstance(fixture, Powercut):
        fixture.check_picked()
    return result


@pytest.fixture
def powercut(request: pytest.FixtureRequest) -> Powercut:
    return Powercut(
        databases=_django_orm.allowed_databases(request.node),
        only_step=request.config.getoption("powercut_step"),
        only_timeout=request.config.getoption("powercut_timeout"),
        list_steps=request.config.getoption("verbose") > 0,
        test_id=request.node.nodeid,
    )
