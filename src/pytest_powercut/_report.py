import os
import shlex
import subprocess
import sysconfig
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

LIBRARY_PATHS = (
    *{sysconfig.get_path(name) for name in ("stdlib", "platstdlib", "purelib")},
    str(Path(__file__).parent),
    "<",
)


@dataclass
class Step:
    label: str
    frame: traceback.FrameSummary | None


@dataclass(frozen=True)
class Point:
    """Where a run crashes, or which HTTP call times out, by index in the
    steps or HTTP calls of the run without a crash."""

    kind: Literal["crash", "timeout"]
    index: int
    label: str = field(compare=False)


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
    calls: Sequence[Step],
    failures: Mapping[Point | None, Sequence[str]],
    never_sent: Sequence[str] = (),
    list_steps: bool = False,
    test_id: str | None = None,
) -> str:
    """Describe failures, keyed by point or None for the run without a crash,
    and calls that invariants check but no run sent. With test_id, end with
    the command that runs only the first failing point; with list_steps,
    with every step and HTTP call, the failing ones marked."""
    crashes = sorted(p.index for p in failures if p and p.kind == "crash")
    timeouts = sorted(p.index for p in failures if p and p.kind == "timeout")
    summary = []
    if never_sent:
        summary.append("invariants check calls never sent")
    if None in failures:
        summary.append("failed without a crash")
    if crashes:
        summary.append(f"{len(crashes)} of {len(steps)} crash points failed")
    if timeouts:
        summary.append(f"{len(timeouts)} of {len(calls)} timeouts failed")
    lines = [f"powercut: {'; '.join(summary)}"]

    if never_sent:
        lines += ["", "never sent"]
        lines += [f"  {message}" for message in never_sent]

    if None in failures:
        lines += ["", "no crash"]
        lines += [f"  {message}" for message in failures[None]]

    for index in crashes:
        step = steps[index]
        title = f"step {index + 1}/{len(steps)}: crash {step.label}"
        lines += _section(title, step, failures[Point("crash", index, step.label)])

    for index in timeouts:
        call = calls[index]
        title = (
            f"timeout {index + 1}/{len(calls)}: {call.label} "
            "timed out after reaching the provider"
        )
        lines += _section(title, call, failures[Point("timeout", index, call.label)])

    if test_id and (crashes or timeouts):
        kind, option, index = (
            ("crash point", "--powercut-step", crashes[0])
            if crashes
            else ("timeout", "--powercut-timeout", timeouts[0])
        )
        lines += [
            "",
            f"run only {kind} {index + 1}: "
            f"pytest {shell_quote(test_id)} {option} {index + 1} --pdb",
        ]

    if list_steps:
        lines += _listing("steps", steps, "crash", failures)
        lines += _listing("timeouts", calls, "timeout", failures)

    return "\n".join(lines)


def shell_quote(value: str, windows: bool = os.name == "nt") -> str:
    """Quote value for a shell: on Windows, for cmd and PowerShell, which do
    not read single quotes."""
    return subprocess.list2cmdline([value]) if windows else shlex.quote(value)


def _section(title: str, step: Step, messages: Sequence[str]) -> list[str]:
    lines = ["", title]
    if step.frame:
        lines.append(f"  at {format_location(step.frame)}")
        if step.frame.line:
            lines.append(f"    {step.frame.line}")
    return lines + [f"  {message}" for message in messages]


def _listing(
    title: str,
    steps: Sequence[Step],
    kind: Literal["crash", "timeout"],
    failures: Mapping[Point | None, Sequence[str]],
) -> list[str]:
    if not steps:
        return []
    lines = ["", title]
    for index, step in enumerate(steps):
        failed = Point(kind, index, step.label) in failures
        lines.append(f"  {index + 1}. {step.label}{'  (failed)' if failed else ''}")
    return lines
