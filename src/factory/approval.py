"""Approval logic — pure functions + DB constraints. No messaging code.

An approval binds to (video_id, video_sha256, script_version,
caption_version). If any of the four changes after approval, the approval
is invalid. A timeout or silence is never approval: with no approval row,
is_approval_valid() is False. Only an allowlisted reviewer may decide.
Duplicate or replayed decisions never create a second approval row.
"""

from __future__ import annotations

import sqlite3

from .db import Repository

# Placeholder reviewer id used in this phase. A later phase replaces this
# with the real reviewer id from config/secrets — never a real id here.
DEFAULT_ALLOWLIST = ["reviewer-placeholder-001"]


class ApprovalError(ValueError):
    pass


def create_approval(repo: Repository, video_id: int, decision_id: str,
                    callback_nonce: str, script_version: int,
                    caption_version: int, video_sha256: str) -> dict:
    """Create a pending approval. Replay-safe: an existing decision_id or
    callback_nonce returns the existing row instead of a second row."""
    existing = repo.get_approval_by_decision(decision_id)
    if existing is not None:
        return dict(existing)
    try:
        repo.create_approval(video_id, decision_id, callback_nonce,
                             script_version, caption_version, video_sha256)
    except sqlite3.IntegrityError:
        # Lost a race with an identical insert; return the stored row.
        existing = repo.get_approval_by_decision(decision_id)
        if existing is not None:
            return dict(existing)
        raise
    return dict(repo.get_approval_by_decision(decision_id))


def decide_approval(repo: Repository, decision_id: str, reviewer_id: str,
                    decision: str, note: str = None,
                    allowlist=None) -> dict:
    """Record a decision. decision: approved | rejected | changes_requested.

    Raises ApprovalError for an unauthorized reviewer or an unknown
    decision_id. Replaying the same decision returns the stored row;
    a different decision after one was recorded is rejected.
    """
    allowlist = list(allowlist) if allowlist is not None else DEFAULT_ALLOWLIST
    if reviewer_id not in allowlist:
        raise ApprovalError(f"reviewer '{reviewer_id}' is not allowlisted")
    if decision not in ("approved", "rejected", "changes_requested"):
        raise ApprovalError(f"unknown decision: {decision}")
    row = repo.get_approval_by_decision(decision_id)
    if row is None:
        raise ApprovalError(f"unknown decision_id: {decision_id}")
    if row["status"] != "pending":
        if row["status"] == decision:
            return dict(row)  # replay of the same decision: no-op
        raise ApprovalError(
            f"approval {decision_id} already decided as {row['status']}; "
            "a second decision is not allowed"
        )
    repo.update_approval(decision_id, decision, decided_by=reviewer_id, note=note)
    return dict(repo.get_approval_by_decision(decision_id))


def is_approval_valid(repo: Repository, decision_id: str, video_id: int,
                      video_sha256: str, script_version: int,
                      caption_version: int) -> bool:
    """True only if the approval exists, is approved, and all four bound
    values still match. Any change invalidates it."""
    row = repo.get_approval_by_decision(decision_id)
    if row is None:
        return False
    if row["status"] != "approved":
        return False
    return (
        row["video_id"] == video_id
        and row["video_sha256"] == video_sha256
        and row["script_version"] == script_version
        and row["caption_version"] == caption_version
    )
