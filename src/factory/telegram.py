"""Telegram Bot API transport + review message building.

Two clients implement TelegramClient:
- TelegramBotClient: real Bot API calls over HTTPS (stdlib urllib only).
  The token is passed in, never stored in code. No call is made in tests;
  the live test is out of scope for this phase.
- MockTelegramClient (in factory.mocks): deterministic in-memory stand-in.

callback_data is 1-64 bytes (Bot API limit). It carries only an opaque
decision id + nonce: `approve:<decision_id>:<nonce>`. All binding data
(video hash, script/caption versions) lives in the DB and is looked up
server-side; nothing in the button payload is trusted.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from abc import ABC, abstractmethod

TELEGRAM_API_BASE = "https://api.telegram.org"
MAX_CALLBACK_DATA_BYTES = 64

# callback action -> approval decision
ACTIONS = {
    "approve": "approved",
    "reject": "rejected",
    "changes": "changes_requested",
}
ACTION_LABELS = {
    "approve": "موافقة",
    "reject": "رفض",
    "changes": "تعديلات",
}


class TelegramError(ValueError):
    pass


class TelegramClient(ABC):
    @abstractmethod
    def send_video(self, chat_id, video_path: str, caption: str) -> str:
        """Send a video file. Returns the message id as a string."""

    @abstractmethod
    def send_message(self, chat_id, text: str, reply_markup=None) -> str:
        """Send a text message, optionally with an inline keyboard.
        Returns the message id as a string."""

    @abstractmethod
    def get_updates(self, offset=None, timeout: int = 0) -> list:
        """Return unconfirmed updates (earliest first)."""

    @abstractmethod
    def answer_callback_query(self, callback_query_id: str, text=None) -> None:
        """Acknowledge a button press (toast shown to the reviewer)."""

    @abstractmethod
    def edit_message_reply_markup(self, chat_id, message_id,
                                  reply_markup) -> None:
        """Replace (or clear) the inline keyboard of a message."""


def build_callback_data(action: str, decision_id: str, nonce: str) -> str:
    """Build callback_data for one button. Raises if it exceeds 64 bytes."""
    if action not in ACTIONS:
        raise TelegramError(f"unknown callback action: {action}")
    data = f"{action}:{decision_id}:{nonce}"
    if len(data.encode("utf-8")) > MAX_CALLBACK_DATA_BYTES:
        raise TelegramError(
            f"callback_data is {len(data.encode('utf-8'))} bytes, "
            f"over the {MAX_CALLBACK_DATA_BYTES} byte limit"
        )
    return data


def parse_callback_data(data: str):
    """Parse callback_data. Returns (action, decision_id, nonce) or None
    when the payload is not one of ours."""
    if not isinstance(data, str):
        return None
    parts = data.split(":")
    if len(parts) != 3 or parts[0] not in ACTIONS:
        return None
    return parts[0], parts[1], parts[2]


def build_keyboard(decision_id: str, nonce: str) -> dict:
    """One row, three buttons: approve / reject / request changes."""
    return {
        "inline_keyboard": [
            [
                {"text": f"{ACTION_LABELS[a]}",
                 "callback_data": build_callback_data(a, decision_id, nonce)}
                for a in ("approve", "reject", "changes")
            ]
        ]
    }


def build_review_caption(title: str, video_id: int, script_version: int,
                         caption_version: int, sha256: str) -> str:
    """Short caption for the video itself (Telegram caps captions at
    1024 characters). The full review text goes in a separate message."""
    caption = (
        f"مراجعة فيديو #{video_id}\n"
        f"{title}\n"
        f"النص v{script_version} | التعليق v{caption_version}\n"
        f"sha256: {sha256[:12]}…"
    )
    return caption[:1024]


def build_review_text(video_id: int, title: str, status: str,
                      script_version: int, caption_version: int,
                      sha256: str, verification_status: str,
                      sources: list) -> str:
    """Full review message: binding versions, verification, sources."""
    lines = [
        f"مراجعة فيديو #{video_id}",
        f"العنوان: {title}",
        f"الحالة: {status}",
        f"النص v{script_version} | التعليق v{caption_version}",
        f"sha256: {sha256}",
        f"التحقق: {verification_status}",
        "",
        "المصادر:",
    ]
    shown = sources[:8]
    for src in shown:
        date = f" ({src['data_date']})" if src.get("data_date") else ""
        lines.append(f"• [{src['kind']}] {src['url']}{date}")
    if len(sources) > len(shown):
        lines.append(f"• … و{len(sources) - len(shown)} مصادر أخرى")
    if not sources:
        lines.append("• لا مصادر مسجلة — راجع قبل الموافقة")
    lines += [
        "",
        "عدم الرد لا يعني الموافقة — لن يُنشر الفيديو بدون موافقة صريحة.",
    ]
    text = "\n".join(lines)
    return text[:4096]


class TelegramBotClient(TelegramClient):
    """Real Bot API client (stdlib urllib). One instance per bot token."""

    def __init__(self, token: str):
        if not token:
            raise TelegramError("a Telegram bot token is required")
        self._token = token

    # -- low level --------------------------------------------------------
    def _post_json(self, method: str, payload: dict) -> dict:
        url = f"{TELEGRAM_API_BASE}/bot{self._token}/{method}"
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url, data=data,
            headers={"Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise TelegramError(
                f"Telegram {method} failed: HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise TelegramError(f"Telegram {method} failed: {exc}") from exc
        if not body.get("ok"):
            raise TelegramError(
                f"Telegram {method} failed: {body.get('description')}")
        return body["result"]

    def _post_video(self, chat_id, video_path: str, caption: str) -> dict:
        """Multipart upload for sendVideo (video must be a file upload)."""
        boundary = "----factory-telegram-boundary"
        with open(video_path, "rb") as fh:
            video_bytes = fh.read()
        fields = {
            "chat_id": str(chat_id),
            "caption": caption,
            "supports_streaming": "true",
        }
        parts = []
        for name, value in fields.items():
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n".encode("utf-8"))
        filename = os.path.basename(video_path)
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="video"; '
            f'filename="{filename}"\r\n'
            "Content-Type: video/mp4\r\n\r\n".encode("utf-8"))
        parts.append(video_bytes)
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)
        url = f"{TELEGRAM_API_BASE}/bot{self._token}/sendVideo"
        request = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise TelegramError(
                f"Telegram sendVideo failed: HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise TelegramError(f"Telegram sendVideo failed: {exc}") from exc
        if not result.get("ok"):
            raise TelegramError(
                f"Telegram sendVideo failed: {result.get('description')}")
        return result["result"]

    # -- TelegramClient ----------------------------------------------------
    def send_video(self, chat_id, video_path: str, caption: str) -> str:
        result = self._post_video(chat_id, video_path, caption)
        return str(result["message_id"])

    def send_message(self, chat_id, text: str, reply_markup=None) -> str:
        payload = {"chat_id": chat_id, "text": text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        result = self._post_json("sendMessage", payload)
        return str(result["message_id"])

    def get_updates(self, offset=None, timeout: int = 0) -> list:
        payload = {"timeout": timeout}
        if offset:
            payload["offset"] = offset
        return self._post_json("getUpdates", payload)

    def answer_callback_query(self, callback_query_id: str, text=None) -> None:
        payload = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        self._post_json("answerCallbackQuery", payload)

    def edit_message_reply_markup(self, chat_id, message_id,
                                  reply_markup) -> None:
        payload = {
            "chat_id": chat_id,
            "message_id": message_id,
            "reply_markup": reply_markup,
        }
        self._post_json("editMessageReplyMarkup", payload)
