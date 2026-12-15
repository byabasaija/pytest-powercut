import pytest

from pytest_powercut import _django_orm, _requests


class Powercut:
    def __init__(self):
        self.steps = []

    def run(self, scenario):
        self.steps = []
        with (
            _django_orm.watch_writes(self.steps.append),
            _requests.watch_calls(self.steps.append),
        ):
            scenario()


@pytest.fixture
def powercut():
    return Powercut()
