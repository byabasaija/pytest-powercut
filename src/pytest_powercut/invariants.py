"""Ready-made invariants for the three classic rules.

Nothing done twice, nothing lost, nothing left half done. Each returns a
function to pass in `invariants=`. The calls they check are matched by
`call`, as shown in step labels, such as "POST https://provider.example/payouts".
"""

from collections import Counter
from collections.abc import Callable, Hashable, Iterable

from pytest_powercut._http import SentRequest, current_sent, in_run_without_crash

Invariant = Callable[[], None]


def at_most_once(
    call: str, *, key: Callable[[SentRequest], Hashable] | None = None
) -> Invariant:
    """Nothing done twice: no two sent requests for `call` share a key.

    For a provider that executes every request it receives. One that
    deduplicates by idempotency key makes a retry safe: check
    `same_idempotency_key` instead.

    The key defaults to the whole request: method, URL and body. When the
    body holds values generated per attempt, such as a request ID, pass what
    identifies the operation instead, for example
    `key=lambda r: r.json()["reference"]`.
    """
    key_of = key or (lambda request: (request.method, request.url, request.body))

    def check() -> None:
        counts = Counter(key_of(request) for request in _sent(call))
        repeated = [(value, count) for value, count in counts.items() if count > 1]
        if repeated:
            value, count = repeated[0]
            raise AssertionError(f"sent {count} times with key {_short(value)}")

    check.__name__ = f"at_most_once {call}"
    return check


def same_idempotency_key(
    call: str,
    *,
    per: Callable[[SentRequest], Hashable],
    header: str | None = None,
    key: Callable[[SentRequest], Hashable | None] | None = None,
) -> Invariant:
    """Nothing done twice, with a provider that deduplicates by idempotency
    key: every request for `call` has a key, each operation has one key, and
    each key belongs to one operation.

    `per` identifies the operation, such as
    `per=lambda r: r.json()["reference"]`. Give the key as a `header`, such as
    `header="Idempotency-Key"`, or read it with `key`, which returns None when
    the request has none. A retry with a new key would be executed again, and
    an operation that reuses another's key would be dropped as a duplicate.
    """
    if (header is None) == (key is None):
        raise TypeError("same_idempotency_key needs one of header or key")

    def key_of(request: SentRequest) -> Hashable | None:
        if key is not None:
            return key(request)
        assert header is not None  # checked above
        return request.headers.get(header)

    def check() -> None:
        keys: dict[Hashable, list[Hashable]] = {}
        operations: dict[Hashable, list[Hashable]] = {}
        for request in _sent(call):
            operation, value = per(request), key_of(request)
            if value is None:
                raise AssertionError(f"sent without a key for {_short(operation)}")
            _add(keys.setdefault(operation, []), value)
            _add(operations.setdefault(value, []), operation)
        for operation, values in keys.items():
            if len(values) > 1:
                raise AssertionError(
                    f"{len(values)} keys for {_short(operation)}: {_list(values)}"
                )
        for value, shared in operations.items():
            if len(shared) > 1:
                raise AssertionError(
                    f"key {_short(value)} used for {len(shared)} operations: "
                    f"{_list(shared)}"
                )

    check.__name__ = f"same_idempotency_key {call}"
    return check


def every_call_recorded(
    call: str, *, recorded: Callable[[SentRequest], object]
) -> Invariant:
    """Nothing lost: `recorded(request)` is true for every sent request for `call`."""

    def check() -> None:
        sent = _sent(call)
        missing = [request for request in sent if not recorded(request)]
        if missing:
            raise AssertionError(
                f"{len(missing)} of {len(sent)} sent not recorded, "
                f"such as {_short(missing[0].body)}"
            )

    check.__name__ = f"every_call_recorded {call}"
    return check


def nothing_left(query: Callable[[], Iterable[object]]) -> Invariant:
    """Nothing half done: `query()` returns nothing after recovery.

    Pass a function, such as `lambda: Payout.objects.filter(status="pending")`,
    so that the query runs anew in every run.
    """

    def check() -> None:
        left = list(query())
        if left:
            raise AssertionError(f"{len(left)} left, such as {_short(left[0])}")

    check.__name__ = "nothing_left"
    return check


def _sent(call: str) -> list[SentRequest]:
    sent = current_sent.get(None)
    if sent is None:
        raise RuntimeError("powercut invariants only work inside powercut.run")
    matching = [request for request in sent if request.call == call]
    # A call that is never sent, such as one with a typo, would make the
    # invariant hold at every crash point.
    if not matching and in_run_without_crash.get():
        calls = sorted({request.call for request in sent})
        raise AssertionError(
            f"not sent in the run without a crash; sent: {', '.join(calls) or 'none'}"
        )
    return matching


def _add(values: list[Hashable], value: Hashable) -> None:
    if value not in values:
        values.append(value)


def _list(values: Iterable[object]) -> str:
    return ", ".join(_short(value) for value in values)


def _short(value: object, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."
