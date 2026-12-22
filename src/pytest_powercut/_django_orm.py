import re
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from typing import Any, NamedTuple

import pytest

from pytest_powercut._http import BeforeEffect, OnStep

try:
    from django.conf import settings
    from django.core.management import call_command
    from django.db import DEFAULT_DB_ALIAS, DatabaseError, connections, transaction
except ImportError:
    settings = None

# INSERT also matches SQLite's "INSERT OR IGNORE INTO" and MySQL's
# "INSERT IGNORE INTO", which Django emits for bulk_create(ignore_conflicts=True).
# A name, quoted or not: "audit-log", `audit-log` or audit_log.
NAME = r"(?:\"[^\"]+\"|`[^`]+`|\w+)"
WRITE = re.compile(
    r"(?:(INSERT)\s+(?:OR\s+\w+\s+|IGNORE\s+)?INTO|(REPLACE)\s+INTO|(MERGE)\s+INTO"
    rf"|(UPDATE)|(DELETE)\s+FROM)\s+((?:{NAME}\.)?{NAME})",
    re.I,
)
STATEMENTS = ("INSERT INTO", "REPLACE INTO", "MERGE INTO", "UPDATE", "DELETE FROM")
COMMENTS = re.compile(r"(?:\s+|/\*.*?\*/|--[^\n]*)*", re.S)
CTE_BODY = re.compile(r"\bAS\s+(?:NOT\s+)?(?:MATERIALIZED\s+)?\(", re.I)


class Write(NamedTuple):
    statement: str
    # Unquoted, with its schema if the SQL names one: billing.loans_loan.
    table: str
    # As the SQL names it, quotes included: "billing"."loans_loan".
    name: str

    def __str__(self) -> str:
        return f"{self.statement} {self.table}"


def writes(sql: str) -> list[Write]:
    """Return the writes in sql, such as INSERT INTO table: one, or several
    for a statement whose common table expressions write."""
    found: list[Write] = []
    for statement in _statements(sql):
        match = WRITE.match(statement)
        if match:
            *statements, table = match.groups()
            name = next(
                name
                for name, matched in zip(STATEMENTS, statements, strict=True)
                if matched
            )
            found.append(Write(name, re.sub(r"[\"`]", "", table), table))
    return found


def _statements(sql: str) -> Iterator[str]:
    """Yield the statement after any leading comments, preceded by the bodies
    of its common table expressions, which can write in PostgreSQL."""
    sql = _skip_comments(sql)
    if not re.match(r"WITH\b", sql, re.I):
        yield sql
        return
    position = 0
    while body := CTE_BODY.search(sql, position):
        end = _closing_parenthesis(sql, body.end() - 1)
        yield from _statements(sql[body.end() : end])
        rest = _skip_comments(sql[end + 1 :])
        if not rest.startswith(","):
            yield from _statements(rest)
            return
        position = len(sql) - len(rest) + 1


def _skip_comments(sql: str) -> str:
    match = COMMENTS.match(sql)
    return sql[match.end() :] if match else sql


def _closing_parenthesis(sql: str, start: int) -> int:
    """Return the index of the parenthesis closing the one at start, skipping
    quoted strings and names, or the end of sql if it is not closed."""
    depth = 0
    quote = None
    for index in range(start, len(sql)):
        char = sql[index]
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
    return len(sql)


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


def require_real_commits(databases: Sequence[str]) -> None:
    for alias in databases:
        if connections[alias].in_atomic_block:
            pytest.fail(
                "powercut needs real commits: mark the test with "
                "@pytest.mark.django_db(transaction=True)",
                pytrace=False,
            )


@contextmanager
def track_tables(
    databases: Sequence[str], tables: dict[str, set[str]]
) -> Iterator[None]:
    """Add each table a statement writes to tables[alias], named as the
    statement names it."""
    with ExitStack() as stack:
        for alias in databases:
            written = tables.setdefault(alias, set())

            def execute_wrapper(
                execute: Any,
                sql: str,
                params: Any,
                many: bool,
                context: Any,
                written: set[str] = written,
            ) -> Any:
                written.update(write.name for write in writes(sql))
                return execute(sql, params, many, context)

            stack.enter_context(connections[alias].execute_wrapper(execute_wrapper))
        yield


def empty(tables: dict[str, set[str]]) -> None:
    """Delete every row of the given tables, by database alias.

    Faster than flush, and needs no TRUNCATE privilege. Other tables, such
    as content types, keep their rows, and ID sequences are not reset.
    """
    for alias, names in tables.items():
        if not names:
            continue
        connection = connections[alias]
        # Each name as the code's SQL wrote it, so it means the same table.
        quoted = sorted(names)
        try:
            # Foreign keys are checked at commit or not at all, so the order
            # of the deletes does not matter.
            with (
                connection.constraint_checks_disabled(),
                transaction.atomic(using=alias),
                connection.cursor() as cursor,
            ):
                _delete_rows(connection.vendor, cursor, quoted)
        except DatabaseError as error:
            suffix = "" if alias == DEFAULT_DB_ALIAS else f" on {alias}"
            message = str(error).splitlines()[0] if str(error) else repr(error)
            pytest.fail(
                f"powercut could not empty the tables earlier runs wrote{suffix}: "
                f"{message}. Pass reset= to powercut.run, with your own reset or "
                "powercut.flush",
                pytrace=False,
            )


def _delete_rows(vendor: str, cursor: Any, quoted: Sequence[str]) -> None:
    """Delete every row of the quoted tables.

    On PostgreSQL, the tables' own triggers are off meanwhile, as they are
    for flush's TRUNCATE: a trigger that keeps a ledger append-only would
    refuse the delete. Turning them off needs ownership of the table.
    """
    triggered = _with_triggers(cursor, quoted) if vendor == "postgresql" else []
    for name in triggered:
        cursor.execute(f"ALTER TABLE {name} DISABLE TRIGGER USER")
    for name in quoted:
        cursor.execute(f"DELETE FROM {name}")
    if triggered:
        # PostgreSQL alters no table with foreign keys still to check.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    for name in triggered:
        cursor.execute(f"ALTER TABLE {name} ENABLE TRIGGER USER")


def _with_triggers(cursor: Any, quoted: Sequence[str]) -> list[str]:
    """Return the tables among quoted that have triggers of their own."""
    cursor.execute(
        "SELECT name FROM unnest(%s::text[]) AS name WHERE EXISTS ("
        "SELECT FROM pg_trigger WHERE tgrelid = name::regclass AND NOT tgisinternal)",
        [list(quoted)],
    )
    found = {row[0] for row in cursor.fetchall()}
    return [name for name in quoted if name in found]


def flush(databases: Sequence[str]) -> None:
    """Empty the databases as Django's transactional tests do: ID sequences
    are reset, and post_migrate handlers recreate rows such as content types
    and permissions."""
    for alias in databases:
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
        found = writes(sql)
        if not found:
            return execute(sql, params, many, context)
        effect = f"{found[0]}{suffix}"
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
        # Django runs on_commit callbacks after commit() returns.
        callbacks = len(connection.run_on_commit)
        label = f"after {effect}"
        if callbacks:
            plural = "s" if callbacks > 1 else ""
            label += f" ({callbacks} on_commit callback{plural} not run)"
        try:
            on_step(label)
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
