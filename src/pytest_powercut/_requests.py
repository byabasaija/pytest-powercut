from contextlib import AbstractContextManager, nullcontext

from pytest_powercut._http import BeforeEffect, OnSent, OnStep, watch_send

try:
    import requests
except ImportError:
    requests = None  # type: ignore[assignment]


def watch_calls(
    before_effect: BeforeEffect, on_step: OnStep, on_sent: OnSent
) -> AbstractContextManager[None]:
    if requests is None:
        return nullcontext()
    return watch_send(requests.Session, before_effect, on_step, on_sent)
