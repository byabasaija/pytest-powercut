import os
import traceback

import pytest

from pytest_powercut._report import format_location, shell_quote


def frame_in(directory):
    path = os.path.join(directory, "app", "services.py")
    return traceback.FrameSummary(path, 12, "disburse")


def test_location_is_relative_to_the_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    location = format_location(frame_in(tmp_path))

    assert location == f"{os.path.join('app', 'services.py')}:12, in disburse"


def test_location_is_absolute_without_a_relative_path(monkeypatch, tmp_path):
    def relpath(path):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(os.path, "relpath", relpath)
    frame = frame_in(tmp_path)

    assert format_location(frame) == f"{frame.filename}:12, in disburse"


def test_report_ends_with_the_command_for_the_first_failing_crash_point(project):
    project.makepyfile(
        test_rerun="""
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
            "run only crash point 2: "
            "pytest test_rerun.py::test_charge --powercut-step 2 --pdb"
        ]
    )


def test_report_ends_with_the_command_for_a_failing_timeout(project):
    project.makepyfile(
        test_rerun="""
        import pytest
        import requests

        from conftest import URL


        @pytest.mark.parametrize("amount", [100])
        def test_charge(powercut, provider, setup, ledger, amount):
            def charge():
                ledger.append("pending")
                try:
                    requests.post(URL, json={"amount": amount})
                except requests.Timeout:
                    ledger.clear()
                    return
                ledger[:] = ["charged"]

            def recover():
                if ledger == ["pending"]:
                    ledger[:] = ["charged"] if provider.calls else []

            def charges_are_recorded():
                assert len(provider.calls) == ledger.count("charged")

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
            "powercut: 1 of 1 timeouts failed",
            "run only timeout 1: "
            f"pytest {shell_quote('test_rerun.py::test_charge[100]')} "
            "--powercut-timeout 1 --pdb",
        ]
    )


@pytest.mark.parametrize(
    ("windows", "quoted"),
    [
        (False, "'test_pay.py::test_charge[cash payment]'"),
        (True, '"test_pay.py::test_charge[cash payment]"'),
    ],
)
def test_rerun_command_quotes_for_the_shell(windows, quoted):
    assert shell_quote("test_pay.py::test_charge[cash payment]", windows) == quoted
