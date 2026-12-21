import re
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from typing import Any

import pytest

from pytest_powercut._http import BeforeEffect, OnStep

try:
    from django.conf import settings
    from django.core.management import call_command
    from django.db import DEFAULT_DB_ALIAS, connections
except ImportError:
    settings = None

# INSERT also matches SQLite's "INSERT OR IGNORE INTO" and MySQL's
# "INSERT IGNORE INTO", which Django emits for bulk_create(ignore_conflicts=True).
WRITE = re.compile(
    r"\s*(?:(INSERT)\s+(?:OR\s+\w+\s+|IGNORE\s+)?INTO|(UPDATE)|(DELETE)\s+FROM)"
    r"\s+[\"`]?([\w.]+)",
    re.I,
)


def write_effect(sql: str) -> str | None:
    """Describe a write as, for example, "INSERT INTO table", or return None."""
    match = WRITE.match(sql)
    if not match:
        return None
    insert, update, delete, table = match.groups()
    statement = "INSERT INTO" if insert else "UPDATE" if update else "DELETE FROM"
    return f"{statement} {table}"


def _in_use() -> bool:
    # Django can be installed in a project whose tests don't configure it.
    return settings is not None and settings.configured


# pytest-django fixtures that give a test access to the default database.
DATABASE_FIXTURES = {
    "db",
    "transactional_db",
    "django_db_reset_sequences",
    "django_db_serialized_rollback",
    "live_server",
}


def allowed_databases(node: pytest.Item) -> list[str]:
    """Return the aliases of the databases a test may use.

    Follows pytest-django: none without the django_db marker or a database
    fixture; otherwise `default` unless the marker names other databases, or
    "__all__" for every one.
    """
    if not _in_use():
        return []
    marker = node.get_closest_marker("django_db")
    if marker is None:
        fixtures = getattr(node, "fixturenames", ())
        uses_database = DATABASE_FIXTURES.intersection(fixtures)
        return [DEFAULT_DB_ALIAS] if uses_database else []
    databases = _marker_databases(*marker.args, **marker.kwargs)
    if databases is None:
        return [DEFAULT_DB_ALIAS]
    if databases == "__all__":
        return list(connections)
    return list(databases)


def _marker_databases(
    transaction: bool = False,
    reset_sequences: bool = False,
    databases: Any = None,
    **_: Any,
) -> Any:
    """Read `databases` from django_db marker arguments, positional or not."""
    return databases


def reset(databases: Sequence[str]) -> None:
    """Empty the databases as Django's transactional tests do.

    ID sequences are reset, and post_migrate handlers recreate rows such as
    content types and permissions.
    """
    for alias in databases:
        if connections[alias].in_atomic_block:
            pytest.fail(
                "powercut needs real commits: mark the test with "
                "@pytest.mark.django_db(transaction=True)",
                pytrace=False,
            )
        call_command("flush", database=alias, interactive=False, verbosity=0)


@contextmanager
def watch_writes(
    databases: Sequence[str], before_effect: BeforeEffect, on_step: OnStep
) -> Iterator[None]:
    """Around each INSERT, UPDATE or DELETE, and each COMMIT of a transaction
    that wrote, call before_effect(effect) before it runs and on_step(label)
    after it.
    """
    with ExitStack() as stack:
        for alias in databases:
            stack.enter_context(_watch_connection(alias, before_effect, on_step))
        yield


@contextmanager
def _watch_connection(
    alias: str, before_effect: BeforeEffect, on_step: OnStep
) -> Iterator[None]:
    connection = connections[alias]
    suffix = "" if alias == DEFAULT_DB_ALIAS else f" on {alias}"
    original_commit = connection.commit
    original_rollback = connection.rollback
    # Commits of transactions that only read add no step: their crash
    # points would test the same state twice.
    wrote = False

    def execute_wrapper(
        execute: Any, sql: str, params: Any, many: bool, context: Any
    ) -> Any:
        nonlocal wrote
        effect = write_effect(sql)
        if effect is None:
            return execute(sql, params, many, context)
        effect += suffix
        before_effect(effect)
        result = execute(sql, params, many, context)
        if not connection.get_autocommit():
            wrote = True
        on_step(f"after {effect}")
        return result

    # Django commits through connection.commit(), which execute_wrapper
    # does not see.
    def commit() -> None:
        nonlocal wrote
        if not wrote:
            original_commit()
            return
        effect = f"COMMIT{suffix}"
        before_effect(effect)
        original_commit()
        wrote = False
        try:
            on_step(f"after {effect}")
        except BaseException:
            # atomic() runs on_commit callbacks while unwinding from the
            # crash; on a real crash they never run.
            connection.run_on_commit.clear()
            raise

    def rollback() -> None:
        nonlocal wrote
        wrote = False
        original_rollback()

    connection.commit = commit
    connection.rollback = rollback
    try:
        with connection.execute_wrapper(execute_wrapper):
            yield
    except BaseException:
        # A real crash closes the connection, and the database discards the
        # open transaction. atomic() has rolled back already; this covers
        # transactions managed with set_autocommit(False).
        try:
            if not connection.in_atomic_block and not connection.get_autocommit():
                connection.rollback()
                connection.set_autocommit(True)
        except Exception:
            # The connection is broken, which is likely what the scenario
            # raised for; that error is the one to report.
            pass
        raise
    finally:
        del connection.commit
        del connection.rollback
