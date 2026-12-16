import re
from contextlib import ExitStack, contextmanager

import pytest

try:
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections
except ImportError:
    settings = None

# INSERT also matches SQLite's "INSERT OR IGNORE INTO" and MySQL's
# "INSERT IGNORE INTO", which Django emits for bulk_create(ignore_conflicts=True).
WRITE = re.compile(
    r"\s*(?:(INSERT)\s+(?:OR\s+\w+\s+|IGNORE\s+)?INTO|(UPDATE)|(DELETE)\s+FROM)"
    r"\s+[\"`]?([\w.]+)",
    re.I,
)


def write_effect(sql):
    """Describe a write as, for example, "INSERT INTO table", or return None."""
    match = WRITE.match(sql)
    if not match:
        return None
    insert, update, delete, table = match.groups()
    statement = "INSERT INTO" if insert else "UPDATE" if update else "DELETE FROM"
    return f"{statement} {table}"


def _in_use():
    # Django can be installed in a project whose tests don't configure it.
    return settings is not None and settings.configured


def reset():
    """Empty every database as Django's transactional tests do.

    ID sequences are reset, and post_migrate handlers recreate rows such as
    content types and permissions.
    """
    if not _in_use():
        return
    for connection in connections.all():
        if connection.in_atomic_block:
            pytest.fail(
                "powercut needs real commits: mark the test with "
                "@pytest.mark.django_db(transaction=True)",
                pytrace=False,
            )
        call_command(
            "flush",
            database=connection.alias,
            interactive=False,
            verbosity=0,
        )


@contextmanager
def watch_writes(before_effect, on_step):
    """Around each INSERT, UPDATE or DELETE, call before_effect(effect) before
    it runs and on_step(label) after it.
    """
    if not _in_use():
        yield
        return

    def wrapper(execute, sql, params, many, context):
        effect = write_effect(sql)
        if effect is None:
            return execute(sql, params, many, context)
        before_effect(effect)
        result = execute(sql, params, many, context)
        on_step(f"after {effect}")
        return result

    with ExitStack() as stack:
        for connection in connections.all():
            stack.enter_context(connection.execute_wrapper(wrapper))
        yield
