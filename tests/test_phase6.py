"""Phase 6 — Telegram approval loop (mock client, no network)."""

import hashlib
import json
import os
import socket

import pytest

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")

from factory.approval import DEFAULT_ALLOWLIST
from factory.db import Repository, apply_migrations, connect
from factory.mocks import MockTelegramClient
from factory.review import (
    handle_callback,
    poll_once,
    review_status,
    send_for_review,
)
from factory.telegram import (
    build_callback_data,
    parse_callback_data,
    TelegramError,
)

REVIEWER = "12345"
DECISION_ID = "11111111-2222-3333-4444-555555555555"
NONCE = "a1b2c3d4"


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


def _callback_update(update_id, cq_id, user_id, data, message_id=5,
                     chat_id=12345):
    return {
        "update_id": update_id,
        "callback_query": {
            "id": cq_id,
            "from": {"id": user_id, "is_bot": False, "first_name": "Rev"},
            "message": {"message_id": message_id,
                        "chat": {"id": chat_id, "type": "private"}},
            "data": data,
        },
    }


def _send(repo, niche_id, tmp_path, decision_id=DECISION_ID, nonce=NONCE):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    client = MockTelegramClient()
    result = send_for_review(repo, client, video_id, REVIEWER, [REVIEWER],
                             decision_id=decision_id, nonce=nonce)
    return video_id, client, result


# -- callback_data ---------------------------------------------------------

def test_callback_data_within_64_bytes():
    for action in ("approve", "reject", "changes"):
        data = build_callback_data(action, DECISION_ID, NONCE)
        assert len(data.encode("utf-8")) <= 64, data
        assert parse_callback_data(data) == (action, DECISION_ID, NONCE)


def test_callback_data_rejects_oversized_decision_id():
    with pytest.raises(TelegramError, match="64 byte"):
        build_callback_data("approve", "x" * 100, NONCE)


def test_parse_callback_data_rejects_unknown_payloads():
    assert parse_callback_data("hello") is None
    assert parse_callback_data("approve:only-two") is None
    assert parse_callback_data("explode:abc:def") is None
    assert parse_callback_data(None) is None


# -- migration 002 -----------------------------------------------------------

def test_migration_002_applies_on_empty_db(tmp_path):
    conn = connect(str(tmp_path / "m.db"))
    applied = apply_migrations(conn)
    assert applied == [1, 2]
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    assert "telegram_state" in names
    assert "processed_callbacks" in names
    cols = [r[1] for r in conn.execute("PRAGMA table_info(approvals)")]
    assert "telegram_message_id" in cols
    assert apply_migrations(conn) == []
    conn.close()


# -- send ---------------------------------------------------------------------

def test_send_creates_pending_approval_with_keyboard(repo, niche_id, tmp_path):
    video_id, client, result = _send(repo, niche_id, tmp_path)
    assert result["status"] == "pending"
    assert result["decision_id"] == DECISION_ID
    assert result["script_version"] == 1 and result["caption_version"] == 1
    row = repo.get_approval_by_decision(DECISION_ID)
    assert row["status"] == "pending"
    assert row["video_id"] == video_id
    assert row["callback_nonce"] == NONCE
    assert row["telegram_message_id"] == result["message_id"]
    assert len(client.sent_videos) == 1
    assert client.sent_videos[0]["chat_id"] == REVIEWER
    assert len(client.sent_messages) == 1
    keyboard = client.sent_messages[0]["reply_markup"]["inline_keyboard"][0]
    assert len(keyboard) == 3
    for button in keyboard:
        action, decision_id, nonce = parse_callback_data(
            button["callback_data"])
        assert decision_id == DECISION_ID and nonce == NONCE
    text = client.sent_messages[0]["text"]
    assert "v1" in text and "example.invalid/source" in text
    assert "لن يُنشر" in text


