import pytest

from pytest_powercut import _django_orm, _requests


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
        failures = []
        self.steps = self._run_once(setup, scenario, recover, invariants, failures)
        for index in range(len(self.steps)):
            self._run_once(setup, scenario, recover, invariants, failures, index)
        if failures:
            pytest.fail("\n".join(failures), pytrace=False)

    def _run_once(self, setup, scenario, recover, invariants, failures, crash_at=None):
        steps = []
        crashed_at = None

        def on_step(label):
            nonlocal crashed_at
            steps.append(label)
            if len(steps) - 1 == crash_at:
                crashed_at = label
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
            if crashed_at:
                failures.append(f"crash {crashed_at}: caught by the code under test")
                return steps

        if recover:
            recover()

        when = f"crash {crashed_at}" if crashed_at else "no crash"
        for invariant in invariants:
            try:
                invariant()
            except AssertionError as error:
                failures.append(f"{when}: {invariant.__name__} failed: {error}")
        return steps


@pytest.fixture
def powercut():
    return Powercut()
