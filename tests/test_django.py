import shutil
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).parent.parent / "example"


@pytest.fixture
def example(pytester):
    """A copy of the example Django project to run tests against.

    Django configures itself once per process, so tests run it in a
    subprocess.
    """
    shutil.copytree(
        EXAMPLE,
        pytester.path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.sqlite3"),
    )
    return pytester


def test_example_fails_the_naive_disbursement_only(example):
    result = example.runpytest_subprocess("test_disburse.py", "-v")

    result.assert_outcomes(passed=2, failed=1)
    result.stdout.fnmatch_lines(
        [
            "*::test_naive_disbursement_survives_crashes FAILED*",
            "*::test_disbursement_with_intent_survives_crashes PASSED*",
        ]
    )
    result.stdout.fnmatch_lines(
        [
            "powercut: 2 of 4 crash points failed",
            "",
            "step 2/4: crash after POST https://provider.example/payouts "
            "(response lost)",
            "  at loans?provider.py:*, in send_payout",
            "    response = requests.post(",
            "  payout_is_recorded: executed ['loan-1'], recorded []",
            "  balance_matches_payouts: balance 0.00, executed 100.00",
            "",
            "step 3/4: crash after UPDATE loans_loan",
            "  at loans?services.py:*, in disburse_naive",
            "    loan.save()",
            "  payout_is_recorded: executed ['loan-1'], recorded []",
        ],
        consecutive=True,
    )


def test_scenario_writes_are_steps_and_setup_writes_are_not(example):
    example.makepyfile(
        test_writes="""
        import pytest

        from loans.models import Loan, Payout


        @pytest.mark.django_db(transaction=True)
        def test_writes(powercut):
            def setup():
                Loan.objects.create(id=1, phone="+256700000001", amount=100)

            def scenario():
                loan = Loan.objects.get(id=1)
                loan.save()
                Payout.objects.create(loan=loan, reference="p-1", amount=100)
                Payout.objects.all().delete()

            powercut.run(setup=setup, scenario=scenario)

            assert powercut.steps == [
                "after UPDATE loans_loan",
                "after INSERT INTO loans_payout",
                "after DELETE FROM loans_payout",
            ]
        """
    )
    example.runpytest_subprocess("test_writes.py").assert_outcomes(passed=1)


def test_steps_follow_the_order_of_writes_and_calls(example):
    example.makepyfile(
        test_steps="""
        import pytest

        from loans.models import Loan


        def create_loan():
            Loan.objects.create(id=1, phone="+256700000001", amount=100)


        @pytest.mark.django_db(transaction=True)
        def test_naive(client, provider, powercut):
            powercut.run(
                setup=create_loan,
                scenario=lambda: client.post("/loans/1/disburse/naive"),
            )

            assert powercut.steps == [
                "before POST https://provider.example/payouts",
                "after POST https://provider.example/payouts (response lost)",
                "after UPDATE loans_loan",
                "after INSERT INTO loans_payout",
            ]


        @pytest.mark.django_db(transaction=True)
        def test_with_intent(client, provider, powercut):
            powercut.run(
                setup=create_loan,
                scenario=lambda: client.post("/loans/1/disburse/with-intent"),
            )

            assert powercut.steps == [
                "after INSERT INTO loans_payout",
                "before POST https://provider.example/payouts",
                "after POST https://provider.example/payouts (response lost)",
                "after UPDATE loans_loan",
                "after UPDATE loans_payout",
            ]
        """
    )
    example.runpytest_subprocess("test_steps.py").assert_outcomes(passed=2)


def test_inserts_that_ignore_conflicts_are_steps(example):
    example.makepyfile(
        test_bulk="""
        import pytest

        from loans.models import Loan, Payout


        @pytest.mark.django_db(transaction=True)
        def test_bulk(powercut):
            def setup():
                Loan.objects.create(id=1, phone="+256700000001", amount=100)

            def scenario():
                Payout.objects.bulk_create(
                    [Payout(loan_id=1, reference="p-1", amount=100)],
                    ignore_conflicts=True,
                )

            powercut.run(setup=setup, scenario=scenario)

            assert powercut.steps == ["after INSERT INTO loans_payout"]
        """
    )
    example.runpytest_subprocess("test_bulk.py").assert_outcomes(passed=1)


def test_uses_only_the_databases_the_test_may_access(example):
    with (example.path / "settings.py").open("a") as settings:
        settings.write(
            'DATABASES["other"] = {**DATABASES["default"], '
            '"NAME": DATABASES["default"]["NAME"] + "_other"}\n'
        )
    example.makepyfile(
        test_databases="""
        import pytest

        from loans.models import Loan


        @pytest.mark.django_db(transaction=True)
        def test_default_only(powercut):
            powercut.run(scenario=lambda: Loan.objects.create(phone="x", amount=1))

            assert powercut.steps == ["after INSERT INTO loans_loan"]


        @pytest.mark.django_db(transaction=True, databases=["default", "other"])
        def test_both(powercut):
            def scenario():
                assert not Loan.objects.using("other").exists()
                Loan.objects.create(phone="x", amount=1)
                Loan.objects.using("other").create(phone="x", amount=1)

            powercut.run(scenario=scenario)

            assert powercut.steps == [
                "after INSERT INTO loans_loan",
                "after INSERT INTO loans_loan on other",
            ]


        @pytest.mark.django_db(transaction=True, databases="__all__")
        def test_all(powercut):
            powercut.run(
                scenario=lambda: Loan.objects.using("other").create(phone="x", amount=1)
            )

            assert powercut.steps == ["after INSERT INTO loans_loan on other"]


        @pytest.mark.django_db(True, False, ["other"])
        def test_positional(powercut):
            powercut.run(
                scenario=lambda: Loan.objects.using("other").create(phone="x", amount=1)
            )

            assert powercut.steps == ["after INSERT INTO loans_loan on other"]
        """
    )
    example.runpytest_subprocess("test_databases.py").assert_outcomes(passed=4)


