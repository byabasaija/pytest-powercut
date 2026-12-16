import re
from contextlib import ExitStack, contextmanager

import pytest

try:
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections
except ImportError:
    settings = None

WRITE = re.compile(r"\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+[\"`]?([\w.]+)", re.I)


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
        match = WRITE.match(sql)
        if not match:
            return execute(sql, params, many, context)
        effect = f"{' '.join(match[1].split()).upper()} {match[2]}"
        before_effect(effect)
        result = execute(sql, params, many, context)
        on_step(f"after {effect}")
        return result

    with ExitStack() as stack:
        for connection in connections.all():
            stack.enter_context(connection.execute_wrapper(wrapper))
        yield
