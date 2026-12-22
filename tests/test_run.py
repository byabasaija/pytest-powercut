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
                timeouts=False,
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
                setup=setup, scenario=charge, invariants=[charges_are_recorded],
                timeouts=False,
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
            "  found no steps: *",
            "  always_violated: assert 1 == 2",
        ],
        consecutive=True,
    )


def test_fails_when_the_scenario_has_no_steps(project):
    project.makepyfile(
        """
        from unittest import mock

        import requests


        def test_mocked_client(powercut):
            with mock.patch("requests.post"):
                powercut.run(scenario=lambda: requests.post("https://provider.test"))
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: failed without a crash",
            "",
            "no crash",
            "  found no steps: the scenario made no database write, HTTP request or *",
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
                setup=setup, scenario=scenario, invariants=[charges_are_recorded],
                timeouts=False,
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


def test_reports_an_error_in_an_invariant_under_its_crash_point(project):
    project.makepyfile(
        test_error="""
        def test_charge(powercut, setup, charge, ledger):
            def first_charge_recorded():
                assert ledger[0] == "charge"

            powercut.run(
                setup=setup, scenario=charge, invariants=[first_charge_recorded],
                timeouts=False,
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
            "  first_charge_recorded raised IndexError: list index out of range "
            "at test_error.py:*, in first_charge_recorded",
            "",
            "step 2/2: *",
            "*",
            "*",
            "  first_charge_recorded raised IndexError*",
        ],
        consecutive=True,
    )


def test_error_in_an_invariant_without_a_crash_is_raised(project):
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

            powercut.run(scenario=scenario, timeouts=False)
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

            powercut.run(scenario=scenario, timeouts=False)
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

            powercut.run(
                setup=lambda: received.append([]), scenario=scenario, timeouts=False
            )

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
                timeouts=False,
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
                timeouts=False,
            )

            post = (f"POST {URL}", b'{"reference": "c-1"}')
            get = (f"GET {URL}", b"")
            assert seen == [[post, get], [get], [post, get]]
            assert powercut.sent[0].json() == {"reference": "c-1"}
            assert powercut.sent[0].status_code == 200
            assert powercut.sent[0].headers["content-type"] == "application/json"
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_records_httpx_requests(project):
    project.makepyfile(
        """
        import httpx


        def test_sent(powercut):
            def scenario():
                transport = httpx.MockTransport(lambda request: httpx.Response(201))
                with httpx.Client(transport=transport) as client:
                    client.post(
                        "https://provider.test/orders",
                        json={"id": 7},
                        headers={"Idempotency-Key": "order-7"},
                    )

            powercut.run(scenario=scenario, timeouts=False)

            [request] = powercut.sent
            assert request.call == "POST https://provider.test/orders"
            assert request.json() == {"id": 7}
            assert request.status_code == 201
            assert request.headers["idempotency-key"] == "order-7"
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_names_invariants_without_a_name_of_their_own(project):
    project.makepyfile(
        """
        import functools


        def at_most(limit, ledger):
            assert len(ledger) <= limit, f"{len(ledger)} charges"


        class NoCharges:
            def __init__(self, ledger):
                self.ledger = ledger

            def __call__(self):
                assert not self.ledger, "charged"


        def test_charge(powercut, setup, charge, ledger):
            powercut.run(
                setup=setup,
                scenario=charge,
                invariants=[functools.partial(at_most, 0, ledger), NoCharges(ledger)],
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["no crash", "  at_most: 1 charges", "  NoCharges: charged"],
        consecutive=True,
    )


def test_records_requests_without_a_response(project):
    project.makepyfile(
        """
        import httpx
        import requests
        import responses


        def timed_out(request):
            raise httpx.ReadTimeout("timed out", request=request)


        def test_sent(powercut):
            def scenario():
                with responses.RequestsMock() as mock:
                    mock.post(
                        "https://provider.test/charges",
                        body=requests.exceptions.ReadTimeout(),
                    )
                    try:
                        requests.post("https://provider.test/charges")
                    except requests.exceptions.Timeout:
                        pass
                transport = httpx.MockTransport(timed_out)
                with httpx.Client(transport=transport) as client:
                    try:
                        client.post("https://provider.test/orders")
                    except httpx.TimeoutException:
                        pass

            seen = []

            def record():
                seen.append([(r.call, r.status_code) for r in powercut.sent])

            powercut.run(scenario=scenario, invariants=[record])

            assert powercut.steps == [
                "before POST https://provider.test/charges",
                "before POST https://provider.test/orders",
            ]
            assert seen[0] == [
                ("POST https://provider.test/charges", None),
                ("POST https://provider.test/orders", None),
            ]
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_leaves_out_requests_that_never_connected(project):
    project.makepyfile(
        """
        import httpx
        import requests
        import responses
        from urllib3.exceptions import MaxRetryError, NewConnectionError

        PROVIDER = "https://provider.test"
        ERRORS = {
            "refused": requests.exceptions.ConnectionError(
                MaxRetryError(None, "/", NewConnectionError(None, "refused"))
            ),
            "connect-timeout": requests.exceptions.ConnectTimeout(),
            "read-timeout": requests.exceptions.ReadTimeout(),
        }


        def refused(request):
            raise httpx.ConnectError("refused", request=request)


        def test_sent(powercut):
            def scenario():
                with responses.RequestsMock() as mock:
                    for path, error in ERRORS.items():
                        mock.post(f"{PROVIDER}/{path}", body=error)
                        try:
                            requests.post(f"{PROVIDER}/{path}")
                        except requests.exceptions.RequestException:
                            pass
                transport = httpx.MockTransport(refused)
                with httpx.Client(transport=transport) as client:
                    try:
                        client.post(f"{PROVIDER}/orders")
                    except httpx.ConnectError:
                        pass

            seen = []

            def record():
                seen.append([(r.call, r.status_code) for r in powercut.sent])

            powercut.run(scenario=scenario, invariants=[record])

            assert seen[0] == [(f"POST {PROVIDER}/read-timeout", None)]
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_runs_a_single_crash_point_and_raises_its_failure(project):
    project.makepyfile(
        test_step="""
        def test_charge(powercut, setup, charge, charges_are_recorded):
            runs = []

            def count_runs():
                runs.append(1)
                setup()

            try:
                powercut.run(
                    setup=count_runs,
                    scenario=charge,
                    invariants=[charges_are_recorded],
                )
            finally:
                print(f"runs: {len(runs)}")
        """
    )
    result = project.runpytest("-s", "--powercut-step", "2")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*runs: 2"])
    # The assertion raises where it fails instead of going into a report.
    result.stdout.fnmatch_lines(["E * AssertionError: charged 1, recorded 0"])
    result.stdout.no_fnmatch_line("powercut:*")


def test_single_crash_point_raises_an_error_in_an_invariant(project):
    project.makepyfile(
        test_step="""
        def test_charge(powercut, setup, charge, ledger):
            def first_charge_recorded():
                assert ledger[0] == "charge"

            powercut.run(
                setup=setup, scenario=charge, invariants=[first_charge_recorded]
            )
        """
    )
    result = project.runpytest("--powercut-step", "1")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["E * IndexError: list index out of range"])
    result.stdout.no_fnmatch_line("powercut:*")


def test_single_crash_point_out_of_range(project):
    project.makepyfile(
        test_step="""
        def test_charge(powercut, setup, charge):
            powercut.run(setup=setup, scenario=charge)
        """
    )
    result = project.runpytest("--powercut-step", "3")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*--powercut-step 3: no powercut.run in this test has 3 steps; the most is 2*"]
    )


