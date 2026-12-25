"""What the run of a scheduled job has to say about itself. Batch 296.

Every job logs and swallows its own errors (``scheduler.py``'s module docstring), so the
wrapper in :mod:`src.services.job_records` never sees an exception from most of them. This
holds the one run in progress, per task, so two things can reach it from inside a job
without a change to its signature:

- :func:`capture_error_class`, a structlog processor, records the class of any exception a
  log line carries (``log.exception`` and ``exc_info=``), which is how a swallowed error's
  class reaches the run's row.
- :func:`note` lets a job add counts (an archive's size, obligations written).

Deliberately free of heavy imports: ``logging_config`` imports it at boot.
"""

from __future__ import annotations

import sys
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

import structlog


@dataclass
class RunNotes:
    """The run in progress: its job id, the last error class logged, and its counts."""

    job: str
    error_class: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


_current: ContextVar[RunNotes | None] = ContextVar("scheduled_job_run", default=None)


def start_run(job: str) -> tuple[RunNotes, Token[RunNotes | None]]:
    """Open a run for this task. Returns the notes and the token :func:`end_run` needs."""
    notes = RunNotes(job=job)
    return notes, _current.set(notes)


def end_run(token: Token[RunNotes | None]) -> None:
    _current.reset(token)


def current_run() -> RunNotes | None:
    return _current.get()


def note(**counts: Any) -> None:
    """Add counts to the run in progress. A no-op outside a recorded run."""
    run = _current.get()
    if run is not None:
        run.detail.update(counts)


def _exception_class(exc_info: Any) -> str | None:
    if exc_info is True:
        exc = sys.exc_info()[1]
    elif isinstance(exc_info, BaseException):
        exc = exc_info
    elif isinstance(exc_info, tuple) and len(exc_info) == 3:
        exc = exc_info[1]
    else:
        return None
    return type(exc).__name__ if exc is not None else None


def capture_error_class(
    logger: structlog.types.WrappedLogger,
    name: str,
    event_dict: structlog.types.EventDict,
) -> structlog.types.EventDict:
    """Record the class of an exception a log line carries on the run in progress.

    Changes nothing in the line itself. Outside a recorded run it does nothing.
    """
    run = _current.get()
    if run is not None and "exc_info" in event_dict:
        cls = _exception_class(event_dict["exc_info"])
        if cls is not None:
            run.error_class = cls[:120]
    return event_dict
