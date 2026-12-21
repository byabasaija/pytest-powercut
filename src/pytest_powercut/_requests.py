from contextlib import AbstractContextManager, nullcontext

from pytest_powercut._http import BeforeEffect, OnSent, OnStep, watch_send

try:
    import requests
    from urllib3.exceptions import ConnectTimeoutError
except ImportError:
    requests = None  # type: ignore[assignment]


def watch_calls(
    before_effect: BeforeEffect, on_step: OnStep, on_sent: OnSent
) -> AbstractContextManager[None]:
    if requests is None:
        return nullcontext()
    return watch_send(requests.Session, before_effect, on_step, on_sent, _not_connected)


def _not_connected(error: Exception) -> bool:
    """Whether the request failed before a connection was made: refused, not
    resolved or timed out while connecting."""
    if isinstance(error, requests.exceptions.ConnectTimeout):
        return True
    reason = getattr(error.args[0], "reason", None) if error.args else None
    return isinstance(error, requests.exceptions.ConnectionError) and isinstance(
        reason, ConnectTimeoutError
    )
