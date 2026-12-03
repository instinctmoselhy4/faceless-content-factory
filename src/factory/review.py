"""Telegram approval loop: send for review, poll callbacks, decide.

Binding rules (Phase 2 design, Phase 3 approval logic):
- A review binds to (video_id, sha256, script_version, caption_version).
  The callback button carries only an opaque decision id + nonce; every
  bound value is re-read from the DB at decision time.
- Only an allowlisted reviewer may decide. Silence is never approval.
- A callback is processed at most once (processed_callbacks unique
  constraint); a replay returns the stored outcome.
- A decision on an already-decided approval is refused; a decision whose
  bound values changed since send time is STALE and refused.
- Re-sending a pending review reissues the same approval row with a fresh
  decision id + nonce, voiding the old buttons (approvals.video_id is
  UNIQUE, so there is never a second row for one video).

No network happens here beyond what the injected TelegramClient does.
Tests inject the mock client; the live client is never constructed in
tests. The reviewer chat is the 1:1 DM with the reviewer, so chat_id
defaults to the reviewer id.
"""

from __future__ import annotations

import os
import secrets
import uuid

from .approval import DEFAULT_ALLOWLIST, ApprovalError, create_approval, decide_approval, is_approval_valid
from .db import Repository
from .interfaces import ApprovalChannel
from .telegram import (
    ACTIONS,
    TelegramClient,
    TelegramError,
    build_keyboard,
    build_review_caption,
    build_review_text,
    parse_callback_data,
)

OFFSET_KEY = "getupdates_offset"


def _answer(client, repo, callback_query_id: str, text: str) -> bool:
    """Best-effort callback toast.

    The decision is the source of truth; the toast is only feedback.
    Telegram answers 400 when the query id is too old (the reviewer
    tapped, then the poll ran late), so a failed toast is logged and
    never loses the decision or wedges the poll offset.
    """
    try:
        client.answer_callback_query(callback_query_id, text)
        return True
    except TelegramError as exc:
        repo.add_error("review", f"answerCallbackQuery failed: {exc}")
        return False


class ReviewError(ValueError):
    pass


def _allowlist(allowlist) -> list:
    return list(allowlist) if allowlist is not None else list(DEFAULT_ALLOWLIST)


def _binding(repo: Repository, video_id: int) -> dict:
    """Current bound values for a video, as the DB sees them now."""
    video = repo.get_video(video_id)
    if video is None:
        raise ReviewError(f"unknown video: {video_id}")
    script = repo.get_latest_script(video_id)
    if script is None:
        raise ReviewError(f"video {video_id} has no script recorded")
    caption_version = repo.get_latest_caption_version(video_id)
    if caption_version is None:
        raise ReviewError(f"video {video_id} has no caption recorded")
    return {
        "video": video,
        "sha256": video["sha256"],
        "script_version": script["version"],
        "caption_version": caption_version,
        "verification_status": script["verification_status"],
        "sources": [dict(row) for row in repo.list_sources(video_id)],
    }


def send_for_review(repo: Repository, client: TelegramClient, video_id: int,
                    chat_id, allowlist=None, decision_id: str = None,
                    nonce: str = None) -> dict:
    """Send a video for review and create (or reissue) its approval.

    Sends the video with a short caption, then a review message with the
    sources + verification report and the approve/reject/changes keyboard.
    Returns the decision id, message ids and the bound values.
    """
    binding = _binding(repo, video_id)
    video = binding["video"]
    asset = repo.get_asset(video_id, "video")
    if asset is None or not asset["local_path"]:
        raise ReviewError(f"video {video_id} has no recorded video file")
    if not os.path.isfile(asset["local_path"]):
        raise ReviewError(
            f"video file for video {video_id} is missing: "
            f"{asset['local_path']}"
        )

    decision_id = decision_id or str(uuid.uuid4())
    nonce = nonce or secrets.token_hex(4)
    existing = repo.get_approval_by_video(video_id)
    if existing is not None and existing["status"] != "pending":
        raise ReviewError(
            f"video {video_id} already decided as {existing['status']}; "
            "a decided approval cannot be sent for review again"
        )
    if existing is not None:
        repo.reissue_approval(
            video_id, decision_id, nonce, binding["script_version"],
            binding["caption_version"], binding["sha256"])
    else:
        create_approval(
            repo, video_id, decision_id, nonce, binding["script_version"],
            binding["caption_version"], binding["sha256"])

    caption = build_review_caption(
        video["title"], video_id, binding["script_version"],
        binding["caption_version"], binding["sha256"])
    video_message_id = client.send_video(chat_id, asset["local_path"], caption)
    text = build_review_text(
        video_id, video["title"], video["status"],
        binding["script_version"], binding["caption_version"],
        binding["sha256"], binding["verification_status"], binding["sources"])
    message_id = client.send_message(
        chat_id, text, build_keyboard(decision_id, nonce))
    repo.set_approval_message_id(decision_id, message_id)
    return {
        "decision_id": decision_id,
        "video_id": video_id,
        "status": "pending",
        "video_message_id": video_message_id,
        "message_id": message_id,
        "script_version": binding["script_version"],
        "caption_version": binding["caption_version"],
        "sha256": binding["sha256"],
    }