def test_send_rejects_missing_video_file(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    os.remove(str(tmp_path / "video-1.mp4"))
    client = MockTelegramClient()
    with pytest.raises(Exception, match="missing"):
        send_for_review(repo, client, video_id, REVIEWER, [REVIEWER])
    assert repo.get_approval_by_video(video_id) is None


def test_send_refuses_already_decided_video(repo, niche_id, tmp_path):
    video_id, client, result = _send(repo, niche_id, tmp_path)
    data = build_callback_data("approve", DECISION_ID, NONCE)
    update = _callback_update(1, "cq-1", int(REVIEWER), data)
    assert handle_callback(repo, client, update, [REVIEWER])["status"] == "decided"
    with pytest.raises(Exception, match="already decided"):
        send_for_review(repo, client, video_id, REVIEWER, [REVIEWER])


# -- callback handling ----------------------------------------------------------

def test_callback_approve_records_decision_and_disables_buttons(
        repo, niche_id, tmp_path):
    video_id, client, result = _send(repo, niche_id, tmp_path)
    data = build_callback_data("approve", DECISION_ID, NONCE)
    update = _callback_update(1, "cq-1", int(REVIEWER), data)
    outcome = handle_callback(repo, client, update, [REVIEWER])
    assert outcome["status"] == "decided"
    assert outcome["decision"] == "approved"
    row = repo.get_approval_by_decision(DECISION_ID)
    assert row["status"] == "approved"
    assert row["decided_by"] == REVIEWER
    assert client.answered[0]["callback_query_id"] == "cq-1"
    assert len(client.edited) == 1
    assert client.edited[0]["reply_markup"] == {"inline_keyboard": []}
    assert repo.count_processed_callbacks() == 1


def test_callback_non_allowlisted_reviewer_rejected(repo, niche_id, tmp_path):
    _, client, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("approve", DECISION_ID, NONCE)
    update = _callback_update(1, "cq-1", 99999, data)
    outcome = handle_callback(repo, client, update, [REVIEWER])
    assert outcome["status"] == "unauthorized"
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "pending"
    assert client.edited == []
    assert "not authorized" in (client.answered[0]["text"] or "")


def test_callback_replay_same_query_id_is_duplicate(repo, niche_id, tmp_path):
    _, client, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("approve", DECISION_ID, NONCE)
    first = handle_callback(
        repo, client, _callback_update(1, "cq-1", int(REVIEWER), data),
        [REVIEWER])
    second = handle_callback(
        repo, client, _callback_update(2, "cq-1", int(REVIEWER), data),
        [REVIEWER])
    assert first["status"] == "decided"
    assert second["status"] == "duplicate"
    assert repo.count_processed_callbacks() == 1
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "approved"


def test_callback_second_different_decision_refused(repo, niche_id, tmp_path):
    _, client, _ = _send(repo, niche_id, tmp_path)
    approve = build_callback_data("approve", DECISION_ID, NONCE)
    reject = build_callback_data("reject", DECISION_ID, NONCE)
    handle_callback(repo, client, _callback_update(1, "cq-1", int(REVIEWER), approve), [REVIEWER])
    outcome = handle_callback(
        repo, client, _callback_update(2, "cq-2", int(REVIEWER), reject),
        [REVIEWER])
    assert outcome["status"] == "already_decided"
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "approved"


def test_callback_stale_after_video_regenerated(repo, niche_id, tmp_path):
    video_id, client, _ = _send(repo, niche_id, tmp_path)
    repo.conn.execute("UPDATE videos SET sha256 = ? WHERE id = ?",
                      ("0" * 64, video_id))
    repo.conn.commit()
    data = build_callback_data("approve", DECISION_ID, NONCE)
    outcome = handle_callback(
        repo, client, _callback_update(1, "cq-1", int(REVIEWER), data),
        [REVIEWER])
    assert outcome["status"] == "stale"
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "pending"


def test_callback_stale_after_script_version_bump(repo, niche_id, tmp_path):
    video_id, client, _ = _send(repo, niche_id, tmp_path)
    repo.add_script(video_id, 2, "regenerated script")
    data = build_callback_data("reject", DECISION_ID, NONCE)
    outcome = handle_callback(
        repo, client, _callback_update(1, "cq-1", int(REVIEWER), data),
        [REVIEWER])
    assert outcome["status"] == "stale"
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "pending"


def test_callback_wrong_nonce_refused(repo, niche_id, tmp_path):
    _, client, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("approve", DECISION_ID, "ffffffff")
    outcome = handle_callback(
        repo, client, _callback_update(1, "cq-1", int(REVIEWER), data),
        [REVIEWER])
    assert outcome["status"] == "bad_nonce"
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "pending"


def test_callback_unknown_decision_id_refused(repo, niche_id, tmp_path):
    client = MockTelegramClient()
    data = build_callback_data(
        "approve", "22222222-3333-4444-5555-666666666666", NONCE)
    outcome = handle_callback(
        repo, client, _callback_update(1, "cq-1", int(REVIEWER), data),
        [REVIEWER])
    assert outcome["status"] == "unknown_decision"


def test_resend_after_stale_voids_old_buttons(repo, niche_id, tmp_path):
    video_id, client, _ = _send(repo, niche_id, tmp_path)
    repo.conn.execute("UPDATE videos SET sha256 = ? WHERE id = ?",
                      ("0" * 64, video_id))
    repo.conn.commit()
    data = build_callback_data("approve", DECISION_ID, NONCE)
    handle_callback(repo, client, _callback_update(1, "cq-1", int(REVIEWER), data), [REVIEWER])
    # Re-send: same video, fresh decision id + nonce, still one approval row.
    new_decision = "33333333-4444-5555-6666-777777777777"
    result = send_for_review(repo, client, video_id, REVIEWER, [REVIEWER],
                             decision_id=new_decision, nonce="bbbbcccc")
    assert result["decision_id"] == new_decision
    assert repo.count("approvals") == 1
    # The old button no longer resolves.
    outcome = handle_callback(
        repo, client, _callback_update(2, "cq-2", int(REVIEWER), data),
        [REVIEWER])
    assert outcome["status"] == "unknown_decision"
    # The new button works.
    new_data = build_callback_data("approve", new_decision, "bbbbcccc")
    outcome = handle_callback(
        repo, client, _callback_update(3, "cq-3", int(REVIEWER), new_data),
        [REVIEWER])
    assert outcome["status"] == "decided"


# -- polling ----------------------------------------------------------------------

def test_poll_advances_offset_and_persists(repo, niche_id, tmp_path):
    _, client, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("approve", DECISION_ID, NONCE)
    client.updates = [_callback_update(10, "cq-1", int(REVIEWER), data)]
    result = poll_once(repo, client, [REVIEWER])
    assert result == {"received": 1, "processed": 1, "duplicates": 0,
                      "ignored": 0, "offset": "11", "error": None}
    assert repo.get_state("getupdates_offset") == "11"
    assert client.get_updates_calls == [None]
    # Second poll asks from the stored offset and gets nothing new.
    result = poll_once(repo, client, [REVIEWER])
    assert result["received"] == 0
    assert client.get_updates_calls[-1] == 11


def test_duplicate_update_delivery_processed_once(repo, niche_id, tmp_path):
    _, client, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("reject", DECISION_ID, NONCE)
    update = _callback_update(7, "cq-9", int(REVIEWER), data)
    client.updates = [update, dict(update)]
    result = poll_once(repo, client, [REVIEWER])
    assert result["processed"] == 1
    assert result["duplicates"] == 1
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "rejected"
    assert repo.count_processed_callbacks() == 1


def test_poll_ignores_non_callback_updates(repo, niche_id, tmp_path):
    client = MockTelegramClient(updates=[
        {"update_id": 3, "message": {"message_id": 1, "text": "hi"}},
    ])
    result = poll_once(repo, client, [REVIEWER])
    assert result == {"received": 1, "processed": 0, "duplicates": 0,
                      "ignored": 1, "offset": "4", "error": None}


# -- status -------------------------------------------------------------------------

def test_review_status_reports_validity(repo, niche_id, tmp_path):
    video_id, client, _ = _send(repo, niche_id, tmp_path)
    info = review_status(repo, video_id)
    assert info["approval"]["status"] == "pending"
    assert info["valid"] is False  # pending is never valid
    data = build_callback_data("approve", DECISION_ID, NONCE)
    handle_callback(repo, client, _callback_update(1, "cq-1", int(REVIEWER), data), [REVIEWER])
    assert review_status(repo, video_id)["valid"] is True
    repo.conn.execute("UPDATE videos SET sha256 = ? WHERE id = ?",
                      ("0" * 64, video_id))
    repo.conn.commit()
    assert review_status(repo, video_id)["valid"] is False


def test_review_status_without_approval(repo, niche_id, tmp_path):
    video_id, _, _ = _make_video(repo, niche_id, tmp_path)
    info = review_status(repo, video_id)
    assert info["approval"] is None
    assert info["valid"] is False


# -- no network -----------------------------------------------------------------------

def test_send_and_poll_with_sockets_blocked(repo, niche_id, tmp_path, monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
    video_id, client, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("changes", DECISION_ID, NONCE)
    client.updates = [_callback_update(1, "cq-1", int(REVIEWER), data)]
    result = poll_once(repo, client, [REVIEWER])
    assert result["processed"] == 1
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "changes_requested"


def test_mock_telegram_client_uses_no_network_modules():
    import inspect

    import factory.mocks as mocks

    source = inspect.getsource(mocks.MockTelegramClient)
    for token in ("socket", "requests", "urllib", "http.client"):
        assert token not in source


# -- CLI ----------------------------------------------------------------------------

def test_cli_review_status_and_send_mock(tmp_path, capsys):
    from factory.cli import main
    from factory.config import load_all_niches

    db_path = str(tmp_path / "cli.db")
    conn = connect(db_path)
    apply_migrations(conn)
    cli_repo = Repository(conn)
    niches = load_all_niches(os.path.join(PROJECT_ROOT, "config", "niches"))
    nid = cli_repo.upsert_niche(niches["general"])
    vid, _, _ = _make_video(cli_repo, nid, tmp_path, sha_seed="cli-1")
    conn.close()
    assert main(["review", "status", "--video-id", str(vid),
                 "--db", db_path]) == 0
    out = capsys.readouterr().out
    assert "approval: none" in out
    assert main(["review", "send", "--video-id", str(vid), "--db", db_path,
                 "--mock"]) == 0
    out = capsys.readouterr().out
    assert "status: pending" in out
    assert main(["review", "status", "--video-id", str(vid),
                 "--db", db_path]) == 0
    out = capsys.readouterr().out
    assert "approval: pending" in out


def test_cli_review_poll_requires_once(tmp_path, capsys):
    from factory.cli import main

    assert main(["review", "poll", "--db", str(tmp_path / "p.db")]) == 2
    assert "only --once polling" in capsys.readouterr().err


# -- best-effort Telegram feedback -------------------------------------------
# Live finding 2026-12-03: Telegram answers 400 to answerCallbackQuery when
# the query id is too old (reviewer tapped, poll ran late). The toast must
# never lose the decision or wedge the poll offset.

class _FlakyTelegramClient(MockTelegramClient):
    """Mock that fails one feedback call the way live Telegram does."""

    def __init__(self, fail_answer=False, fail_edit=False, **kwargs):
        super().__init__(**kwargs)
        self.fail_answer = fail_answer
        self.fail_edit = fail_edit

    def answer_callback_query(self, callback_query_id, text=None):
        if self.fail_answer:
            raise TelegramError(
                "Telegram answerCallbackQuery failed: HTTP 400")
        return super().answer_callback_query(callback_query_id, text)

    def edit_message_reply_markup(self, chat_id, message_id, reply_markup):
        if self.fail_edit:
            raise TelegramError(
                "Telegram editMessageReplyMarkup failed: HTTP 400")
        return super().edit_message_reply_markup(
            chat_id, message_id, reply_markup)


def _errors(repo):
    return [r[0] for r in repo.conn.execute(
        "SELECT message FROM errors WHERE stage = 'review'")]


def test_failed_callback_toast_does_not_lose_decision(repo, niche_id, tmp_path):
    _, _, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("approve", DECISION_ID, NONCE)
    client = _FlakyTelegramClient(
        updates=[_callback_update(4, "cq-1", int(REVIEWER), data)],
        fail_answer=True)
    result = poll_once(repo, client, [REVIEWER])
    assert result["processed"] == 1
    assert result["error"] is None
    assert result["offset"] == "5"
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "approved"
    assert repo.count_processed_callbacks() == 1
    assert any("answerCallbackQuery failed" in m for m in _errors(repo))


def test_failed_keyboard_edit_does_not_lose_decision(repo, niche_id, tmp_path):
    _, _, _ = _send(repo, niche_id, tmp_path)
    data = build_callback_data("reject", DECISION_ID, NONCE)
    client = _FlakyTelegramClient(
        updates=[_callback_update(4, "cq-1", int(REVIEWER), data)],
        fail_edit=True)
    result = poll_once(repo, client, [REVIEWER])
    assert result["processed"] == 1
    assert result["error"] is None
    assert repo.get_approval_by_decision(DECISION_ID)["status"] == "rejected"
    assert any("editMessageReplyMarkup failed" in m for m in _errors(repo))


def test_second_tap_after_decision_is_refused_even_when_toast_fails(
        repo, niche_id, tmp_path):
    _, _, _ = _send(repo, niche_id, tmp_path)
    first = build_callback_data("changes", DECISION_ID, NONCE)
    second = build_callback_data("approve", DECISION_ID, NONCE)
    client = _FlakyTelegramClient(
        updates=[
            _callback_update(4, "cq-1", int(REVIEWER), first),
            _callback_update(5, "cq-2", int(REVIEWER), second),
        ],
        fail_answer=True)
    result = poll_once(repo, client, [REVIEWER])
    assert result["processed"] == 2
    assert result["error"] is None
    assert result["offset"] == "6"
    # First decision wins; the later approve tap is refused.
    assert (repo.get_approval_by_decision(DECISION_ID)["status"]
            == "changes_requested")
