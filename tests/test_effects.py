import pytest

OUTBOX = """
    import functools

    SENT = []


    def send(phone, text, key=None):
        SENT.append((phone, text))


    def fail(phone):
        raise ConnectionError("gateway timed out")


    class Sender:
        def __call__(self, phone):
            SENT.append(phone)


    def queue(gateway, phone):
        SENT.append(phone)


    class Gateway:
        def send(self, phone):
            SENT.append(phone)

        sender = Sender()
        queue = functools.partialmethod(queue)

        @classmethod
        def broadcast(cls, text):
            SENT.append(text)

        @staticmethod
        def ping():
            SENT.append("ping")


    class Task:
        def delay(self, *args):
            SENT.append(args)


    notify = Task()
"""


@pytest.fixture
def outbox(project):
    project.makepyfile(outbox=OUTBOX)
    return project


def test_calls_are_steps_and_recorded(outbox):
    outbox.makepyfile(
        """
        import outbox
        from pytest_powercut import EffectCall

        send = outbox.send


        def test_notify(powercut):
            def scenario():
                outbox.send("+256700000001", "paid")
                outbox.notify.delay(1)

            effects = ["outbox.send", "outbox.notify.delay"]
            powercut.run(scenario=scenario, effects=effects)

            assert powercut.steps == [
                "before outbox.send",
                "after outbox.send (result lost)",
                "before outbox.notify.delay",
                "after outbox.notify.delay (result lost)",
            ]
            assert powercut.calls == [
                EffectCall("outbox.send", ("+256700000001", "paid"), {}),
                EffectCall("outbox.notify.delay", (1,), {}),
            ]
            assert outbox.send is send
            assert "delay" not in vars(outbox.notify)
        """
    )
    outbox.runpytest().assert_outcomes(passed=1)


def test_records_calls_in_recovery_without_making_them_steps(outbox):
    outbox.makepyfile(
        test_resend="""
        import outbox
        from pytest_powercut.invariants import at_most_once


        def test_notify(powercut, ledger):
            def scenario():
                outbox.send("+256700000001", "paid")
                ledger.append("notified")

            def recover():
                if not ledger:
                    scenario()

            powercut.run(
                setup=ledger.clear,
                scenario=scenario,
                recover=recover,
                effects=["outbox.send"],
                invariants=[at_most_once("outbox.send", key=lambda c: c.args[0])],
            )
        """
    )
    result = outbox.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 1 of 2 crash points failed",
            "*",
            "step 2/2: crash after outbox.send (result lost)",
            "*",
            "*",
            "  at_most_once outbox.send: called 2 times with key '+256700000001'",
        ],
        consecutive=True,
    )


def test_at_most_once_allows_the_retry_of_the_effect_in_flight(outbox):
    outbox.makepyfile(
        test_retry="""
        import outbox
        from pytest_powercut.invariants import at_most_once


        def test_notify(powercut, ledger):
            def scenario():
                outbox.send("+256700000001", "paid")
                ledger.append("notified")

            def recover():
                if not ledger:
                    scenario()

            powercut.run(
                setup=ledger.clear,
                scenario=scenario,
                recover=recover,
                effects=["outbox.send"],
                invariants=[
                    at_most_once(
                        "outbox.send", key=lambda c: c.args[0], allow_in_flight=True
                    )
                ],
            )

            assert powercut.in_flight is None
        """
    )
    outbox.runpytest().assert_outcomes(passed=1)


def test_refuses_calls_after_the_crash(outbox):
    outbox.makepyfile(
        test_cleanup="""
        import outbox


        def test_notify(powercut):
            def scenario():
                try:
                    outbox.send("+256700000001", "paid")
                finally:
                    outbox.notify.delay("done")

            effects = ["outbox.send", "outbox.notify.delay"]
            powercut.run(scenario=scenario, effects=effects)
        """
    )
    result = outbox.runpytest()

    result.assert_outcomes(passed=1, warnings=2)
    result.stdout.fnmatch_lines(
        [
            "*PowercutWarning: crash before outbox.send: refused after the crash: "
            "outbox.notify.delay at test_cleanup.py:*, in scenario; "
            "on a real crash this code never runs",
        ]
    )


def test_patches_methods_where_they_are_looked_up(outbox):
    outbox.makepyfile(
        """
        import inspect

        import outbox
        from outbox import Gateway


        def test_gateway(powercut):
            def scenario():
                Gateway().send("+256700000001")
                Gateway.broadcast("paid")
                Gateway.ping()
                Gateway().sender("+256700000002")
                Gateway().queue("+256700000003")

            powercut.run(
                scenario=scenario,
                effects=[
                    "outbox.Gateway.send",
                    "outbox.Gateway.broadcast",
                    "outbox.Gateway.ping",
                    "outbox.Gateway.sender",
                    "outbox.Gateway.queue",
                ],
            )

            assert len(powercut.steps) == 10
            assert [call.args for call in powercut.calls] == [
                ("+256700000001",),
                ("paid",),
                (),
                ("+256700000002",),
                ("+256700000003",),
            ]
            assert outbox.SENT[-5:] == [
                "+256700000001",
                "paid",
                "ping",
                "+256700000002",
                "+256700000003",
            ]
            assert isinstance(inspect.getattr_static(Gateway, "broadcast"), classmethod)
            assert isinstance(inspect.getattr_static(Gateway, "ping"), staticmethod)
            assert Gateway.send.__qualname__ == "Gateway.send"
            assert isinstance(vars(Gateway)["sender"], outbox.Sender)
        """
    )
    outbox.runpytest().assert_outcomes(passed=1)


