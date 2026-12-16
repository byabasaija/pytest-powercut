from contextlib import nullcontext

from pytest_powercut._http import watch_send

try:
    import requests
except ImportError:
    requests = None


def watch_calls(before_effect, on_step):
    if requests is None:
        return nullcontext()
    return watch_send(requests.Session, before_effect, on_step)
