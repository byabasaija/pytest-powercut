import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit

# Called with an effect before it happens; raises to refuse it after a crash.
BeforeEffect = Callable[[str], None]
# Called with a step label; raises to crash at that step.
OnStep = Callable[[str], None]

# Path segments that are likely generated per run: UUIDs, numbers, and long
# tokens such as provider IDs. Runs are compared by step label, so these must
# not appear in it.
GENERATED = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|\d+"
    r"|(?=[\w-]*\d)[\w-]{16,}",
    re.IGNORECASE,
)


def call_label(method: str, url: object) -> str:
    """Return "METHOD url" with generated path segments replaced by {id}.

    Credentials and the query string are dropped: they may hold generated
    values or secrets, which must not appear in reports.
    """
    parts = urlsplit(str(url))
    host = parts.netloc.rpartition("@")[2]
    path = "/".join(
        "{id}" if GENERATED.fullmatch(segment) else segment
        for segment in parts.path.split("/")
    )
    return f"{method} {parts.scheme}://{host}{path}"


@contextmanager
def watch_send(
    client_class: Any, before_effect: BeforeEffect, on_step: OnStep
) -> Iterator[None]:
    """Patch client_class.send to report each request.

    Calls before_effect(effect) before anything else, then on_step(label)
    before the request is sent and after the response arrives.

    `send` sits above the transport, which is what mocking libraries such as
    `responses` and `respx` replace, so existing mocks keep working.
    """
    original_send = client_class.send

    def send(client: Any, request: Any, **kwargs: Any) -> Any:
        call = call_label(request.method, request.url)
        before_effect(call)
        on_step(f"before {call}")
        response = original_send(client, request, **kwargs)
        on_step(f"after {call} (response lost)")
        return response

    client_class.send = send
    try:
        yield
    finally:
        client_class.send = original_send