def test_uses_no_database_in_a_test_without_database_access(example):
    example.makepyfile(
        test_http_only="""
        import requests
        import responses

        URL = "https://provider.test/charges"


        def test_http_only(powercut):
            with responses.RequestsMock() as mock:
                mock.post(URL)
                powercut.run(scenario=lambda: requests.post(URL))

            assert powercut.steps == [
                f"before POST {URL}",
                f"after POST {URL} (response lost)",
            ]
        """
    )
    example.runpytest_subprocess("test_http_only.py").assert_outcomes(passed=1)


def test_uses_the_default_database_with_a_database_fixture(example):
    example.makepyfile(
        test_fixture="""
        from loans.models import Loan


        def test_fixture(powercut, transactional_db):
            def scenario():
                assert not Loan.objects.exists()
                Loan.objects.create(phone="x", amount=1)

            powercut.run(scenario=scenario)

            assert powercut.steps == ["after INSERT INTO loans_loan"]
        """
    )
    example.runpytest_subprocess("test_fixture.py").assert_outcomes(passed=1)


def test_each_run_starts_from_an_empty_database(example):
    example.makepyfile(
        test_reset="""
        import pytest

        from loans.models import Loan


        @pytest.mark.django_db(transaction=True)
        def test_reset(powercut):
            def scenario():
                assert list(Loan.objects.values_list("id", flat=True)) == [1]
                Loan.objects.update(balance=100)

            powercut.run(
                setup=lambda: Loan.objects.create(phone="+256700000001", amount=100),
                scenario=scenario,
            )
        """
    )
    example.runpytest_subprocess("test_reset.py").assert_outcomes(passed=1)


def test_crash_rolls_back_an_open_transaction(example):
    example.makepyfile(
        test_atomic="""
        import pytest
        from django.db import transaction

        from loans.models import Loan, Payout


        def setup():
            Loan.objects.create(id=1, phone="+256700000001", amount=100)


        def confirm():
            Loan.objects.filter(id=1).update(balance=100)
            Payout.objects.create(loan_id=1, reference="p-1", amount=100)


        def balance_and_payout_change_together():
            balance = Loan.objects.get(id=1).balance
            assert (balance == 100) == Payout.objects.exists()


        @pytest.mark.django_db(transaction=True)
        def test_with_atomic(powercut):
            def scenario():
                with transaction.atomic():
                    confirm()

            powercut.run(
                setup=setup,
                scenario=scenario,
                invariants=[balance_and_payout_change_together],
            )


        @pytest.mark.django_db(transaction=True)
        def test_without_atomic(powercut):
            powercut.run(
                setup=setup,
                scenario=confirm,
                invariants=[balance_and_payout_change_together],
            )
        """
    )
    result = example.runpytest_subprocess("test_atomic.py", "-v")

    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(
        [
            "*::test_with_atomic PASSED*",
            "*::test_without_atomic FAILED*",
        ]
    )
    result.stdout.fnmatch_lines(
        ["step 1/2: crash after UPDATE loans_loan", "*", "  balance_and_payout*"]
    )


def test_refuses_writes_after_the_crash(example):
    example.makepyfile(
        test_cleanup="""
        import pytest

        from loans.models import Loan, Payout


        def setup():
            Loan.objects.create(id=1, phone="+256700000001", amount=100)


        def scenario():
            try:
                Payout.objects.create(loan_id=1, reference="p-1", amount=100)
            finally:
                Loan.objects.filter(id=1).update(disbursed=True)


        def payout_marks_loan_disbursed():
            if Payout.objects.exists():
                assert Loan.objects.get(id=1).disbursed


        @pytest.mark.django_db(transaction=True)
        def test_cleanup(powercut):
            powercut.run(
                setup=setup,
                scenario=scenario,
                invariants=[payout_marks_loan_disbursed],
            )
        """
    )
    result = example.runpytest_subprocess("test_cleanup.py")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "step 1/2: crash after INSERT INTO loans_payout",
            "*",
            "*",
            "  refused after the crash: UPDATE loans_loan "
            "at test_cleanup.py:*, in scenario",
            "  payout_marks_loan_disbursed: assert False*",
        ],
        consecutive=True,
    )


def test_reset_keeps_content_types_and_permissions(example):
    example.makepyfile(
        test_framework_tables="""
        import pytest
        from django.contrib.auth.models import Permission
        from django.contrib.contenttypes.models import ContentType

        from loans.models import Loan


        @pytest.mark.django_db(transaction=True)
        def test_framework_tables(powercut):
            def scenario():
                ContentType.objects.get_for_model(Loan)
                Permission.objects.get(codename="add_loan")

            powercut.run(scenario=scenario)

            assert powercut.steps == []
        """
    )
    example.runpytest_subprocess("test_framework_tables.py").assert_outcomes(passed=1)


def test_requires_a_transactional_test(example):
    example.makepyfile(
        test_guard="""
        import pytest


        @pytest.mark.django_db
        def test_guard(powercut):
            powercut.run(scenario=lambda: None)
        """
    )
    result = example.runpytest_subprocess("test_guard.py")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*powercut needs real commits: mark the test with "
            "@pytest.mark.django_db(transaction=True)*"
        ]
    )