def test_records_a_call_that_raised(outbox):
    # Records are read from an invariant: powercut.calls holds only the last
    # run's, and the one crash run crashes before the call.
    outbox.makepyfile(
        test_fail="""
        import outbox


        def test_fail(powercut):
            seen = []

            def scenario():
                try:
                    outbox.fail("+256700000001")
                except ConnectionError:
                    pass

            powercut.run(
                scenario=scenario,
                effects=["outbox.fail"],
                invariants=[lambda: seen.extend(powercut.calls)],
            )

            assert powercut.steps == ["before outbox.fail"]
            assert seen[0].args == ("+256700000001",)
            assert isinstance(seen[0].exception, ConnectionError)
        """
    )
    outbox.runpytest().assert_outcomes(passed=1)


def test_fails_on_an_effect_that_cannot_be_found(outbox):
    outbox.makepyfile(
        """
        import pytest


        @pytest.mark.parametrize("effects", [["outbox.sned"], "outbox.send"])
        def test_typo(powercut, effects):
            powercut.run(scenario=lambda: None, effects=effects)
        """
    )
    result = outbox.runpytest()

    result.assert_outcomes(failed=2)
    result.stdout.fnmatch_lines(
        [
            "*effects=: cannot find outbox.sned: *",
            "*effects= takes a list of dotted paths, not 'outbox.send'",
        ]
    )


def test_helpers_report_an_effect_never_called(outbox):
    outbox.makepyfile(
        """
        import outbox
        from pytest_powercut.invariants import every_call_recorded


        def test_notify(powercut):
            powercut.run(
                scenario=lambda: outbox.send("+256700000001", "paid"),
                effects=["outbox.send"],
                invariants=[every_call_recorded("outbox.sendd", recorded=bool)],
            )
        """
    )
    result = outbox.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "  outbox.sendd: checked by an invariant, but sent in no run; "
            "sent: outbox.send",
        ]
    )


def test_every_call_recorded_checks_effect_calls(outbox):
    outbox.makepyfile(
        """
        import outbox
        from pytest_powercut.invariants import every_call_recorded


        def test_notify(powercut, ledger):
            def scenario():
                outbox.send("+256700000001", "paid")
                ledger.append("+256700000001")

            powercut.run(
                setup=ledger.clear,
                scenario=scenario,
                effects=["outbox.send"],
                invariants=[
                    every_call_recorded(
                        "outbox.send", recorded=lambda c: c.args[0] in ledger
                    )
                ],
            )
        """
    )
    result = outbox.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "step 2/2: crash after outbox.send (result lost)",
            "*",
            "*",
            "  every_call_recorded outbox.send: 1 of 1 calls not recorded, "
            "such as \"('+256700000001', 'paid')\"",
        ],
        consecutive=True,
    )


def test_same_idempotency_key_checks_effect_calls(outbox):
    outbox.makepyfile(
        """
        import uuid

        import outbox
        from pytest_powercut.invariants import same_idempotency_key


        def test_notify(powercut, ledger):
            def scenario():
                outbox.send("+256700000001", "paid", key=str(uuid.uuid4()))
                ledger.append("notified")

            def recover():
                if not ledger:
                    scenario()

            powercut.run(
                setup=ledger.clear,
                scenario=scenario,
                recover=recover,
                effects=["outbox.send"],
                invariants=[
                    same_idempotency_key(
                        "outbox.send",
                        per=lambda c: c.args[0],
                        key=lambda c: c.kwargs["key"],
                    )
                ],
            )
        """
    )
    result = outbox.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["  same_idempotency_key outbox.send: 2 keys for '+256700000001': *"]
    )


def test_same_idempotency_key_needs_key_for_an_effect(outbox):
    outbox.makepyfile(
        """
        import outbox
        from pytest_powercut.invariants import same_idempotency_key


        def test_notify(powercut):
            powercut.run(
                scenario=lambda: outbox.send("+256700000001", "paid"),
                effects=["outbox.send"],
                invariants=[
                    same_idempotency_key(
                        "outbox.send", per=lambda c: c.args[0], header="Key"
                    )
                ],
            )
        """
    )
    result = outbox.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*TypeError: outbox.send is an effect, not an HTTP call: pass key="]
    )
