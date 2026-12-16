from contextlib import nullcontext

from pytest_powercut._http import watch_send

try:
    import httpx
except ImportError:
    httpx = None


def watch_calls(before_effect, on_step):
    """Watch the synchronous client; AsyncClient is not supported yet."""
    if httpx is None:
        return nullcontext()
    return watch_send(httpx.Client, before_effect, on_step)
