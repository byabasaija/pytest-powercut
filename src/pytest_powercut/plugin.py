import pytest


class Powercut:
    def run(self, scenario):
        scenario()


@pytest.fixture
def powercut():
    return Powercut()