def test_single_crash_point_runs_in_each_run_that_has_it(project):
    project.makepyfile(
        test_step="""
        import requests

        from conftest import URL


        def test_charge(powercut, setup, charge, charges_are_recorded):
            powercut.run(setup=setup, scenario=charge)

            def check_then_charge():
                requests.get(URL)
                charge()

            powercut.run(
                setup=setup,
                scenario=check_then_charge,
                invariants=[charges_are_recorded],
            )
        """
    )
    result = project.runpytest("--powercut-step", "4")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*AssertionError: charged 2, recorded 0"])


def test_verbose_report_lists_every_step(project):
    project.makepyfile(
        test_steps="""
        def test_charge(powercut, setup, charge, charges_are_recorded):
            powercut.run(
                setup=setup, scenario=charge, invariants=[charges_are_recorded]
            )
        """
    )
    result = project.runpytest("-v")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "steps",
            "  1. before POST https://provider.test/charges",
            "  2. after POST https://provider.test/charges (response lost)  (failed)",
        ],
        consecutive=True,
    )


def test_single_crash_point_does_not_report_calls_sent_by_others(project):
    project.makepyfile(
        test_step="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_charge(powercut, provider, setup):
            def recover():
                if not provider.calls:
                    requests.get(URL)

            powercut.run(
                setup=setup,
                scenario=lambda: requests.post(URL),
                recover=recover,
                invariants=[at_most_once(f"GET {URL}", key=lambda r: r.url)],
            )
        """
    )
    project.runpytest().assert_outcomes(passed=1)
    project.runpytest("--powercut-step", "2").assert_outcomes(passed=1)
