from contextlib import AbstractContextManager, nullcontext
from typing import Any

from pytest_powercut._http import (
    TIMEOUT_MESSAGE,
    BeforeEffect,
    OnSent,
    OnStep,
    TimesOut,
    never,
    watch_send,
)

try:
    import requests
    from urllib3.exceptions import ConnectTimeoutError
except ImportError:
    requests = None  # type: ignore[assignment]


def watch_calls(
    before_effect: BeforeEffect,
    on_step: OnStep,
    on_sent: OnSent,
    times_out: TimesOut = never,
) -> AbstractContextManager[None]:
    if requests is None:
        return nullcontext()
    return watch_send(
        requests.Session,
        before_effect,
        on_step,
        on_sent,
        times_out,
        _not_connected,
        _read_timeout,
    )


def _read_timeout(request: Any) -> Exception:
    return requests.exceptions.ReadTimeout(TIMEOUT_MESSAGE, request=request)


def _not_connected(error: Exception) -> bool:
    """Whether the request failed before a connection was made: refused, not
    resolved or timed out while connecting."""
    if isinstance(error, requests.exceptions.ConnectTimeout):
        return True
    reason = getattr(error.args[0], "reason", None) if error.args else None
    return isinstance(error, requests.exceptions.ConnectionError) and isinstance(
        reason, ConnectTimeoutError
    )
