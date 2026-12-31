"""One row per run of a scheduled job. Batch 296, migration 034."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class JobRun(Base):
    """A run's start, finish, result, error class and counts.

    ``result`` is ``running`` until the run ends, then ``ok`` or ``failed``; the check
    constraint keeps ``finished_at_utc`` empty exactly while it is running.
    """

    __tablename__ = "job_runs"
    __table_args__ = (
        CheckConstraint("result IN ('running', 'ok', 'failed')", name="ck_job_runs_result"),
        CheckConstraint(
            "(result = 'running') = (finished_at_utc IS NULL)", name="ck_job_runs_finished"
        ),
        Index("ix_job_runs_job_started", "job", text("started_at_utc DESC")),
        Index("ix_job_runs_started", "started_at_utc"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    finished_at_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    result: Mapped[str] = mapped_column(String(12), nullable=False, server_default="running")
    error_class: Mapped[str | None] = mapped_column(String(120), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
