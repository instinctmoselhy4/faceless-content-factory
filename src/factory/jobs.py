"""Job state machine.

States: pending, running, succeeded, failed, needs_review,
manual_action_required, cancelled.

Every job has a unique job_key. Re-running the same job_key is idempotent:
a succeeded job is returned as-is (no duplicate row, no duplicate effect);
a failed job may be retried with an incremented attempts counter and
exponential backoff; a job left 'running' by a killed process is treated
as stale and resumable.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .db import Repository, utcnow

STATES = {
    "pending",
    "running",
    "succeeded",
    "failed",
    "needs_review",
    "manual_action_required",
    "cancelled",
}

# Allowed transitions. 'running' -> 'pending' is the crash-resume path.
TRANSITIONS = {
    "pending": {"running", "cancelled"},
    "running": {"succeeded", "failed", "needs_review", "manual_action_required",
                "cancelled", "pending"},
    "failed": {"pending", "cancelled"},
    "needs_review": {"pending", "cancelled", "manual_action_required"},
    "manual_action_required": {"pending", "cancelled"},
    "succeeded": set(),
    "cancelled": set(),
}


def backoff_seconds(attempts: int) -> int:
    """Exponential backoff, capped at one hour."""
    return min(2 ** max(attempts, 0), 3600)


class JobError(ValueError):
    pass


def transition(repo: Repository, job_key: str, new_state: str) -> None:
    if new_state not in STATES:
        raise JobError(f"unknown job state: {new_state}")
    row = repo.get_job(job_key)
    if row is None:
        raise JobError(f"unknown job: {job_key}")
    if new_state not in TRANSITIONS[row["state"]]:
        raise JobError(
            f"illegal transition {row['state']} -> {new_state} for job {job_key}"
        )
    repo.update_job(job_key, new_state)


def claim_job(repo: Repository, job_key: str, kind: str, payload_json=None):
    """Claim a job idempotently.

    Returns (row, already_done). A succeeded job is never re-executed.
    A stale 'running' job (crashed process) is reset to pending first.
    A failed job is retried: attempts increments on failure, not on claim.
    """
    row = repo.get_job(job_key)
    if row is None:
        repo.create_job(job_key, kind, payload_json)
        row = repo.get_job(job_key)
    if row["state"] == "succeeded":
        return row, True
    if row["state"] == "running":
        # Crash left it running; resume from this checkpoint.
        repo.update_job(job_key, "pending")
        row = repo.get_job(job_key)
    if row["state"] in ("pending", "failed"):
        repo.update_job(job_key, "running")
        return repo.get_job(job_key), False
    # needs_review / manual_action_required / cancelled: do not auto-run.
    return row, False


def complete_job(repo: Repository, job_key: str) -> None:
    transition(repo, job_key, "succeeded")


def fail_job(repo: Repository, job_key: str, error: str) -> None:
    row = repo.get_job(job_key)
    attempts = (row["attempts"] if row else 0) + 1
    retry_at = (
        datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds(attempts))
    ).isoformat()
    repo.update_job(job_key, "failed", attempts=attempts, last_error=error,
                    next_retry_at=retry_at)


def mark_needs_review(repo: Repository, job_key: str, reason: str) -> None:
    repo.update_job(job_key, "needs_review", last_error=reason)
