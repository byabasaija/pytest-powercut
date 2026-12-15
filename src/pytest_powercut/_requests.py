from contextlib import contextmanager

try:
    import requests
except ImportError:
    requests = None


@contextmanager
def watch_calls(on_step):
    """Call on_step(label) before and after each request is sent."""
    if requests is None:
        yield
        return

    original_send = requests.Session.send

    # Session.send sits above the transport adapter, which is what mocking
    # libraries such as `responses` replace, so existing mocks keep working.
    def send(session, request, **kwargs):
        call = f"{request.method} {request.url}"
        on_step(f"before {call}")
        response = original_send(session, request, **kwargs)
        on_step(f"after {call} (response lost)")
        return response

    requests.Session.send = send
    try:
        yield
    finally:
        requests.Session.send = original_send
