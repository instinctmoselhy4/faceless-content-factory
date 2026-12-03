"""Approval logic tests: binding, invalidation, replay, authorization."""

import pytest

from factory import approval

REVIEWER = "reviewer-placeholder-001"


def _setup(repo, niche_id, sha="sha-v1"):
    video = repo.create_video(niche_id, "t", sha)
    ap = approval.create_approval(repo, video, "dec-1", "nonce-1", 1, 1, sha)
    return video, ap


def test_approval_valid_when_nothing_changed(repo, niche_id):
    video, _ = _setup(repo, niche_id)
    approval.decide_approval(repo, "dec-1", REVIEWER, "approved")
    assert approval.is_approval_valid(repo, "dec-1", video, "sha-v1", 1, 1) is True


def test_hash_change_invalidates(repo, niche_id):
    video, _ = _setup(repo, niche_id)
    approval.decide_approval(repo, "dec-1", REVIEWER, "approved")
    assert approval.is_approval_valid(repo, "dec-1", video, "sha-CHANGED", 1, 1) is False


def test_script_change_invalidates(repo, niche_id):
    video, _ = _setup(repo, niche_id)
    approval.decide_approval(repo, "dec-1", REVIEWER, "approved")
    assert approval.is_approval_valid(repo, "dec-1", video, "sha-v1", 2, 1) is False


def test_caption_change_invalidates(repo, niche_id):
    video, _ = _setup(repo, niche_id)
    approval.decide_approval(repo, "dec-1", REVIEWER, "approved")
    assert approval.is_approval_valid(repo, "dec-1", video, "sha-v1", 1, 2) is False


def test_silence_is_never_approval(repo, niche_id):
    video, _ = _setup(repo, niche_id)
    # No decision was ever recorded.
    assert approval.is_approval_valid(repo, "dec-1", video, "sha-v1", 1, 1) is False


def test_rejected_is_not_valid(repo, niche_id):
    video, _ = _setup(repo, niche_id)
    approval.decide_approval(repo, "dec-1", REVIEWER, "rejected")
    assert approval.is_approval_valid(repo, "dec-1", video, "sha-v1", 1, 1) is False


def test_duplicate_decision_replay_creates_no_second_row(repo, niche_id):
    video, _ = _setup(repo, niche_id)
    first = approval.decide_approval(repo, "dec-1", REVIEWER, "approved")
    second = approval.decide_approval(repo, "dec-1", REVIEWER, "approved")
    assert first["id"] == second["id"]
    assert repo.count("approvals") == 1


def test_second_different_decision_rejected(repo, niche_id):
    _setup(repo, niche_id)
    approval.decide_approval(repo, "dec-1", REVIEWER, "approved")
    with pytest.raises(approval.ApprovalError, match="already decided"):
        approval.decide_approval(repo, "dec-1", REVIEWER, "rejected")


def test_duplicate_create_approval_replay_safe(repo, niche_id):
    video, first = _setup(repo, niche_id)
    second = approval.create_approval(repo, video, "dec-1", "nonce-1", 1, 1, "sha-v1")
    assert first["id"] == second["id"]
    assert repo.count("approvals") == 1


def test_unauthorized_reviewer_rejected(repo, niche_id):
    _setup(repo, niche_id)
    with pytest.raises(approval.ApprovalError, match="not allowlisted"):
        approval.decide_approval(repo, "dec-1", "someone-else", "approved")
    assert repo.get_approval_by_decision("dec-1")["status"] == "pending"


def test_unknown_decision_id_rejected(repo, niche_id):
    with pytest.raises(approval.ApprovalError, match="unknown decision_id"):
        approval.decide_approval(repo, "dec-nope", REVIEWER, "approved")
