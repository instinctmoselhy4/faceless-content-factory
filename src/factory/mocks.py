"""Deterministic mock providers. No network, no randomness.

Every mock derives its output from a SHA-256 of its input, so the same
input always produces the same output — reruns are identical.
"""

from __future__ import annotations

import hashlib

from .interfaces import (
    ApprovalChannel,
    LLMProvider,
    MusicProvider,
    Publisher,
    StockProvider,
    StorageHost,
    TTSProvider,
)
from .telegram import TelegramClient


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class MockLLM(LLMProvider):
    def generate(self, prompt: str) -> str:
        return f"mock-text:{_digest(prompt)[:16]}"


class MockTTS(TTSProvider):
    def synthesize(self, text: str, voice: str) -> bytes:
        return b"MOCK-AUDIO:" + _digest(f"{voice}:{text}").encode("ascii")


class MockStock(StockProvider):
    def search(self, query: str) -> list:
        digest = _digest(query)[:12]
        return [
            {
                "id": f"mock-stock-{digest}",
                "provider": "mock-stock",
                "url": f"https://example.invalid/stock/{digest}.mp4",
                "licence": "mock-licence",
            }
        ]


class MockMusic(MusicProvider):
    def search(self, mood: str) -> list:
        digest = _digest(mood)[:12]
        return [
            {
                "id": f"mock-music-{digest}",
                "provider": "mock-music",
                "url": f"https://example.invalid/music/{digest}.mp3",
                "licence": "mock-licence-cc0",
            }
        ]


class MockStorage(StorageHost):
    def upload(self, local_path: str, key: str) -> str:
        return f"https://example.invalid/hosted/{key}"


class MockPublisher(Publisher):
    def publish(self, video_url: str, caption: str) -> str:
        return f"mock-media-{_digest(video_url + caption)[:12]}"


class MockApprovalChannel(ApprovalChannel):
    """In-memory outbox only. No messaging code in this phase."""

    def __init__(self):
        self.sent: list = []

    def send_for_review(self, video_id: int, summary: str) -> str:
        message_id = f"mock-message-{video_id}-{len(self.sent) + 1}"
        self.sent.append(
            {"message_id": message_id, "video_id": video_id, "summary": summary}
        )
        return message_id


class MockTelegramClient(TelegramClient):
    """Deterministic in-memory Telegram stand-in. No network.

    Sent videos/messages are recorded in order with sequential message
    ids (mock-tg-1, mock-tg-2, ...). getUpdates returns the queued updates
    verbatim, filtered by offset, so tests can script exact deliveries —
    including delivering the same update twice.
    """

    def __init__(self, updates=None):
        self.sent_videos: list = []
        self.sent_messages: list = []
        self.answered: list = []
        self.edited: list = []
        self.updates: list = list(updates or [])
        self.get_updates_calls: list = []
        self._next_message_id = 1

    def _next_id(self) -> str:
        message_id = f"mock-tg-{self._next_message_id}"
        self._next_message_id += 1
        return message_id

    def send_video(self, chat_id, video_path: str, caption: str) -> str:
        message_id = self._next_id()
        self.sent_videos.append(
            {"message_id": message_id, "chat_id": chat_id,
             "video_path": video_path, "caption": caption}
        )
        return message_id

    def send_message(self, chat_id, text: str, reply_markup=None) -> str:
        message_id = self._next_id()
        self.sent_messages.append(
            {"message_id": message_id, "chat_id": chat_id,
             "text": text, "reply_markup": reply_markup}
        )
        return message_id

    def get_updates(self, offset=None, timeout: int = 0) -> list:
        self.get_updates_calls.append(offset)
        if offset:
            return [u for u in self.updates if u["update_id"] >= offset]
        return list(self.updates)

    def answer_callback_query(self, callback_query_id: str, text=None) -> None:
        self.answered.append(
            {"callback_query_id": callback_query_id, "text": text})

    def edit_message_reply_markup(self, chat_id, message_id,
                                  reply_markup) -> None:
        self.edited.append(
            {"chat_id": chat_id, "message_id": message_id,
             "reply_markup": reply_markup})
