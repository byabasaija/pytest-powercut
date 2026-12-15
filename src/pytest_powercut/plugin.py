import pytest

from pytest_powercut import _django_orm, _requests
from pytest_powercut._report import Step, format_report, project_frame


class Crash(BaseException):
    """A simulated process death.

    It derives from BaseException so that `except Exception` in application
    code cannot catch it, just as no handler runs when a process is killed.
    """


class Powercut:
    def __init__(self):
        self.steps = []

    def run(self, scenario, *, setup=None, recover=None, invariants=()):
        """Crash the scenario at every step and check the invariants each time.

        Before each run the database is emptied and setup() is called. After
        the crash, recover() runs, then every invariant. The first run has no
        crash: it finds the steps and checks the invariants hold without one.
        """
        failures = {}
        steps = self._run_once(setup, scenario, recover, invariants, failures)
        self.steps = [step.label for step in steps]
        for index in range(len(steps)):
            self._run_once(setup, scenario, recover, invariants, failures, index)
        if failures:
            pytest.fail(format_report(steps, failures), pytrace=False)

    def _run_once(self, setup, scenario, recover, invariants, failures, crash_at=None):
        steps = []

        def on_step(label):
            steps.append(Step(label, project_frame()))
            if len(steps) - 1 == crash_at:
                raise Crash(label)

        _django_orm.reset()
        if setup:
            setup()

        try:
            with (
                _django_orm.watch_writes(on_step),
                _requests.watch_calls(on_step),
            ):
                scenario()
        except Crash:
            pass
        else:
            if crash_at is not None and len(steps) > crash_at:
                failures.setdefault(crash_at, []).append(
                    "the crash was caught by the code under test "
                    "(for example, by a bare except)"
                )
                return steps

        if recover:
            recover()

        for invariant in invariants:
            try:
                invariant()
            except AssertionError as error:
                message = str(error).splitlines()[0] if str(error) else "failed"
                failures.setdefault(crash_at, []).append(
                    f"{invariant.__name__}: {message}"
                )
        return steps


@pytest.fixture
def powercut():
    return Powercut()
