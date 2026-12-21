import os
import sysconfig
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

LIBRARY_PATHS = (
    *{sysconfig.get_path(name) for name in ("stdlib", "platstdlib", "purelib")},
    str(Path(__file__).parent),
    "<",
)


@dataclass
class Step:
    label: str
    frame: traceback.FrameSummary | None


def project_frame() -> traceback.FrameSummary | None:
    """Return the innermost frame of the calling stack outside any library."""
    return _innermost_project_frame(traceback.extract_stack())


def _innermost_project_frame(
    frames: Sequence[traceback.FrameSummary],
) -> traceback.FrameSummary | None:
    for frame in reversed(frames):
        if not frame.filename.startswith(LIBRARY_PATHS):
            return frame
    return None


def format_location(frame: traceback.FrameSummary | None) -> str:
    if frame is None:
        return "an unknown location"
    try:
        path = os.path.relpath(frame.filename)
    except ValueError:
        # On Windows, a file on another drive has no relative path.
        path = frame.filename
    return f"{path}:{frame.lineno}, in {frame.name}"


def format_exception(error: BaseException) -> str:
    """Describe an exception and the project code that raised it."""
    message = str(error).splitlines()[0] if str(error) else ""
    description = type(error).__name__ + (f": {message}" if message else "")
    frame = _innermost_project_frame(traceback.extract_tb(error.__traceback__))
    return f"{description} at {format_location(frame)}"


def format_report(
    steps: Sequence[Step],
    failures: Mapping[int | None, Sequence[str]],
    never_sent: Sequence[str] = (),
    list_steps: bool = False,
) -> str:
    """Describe failures, keyed by crash point index or None for no crash,
    and calls that invariants check but no run sent. With list_steps, end
    with every step, the failing ones marked."""
    crash_points = sorted(index for index in failures if index is not None)
    summary = []
    if never_sent:
        summary.append("invariants check calls never sent")
    if None in failures:
        summary.append("failed without a crash")
    if crash_points:
        summary.append(f"{len(crash_points)} of {len(steps)} crash points failed")
    lines = [f"powercut: {'; '.join(summary)}"]

    if never_sent:
        lines += ["", "never sent"]
        lines += [f"  {message}" for message in never_sent]

    if None in failures:
        lines += ["", "no crash"]
        lines += [f"  {message}" for message in failures[None]]

    for index in crash_points:
        step = steps[index]
        lines += ["", f"step {index + 1}/{len(steps)}: crash {step.label}"]
        if step.frame:
            lines.append(f"  at {format_location(step.frame)}")
            if step.frame.line:
                lines.append(f"    {step.frame.line}")
        lines += [f"  {message}" for message in failures[index]]

    if list_steps and steps:
        lines += ["", "steps"]
        for index, step in enumerate(steps):
            mark = "  (failed)" if index in failures else ""
            lines.append(f"  {index + 1}. {step.label}{mark}")

    return "\n".join(lines)
