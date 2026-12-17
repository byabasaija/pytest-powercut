import pytest

CONFTEST = """
    import pytest
    import requests
    import responses

    URL = "https://provider.test/charges"


    @pytest.fixture
    def provider():
        with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
            mock.post(URL, json={"status": "succeeded"})
            mock.get(URL, json=[])
            yield mock


    @pytest.fixture
    def ledger():
        return []


    @pytest.fixture
    def setup(provider, ledger):
        def setup():
            provider.calls.reset()
            ledger.clear()

        return setup


    @pytest.fixture
    def charge(ledger):
        def charge():
            requests.post(URL)
            ledger.append("charge")

        return charge


    @pytest.fixture
    def charges_are_recorded(provider, ledger):
        def charges_are_recorded():
            charged = len(provider.calls)
            assert charged == len(ledger), f"charged {charged}, recorded {len(ledger)}"

        return charges_are_recorded
"""


@pytest.fixture
def project(pytester):
    pytester.makeconftest(CONFTEST)
    return pytester


def test_steps_are_recorded_in_order(project):
    project.makepyfile(
        """
        import requests

        from conftest import URL


        def test_steps(powercut, provider):
            def scenario():
                requests.post(URL)
                requests.get(URL)

            powercut.run(scenario=scenario)

            assert powercut.steps == [
                f"before POST {URL}",
                f"after POST {URL} (response lost)",
                f"before GET {URL}",
                f"after GET {URL} (response lost)",
            ]
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_runs_without_a_crash_then_once_per_step(project):
    project.makepyfile(
        """
        import requests

        from conftest import URL


        def test_runs(powercut, provider):
            calls = []

            def scenario():
                calls.append("scenario")
                requests.post(URL)

            powercut.run(
                setup=lambda: calls.append("setup"),
                scenario=scenario,
                recover=lambda: calls.append("recover"),
            )

            assert calls == ["setup", "scenario", "recover"] * 3
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_passes_when_invariants_hold_at_every_crash_point(project):
    project.makepyfile(
        """
        def test_charge(powercut, provider, setup, charge):
            def charged_at_most_once():
                assert len(provider.calls) <= 1

            powercut.run(
                setup=setup, scenario=charge, invariants=[charged_at_most_once]
            )
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_report_groups_violations_by_crash_point(project):
    project.makepyfile(
        """
        def test_charge(powercut, setup, charge, charges_are_recorded):
            powercut.run(
                setup=setup, scenario=charge, invariants=[charges_are_recorded]
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 1 of 2 crash points failed",
            "",
            "step 2/2: crash after POST https://provider.test/charges (response lost)",
            "  at conftest.py:*, in charge",
            "    requests.post(URL)",
            "  charges_are_recorded: charged 1, recorded 0",
        ],
        consecutive=True,
    )
    result.stdout.no_fnmatch_line("step 1/2*")


def test_reports_violations_without_a_crash(project):
    project.makepyfile(
        """
        def test_nothing(powercut):
            def always_violated():
                assert 1 == 2

            powercut.run(scenario=lambda: None, invariants=[always_violated])
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: failed without a crash",
            "",
            "no crash",
            "  always_violated: assert 1 == 2",
        ],
        consecutive=True,
    )


def test_crash_is_not_caught_by_except_exception(project):
    project.makepyfile(
        """
        def test_charge(powercut, setup, charge, charges_are_recorded):
            def scenario():
                try:
                    charge()
                except Exception:
                    pass

            powercut.run(
                setup=setup, scenario=scenario, invariants=[charges_are_recorded]
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["  charges_are_recorded: charged 1, recorded 0"])
    result.stdout.no_fnmatch_line("*caught by the code under test*")


def test_reports_a_crash_caught_by_the_code_under_test(project):
    project.makepyfile(
        """
        def test_charge(powercut, setup, charge, charges_are_recorded):
            def scenario():
                try:
                    charge()
                except BaseException:
                    pass

            powercut.run(
                setup=setup, scenario=scenario, invariants=[charges_are_recorded]
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 2 of 2 crash points failed",
            "*",
            "step 1/2: crash before POST https://provider.test/charges",
            "*",
            "  the crash was caught by the code under test*",
        ]
    )


def test_error_in_an_invariant_is_not_reported_as_a_violation(project):
    project.makepyfile(
        """
        def test_charge(powercut):
            def broken():
                raise ZeroDivisionError

            powercut.run(scenario=lambda: None, invariants=[broken])
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*ZeroDivisionError*"])
    result.stdout.no_fnmatch_line("powercut:*")


def test_reports_crash_points_a_run_ends_before(project):
    project.makepyfile(
        """
        import requests

        from conftest import URL


        def test_charge(powercut, provider):
            runs = []

            def scenario():
                runs.append(1)
                requests.post(URL)
                if len(runs) == 1:
                    requests.get(URL)

            powercut.run(scenario=scenario)
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 2 of 4 crash points failed",
            "step 3/4: crash before GET https://provider.test/charges",
            "  not reached: this run took a different path and ended after 2 steps",
            "step 4/4: crash after GET https://provider.test/charges (response lost)",
            "  not reached: this run took a different path and ended after 2 steps",
        ]
    )


def test_reports_crash_points_where_a_run_reaches_another_step(project):
    project.makepyfile(
        """
        import requests

        from conftest import URL


        def test_charge(powercut, provider):
            runs = []

            def scenario():
                runs.append(1)
                if len(runs) == 1:
                    requests.post(URL)
                else:
                    requests.get(URL)

            powercut.run(scenario=scenario)
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 2 of 2 crash points failed",
            "step 1/2: crash before POST https://provider.test/charges",
            '  not reached: this run took a different path and reached "before GET'
            ' https://provider.test/charges" instead',
        ]
    )


def test_refuses_calls_after_the_crash_and_reports_them(project):
    project.makepyfile(
        test_cleanup="""
        import requests

        from conftest import URL


        def test_charge(powercut, setup, charge, charges_are_recorded):
            def scenario():
                try:
                    charge()
                finally:
                    requests.get(URL)

            powercut.run(
                setup=setup, scenario=scenario, invariants=[charges_are_recorded]
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1, warnings=1)
    result.stdout.fnmatch_lines(
        [
            "step 2/4: crash after POST https://provider.test/charges (response lost)",
            "  at conftest.py:*, in charge",
            "    requests.post(URL)",
            "  refused after the crash: GET https://provider.test/charges "
            "at test_cleanup.py:*, in scenario",
            "  charges_are_recorded: charged 1, recorded 0",
        ],
        consecutive=True,
    )
    result.stdout.fnmatch_lines(
        [
            "*PowercutWarning: crash before POST https://provider.test/charges: "
            "refused after the crash: GET https://provider.test/charges "
            "at test_cleanup.py:*, in scenario; "
            "on a real crash this code never runs",
        ]
    )


def test_passes_with_a_warning_when_refused_calls_do_not_matter(project):
    project.makepyfile(
        """
        import requests

        from conftest import URL


        def test_charge(powercut, provider):
            def scenario():
                try:
                    requests.post(URL)
                finally:
                    requests.get(URL)

            powercut.run(scenario=scenario)
        """
    )
    project.runpytest().assert_outcomes(passed=1, warnings=2)


def test_records_and_refuses_httpx_calls(project):
    project.makepyfile(
        """
        import httpx

        URL = "https://provider.test/orders"


        def test_order(powercut):
            received = []

            def handle(request):
                received[-1].append(request.method)
                return httpx.Response(201)

            def scenario():
                with httpx.Client(transport=httpx.MockTransport(handle)) as client:
                    try:
                        client.post(URL)
                    finally:
                        client.delete(URL)

            powercut.run(setup=lambda: received.append([]), scenario=scenario)

            assert powercut.steps == [
                f"before POST {URL}",
                f"after POST {URL} (response lost)",
                f"before DELETE {URL}",
                f"after DELETE {URL} (response lost)",
            ]
            assert received == [
                ["POST", "DELETE"],
                [],
                ["POST"],
                ["POST"],
                ["POST", "DELETE"],
            ]
        """
    )
    project.runpytest().assert_outcomes(passed=1, warnings=2)


def test_values_generated_per_run_do_not_change_the_path(project):
    project.makepyfile(
        """
        import uuid

        import httpx


        def test_payout(powercut):
            def scenario():
                transport = httpx.MockTransport(lambda request: httpx.Response(201))
                with httpx.Client(transport=transport) as client:
                    client.post(
                        f"https://provider.test/payouts/{uuid.uuid4()}",
                        params={"token": uuid.uuid4().hex},
                    )

            powercut.run(scenario=scenario)

            assert powercut.steps == [
                "before POST https://provider.test/payouts/{id}",
                "after POST https://provider.test/payouts/{id} (response lost)",
            ]
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_reports_an_error_in_recovery_and_checks_the_next_crash_point(project):
    project.makepyfile(
        test_recover="""
        def test_charge(powercut, provider, setup, charge, charges_are_recorded):
            def recover():
                if not provider.calls:
                    raise LookupError("no charge to reconcile")

            powercut.run(
                setup=setup,
                scenario=charge,
                recover=recover,
                invariants=[charges_are_recorded],
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 2 of 2 crash points failed",
            "",
            "step 1/2: crash before POST https://provider.test/charges",
            "*",
            "*",
            "  recover raised LookupError: no charge to reconcile "
            "at test_recover.py:*, in recover",
            "",
            "step 2/2: crash after POST https://provider.test/charges (response lost)",
            "*",
            "*",
            "  charges_are_recorded: charged 1, recorded 0",
        ],
        consecutive=True,
    )


def test_an_exception_that_replaces_the_crash_counts_as_the_crash(project):
    project.makepyfile(
        test_replace="""
        class PaymentError(Exception):
            pass


        def test_charge(powercut, setup, charge, charges_are_recorded):
            def scenario():
                try:
                    charge()
                except BaseException as error:
                    raise PaymentError("charge failed") from error

            powercut.run(
                setup=setup, scenario=scenario, invariants=[charges_are_recorded]
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1, warnings=1)
    result.stdout.fnmatch_lines(
        [
            "step 2/2: crash after POST https://provider.test/charges (response lost)",
            "*",
            "*",
            "  the crash was turned into PaymentError: charge failed "
            "at test_replace.py:*, in scenario",
            "  charges_are_recorded: charged 1, recorded 0",
        ],
        consecutive=True,
    )
    result.stdout.fnmatch_lines(
        [
            "*PowercutWarning: crash before POST https://provider.test/charges: "
            "the crash was turned into PaymentError: charge failed "
            "at test_replace.py:*, in scenario; "
            "on a real crash this code never runs",
        ]
    )


def test_reports_an_error_in_the_scenario_before_the_crash_point(project):
    project.makepyfile(
        test_raise="""
        def test_charge(powercut, setup, charge):
            runs = []

            def scenario():
                runs.append(None)
                if len(runs) == 3:
                    raise ValueError("unexpected state")
                charge()

            powercut.run(setup=setup, scenario=scenario)
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "step 2/2: crash after POST https://provider.test/charges (response lost)",
            "*",
            "*",
            "  scenario raised ValueError: unexpected state "
            "at test_raise.py:*, in scenario",
        ],
        consecutive=True,
    )


def test_warning_points_to_the_call_of_run(project):
    project.makepyfile(
        test_warn="""
        import requests

        from conftest import URL


        def test_charge(powercut, provider):
            def scenario():
                try:
                    requests.post(URL)
                finally:
                    requests.get(URL)

            powercut.run(scenario=scenario)
        """
    )
    result = project.runpytest()

    result.assert_outcomes(passed=1, warnings=2)
    result.stdout.fnmatch_lines(["*test_warn.py:13: PowercutWarning: *"])


def test_public_types_are_importable_from_the_package(project):
    project.makepyfile(
        """
        from pytest_powercut import Crash, Powercut, PowercutWarning


        def test_types(powercut):
            assert isinstance(powercut, Powercut)
            assert issubclass(Crash, BaseException)
            assert issubclass(PowercutWarning, UserWarning)
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_records_the_requests_that_reached_the_provider(project):
    project.makepyfile(
        """
        import requests

        from conftest import URL


        def test_sent(powercut, provider):
            seen = []

            def record():
                seen.append([(request.call, request.body) for request in powercut.sent])

            powercut.run(
                scenario=lambda: requests.post(URL, json={"reference": "c-1"}),
                recover=lambda: requests.get(URL),
                invariants=[record],
            )

            post = (f"POST {URL}", b'{"reference": "c-1"}')
            get = (f"GET {URL}", b"")
            assert seen == [[post, get], [get], [post, get]]
            assert powercut.sent[0].json() == {"reference": "c-1"}
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_records_httpx_request_bodies(project):
    project.makepyfile(
        """
        import httpx


        def test_sent(powercut):
            def scenario():
                transport = httpx.MockTransport(lambda request: httpx.Response(201))
                with httpx.Client(transport=transport) as client:
                    client.post("https://provider.test/orders", json={"id": 7})

            powercut.run(scenario=scenario)

            [request] = powercut.sent
            assert request.call == "POST https://provider.test/orders"
            assert request.json() == {"id": 7}
        """
    )
    project.runpytest().assert_outcomes(passed=1)
