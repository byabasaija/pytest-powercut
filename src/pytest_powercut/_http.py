import json
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

# Called with an effect before it happens; raises to refuse it after a crash.
BeforeEffect = Callable[[str], None]
# Called with a step label; raises to crash at that step.
OnStep = Callable[[str], None]


@dataclass(frozen=True)
class SentRequest:
    """An HTTP request that reached the provider.

    `call` is its method and URL as in step labels, such as
    "POST https://provider.example/payouts/{id}". `status_code` is the
    provider's response; a request it accepted may still not have been
    executed, such as a retry it deduplicated by idempotency key. It is None
    when sending raised after connecting, such as on a timeout: the provider
    may have executed the request all the same. `headers` are case-insensitive.
    """

    call: str
    method: str
    url: str
    body: bytes
    status_code: int | None
    headers: Mapping[str, str] = field(compare=False)

    def json(self) -> Any:
        return json.loads(self.body)


OnSent = Callable[[SentRequest], None]
# Called with a call once its request has reached the provider; returns
# whether to lose the response to a timeout.
TimesOut = Callable[[str], bool]


TIMEOUT_MESSAGE = "read timed out (simulated by powercut)"


def never(call: str) -> bool:
    return False


# The sent requests of the current powercut.run, for ready-made invariants.
current_sent: ContextVar[list[SentRequest]] = ContextVar("current_sent")
# The calls ready-made invariants of the current powercut.run checked, to
# report those never sent in any run.
checked_calls: ContextVar[set[str]] = ContextVar("checked_calls")

# Path segments that are likely generated per run: UUIDs, numbers, long
# tokens, and provider IDs such as "pay_01f93c15": an optional prefix, then
# eight or more letters and digits. Runs are compared by step label, so these
# must not appear in it.
GENERATED = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|\d+"
    r"|(?=[\w-]*\d)[\w-]{16,}"
    r"|(?:[a-z]+[_-])?(?=[a-z0-9]*\d)[a-z0-9]{8,}",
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


def _body(request: Any) -> bytes:
    if hasattr(request, "body"):  # requests
        body = request.body
    else:  # httpx
        try:
            body = request.content
        except RuntimeError:  # a stream that has not been read
            body = None
    if isinstance(body, str):
        return body.encode()
    return body if isinstance(body, bytes) else b""


@contextmanager
def watch_send(
    client_class: Any,
    before_effect: BeforeEffect,
    on_step: OnStep,
    on_sent: OnSent,
    times_out: TimesOut,
    not_connected: Callable[[Exception], bool],
    read_timeout: Callable[[Any], Exception],
) -> Iterator[None]:
    """Patch client_class.send to report each request.

    Calls before_effect(effect) before anything else, then on_step(label)
    before the request is sent. Once it is sent, calls on_sent(request), then
    on_step(label) for the lost response. If times_out(call) is true, the
    response is dropped and read_timeout(request) raised instead.

    `send` sits above the transport, which is what mocking libraries such as
    `responses` and `respx` replace, so existing mocks keep working.
    """
    original_send = client_class.send

    def send(client: Any, request: Any, **kwargs: Any) -> Any:
        call = call_label(request.method, request.url)
        before_effect(call)
        on_step(f"before {call}")

        def sent(status_code: int | None) -> SentRequest:
            return SentRequest(
                call=call,
                method=request.method,
                url=str(request.url),
                body=_body(request),
                status_code=status_code,
                headers=request.headers.copy(),
            )

        try:
            response = original_send(client, request, **kwargs)
        except Exception as error:
            # Once connected, a timeout or a dropped connection says nothing
            # of whether the provider received the request, so it counts as
            # sent.
            if not not_connected(error):
                on_sent(sent(None))
            raise
        if times_out(call):
            response.close()
            on_sent(sent(None))
            raise read_timeout(request)
        on_sent(sent(response.status_code))
        on_step(f"after {call} (response lost)")
        return response

    client_class.send = send
    try:
        yield
    finally:
        client_class.send = original_send
