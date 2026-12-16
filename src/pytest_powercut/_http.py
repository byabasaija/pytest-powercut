from contextlib import contextmanager


@contextmanager
def watch_send(client_class, before_effect, on_step):
    """Patch client_class.send to report each request.

    Calls before_effect(effect) before anything else, then on_step(label)
    before the request is sent and after the response arrives.

    `send` sits above the transport, which is what mocking libraries such as
    `responses` and `respx` replace, so existing mocks keep working.
    """
    original_send = client_class.send

    def send(client, request, **kwargs):
        call = f"{request.method} {request.url}"
        before_effect(call)
        on_step(f"before {call}")
        response = original_send(client, request, **kwargs)
        on_step(f"after {call} (response lost)")
        return response

    client_class.send = send
    try:
        yield
    finally:
        client_class.send = original_send
