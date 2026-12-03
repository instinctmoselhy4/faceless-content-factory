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
from .instagram import (
    STATUS_FINISHED,
    STATUS_IN_PROGRESS,
    InstagramClient,
    InstagramError,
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


class MockInstagramClient(InstagramClient):
    """Deterministic in-memory Instagram stand-in. No network.

    The container lifecycle is scripted: each container_status call
    returns the next entry of `status_script` (default
    ["IN_PROGRESS", "FINISHED"]). When the script runs out it stays
    FINISHED, so a default client always completes. Pass ["ERROR"] or
    ["IN_PROGRESS", "EXPIRED"] to script a failed container. All calls
    are recorded, so tests can prove a second publish made no new API
    call. publish_container refuses a container that is not FINISHED,
    exactly like the real flow must.
    """

    def __init__(self, status_script=None):
        self.status_script = list(
            status_script if status_script is not None
            else [STATUS_IN_PROGRESS, STATUS_FINISHED])
        self.created: list = []
        self.status_calls: list = []
        self.published: list = []
        self.media_lookups: list = []
        self._statuses: dict = {}
        self._last_status: dict = {}
        self._next_container = 1
        self._next_media = 1

    def create_container(self, video_url: str, caption: str,
                         cover_url: str = None, thumb_offset: int = None,
                         share_to_feed: bool = None) -> str:
        container_id = f"mock-ig-container-{self._next_container}"
        self._next_container += 1
        self.created.append(
            {"container_id": container_id, "video_url": video_url,
             "caption": caption, "cover_url": cover_url,
             "thumb_offset": thumb_offset, "share_to_feed": share_to_feed})
        self._statuses[container_id] = list(self.status_script)
        return container_id

    def container_status(self, container_id: str) -> str:
        self.status_calls.append(container_id)
        script = self._statuses.get(container_id)
        if script is None:
            raise InstagramError(f"unknown container: {container_id}")
        status = script.pop(0) if script else STATUS_FINISHED
        self._last_status[container_id] = status
        return status

    def publish_container(self, container_id: str) -> str:
        if container_id not in self._statuses:
            raise InstagramError(f"unknown container: {container_id}")
        # The last status the poller saw must be FINISHED: publishing an
        # unfinished container is refused, never attempted.
        if self._last_status.get(container_id) != STATUS_FINISHED:
            raise InstagramError(
                f"container {container_id} is not FINISHED; refusing "
                "to publish")
        media_id = f"mock-ig-media-{self._next_media}"
        self._next_media += 1
        self.published.append(
            {"container_id": container_id, "media_id": media_id})
        return media_id

    def get_media(self, media_id: str) -> dict:
        self.media_lookups.append(media_id)
        return {"id": media_id, "media_type": "REELS",
                "permalink": f"https://example.invalid/reel/{media_id}"}
