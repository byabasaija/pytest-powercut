import pytest

from pytest_powercut._django_orm import write_effect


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
        ('SELECT "id" FROM "loans_loan"', None),
        ('SAVEPOINT "s1_x1"', None),
        ('ROLLBACK TO SAVEPOINT "s1_x1"', None),
    ],
)
def test_write_effect(sql, effect):
    assert write_effect(sql) == effect
