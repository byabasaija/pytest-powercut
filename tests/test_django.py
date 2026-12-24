import os
import shutil
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).parent.parent / "example"
DB_ENGINE = os.environ.get("DB_ENGINE", "django.db.backends.sqlite3")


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
            "powercut: 2 of 4 crash points failed; 1 of 1 timeouts failed",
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
            "",
            "timeout 1/1: POST https://provider.example/payouts "
            "timed out after reaching the provider",
            "  at loans?provider.py:*, in send_payout",
            "    response = requests.post(",
            "  payout_is_recorded: executed ['loan-1'], recorded []",
            "  balance_matches_payouts: balance 0.00, executed 100.00",
        ],
        consecutive=True,
    )


def test_example_fails_the_naive_notifications(example):
    result = example.runpytest_subprocess("test_notify.py", "-v")

    result.assert_outcomes(passed=2, failed=3)
    result.stdout.fnmatch_lines(
        [
            "*::test_naive_alert_survives_crashes FAILED*",
            "*::test_alert_survives_crashes PASSED*",
            "*::test_naive_digest_survives_crashes FAILED*",
            "*::test_digest_survives_crashes PASSED*",
            "*::test_digest_sends_each_message_once FAILED*",
        ]
    )
    result.stdout.fnmatch_lines(
        [
            "step 2/3: crash after COMMIT (1 on_commit callback not run)",
            "  at notify?alerts.py:*, in fire_naive",
            "    with transaction.atomic():",
            "  nothing_left: 1 left, such as <Alert: Alert object (1)>",
        ],
        consecutive=True,
    )
    result.stdout.fnmatch_lines(
        [
            "step 3/8: crash before notify.sms.send",
            "  at notify?digest.py:*, in send_digest_naive",
            '    sms.send(subscriber.phone, f"Your summary for {day}")',
            "  at_most_once notify.sms.send: called 2 times with key '+256700000001'",
        ],
        consecutive=True,
    )
    result.stdout.fnmatch_lines(
        [
            "powercut: 3 of 9 crash points failed",
            "",
            "step 2/9: crash after notify.sms.send (result lost)",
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
                # delete() runs in its own transaction.
                "after COMMIT",
            ]
        """
    )
    example.runpytest_subprocess("test_writes.py").assert_outcomes(passed=1)


def test_raw_sql_writes_with_a_comment_are_steps(example):
    example.makepyfile(
        test_raw="""
        import pytest
        from django.db import connection

        from loans.models import Loan


        @pytest.mark.django_db(transaction=True)
        def test_raw(powercut):
            def setup():
                Loan.objects.create(id=1, phone="+256700000001", amount=100)

            def scenario():
                with connection.cursor() as cursor:
                    cursor.execute("/* reconcile */ UPDATE loans_loan SET balance = 1")

            powercut.run(setup=setup, scenario=scenario)

            assert powercut.steps == ["after UPDATE loans_loan"]
        """
    )
    example.runpytest_subprocess("test_raw.py").assert_outcomes(passed=1)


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
                "after COMMIT",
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

            # Django 5.2 runs bulk_create in a transaction, which adds a
            # commit step; Django 6.1 does not.
            assert powercut.steps[0] == "after INSERT INTO loans_payout"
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


def test_each_run_starts_without_the_rows_earlier_runs_wrote(example):
    example.makepyfile(
        test_reset="""
        import pytest

        from loans.models import Loan, Payout


        @pytest.mark.django_db(transaction=True)
        def test_reset(powercut):
            def scenario():
                assert Loan.objects.count() == 1
                assert not Payout.objects.exists()
                loan = Loan.objects.get()
                Payout.objects.create(loan=loan, reference="p-1", amount=100)
                Loan.objects.update(disbursed=True)

            def recover():
                Payout.objects.get_or_create(
                    loan=Loan.objects.get(), reference="p-2", amount=100
                )

            powercut.run(
                setup=lambda: Loan.objects.create(phone="+256700000001", amount=100),
                scenario=scenario,
                recover=recover,
            )

            assert len(powercut.steps) == 2
        """
    )
    example.runpytest_subprocess("test_reset.py").assert_outcomes(passed=1)


def test_reset_covers_tables_written_by_earlier_runs_of_the_test(example):
    example.makepyfile(
        test_two_runs="""
        import pytest

        from loans.models import Loan


        @pytest.mark.django_db(transaction=True)
        def test_two_runs(powercut):
            powercut.run(scenario=lambda: Loan.objects.create(phone="a", amount=1))

            def second():
                assert not Loan.objects.exists()
                Loan.objects.create(phone="b", amount=1)

            powercut.run(scenario=second)
        """
    )
    example.runpytest_subprocess("test_two_runs.py").assert_outcomes(passed=1)


def test_reset_empties_tables_whose_names_need_quotes(example):
    example.makepyfile(
        test_quoted="""
        import pytest
        from django.db import connection

        from loans.models import Loan

        TABLE = connection.ops.quote_name("audit-log")


        @pytest.fixture
        def audit_log():
            with connection.cursor() as cursor:
                cursor.execute(f"CREATE TABLE {TABLE} (id integer)")
            yield
            with connection.cursor() as cursor:
                cursor.execute(f"DROP TABLE {TABLE}")


        @pytest.mark.django_db(transaction=True)
        def test_quoted(powercut, audit_log):
            def scenario():
                with connection.cursor() as cursor:
                    cursor.execute(f"SELECT count(*) FROM {TABLE}")
                    assert cursor.fetchone()[0] == 0
                    cursor.execute(f"INSERT INTO {TABLE} (id) VALUES (1)")
                Loan.objects.create(phone="+256700000001", amount=100)

            powercut.run(scenario=scenario)

            assert powercut.steps[0] == "after INSERT INTO audit-log"
        """
    )
    example.runpytest_subprocess("test_quoted.py").assert_outcomes(passed=1)


def test_reset_keeps_rows_of_tables_no_run_writes(example):
    example.makepyfile(
        test_kept="""
        import pytest

        from loans.models import Loan, Payout


        @pytest.mark.django_db(transaction=True)
        def test_kept(powercut):
            loan = Loan.objects.create(phone="+256700000001", amount=100)

            def scenario():
                assert list(Loan.objects.all()) == [loan]
                assert not Payout.objects.exists()
                Payout.objects.create(loan=loan, reference="p-1", amount=100)
                Payout.objects.update(status="succeeded")

            powercut.run(scenario=scenario)

            assert len(powercut.steps) == 2
        """
    )
    example.runpytest_subprocess("test_kept.py").assert_outcomes(passed=1)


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


def test_commits_are_steps(example):
    example.makepyfile(
        test_commits="""
        import pytest
        from django.db import transaction

        from loans.models import Loan


        def create_loan(id):
            Loan.objects.create(id=id, phone="+256700000001", amount=100)


        @pytest.mark.django_db(transaction=True)
        def test_commits(powercut):
            states = []

            def scenario():
                with transaction.atomic():
                    create_loan(1)
                    create_loan(2)
                with transaction.atomic():
                    Loan.objects.select_for_update().get(id=1)
                create_loan(3)

            def record_state():
                states.append(sorted(Loan.objects.values_list("id", flat=True)))

            powercut.run(scenario=scenario, invariants=[record_state])

            assert powercut.steps == [
                "after INSERT INTO loans_loan",
                "after INSERT INTO loans_loan",
                "after COMMIT",
                "after INSERT INTO loans_loan",
            ]
            assert states == [[1, 2, 3], [], [], [1, 2], [1, 2, 3]]
        """
    )
    example.runpytest_subprocess("test_commits.py").assert_outcomes(passed=1)


def test_crash_after_a_commit_skips_on_commit_callbacks(example):
    example.makepyfile(
        test_on_commit="""
        import pytest
        from django.db import transaction

        from loans.models import Loan


        @pytest.mark.django_db(transaction=True)
        def test_on_commit(powercut):
            notified = []
            counts = []

            def scenario():
                with transaction.atomic():
                    Loan.objects.create(id=1, phone="+256700000001", amount=100)
                    transaction.on_commit(lambda: notified.append("loan-1"))
                    transaction.on_commit(lambda: notified.append("sms-1"))

            powercut.run(
                setup=notified.clear,
                scenario=scenario,
                invariants=[lambda: counts.append(len(notified))],
            )

            assert powercut.steps == [
                "after INSERT INTO loans_loan",
                "after COMMIT (2 on_commit callbacks not run)",
            ]
            assert counts == [2, 0, 0]
        """
    )
    example.runpytest_subprocess("test_on_commit.py").assert_outcomes(passed=1)


def test_crash_discards_a_transaction_managed_by_hand(example):
    example.makepyfile(
        test_manual="""
        import pytest
        from django.db import connection, transaction

        from loans.models import Loan


        def create_loan(id):
            Loan.objects.create(id=id, phone="+256700000001", amount=100)


        @pytest.mark.django_db(transaction=True)
        def test_manual(powercut):
            states = []

            def scenario():
                transaction.set_autocommit(False)
                try:
                    create_loan(1)
                    create_loan(2)
                finally:
                    transaction.commit()
                    transaction.set_autocommit(True)

            def record_state():
                loans = sorted(Loan.objects.values_list("id", flat=True))
                states.append((loans, connection.get_autocommit()))

            powercut.run(scenario=scenario, invariants=[record_state])

            assert states == [
                ([1, 2], True),
                ([], True),
                ([], True),
                ([1, 2], True),
            ]
        """
    )
    result = example.runpytest_subprocess("test_manual.py")

    result.assert_outcomes(passed=1, warnings=1)
    result.stdout.fnmatch_lines(["*refused after the crash: COMMIT at *"])


def test_reports_the_scenario_error_when_the_connection_breaks(example):
    example.makepyfile(
        test_broken="""
        import pytest
        from django.db import connection

        from loans.models import Loan


        def broken():
            raise RuntimeError("connection broken")


        @pytest.mark.django_db(transaction=True)
        def test_broken(powercut):
            def scenario():
                Loan.objects.create(phone="+256700000001", amount=100)
                connection.get_autocommit = broken
                raise ValueError("scenario error")

            try:
                with pytest.raises(ValueError, match="scenario error"):
                    powercut.run(scenario=scenario)
            finally:
                del connection.get_autocommit
        """
    )
    example.runpytest_subprocess("test_broken.py").assert_outcomes(passed=1)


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


@pytest.mark.skipif(not DB_ENGINE.endswith("postgresql"), reason="PostgreSQL only")
def test_reset_turns_off_triggers_that_refuse_deletes(example):
    example.makepyfile(
        test_ledger="""
        import pytest
        from django.db import DatabaseError, connection

        from loans.models import Loan, Payout


        @pytest.fixture
        def append_only():
            with connection.cursor() as cursor:
                cursor.execute(
                    "CREATE FUNCTION refuse_change() RETURNS trigger AS $$ BEGIN "
                    "RAISE EXCEPTION 'payouts are immutable'; END $$ LANGUAGE plpgsql"
                )
                cursor.execute(
                    "CREATE TRIGGER append_only BEFORE UPDATE OR DELETE "
                    "ON loans_payout FOR EACH ROW EXECUTE FUNCTION refuse_change()"
                )
            yield
            with connection.cursor() as cursor:
                cursor.execute("DROP TRIGGER append_only ON loans_payout")
                cursor.execute("DROP FUNCTION refuse_change()")


        @pytest.mark.django_db(transaction=True)
        def test_ledger(powercut, append_only):
            def scenario():
                assert not Payout.objects.exists()
                loan = Loan.objects.create(phone="+256700000001", amount=100)
                Payout.objects.create(loan=loan, reference="p-1", amount=100)

            powercut.run(scenario=scenario)

            assert len(powercut.steps) == 2
            with pytest.raises(DatabaseError, match="immutable"):
                Payout.objects.all().delete()
        """
    )
    example.runpytest_subprocess("test_ledger.py").assert_outcomes(passed=1)


@pytest.mark.skipif(not DB_ENGINE.endswith("sqlite3"), reason="SQLite only")
def test_reset_that_fails_points_to_the_reset_argument(example):
    example.makepyfile(
        test_ledger="""
        import pytest
        from django.db import connection

        from loans.models import Loan, Payout


        @pytest.fixture
        def append_only():
            with connection.cursor() as cursor:
                cursor.execute(
                    "CREATE TRIGGER append_only BEFORE DELETE ON loans_payout "
                    "BEGIN SELECT RAISE(ABORT, 'payouts are immutable'); END"
                )
            yield
            with connection.cursor() as cursor:
                cursor.execute("DROP TRIGGER append_only")


        @pytest.mark.django_db(transaction=True)
        def test_ledger(powercut, append_only):
            def scenario():
                loan = Loan.objects.create(phone="+256700000001", amount=100)
                Payout.objects.create(loan=loan, reference="p-1", amount=100)

            powercut.run(scenario=scenario)
        """
    )
    result = example.runpytest_subprocess("test_ledger.py")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*powercut could not empty the tables earlier runs wrote: "
            "payouts are immutable. Pass reset= to powercut.run, with your own "
            "reset or powercut.flush*"
        ]
    )


def test_reset_replaces_emptying_the_written_tables(example):
    example.makepyfile(
        test_custom_reset="""
        import pytest

        from loans.models import Loan

        resets = []


        @pytest.mark.django_db(transaction=True)
        def test_custom_reset(powercut):
            def scenario():
                assert Loan.objects.count() == len(resets) - 1
                Loan.objects.create(phone="+256700000001", amount=100)

            powercut.run(scenario=scenario, reset=lambda: resets.append(1))

            assert len(resets) == 1 + len(powercut.steps)
        """
    )
    example.runpytest_subprocess("test_custom_reset.py").assert_outcomes(passed=1)


def test_flush_empties_every_table(example):
    example.makepyfile(
        test_flush="""
        import pytest
        from django.contrib.auth.models import Permission

        from loans.models import Loan, Payout


        @pytest.mark.django_db(transaction=True)
        def test_flush(powercut):
            Loan.objects.create(phone="+256700000001", amount=100)

            def scenario():
                assert not Loan.objects.exists()
                assert Permission.objects.filter(codename="add_loan").exists()
                loan = Loan.objects.create(phone="+256700000002", amount=100)
                Payout.objects.create(loan=loan, reference="p-1", amount=100)

            powercut.run(scenario=scenario, reset=powercut.flush)

            assert len(powercut.steps) == 2
        """
    )
    example.runpytest_subprocess("test_flush.py").assert_outcomes(passed=1)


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
                Loan.objects.create(phone="+256700000001", amount=100)

            powercut.run(scenario=scenario)

            assert powercut.steps == ["after INSERT INTO loans_loan"]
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
