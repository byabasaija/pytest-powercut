"""Functions named in `effects=`, such as a task queue or an SMS client,
crashed before and after each call as HTTP calls are."""

import functools
import inspect
import pkgutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any
from unittest import mock

from pytest_powercut._http import BeforeEffect, OnStep, SentRequest


@dataclass(frozen=True)
class EffectCall:
    """A call to a function named in `effects=`.

    `call` is its dotted path, as in step labels. For a method, `args` leave
    out the instance or class it was called on. `exception` is what the call
    raised, or None if it returned: one that raised may have taken effect
    all the same.
    """

    call: str
    args: tuple[Any, ...]
    kwargs: Mapping[str, Any] = field(compare=False)
    exception: Exception | None = field(default=None, compare=False)


OnCalled = Callable[[EffectCall], None]

# The effect calls of the current powercut.run, for ready-made invariants.
current_calls: ContextVar[list[EffectCall]] = ContextVar("current_calls")
# The request or call whose response or result the current run lost, or None.
current_in_flight: ContextVar[SentRequest | EffectCall | None] = ContextVar(
    "current_in_flight", default=None
)


@dataclass(frozen=True)
class Target:
    path: str
    owner: Any
    name: str


def resolve(paths: Sequence[str]) -> list[Target]:
    """Find each dotted path; raise LookupError naming one that is not found."""
    if isinstance(paths, str):
        raise LookupError(f"effects= takes a list of dotted paths, not {paths!r}")
    targets = []
    for path in dict.fromkeys(paths):
        owner_path, _, name = path.rpartition(".")
        try:
            owner = pkgutil.resolve_name(owner_path)
            found = getattr(owner, name)
        except (ImportError, AttributeError, ValueError) as error:
            raise LookupError(f"effects=: cannot find {path}: {error}") from None
        if not callable(found):
            raise LookupError(f"effects=: {path} is not callable")
        targets.append(Target(path, owner, name))
    return targets


@contextmanager
def watch(
    targets: Sequence[Target],
    before_effect: BeforeEffect,
    on_step: OnStep,
    on_called: OnCalled,
) -> Iterator[None]:
    """Patch each target where the code looks it up, as `mock.patch` does.

    Calls before_effect(path) before anything else, then on_step(label)
    before the call. Once it returns, calls on_called(call), then
    on_step(label) for the lost result.
    """
    with ExitStack() as stack:
        for target in targets:
            stack.enter_context(
                mock.patch.object(
                    target.owner,
                    target.name,
                    _replacement(target, before_effect, on_step, on_called),
                )
            )
        yield


def _replacement(
    target: Target, before_effect: BeforeEffect, on_step: OnStep, on_called: OnCalled
) -> Any:
    attribute = getattr(target.owner, target.name)
    kind = "function"
    if inspect.isclass(target.owner):
        attribute = inspect.getattr_static(target.owner, target.name)
        if isinstance(attribute, classmethod):
            kind = "classmethod"
        elif isinstance(attribute, staticmethod):
            kind, attribute = "staticmethod", attribute.__func__
        elif hasattr(type(attribute), "__get__"):
            # Functions and other descriptors, such as partialmethod.
            kind = "method"
        else:
            # A callable object on a class is not bound to the instance.
            kind = "staticmethod"

    def bind(args: tuple[Any, ...]) -> tuple[Callable[..., Any], tuple[Any, ...]]:
        """Return the original as Python would bind it, and the arguments
        without the instance or class, which are not recorded."""
        if kind == "method":
            return attribute.__get__(args[0], type(args[0])), args[1:]
        if kind == "classmethod":
            return attribute.__get__(None, args[0]), args[1:]
        return attribute, args

    @functools.wraps(getattr(attribute, "__func__", attribute))
    def call(*args: Any, **kwargs: Any) -> Any:
        before_effect(target.path)
        on_step(f"before {target.path}")
        original, arguments = bind(args)
        record = functools.partial(EffectCall, target.path, arguments, kwargs)
        try:
            result = original(*arguments, **kwargs)
        except Exception as error:
            on_called(record(error))
            raise
        on_called(record())
        on_step(f"after {target.path} (result lost)")
        return result

    if kind == "classmethod":
        return classmethod(call)
    if kind == "staticmethod":
        return staticmethod(call)
    return call
