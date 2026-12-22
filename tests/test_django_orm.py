import pytest

from pytest_powercut._django_orm import writes


@pytest.mark.parametrize(
    ("sql", "effect"),
    [
        ('INSERT INTO "loans_payout" ("id") VALUES (%s)', "INSERT INTO loans_payout"),
        (
            'INSERT OR IGNORE INTO "loans_payout" ("id") VALUES (%s)',
            "INSERT INTO loans_payout",
        ),
        (
            "INSERT IGNORE INTO `loans_payout` (`id`) VALUES (%s)",
            "INSERT INTO loans_payout",
        ),
        ("  insert into loans_payout values (1)", "INSERT INTO loans_payout"),
        ('UPDATE "loans_loan" SET "balance" = %s', "UPDATE loans_loan"),
        ('DELETE FROM "loans_payout" WHERE "id" = %s', "DELETE FROM loans_payout"),
        (
            '/* controller=payouts */ INSERT INTO "loans_payout" ("id") VALUES (%s)',
            "INSERT INTO loans_payout",
        ),
        ('-- reconcile\nUPDATE "loans_loan" SET "balance" = %s', "UPDATE loans_loan"),
        (
            "REPLACE INTO `loans_payout` (`id`) VALUES (%s)",
            "REPLACE INTO loans_payout",
        ),
        (
            'MERGE INTO "loans_loan" AS l USING "due" AS d ON ...',
            "MERGE INTO loans_loan",
        ),
        (
            'WITH due AS (SELECT "id" FROM "loans_loan") UPDATE "loans_loan" SET x = 1',
            "UPDATE loans_loan",
        ),
        (
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n), "
            'm AS MATERIALIZED (SELECT 2) INSERT INTO "loans_payout" SELECT * FROM n',
            "INSERT INTO loans_payout",
        ),
        (
            'WITH gone AS (DELETE FROM "loans_payout" RETURNING "id") '
            "SELECT count(*) FROM gone",
            "DELETE FROM loans_payout",
        ),
        (
            "WITH a AS (SELECT ')' AS p) /* next */ , b AS (SELECT 1) "
            'DELETE FROM "loans_payout"',
            "DELETE FROM loans_payout",
        ),
        (
            'UPDATE "billing"."loans_loan" SET "balance" = %s',
            "UPDATE billing.loans_loan",
        ),
        ('INSERT INTO "audit-log" ("id") VALUES (%s)', "INSERT INTO audit-log"),
        ("DELETE FROM `audit log` WHERE `id` = %s", "DELETE FROM audit log"),
        ('WITH a AS (SELECT 1) SELECT * FROM "loans_loan"', None),
        ('SELECT "id" FROM "loans_loan" FOR UPDATE', None),
        ('SELECT "id" FROM "loans_loan"', None),
        ('SAVEPOINT "s1_x1"', None),
        ('ROLLBACK TO SAVEPOINT "s1_x1"', None),
    ],
)
def test_first_write(sql, effect):
    found = writes(sql)
    assert (str(found[0]) if found else None) == effect


def test_every_write_of_a_statement():
    sql = (
        'WITH gone AS (DELETE FROM "loans_payout" RETURNING "id") '
        'UPDATE "loans_loan" SET "paid" = false'
    )
    assert [write.table for write in writes(sql)] == ["loans_payout", "loans_loan"]


@pytest.mark.parametrize(
    ("sql", "name"),
    [
        ('UPDATE "billing"."loans_loan" SET x = 1', '"billing"."loans_loan"'),
        ("UPDATE `audit log` SET x = 1", "`audit log`"),
        ("UPDATE Orders SET x = 1", "Orders"),
    ],
)
def test_writes_keep_the_table_name_as_written(sql, name):
    assert writes(sql)[0].name == name