def handle_callback(repo: Repository, client: TelegramClient, update: dict,
                    allowlist=None) -> dict:
    """Handle one getUpdates entry. Returns a result dict.

    Result statuses: ignored | duplicate | unauthorized | invalid_data |
    unknown_decision | bad_nonce | stale | already_decided | replay |
    decided | error. The outcome is recorded in processed_callbacks so a
    re-delivered update is recognised as a duplicate.
    """
    allowlist = _allowlist(allowlist)
    callback = update.get("callback_query")
    if callback is None:
        return {"status": "ignored", "update_id": update.get("update_id")}
    cq_id = callback["id"]
    update_id = update.get("update_id")
    if repo.get_processed_callback(cq_id) is not None:
        return {"status": "duplicate", "callback_query_id": cq_id,
                "update_id": update_id}

    parsed = parse_callback_data(callback.get("data"))
    reviewer = callback.get("from", {})
    reviewer_id = str(reviewer.get("id", ""))
    message = callback.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    message_id = message.get("message_id")

    def _record(result, decision_id=None, action=None):
        repo.record_processed_callback(
            cq_id, update_id, decision_id, action, reviewer_id or None, result)

    if parsed is None:
        _answer(client, repo, cq_id, "unknown button")
        _record("invalid_data")
        return {"status": "invalid_data", "callback_query_id": cq_id,
                "update_id": update_id}
    action, decision_id, nonce = parsed
    decision = ACTIONS[action]

    if reviewer_id not in allowlist:
        _answer(client, repo, cq_id, "not authorized")
        _record("unauthorized", decision_id, action)
        return {"status": "unauthorized", "callback_query_id": cq_id,
                "update_id": update_id, "decision_id": decision_id}

    approval = repo.get_approval_by_decision(decision_id)
    if approval is None:
        _answer(client, repo, cq_id, "approval not found")
        _record("unknown_decision", decision_id, action)
        return {"status": "unknown_decision", "callback_query_id": cq_id,
                "update_id": update_id, "decision_id": decision_id}
    if approval["callback_nonce"] != nonce:
        _answer(client, repo, cq_id, "invalid button")
        _record("bad_nonce", decision_id, action)
        return {"status": "bad_nonce", "callback_query_id": cq_id,
                "update_id": update_id, "decision_id": decision_id}

    if approval["status"] != "pending":
        if approval["status"] == decision:
            _answer(client, repo, cq_id, "already recorded")
            _record("replay", decision_id, action)
            return {"status": "replay", "callback_query_id": cq_id,
                    "update_id": update_id, "decision_id": decision_id}
        _answer(client, repo, cq_id, "already decided")
        _record("already_decided", decision_id, action)
        return {"status": "already_decided", "callback_query_id": cq_id,
                "update_id": update_id, "decision_id": decision_id}

    # Stale check: re-read the bound values; any change voids the review.
    current = _binding(repo, approval["video_id"])
    if (current["sha256"] != approval["video_sha256"]
            or current["script_version"] != approval["script_version"]
            or current["caption_version"] != approval["caption_version"]):
        _answer(client, repo, cq_id,
                "stale: video changed, a new review will be sent")
        repo.add_error(
            "review", f"stale approval {decision_id}: video "
            f"{approval['video_id']} changed since send")
        _record("stale", decision_id, action)
        return {"status": "stale", "callback_query_id": cq_id,
                "update_id": update_id, "decision_id": decision_id}

    try:
        decided = decide_approval(repo, decision_id, reviewer_id, decision,
                                  allowlist=allowlist)
    except ApprovalError as exc:
        _answer(client, repo, cq_id, str(exc)[:200])
        _record("error", decision_id, action)
        return {"status": "error", "callback_query_id": cq_id,
                "update_id": update_id, "decision_id": decision_id,
                "error": str(exc)}

    edited = False
    if chat_id is not None and message_id is not None:
        try:
            client.edit_message_reply_markup(
                chat_id, message_id, {"inline_keyboard": []})
            edited = True
        except TelegramError as exc:
            repo.add_error(
                "review", f"editMessageReplyMarkup failed: {exc}")
    _answer(client, repo, cq_id, f"recorded: {decided['status']}")
    _record(f"decided:{decision}", decision_id, action)
    return {"status": "decided", "callback_query_id": cq_id,
            "update_id": update_id, "decision_id": decision_id,
            "decision": decided["status"], "edited": edited}


