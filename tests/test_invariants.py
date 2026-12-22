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
                    at_most_once(f"POST {URL}", key=lambda r: r.json()["reference"]),
                ],
                timeouts=False,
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


def test_at_most_once_requires_a_key():
    from pytest_powercut.invariants import at_most_once

    with pytest.raises(TypeError, match="key"):
        at_most_once("POST https://provider.test/charges")


def test_at_most_once_allows_the_retry_of_the_call_in_flight(project):
    project.makepyfile(
        test_retry="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_charge(powercut, setup, ledger):
            def charge():
                requests.post(URL, json={"reference": "c-1"})
                ledger.append("c-1")

            def recover():
                if not ledger:
                    charge()

            powercut.run(
                setup=setup,
                scenario=charge,
                recover=recover,
                invariants=[
                    at_most_once(
                        f"POST {URL}",
                        key=lambda r: r.json()["reference"],
                        allow_in_flight=True,
                    )
                ],
            )
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_at_most_once_allows_no_other_repeat(project):
    project.makepyfile(
        test_other="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_charge(powercut, setup, ledger):
            def charge():
                requests.post(URL, json={"reference": "c-1"})
                requests.get(URL)
                ledger.append("c-1")

            def recover():
                if not ledger:
                    requests.post(URL, json={"reference": "c-1"})

            powercut.run(
                setup=setup,
                scenario=charge,
                recover=recover,
                invariants=[
                    at_most_once(
                        f"POST {URL}",
                        key=lambda r: r.json()["reference"],
                        allow_in_flight=True,
                    )
                ],
                timeouts=False,
            )
        """
    )
    result = project.runpytest("-v")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "steps",
            "  1. before POST https://provider.test/charges",
            "  2. after POST https://provider.test/charges (response lost)",
            "  3. before GET https://provider.test/charges  (failed)",
            "  4. after GET https://provider.test/charges (response lost)  (failed)",
        ],
        consecutive=True,
    )


def test_at_most_once_allows_the_call_in_flight_only_one_retry(project):
    project.makepyfile(
        test_third="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_charge(powercut, setup, ledger):
            def charge():
                requests.post(URL, json={"reference": "c-1"})
                ledger.append("c-1")

            def recover():
                if len(ledger) < 2:
                    requests.post(URL, json={"reference": "c-1"})
                    requests.post(URL, json={"reference": "c-1"})
                    ledger.extend(["c-1", "c-1"])

            powercut.run(
                setup=setup,
                scenario=charge,
                recover=recover,
                invariants=[
                    at_most_once(
                        f"POST {URL}",
                        key=lambda r: r.json()["reference"],
                        allow_in_flight=True,
                    )
                ],
                timeouts=False,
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
            "  at_most_once POST https://provider.test/charges: "
            "sent 3 times with key 'c-1'",
        ],
        consecutive=True,
    )


def test_in_flight_is_the_call_whose_response_was_lost(project):
    project.makepyfile(
        test_in_flight="""
        import requests

        from conftest import URL


        def test_charge(powercut, provider):
            seen = []

            def scenario():
                requests.post(URL)
                requests.get(URL)

            powercut.run(
                scenario=scenario,
                invariants=[
                    lambda: seen.append(
                        powercut.in_flight and powercut.in_flight.method
                    )
                ],
            )

            # No crash; four crash points; then the timeouts of POST and GET.
            assert seen == [None, None, "POST", None, "GET", "POST", "GET"]
            assert powercut.in_flight is None
        """
    )
    project.runpytest().assert_outcomes(passed=1)


def test_same_idempotency_key_finds_a_retry_with_a_new_key(project):
    project.makepyfile(
        test_keys="""
        import uuid

        import requests

        from conftest import URL
        from pytest_powercut.invariants import same_idempotency_key

        KEYS = same_idempotency_key(
            f"POST {URL}",
            header="Idempotency-Key",
            per=lambda r: r.json()["reference"],
        )


        def charge(key):
            requests.post(
                URL, json={"reference": "c-1"}, headers={"Idempotency-Key": key}
            )


        def test_new_key_per_attempt(powercut, setup, ledger):
            def attempt():
                charge(str(uuid.uuid4()))
                ledger.append("c-1")

            def recover():
                if not ledger:
                    attempt()

            powercut.run(
                setup=setup, scenario=attempt, recover=recover, invariants=[KEYS]
            )


        def test_key_kept_for_retries(powercut, setup, ledger):
            def attempt():
                charge("charge-c-1")
                ledger.append("c-1")

            def recover():
                if not ledger:
                    attempt()

            powercut.run(
                setup=setup, scenario=attempt, recover=recover, invariants=[KEYS]
            )
        """
    )
    result = project.runpytest("-v")

    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(
        [
            "*::test_new_key_per_attempt FAILED*",
            "*::test_key_kept_for_retries PASSED*",
        ]
    )
    result.stdout.fnmatch_lines(
        [
            "step 2/2: crash after POST https://provider.test/charges (response lost)",
            "*",
            "*",
            "  same_idempotency_key POST https://provider.test/charges: "
            "2 keys for 'c-1': '*', '*'",
        ],
        consecutive=True,
    )


def test_same_idempotency_key_finds_a_missing_or_shared_key(project):
    project.makepyfile(
        test_keys="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import same_idempotency_key


        def charge(reference, headers):
            requests.post(URL, json={"reference": reference}, headers=headers)


        def check(**key):
            return same_idempotency_key(
                f"POST {URL}", per=lambda r: r.json()["reference"], **key
            )


        def test_missing(powercut, provider):
            powercut.run(
                scenario=lambda: charge("c-1", {}),
                invariants=[check(header="Idempotency-Key")],
            )


        def test_shared(powercut, provider):
            def scenario():
                charge("c-1", {"Idempotency-Key": "k-1"})
                charge("c-2", {"Idempotency-Key": "k-1"})

            powercut.run(
                scenario=scenario,
                invariants=[check(key=lambda r: r.headers.get("Idempotency-Key"))],
            )
        """
    )
    result = project.runpytest()

    result.assert_outcomes(failed=2)
    call = "same_idempotency_key POST https://provider.test/charges"
    result.stdout.fnmatch_lines([f"  {call}: sent without a key for 'c-1'"])
    result.stdout.fnmatch_lines(
        [f"  {call}: key 'k-1' used for 2 operations: 'c-1', 'c-2'"]
    )


def test_same_idempotency_key_accepts_a_new_key_after_a_rejection(project):
    project.makepyfile(
        test_rejected="""
        import pytest
        import requests
        import responses

        from pytest_powercut.invariants import same_idempotency_key

        URL = "https://provider.test/charges"
        KEYS = same_idempotency_key(
            f"POST {URL}",
            header="Idempotency-Key",
            per=lambda r: r.json()["reference"],
        )


        def send(statuses, attempts):
            with responses.RequestsMock() as mock:
                for status in statuses:
                    mock.post(URL, status=status)
                for reference, key in attempts:
                    requests.post(
                        URL,
                        json={"reference": reference},
                        headers={"Idempotency-Key": key},
                    )


        @pytest.mark.parametrize("status", [400, 409])
        def test_retry(powercut, status):
            attempts = [("c-1", "k-1"), ("c-1", "k-2")]
            powercut.run(
                scenario=lambda: send([status, 200], attempts), invariants=[KEYS]
            )


        def test_shared(powercut):
            attempts = [("c-1", "k-1"), ("c-2", "k-1")]
            powercut.run(
                scenario=lambda: send([200, 400], attempts), invariants=[KEYS]
            )
        """
    )
    result = project.runpytest("-v")

    result.assert_outcomes(passed=1, failed=2)
    result.stdout.fnmatch_lines(
        [
            "*::test_retry[[]400[]] PASSED*",
            "*::test_retry[[]409[]] FAILED*",
            "*::test_shared FAILED*",
        ]
    )
    result.stdout.fnmatch_lines(["*: 2 keys for 'c-1': 'k-1', 'k-2'"])
    result.stdout.fnmatch_lines(["*: key 'k-1' used for 2 operations: 'c-1', 'c-2'"])


def test_same_idempotency_key_needs_one_way_to_read_the_key():
    from pytest_powercut.invariants import same_idempotency_key

    with pytest.raises(TypeError, match="one of header or key"):
        same_idempotency_key("POST https://provider.test/charges", per=str)
    with pytest.raises(TypeError, match="one of header or key"):
        same_idempotency_key(
            "POST https://provider.test/charges",
            per=str,
            header="Idempotency-Key",
            key=str,
        )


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

            powercut.run(
                scenario=scenario,
                invariants=[at_most_once(f"POST {URL}", key=lambda r: r.url)],
            )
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
                    at_most_once(
                        "POST https://provider.test/charge", key=lambda r: r.url
                    ),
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
            "powercut: invariants check calls never sent",
            "",
            "never sent",
            "  POST https://provider.test/charge: checked by an invariant, but sent "
            f"in no run; sent: GET {sent}, POST {sent}",
        ],
        consecutive=True,
    )


def test_helpers_accept_a_call_sent_only_by_recovery(project):
    project.makepyfile(
        test_void="""
        import requests

        from conftest import URL
        from pytest_powercut.invariants import at_most_once


        def test_void(powercut, provider, setup, ledger):
            def scenario():
                ledger.append("pending")
                requests.post(URL)
                ledger.clear()

            def recover():
                if ledger:
                    requests.get(URL)

            powercut.run(
                setup=setup,
                scenario=scenario,
                recover=recover,
                invariants=[at_most_once(f"GET {URL}", key=lambda r: r.url)],
            )
        """
    )
    project.runpytest().assert_outcomes(passed=1)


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
                timeouts=False,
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
        at_most_once("POST https://provider.test/charges", key=lambda r: r.url)()
