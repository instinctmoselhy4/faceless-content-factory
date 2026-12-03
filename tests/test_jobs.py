"""Job state machine tests: idempotency, retries, crash resume."""

from factory import jobs


def test_same_job_twice_is_idempotent(repo):
    row1, done1 = jobs.claim_job(repo, "job-a", "render")
    assert done1 is False
    jobs.complete_job(repo, "job-a")
    row2, done2 = jobs.claim_job(repo, "job-a", "render")
    assert done2 is True
    assert repo.count("jobs") == 1
    assert row2["state"] == "succeeded"


def test_illegal_transition_rejected_real(repo):
    repo.create_job("job-b2", "render")
    import pytest

    with pytest.raises(jobs.JobError, match="illegal transition"):
        jobs.complete_job(repo, "job-b2")


def test_failed_job_retries_with_backoff(repo):
    row, _ = jobs.claim_job(repo, "job-c", "render")
    jobs.fail_job(repo, "job-c", "boom")
    row = repo.get_job("job-c")
    assert row["state"] == "failed"
    assert row["attempts"] == 1
    assert row["last_error"] == "boom"
    assert row["next_retry_at"] is not None
    assert jobs.backoff_seconds(1) == 2
    assert jobs.backoff_seconds(2) == 4
    assert jobs.backoff_seconds(99) == 3600
    # Retry: claim again, fail again — attempts increments, one row only.
    jobs.claim_job(repo, "job-c", "render")
    jobs.fail_job(repo, "job-c", "boom again")
    row = repo.get_job("job-c")
    assert row["attempts"] == 2
    assert repo.count("jobs") == 1


def test_job_resume_after_simulated_crash(repo):
    # A job left 'running' by a killed process is resumable, not stuck.
    repo.create_job("job-d", "render")
    repo.update_job("job-d", "running")
    row, done = jobs.claim_job(repo, "job-d", "render")
    assert done is False
    assert row["state"] == "running"
    jobs.complete_job(repo, "job-d")
    assert repo.get_job("job-d")["state"] == "succeeded"
    assert repo.count("jobs") == 1


def test_needs_review_state(repo):
    repo.create_job("job-e", "fact-check")
    jobs.claim_job(repo, "job-e", "fact-check")
    jobs.mark_needs_review(repo, "job-e", "unverifiable claim")
    assert repo.get_job("job-e")["state"] == "needs_review"
