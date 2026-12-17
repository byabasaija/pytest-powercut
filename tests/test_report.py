import os
import traceback

from pytest_powercut._report import format_location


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
