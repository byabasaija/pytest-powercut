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
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]


def watch_calls(
    before_effect: BeforeEffect,
    on_step: OnStep,
    on_sent: OnSent,
    times_out: TimesOut = never,
) -> AbstractContextManager[None]:
    """Watch the synchronous client; AsyncClient is not supported yet."""
    if httpx is None:
        return nullcontext()
    return watch_send(
        httpx.Client,
        before_effect,
        on_step,
        on_sent,
        times_out,
        _not_connected,
        _read_timeout,
    )


def _read_timeout(request: Any) -> Exception:
    return httpx.ReadTimeout(TIMEOUT_MESSAGE, request=request)


def _not_connected(error: Exception) -> bool:
    """Whether the request failed before a connection was made."""
    return isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout))
