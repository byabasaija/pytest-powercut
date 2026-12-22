def test_a_timeout_run_loses_the_response_and_continues(project):
    project.makepyfile(
        test_retry="""
        import uuid

        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_charge(powercut, provider, setup, ledger):
            errors = []

            def charge():
                for attempt in range(2):
                    try:
                        requests.post(URL, json={"id": str(uuid.uuid4())})
                    except requests.Timeout as error:
                        errors.append(error)
                    else:
                        ledger.append("charged")
                        return

            def charged_at_most_once():
                charged = len(provider.calls)
                assert charged <= 1, f"charged {charged} times"

            try:
                powercut.run(
                    setup=setup, scenario=charge, invariants=[charged_at_most_once]
                )
            finally:
                assert isinstance(errors[0], requests.exceptions.ReadTimeout)
                assert str(errors[0]) == "read timed out (simulated by powercut)"
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 1 of 1 timeouts failed",
            "",
            "timeout 1/1: POST https://provider.test/charges "
            "timed out after reaching the provider",
            "  at test_retry.py:*, in charge",
            '    requests.post(URL, json={"id": str(uuid.uuid4())})',
            "  charged_at_most_once: charged 2 times",
        ],
        consecutive=True,
    )


def test_records_the_request_that_timed_out(project):
    project.makepyfile(
        """
        import requests

        from conftest import URL


        def test_charge(powercut, provider, setup):
            seen = []

            def scenario():
                try:
                    requests.post(URL)
                except requests.Timeout:
                    pass
                requests.get(URL)

            powercut.run(
                setup=setup,
                scenario=scenario,
                recover=lambda: requests.get(URL),
                invariants=[lambda: seen.append(list(powercut.sent))],
            )

            # The run without a crash, four crash points, then two timeouts.
            assert len(seen) == 7
            post, get, recovery = seen[5]
            assert (post.call, post.status_code) == (f"POST {URL}", None)
            assert (get.status_code, recovery.status_code) == (200, 200)
            post, get, recovery = seen[6]
            assert post.status_code == 200
            assert get.status_code is None
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_records_and_times_out_httpx_calls(project):
    project.makepyfile(
        """
        import httpx


        def respond(request):
            return httpx.Response(201)


        def test_order(powercut):
            errors = []

            def scenario():
                with httpx.Client(transport=httpx.MockTransport(respond)) as client:
                    try:
                        client.post("https://provider.test/orders", json={"id": 7})
                    except httpx.TimeoutException as error:
                        errors.append(error)

            seen = []
            powercut.run(
                scenario=scenario,
                invariants=[lambda: seen.append(list(powercut.sent))],
            )

            [error] = errors
            assert isinstance(error, httpx.ReadTimeout)
            assert error.request.url == "https://provider.test/orders"
            # The run without a crash, then the timeout run.
            assert [request.status_code for request in seen[0]] == [201]
            assert [request.status_code for request in seen[-1]] == [None]
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_an_exception_after_the_timeout_ends_the_scenario(project):
    project.makepyfile(
        """
        def test_charge(
            powercut, provider, setup, charge, ledger, charges_are_recorded
        ):
            def reconcile():
                ledger[:] = ["charge"] * len(provider.calls)

            powercut.run(
                setup=setup,
                scenario=charge,
                recover=reconcile,
                invariants=[charges_are_recorded],
            )
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_reports_a_timeout_a_run_does_not_reach(project):
    project.makepyfile(
        test_path="""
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
            "timeout 2/2: GET https://provider.test/charges "
            "timed out after reaching the provider",
            "  at test_path.py:*, in scenario",
            "    requests.get(URL)",
            "  not reached: this run took a different path and ended after 1 HTTP call",
        ],
        consecutive=True,
    )


def test_timeouts_can_be_turned_off(project):
    project.makepyfile(
        """
        def test_charge(powercut, setup, charge, charges_are_recorded):
            runs = []

            def count_runs():
                runs.append(1)
                setup()

            powercut.run(
                setup=count_runs,
                scenario=charge,
                timeouts=False,
            )

            assert len(runs) == 3
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_runs_a_single_timeout_and_raises_its_failure(project):
    project.makepyfile(
        test_timeout="""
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
    result = project.runpytest("-s", "--powercut-timeout", "1")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*runs: 2"])
    result.stdout.fnmatch_lines(["E * AssertionError: charged 1, recorded 0"])
    result.stdout.no_fnmatch_line("powercut:*")


def test_single_timeout_options_are_checked(project):
    project.makepyfile(
        """
        import pytest


        @pytest.mark.parametrize("timeouts", [True, False])
        def test_charge(powercut, setup, charge, timeouts):
            powercut.run(setup=setup, scenario=charge, timeouts=timeouts)
        """
    )
    result = project.runpytest("--powercut-timeout", "2")

    result.assert_outcomes(failed=2)
    result.stdout.fnmatch_lines(
        [
            "*--powercut-timeout 2: no powercut.run in this test has 2 HTTP calls; "
            "the most is 1*",
            "*--powercut-timeout: this powercut.run has timeouts=False*",
        ]
    )

    result = project.runpytest("--powercut-step", "1", "--powercut-timeout", "1")

    result.assert_outcomes(failed=2)
    result.stdout.fnmatch_lines(["*use one of --powercut-step and --powercut-timeout*"])


def test_verbose_report_lists_every_timeout(project):
    project.makepyfile(
        """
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
            "timeouts",
            "  1. POST https://provider.test/charges  (failed)",
        ],
        consecutive=True,
    )
