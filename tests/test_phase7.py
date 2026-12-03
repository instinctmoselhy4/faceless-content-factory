"""Phase 7 — Instagram Reels publishing (mock-first, no network)."""

import hashlib
import inspect
import io
import json
import os
import socket
import urllib.error

import pytest

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")

from factory.approval import DEFAULT_ALLOWLIST, create_approval, decide_approval
from factory.db import Repository, apply_migrations, connect
from factory.instagram import (
    InstagramError,
    InstagramGraphClient,
)
from factory.mocks import MockInstagramClient
from factory.publish import PublishError, publish_status, publish_video

REVIEWER = DEFAULT_ALLOWLIST[0]
DECISION_ID = "11111111-2222-3333-4444-555555555555"
NONCE = "a1b2c3d4"
VIDEO_URL_BASE = "https://example.invalid/videos"
NO_SLEEP = lambda s: None  # noqa: E731


def _make_video(repo, niche_id, tmp_path, sha_seed="video-1"):
    """A ready-for-review video row with script v1, caption v1, a file."""
    path = str(tmp_path / f"{sha_seed}.mp4")
    with open(path, "wb") as fh:
        fh.write(b"FAKE-MP4:" + sha_seed.encode())
    with open(path, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    video_id = repo.create_video(
        niche_id, f"topic {sha_seed}", sha, status="ready-for-review")
    repo.add_script(video_id, 1, f"script text {sha_seed}",
                    verification_status="verified")
    repo.add_caption(video_id, 1, f"caption {sha_seed}", hashtags="#test")
    repo.add_asset(video_id, "video", "local", local_path=path, sha256=sha)
    repo.add_source(video_id, "general", "https://example.invalid/source",
                    data_date="2026-12-03")
    return video_id, path, sha


def _approve(repo, video_id, decision_id=DECISION_ID, nonce=NONCE,
             decision="approved"):
    sha = repo.get_video(video_id)["sha256"]
    create_approval(repo, video_id, decision_id, nonce, 1, 1, sha)
    if decision == "approved":
        return decide_approval(repo, decision_id, REVIEWER, "approved")
    repo.update_approval(decision_id, decision, decided_by=REVIEWER)
    return repo.get_approval_by_decision(decision_id)


def _publish(repo, video_id, client, **kwargs):
    kwargs.setdefault("video_url_base", VIDEO_URL_BASE)
    kwargs.setdefault("sleep", NO_SLEEP)
    return publish_video(repo, client, video_id, **kwargs)


def _publish_rows(repo, decision_id=DECISION_ID):
    return repo.conn.execute(
        "SELECT * FROM publish_log WHERE decision_id = ?",
        (decision_id,)).fetchall()


def _error_count(repo, stage="publish"):
    return repo.conn.execute(
        "SELECT COUNT(*) FROM errors WHERE stage = ?",
        (stage,)).fetchone()[0]


# -- happy path ----------------------------------------------------------------

def test_publish_happy_path_polls_until_finished(repo, niche_id, tmp_path):
    video_id, _, sha = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient()
    result = _publish(repo, video_id, client)
    assert result["status"] == "published"
    assert result["instagram_media_id"] == "mock-ig-media-1"
    assert result["container_id"] == "mock-ig-container-1"
    assert result["public_url"] == f"{VIDEO_URL_BASE}/video-1.mp4"
    assert result["polls"] == 2
    assert len(client.status_calls) == 2
    assert len(client.created) == 1
    assert client.created[0]["caption"] == "caption video-1\n#test"
    assert client.created[0]["video_url"] == f"{VIDEO_URL_BASE}/video-1.mp4"
    assert repo.get_video(video_id)["status"] == "published"
    rows = _publish_rows(repo)
    assert len(rows) == 1
    assert rows[0]["status"] == "published"
    assert rows[0]["instagram_media_id"] == "mock-ig-media-1"
    assert rows[0]["container_id"] == "mock-ig-container-1"
    assert rows[0]["public_url"] == f"{VIDEO_URL_BASE}/video-1.mp4"
    assert rows[0]["published_at"] is not None


def test_publish_polls_multiple_times_before_finished(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient(
        status_script=["IN_PROGRESS", "IN_PROGRESS", "FINISHED"])
    result = _publish(repo, video_id, client)
    assert result["status"] == "published"
    assert result["polls"] == 3
    assert len(client.status_calls) == 3


def test_publish_status_reports_validity(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    info = publish_status(repo, video_id)
    assert info["approval"] is None
    assert info["approval_valid"] is False
    assert info["publish"] is None
    _approve(repo, video_id)
    info = publish_status(repo, video_id)
    assert info["approval"]["status"] == "approved"
    assert info["approval_valid"] is True
    _publish(repo, video_id, MockInstagramClient())
    info = publish_status(repo, video_id)
    assert info["video_status"] == "published"
    assert info["publish"]["status"] == "published"
    assert info["publish"]["instagram_media_id"] == "mock-ig-media-1"


# -- never publish before FINISHED ----------------------------------------------

def test_poll_timeout_never_publishes(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient(status_script=["IN_PROGRESS"] * 10)
    result = _publish(repo, video_id, client, max_polls=2)
    assert result["status"] == "poll_timeout"
    assert result["container_id"] == "mock-ig-container-1"
    assert client.published == []
    assert len(client.created) == 1
    # The container is recorded so a later run can resume polling it.
    rows = _publish_rows(repo)
    assert len(rows) == 1
    assert rows[0]["status"] == "container_created"
    assert rows[0]["container_id"] == "mock-ig-container-1"
    # Not a failure: the video stays ready for review, not needs_review.
    assert repo.get_video(video_id)["status"] == "ready-for-review"
    assert _error_count(repo) == 0


def test_mock_refuses_publish_before_finished(repo, niche_id, tmp_path):
    client = MockInstagramClient(status_script=["IN_PROGRESS"])
    container_id = client.create_container(
        f"{VIDEO_URL_BASE}/video-1.mp4", "caption")
    assert client.container_status(container_id) == "IN_PROGRESS"
    with pytest.raises(InstagramError, match="not FINISHED"):
        client.publish_container(container_id)
    assert client.container_status(container_id) == "FINISHED"
    assert client.publish_container(container_id) == "mock-ig-media-1"


def test_error_container_goes_to_needs_review(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient(status_script=["ERROR"])
    result = _publish(repo, video_id, client)
    assert result["status"] == "failed"
    assert "ERROR" in result["reason"]
    assert client.published == []
    assert repo.get_video(video_id)["status"] == "needs_review"
    rows = _publish_rows(repo)
    assert rows[0]["status"] == "failed"
    assert rows[0]["error_json"] is not None
    assert _error_count(repo) == 1


def test_expired_container_goes_to_needs_review(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient(
        status_script=["IN_PROGRESS", "EXPIRED"])
    result = _publish(repo, video_id, client)
    assert result["status"] == "failed"
    assert "EXPIRED" in result["reason"]
    assert client.published == []
    assert repo.get_video(video_id)["status"] == "needs_review"


def test_already_published_container_is_never_republished(
        repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient(status_script=["PUBLISHED"])
    result = _publish(repo, video_id, client)
    assert result["status"] == "failed"
    assert "already PUBLISHED" in result["reason"]
    assert client.published == []
    assert repo.get_video(video_id)["status"] == "needs_review"


# -- idempotency, resume, retry ---------------------------------------------------

def test_duplicate_publish_returns_stored_outcome(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient()
    first = _publish(repo, video_id, client)
    assert first["status"] == "published"
    second = _publish(repo, video_id, client)
    assert second["status"] == "already_published"
    assert second["instagram_media_id"] == first["instagram_media_id"]
    assert second["container_id"] == first["container_id"]
    # No second API call of any kind.
    assert len(client.created) == 1
    assert len(client.published) == 1
    assert len(client.status_calls) == 2
    assert len(_publish_rows(repo)) == 1


def test_resume_after_poll_timeout_reuses_container(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    client = MockInstagramClient(status_script=["IN_PROGRESS"])
    first = _publish(repo, video_id, client, max_polls=1)
    assert first["status"] == "poll_timeout"
    # The script is exhausted, so the same container now reports FINISHED.
    second = _publish(repo, video_id, client, max_polls=5)
    assert second["status"] == "published"
    assert second["container_id"] == first["container_id"]
    assert len(client.created) == 1  # no second container was created
    assert len(_publish_rows(repo)) == 1


def test_retry_after_failure_updates_same_row(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    failing = MockInstagramClient(status_script=["ERROR"])
    result = _publish(repo, video_id, failing)
    assert result["status"] == "failed"
    assert len(_publish_rows(repo)) == 1
    # A human reviewed the needs_review video, fixed the cause, and
    # re-queued it: the gate only publishes ready-for-review videos.
    repo.set_video_status(video_id, "ready-for-review")
    # A fresh client retries with a new container.
    retry = MockInstagramClient()
    result = _publish(repo, video_id, retry)
    assert result["status"] == "published"
    assert result["container_id"] == "mock-ig-container-1"
    rows = _publish_rows(repo)
    assert len(rows) == 1  # decision_id UNIQUE: the row was updated
    assert rows[0]["status"] == "published"


# -- gate refusals (no API call) ---------------------------------------------------

@pytest.mark.parametrize("decision", ["pending", "rejected", "changes_requested"])
def test_non_approved_decision_refused(repo, niche_id, tmp_path, decision):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id, decision=decision)
    client = MockInstagramClient()
    with pytest.raises(PublishError, match=f"approval is {decision}"):
        _publish(repo, video_id, client)
    assert client.created == []
    assert _publish_rows(repo) == []


def test_no_approval_refused(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    client = MockInstagramClient()
    with pytest.raises(PublishError, match="has no approval"):
        _publish(repo, video_id, client)
    assert client.created == []


def test_stale_approval_refused(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    repo.conn.execute("UPDATE videos SET sha256 = ? WHERE id = ?",
                      ("0" * 64, video_id))
    repo.conn.commit()
    client = MockInstagramClient()
    with pytest.raises(PublishError, match="is stale"):
        _publish(repo, video_id, client)
    assert client.created == []
    assert repo.get_video(video_id)["status"] == "ready-for-review"


def test_stale_caption_refused(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    repo.add_caption(video_id, 2, "new caption", hashtags="#new")
    client = MockInstagramClient()
    with pytest.raises(PublishError, match="is stale"):
        _publish(repo, video_id, client)
    assert client.created == []


def test_needs_review_video_refused(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    repo.set_video_status(video_id, "needs_review")
    client = MockInstagramClient()
    with pytest.raises(PublishError, match="not ready-for-review"):
        _publish(repo, video_id, client)
    assert client.created == []


def test_missing_video_url_refused(repo, niche_id, tmp_path, monkeypatch):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    monkeypatch.delenv("INSTAGRAM_VIDEO_URL_BASE", raising=False)
    client = MockInstagramClient()
    with pytest.raises(PublishError, match="INSTAGRAM_VIDEO_URL_BASE"):
        _publish(repo, video_id, client, video_url_base=None)
    assert client.created == []


def test_missing_video_file_refused(repo, niche_id, tmp_path):
    video_id, path, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    os.remove(path)
    client = MockInstagramClient()
    with pytest.raises(PublishError, match="is missing"):
        _publish(repo, video_id, client)
    assert client.created == []


def test_unknown_video_refused(repo, niche_id, tmp_path):
    with pytest.raises(PublishError, match="unknown video"):
        _publish(repo, 999, MockInstagramClient())


# -- real client wiring (monkeypatched transport, no network) -----------------------

class _FakeResponse:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _capture_urlopen(monkeypatch, payload):
    calls = []

    def fake_urlopen(request, timeout=60):
        calls.append(request)
        return _FakeResponse(payload)

    monkeypatch.setattr(
        "factory.instagram.urllib.request.urlopen", fake_urlopen)
    return calls


def test_real_client_create_container_request(monkeypatch):
    calls = _capture_urlopen(monkeypatch, {"id": "17895695668004550"})
    client = InstagramGraphClient("tok-123", "17841400008460056")
    container_id = client.create_container(
        "https://example.invalid/videos/v.mp4", "caption text",
        cover_url="https://example.invalid/cover.jpg",
        thumb_offset=2, share_to_feed=True)
    assert container_id == "17895695668004550"
    request = calls[0]
    assert request.get_method() == "POST"
    assert request.full_url == (
        "https://graph.instagram.com/v27.0/17841400008460056/media")
    body = request.data.decode("utf-8")
    assert "media_type=REELS" in body
    assert "video_url=https%3A%2F%2Fexample.invalid%2Fvideos%2Fv.mp4" in body
    assert "caption=caption+text" in body
    assert "cover_url=" in body
    assert "thumb_offset=2" in body
    assert "share_to_feed=true" in body
    assert "access_token=tok-123" in body


def test_real_client_status_and_publish(monkeypatch):
    calls = _capture_urlopen(monkeypatch, {"status_code": "FINISHED"})
    client = InstagramGraphClient("tok-123", "17841400008460056")
    assert client.container_status("17895695668004550") == "FINISHED"
    request = calls[0]
    assert request.get_method() == "GET"
    assert "fields=status_code" in request.full_url
    assert "access_token=tok-123" in request.full_url

    calls = _capture_urlopen(monkeypatch, {"id": "17945123456789012"})
    assert client.publish_container("17895695668004550") == "17945123456789012"
    request = calls[0]
    assert request.get_method() == "POST"
    assert request.full_url.endswith("/17841400008460056/media_publish")
    assert "creation_id=17895695668004550" in request.data.decode("utf-8")


def test_real_client_get_media(monkeypatch):
    calls = _capture_urlopen(
        monkeypatch,
        {"id": "17945123456789012", "media_type": "REELS",
         "permalink": "https://example.invalid/reel/1"})
    client = InstagramGraphClient("tok-123", "17841400008460056")
    media = client.get_media("17945123456789012")
    assert media["media_type"] == "REELS"
    assert calls[0].get_method() == "GET"


def test_real_client_error_body_raises(monkeypatch):
    def failing_urlopen(request, timeout=60):
        fp = io.BytesIO(json.dumps(
            {"error": {"message": "Invalid video URL",
                       "type": "OAuthException", "code": 100}}).encode())
        raise urllib.error.HTTPError(
            request.full_url, 400, "Bad Request", {}, fp)

    monkeypatch.setattr(
        "factory.instagram.urllib.request.urlopen", failing_urlopen)
    client = InstagramGraphClient("tok-123", "17841400008460056")
    with pytest.raises(InstagramError, match="400.*Invalid video URL"):
        client.create_container("https://example.invalid/v.mp4", "caption")


def test_real_client_requires_token_and_user_id():
    with pytest.raises(InstagramError, match="access token"):
        InstagramGraphClient("", "17841400008460056")
    with pytest.raises(InstagramError, match="user id"):
        InstagramGraphClient("tok-123", "")


# -- no network -----------------------------------------------------------------------

def test_publish_with_sockets_blocked(repo, niche_id, tmp_path, monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    _approve(repo, video_id)
    result = _publish(repo, video_id, MockInstagramClient())
    assert result["status"] == "published"


def test_mock_instagram_client_uses_no_network_modules():
    source = inspect.getsource(MockInstagramClient)
    for token in ("socket", "requests", "urllib", "http.client"):
        assert token not in source


# -- CLI ----------------------------------------------------------------------------

def _seed_cli_db(tmp_path):
    from factory.config import load_all_niches

    db_path = str(tmp_path / "cli.db")
    conn = connect(db_path)
    apply_migrations(conn)
    cli_repo = Repository(conn)
    niches = load_all_niches(os.path.join(PROJECT_ROOT, "config", "niches"))
    nid = cli_repo.upsert_niche(niches["general"])
    vid, _, _ = _make_video(cli_repo, nid, tmp_path, sha_seed="cli-1")
    conn.close()
    return db_path, vid


def test_cli_publish_mock_and_status(tmp_path, capsys):
    from factory.cli import main

    db_path, vid = _seed_cli_db(tmp_path)
    assert main(["publish", "status", "--video-id", str(vid),
                 "--db", db_path]) == 0
    out = capsys.readouterr().out
    assert "approval: none" in out
    assert "publish: none" in out
    # Approve in the CLI db, then publish with the mock client.
    conn = connect(db_path)
    apply_migrations(conn)
    cli_repo = Repository(conn)
    _approve(cli_repo, vid)
    conn.close()
    assert main(["publish", "--video-id", str(vid), "--db", db_path,
                 "--mock", "--video-url-base", VIDEO_URL_BASE]) == 0
    out = capsys.readouterr().out
    assert "published" in out
    assert "mock-ig-media-1" in out
    assert main(["publish", "status", "--video-id", str(vid),
                 "--db", db_path]) == 0
    out = capsys.readouterr().out
    assert "approval: approved" in out
    assert "publish: published" in out
    # Second publish is the stored outcome, still exit 0.
    assert main(["publish", "--video-id", str(vid), "--db", db_path,
                 "--mock", "--video-url-base", VIDEO_URL_BASE]) == 0
    out = capsys.readouterr().out
    assert "already_published" in out


def test_cli_publish_without_approval_fails(tmp_path, capsys):
    from factory.cli import main

    db_path, vid = _seed_cli_db(tmp_path)
    assert main(["publish", "--video-id", str(vid), "--db", db_path,
                 "--mock", "--video-url-base", VIDEO_URL_BASE]) == 2
    assert "has no approval" in capsys.readouterr().err


def test_cli_publish_without_video_url_fails(tmp_path, capsys, monkeypatch):
    from factory.cli import main

    db_path, vid = _seed_cli_db(tmp_path)
    monkeypatch.delenv("INSTAGRAM_VIDEO_URL_BASE", raising=False)
    conn = connect(db_path)
    apply_migrations(conn)
    cli_repo = Repository(conn)
    _approve(cli_repo, vid)
    conn.close()
    assert main(["publish", "--video-id", str(vid), "--db", db_path,
                 "--mock"]) == 2
    assert "INSTAGRAM_VIDEO_URL_BASE" in capsys.readouterr().err
