"""Ready-made invariants for the three classic rules.

Nothing done twice, nothing lost, nothing left half done. Each returns a
function to pass in `invariants=`. The calls they check are matched by
`call`, as shown in step labels: an HTTP call such as
"POST https://provider.example/payouts", whose records are `SentRequest`, or
a function in `effects=` such as "app.sms.send", whose records are
`EffectCall`.
"""

from collections import Counter
from collections.abc import Callable, Hashable, Iterable
from typing import Any

from pytest_powercut._effects import EffectCall, current_calls, current_in_flight
from pytest_powercut._http import SentRequest, checked_calls, current_sent

Invariant = Callable[[], None]
Record = SentRequest | EffectCall


def at_most_once(
    call: str, *, key: Callable[[Any], Hashable], allow_in_flight: bool = False
) -> Invariant:
    """Nothing done twice: no two sent requests or calls for `call` share a key.

    For a provider that executes every request it receives. One that
    deduplicates by idempotency key makes a retry safe: check
    `same_idempotency_key` instead.

    `key` returns what identifies the operation, such as
    `lambda r: r.json()["reference"]` for a request or
    `lambda c: c.kwargs["phone"]` for a call. There is no default: a whole
    request or the repr of the arguments can differ on every attempt, such
    as with a signed body or a request ID, and then nothing ever repeats.

    With `allow_in_flight`, the operation in flight at the crash or timeout
    may be done twice: once by the lost call and once by its retry. That is
    the best a provider without idempotency keys allows, such as most SMS
    and email APIs. Any other repeat still fails.
    """

    def check() -> None:
        records = _sent(call)
        counts = Counter(key(record) for record in records)
        in_flight = current_in_flight.get()
        retried = (
            key(in_flight)
            if allow_in_flight and in_flight is not None and in_flight.call == call
            else None
        )
        repeated = [
            (value, count)
            for value, count in counts.items()
            if count > (2 if retried is not None and value == retried else 1)
        ]
        if repeated:
            value, count = repeated[0]
            raise AssertionError(
                f"{_verb(records)} {count} times with key {_short(value)}"
            )

    check.__name__ = f"at_most_once {call}"
    return check


def same_idempotency_key(
    call: str,
    *,
    per: Callable[[Any], Hashable],
    header: str | None = None,
    key: Callable[[Any], Hashable | None] | None = None,
) -> Invariant:
    """Nothing done twice, with a provider that deduplicates by idempotency
    key: every request for `call` has a key, each operation has one key, and
    each key belongs to one operation.

    `per` identifies the operation, such as
    `per=lambda r: r.json()["reference"]`. Give the key as a `header`, such as
    `header="Idempotency-Key"`, or read it with `key`, which returns None when
    the request has none. A retry with a new key would be executed again, and
    an operation that reuses another's key would be dropped as a duplicate.
    A retry with a new key is accepted after a request the provider rejected
    with a 4xx status, which it did not execute, except 409, which providers
    return while a request with the same key is still running. For an effect,
    read the key with `key`.
    """
    if (header is None) == (key is None):
        raise TypeError("same_idempotency_key needs one of header or key")

    def key_of(record: Record) -> Hashable | None:
        if key is not None:
            return key(record)
        if isinstance(record, EffectCall):
            raise TypeError(f"{call} is an effect, not an HTTP call: pass key=")
        assert header is not None  # checked above
        return record.headers.get(header)

    def check() -> None:
        keys: dict[Hashable, list[Hashable]] = {}
        operations: dict[Hashable, list[Hashable]] = {}
        for request in _sent(call):
            operation, value = per(request), key_of(request)
            if value is None:
                raise AssertionError(f"sent without a key for {_short(operation)}")
            if not _rejected(request):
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


def every_call_recorded(call: str, *, recorded: Callable[[Any], object]) -> Invariant:
    """Nothing lost: `recorded(record)` is true for every sent request or call
    for `call`."""

    def check() -> None:
        records = _sent(call)
        missing = [record for record in records if not recorded(record)]
        if missing:
            raise AssertionError(
                f"{len(missing)} of {len(records)} "
                f"{'calls' if _verb(records) == 'called' else 'sent'} not recorded, "
                f"such as {_short(_content(missing[0]))}"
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


def _sent(call: str) -> list[Record]:
    sent = current_sent.get(None)
    if sent is None:
        raise RuntimeError("powercut invariants only work inside powercut.run")
    checked_calls.get().add(call)
    records: list[Record] = [*sent, *current_calls.get()]
    return [record for record in records if record.call == call]


def _content(record: Record) -> object:
    """The body of a request, or the arguments of a call as written."""
    if isinstance(record, SentRequest):
        return record.body
    arguments = [repr(value) for value in record.args]
    arguments += [f"{name}={value!r}" for name, value in record.kwargs.items()]
    return f"({', '.join(arguments)})"


def _verb(records: list[Record]) -> str:
    return "called" if records and isinstance(records[0], EffectCall) else "sent"


def _rejected(record: Record) -> bool:
    status = getattr(record, "status_code", None)
    return status is not None and 400 <= status < 500 and status != 409


def _add(values: list[Hashable], value: Hashable) -> None:
    if value not in values:
        values.append(value)


def _list(values: Iterable[object]) -> str:
    return ", ".join(_short(value) for value in values)


def _short(value: object, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."
