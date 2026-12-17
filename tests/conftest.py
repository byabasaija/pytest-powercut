import pytest

pytest_plugins = ["pytester"]

CONFTEST = """
    import pytest
    import requests
    import responses

    URL = "https://provider.test/charges"


    @pytest.fixture
    def provider():
        with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
            mock.post(URL, json={"status": "succeeded"})
            mock.get(URL, json=[])
            yield mock


    @pytest.fixture
    def ledger():
        return []


    @pytest.fixture
    def setup(provider, ledger):
        def setup():
            provider.calls.reset()
            ledger.clear()

        return setup


    @pytest.fixture
    def charge(ledger):
        def charge():
            requests.post(URL)
            ledger.append("charge")

        return charge


    @pytest.fixture
    def charges_are_recorded(provider, ledger):
        def charges_are_recorded():
            charged = len(provider.calls)
            assert charged == len(ledger), f"charged {charged}, recorded {len(ledger)}"

        return charges_are_recorded
"""


@pytest.fixture
def project(pytester):
    pytester.makeconftest(CONFTEST)
    return pytester
