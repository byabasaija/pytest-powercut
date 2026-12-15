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
        self.crashed_at = None

    def run(self, scenario, crash_at=None):
        self.steps = []
        self.crashed_at = None

        def on_step(label):
            self.steps.append(label)
            if len(self.steps) - 1 == crash_at:
                self.crashed_at = label
                raise Crash(label)

        try:
            with (
                _django_orm.watch_writes(on_step),
                _requests.watch_calls(on_step),
            ):
                scenario()
        except Crash:
            pass


@pytest.fixture
def powercut():
    return Powercut()