def poll_once(repo: Repository, client: TelegramClient,
              allowlist=None) -> dict:
    """Fetch unconfirmed updates once and handle callbacks.

    The stored offset advances past each update as it is handled, so a
    crash mid-batch re-delivers only the unhandled tail (Telegram keeps
    unconfirmed updates for 24 h). A handler error stops the batch without
    advancing past the failed update, so it is retried next run.
    """
    allowlist = _allowlist(allowlist)
    stored = repo.get_state(OFFSET_KEY)
    offset = int(stored) if stored else None
    updates = client.get_updates(offset=offset, timeout=0)
    received = len(updates)
    processed = duplicates = ignored = 0
    error = None
    last_id = None
    for update in updates:
        last_id = update.get("update_id")
        try:
            if "callback_query" in update:
                result = handle_callback(repo, client, update, allowlist)
                if result["status"] == "duplicate":
                    duplicates += 1
                else:
                    processed += 1
            else:
                ignored += 1
        except Exception as exc:  # keep the update unconfirmed: retry later
            repo.add_error("review-poll",
                           f"update {last_id} failed: {exc}")
            error = str(exc)
            break
        if last_id is not None:
            repo.set_state(OFFSET_KEY, str(last_id + 1))
    return {
        "received": received,
        "processed": processed,
        "duplicates": duplicates,
        "ignored": ignored,
        "offset": repo.get_state(OFFSET_KEY),
        "error": error,
    }


def review_status(repo: Repository, video_id: int) -> dict:
    """Report a video's review state and whether its approval is valid."""
    video = repo.get_video(video_id)
    if video is None:
        raise ReviewError(f"unknown video: {video_id}")
    approval = repo.get_approval_by_video(video_id)
    if approval is None:
        return {"video_id": video_id, "title": video["title"],
                "video_status": video["status"], "approval": None,
                "valid": False}
    binding = _binding(repo, video_id)
    valid = is_approval_valid(
        repo, approval["decision_id"], video_id, binding["sha256"],
        binding["script_version"], binding["caption_version"])
    return {
        "video_id": video_id,
        "title": video["title"],
        "video_status": video["status"],
        "approval": {
            "decision_id": approval["decision_id"],
            "status": approval["status"],
            "decided_by": approval["decided_by"],
            "decided_at": approval["decided_at"],
            "note": approval["note"],
            "telegram_message_id": approval["telegram_message_id"],
            "script_version": approval["script_version"],
            "caption_version": approval["caption_version"],
        },
        "valid": valid,
    }


class TelegramApprovalChannel(ApprovalChannel):
    """ApprovalChannel backed by a Telegram client.

    send_for_review builds the review from the DB (video row, latest
    script/caption, sources, verification status). The `summary` argument
    is accepted for the interface only; the DB is authoritative.
    """

    def __init__(self, repo: Repository, client: TelegramClient, chat_id,
                 allowlist=None):
        self.repo = repo
        self.client = client
        self.chat_id = chat_id
        self.allowlist = _allowlist(allowlist)

    def send_for_review(self, video_id: int, summary: str) -> str:
        result = send_for_review(self.repo, self.client, video_id,
                                 self.chat_id, self.allowlist)
        return result["message_id"]
