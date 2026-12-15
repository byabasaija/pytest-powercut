import re
from contextlib import ExitStack, contextmanager

try:
    from django.conf import settings
    from django.db import connections
except ImportError:
    settings = None

WRITE = re.compile(r"\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+[\"`]?([\w.]+)", re.I)


@contextmanager
def watch_writes(on_write):
    """Call on_write(label) after each INSERT, UPDATE or DELETE."""
    # Django can be installed in a project whose tests don't configure it.
    if settings is None or not settings.configured:
        yield
        return

    def wrapper(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        match = WRITE.match(sql)
        if match:
            statement = " ".join(match[1].split()).upper()
            on_write(f"after {statement} {match[2]}")
        return result

    with ExitStack() as stack:
        for connection in connections.all():
            stack.enter_context(connection.execute_wrapper(wrapper))
        yield
