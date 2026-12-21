import pytest


def test_at_most_once_finds_a_request_repeated_by_recovery(project):
    project.makepyfile(
        test_twice="""
        import uuid

        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_charge(powercut, setup, ledger):
            def charge():
                requests.post(URL, json={"reference": "c-1", "id": str(uuid.uuid4())})
                ledger.append("c-1")

            def recover():
                if not ledger:
                    charge()

            powercut.run(
                setup=setup,
                scenario=charge,
                recover=recover,
                invariants=[
                    at_most_once(f"POST {URL}"),
                    at_most_once(f"POST {URL}", key=lambda r: r.json()["reference"]),
                ],
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "powercut: 1 of 2 crash points failed",
            "*",
            "step 2/2: crash after POST https://provider.test/charges (response lost)",
            "*",
            "*",
            "  at_most_once POST https://provider.test/charges: "
            "sent 2 times with key 'c-1'",
        ],
        consecutive=True,
    )
    result.stdout.no_fnmatch_line("*sent 2 times with key (*")


def test_helpers_check_only_their_call(project):
    project.makepyfile(
        test_status="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_charge(powercut, provider):
            def scenario():
                requests.post(URL)
                requests.get(URL)
                requests.get(URL)

            powercut.run(scenario=scenario, invariants=[at_most_once(f"POST {URL}")])
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_helpers_fail_when_their_call_is_never_sent(project):
    project.makepyfile(
        test_typo="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once, every_call_recorded


        def test_charge(powercut, provider):
            def scenario():
                requests.post(URL)
                requests.get(URL)

            powercut.run(
                scenario=scenario,
                invariants=[
                    at_most_once("POST https://provider.test/charge"),
                    every_call_recorded(
                        "POST https://provider.test/charge", recorded=lambda r: True
                    ),
                ],
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    sent = "https://provider.test/charges"
    result.stdout.fnmatch_lines(
        [
            "powercut: failed without a crash",
            "",
            "no crash",
            "  at_most_once POST https://provider.test/charge: not sent in the run "
            f"without a crash; sent: GET {sent}, POST {sent}",
            "  every_call_recorded POST https://provider.test/charge: not sent*",
        ],
        consecutive=True,
    )


def test_every_call_recorded_finds_a_request_without_a_record(project):
    project.makepyfile(
        test_lost="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import every_call_recorded


        def test_charge(powercut, setup, ledger):
            def charge():
                requests.post(URL, json={"reference": "c-1"})
                ledger.append("c-1")

            powercut.run(
                setup=setup,
                scenario=charge,
                invariants=[
                    every_call_recorded(
                        f"POST {URL}",
                        recorded=lambda r: r.json()["reference"] in ledger,
                    )
                ],
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "step 2/2: crash after POST https://provider.test/charges (response lost)",
            "*",
            "*",
            "  every_call_recorded POST https://provider.test/charges: "
            '1 of 1 sent not recorded, such as b\'{"reference": "c-1"}\'',
        ],
        consecutive=True,
    )


def test_nothing_left_finds_work_left_half_done(project):
    project.makepyfile(
        test_left="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import nothing_left


        def test_charge(powercut, setup, ledger):
            def charge():
                ledger.append("pending")
                requests.post(URL)
                ledger[-1] = "done"

            powercut.run(
                setup=setup,
                scenario=charge,
                invariants=[nothing_left(lambda: [e for e in ledger if e != "done"])],
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["powercut: 2 of 2 crash points failed", "*", "*", "*", "*", "*", "*", "*"]
    )
    result.stdout.fnmatch_lines(["  nothing_left: 1 left, such as 'pending'"])


def test_invariants_need_a_run():
    from pytest_powercut.invariants import at_most_once

    with pytest.raises(RuntimeError, match="only work inside powercut.run"):
        at_most_once("POST https://provider.test/charges")()
