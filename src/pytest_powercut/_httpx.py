from contextlib import AbstractContextManager, nullcontext

from pytest_powercut._http import BeforeEffect, OnSent, OnStep, watch_send

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]


def watch_calls(
    before_effect: BeforeEffect, on_step: OnStep, on_sent: OnSent
) -> AbstractContextManager[None]:
    """Watch the synchronous client; AsyncClient is not supported yet."""
    if httpx is None:
        return nullcontext()
    return watch_send(httpx.Client, before_effect, on_step, on_sent, _not_connected)


def _not_connected(error: Exception) -> bool:
    """Whether the request failed before a connection was made."""
    return isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout))
